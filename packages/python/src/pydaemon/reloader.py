"""In-process module reloader.

Core reload algorithm — object-identity-preserving module reload — is adapted
from IPython's autoreload extension (IPython/extensions/autoreload.py,
BSD-3-Clause). Swaps function __code__ in place and swaps instance __class__
via gc.get_referrers, so existing references keep working after a module is
re-executed.

Stripped of IPython coupling: no %magic, no shell.user_ns, no AST import
tracker. Added: hook registry (on_before_drop), frozen-bootstrap snapshot,
thread-safe pending queue, importlib cache invalidation.
"""
from __future__ import annotations

import ast
import gc
import importlib
import importlib.util
import logging
import os
import sys
import threading
import traceback
import types
import weakref
from collections import deque
from typing import Callable

log = logging.getLogger("pydaemon.reloader")


# ---------------------------------------------------------------------------
# once() — user-facing idempotency helper for module-level side effects
# ---------------------------------------------------------------------------

_once_fired: set[str] = set()


def once(key: str | None = None) -> bool:
    """Return True on first call per key; False on subsequent reloads.

    Use to guard module-level side effects that must not re-run on reload:

        # worker.py
        from pydaemon.reloader import once

        if once():
            logging.getLogger("app").addHandler(FileHandler("log"))
            signal.signal(SIGINT, cleanup)
            atexit.register(shutdown)

    Key defaults to "<filename>:<lineno>" of the caller. Pass a custom key
    when you need two `once()` calls in the same file to be independent
    (e.g., one in each class).

    State persists across module reloads (lives in the reloader's process).
    Resets only on daemon restart.
    """
    if key is None:
        frame = sys._getframe(1)
        key = f"{frame.f_code.co_filename}:{frame.f_lineno}"
    if key in _once_fired:
        return False
    _once_fired.add(key)
    return True

_func_attrs = ["__code__", "__defaults__", "__doc__", "__closure__", "__globals__", "__dict__"]


class Reloader:
    """Tracks module mtimes post-bootstrap; re-imports changed files with object identity preserved."""

    def __init__(self) -> None:
        self.frozen: set[str] = set()
        self.mtimes: dict[str, float] = {}
        self.old_objects: dict[tuple[str, str], list] = {}
        self.failed: dict[str, float] = {}
        self.hooks: list[Callable[[types.ModuleType], None]] = []
        self.pending: set[str] = set()
        self._lock = threading.Lock()
        # Import graph for `from X import Y` cascade. imports_from[A] = {X, Y}
        # means A does `from X import ...` / `from Y import ...`.
        # importers[X] = {A, B} means A and B import from X.
        self.imports_from: dict[str, set[str]] = {}
        self.importers: dict[str, set[str]] = {}

    def freeze_bootstrap(self) -> None:
        """Snapshot current sys.modules as 'never reload'. Call after framework bootstrap."""
        self.frozen = set(sys.modules)

    def snapshot_new_modules(self) -> None:
        """Record current mtime + import graph for any non-frozen module not yet tracked.

        Call after user code executes — any module imported during the run
        gets its baseline mtime here so the NEXT edit is detectable.
        """
        for name, mod in list(sys.modules.items()):
            if name in self.frozen or name in self.mtimes:
                continue
            mtime = _mtime(mod)
            if mtime is None:
                continue
            self.mtimes[name] = mtime
            self._index_imports(name, mod)

    def _index_imports(self, name: str, mod: types.ModuleType) -> None:
        """Parse module source, record `from X import Y` edges for cascade."""
        f = _source_file(mod)
        if f is None:
            return
        try:
            with open(f, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=f)
        except (OSError, SyntaxError):
            return
        package = getattr(mod, "__package__", "") or ""
        deps: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            try:
                resolved = importlib.util.resolve_name(
                    ("." * node.level) + (node.module or ""), package or None
                )
            except (ImportError, ValueError):
                continue
            if resolved:
                deps.add(resolved)
        # Remove stale edges from previous indexing of this name
        for old_dep in self.imports_from.get(name, ()):
            self.importers.get(old_dep, set()).discard(name)
        self.imports_from[name] = deps
        for dep in deps:
            self.importers.setdefault(dep, set()).add(name)

    def on_before_drop(self, fn: Callable[[types.ModuleType], None]) -> None:
        """Register a hook called with the old module object before reload.

        Use for framework cleanup (unregister Django models, dispose SQLA mappers, etc.).
        Runs on main thread; keep hooks fast and non-blocking.
        """
        self.hooks.append(fn)

    def enqueue_paths(self, paths: set[str]) -> None:
        """Thread-safe: mark modules matching these file paths for reload on next drain."""
        if not paths:
            return
        norm = {os.path.abspath(p) for p in paths}
        with self._lock:
            for name, mod in list(sys.modules.items()):
                if name in self.frozen:
                    continue
                f = _source_file(mod)
                if f and os.path.abspath(f) in norm:
                    self.pending.add(name)

    def drain_and_apply(self) -> tuple[list[str], list[dict]]:
        """Scan for changes, apply reloads, return (dropped_names, errors)."""
        dropped: list[str] = []
        errors: list[dict] = []

        # Start with anything enqueued by external watcher
        with self._lock:
            candidates = set(self.pending)
            self.pending.clear()

        # Also mtime-scan (v0.1 fallback when watcher absent or missed an event)
        candidates.update(self._scan_mtimes())

        if not candidates:
            return [], []

        # Cascade: anything that does `from X import Y` where X is in candidates
        # must also reload so its bound names point at new X.
        candidates = self._cascade(candidates)

        # Topological order: a module reloads AFTER its deps (so re-exec sees new deps).
        ordered = self._topo_order(candidates)

        importlib.invalidate_caches()

        for name in ordered:
            mod = sys.modules.get(name)
            if mod is None or name in self.frozen:
                continue
            try:
                for hook in self.hooks:
                    try:
                        hook(mod)
                    except Exception:
                        errors.append({"module": name, "phase": "hook",
                                       "traceback": traceback.format_exc()})
                _superreload(mod, self.old_objects)
                dropped.append(name)
                f = _source_file(mod)
                if f and f in self.failed:
                    del self.failed[f]
            except Exception:
                tb = traceback.format_exc()
                errors.append({"module": name, "phase": "reload", "traceback": tb})
                f = _source_file(mod)
                if f:
                    self.failed[f] = self.mtimes.get(name, 0)
                log.warning("reload failed for %s: %s", name, tb.splitlines()[-1])

        return dropped, errors

    def _cascade(self, changed: set[str]) -> set[str]:
        """Expand `changed` to include every transitive `from X import Y` consumer."""
        out = set(changed)
        queue = deque(changed)
        while queue:
            dep = queue.popleft()
            for importer in self.importers.get(dep, ()):
                if importer in out or importer in self.frozen:
                    continue
                if importer not in sys.modules:
                    continue
                out.add(importer)
                queue.append(importer)
        return out

    def _topo_order(self, nodes: set[str]) -> list[str]:
        """Kahn: reload deps before dependents. Cycles broken by arbitrary order."""
        in_deg = {n: 0 for n in nodes}
        for n in nodes:
            for dep in self.imports_from.get(n, ()):
                if dep in nodes:
                    in_deg[n] += 1
        queue = deque(n for n, d in in_deg.items() if d == 0)
        out: list[str] = []
        while queue:
            n = queue.popleft()
            out.append(n)
            for m in nodes:
                if n in self.imports_from.get(m, ()):
                    in_deg[m] -= 1
                    if in_deg[m] == 0:
                        queue.append(m)
        # Append anything left (cycles) in arbitrary order
        for n in nodes:
            if n not in out:
                out.append(n)
        return out

    def _scan_mtimes(self) -> set[str]:
        """Return names of modules whose source mtime has advanced since last snapshot."""
        changed: set[str] = set()
        for name, mod in list(sys.modules.items()):
            if name in self.frozen:
                continue
            mtime = _mtime(mod)
            if mtime is None:
                continue
            prev = self.mtimes.get(name)
            if prev is None:
                self.mtimes[name] = mtime
                continue
            if mtime > prev:
                # Skip if last reload of this source already failed at this mtime.
                f = _source_file(mod)
                if f and self.failed.get(f) == mtime:
                    continue
                changed.add(name)
                self.mtimes[name] = mtime
        return changed


# ---------------------------------------------------------------------------
# Mtime helpers
# ---------------------------------------------------------------------------

def _source_file(mod: types.ModuleType | None) -> str | None:
    if mod is None:
        return None
    f = getattr(mod, "__file__", None)
    if not f:
        return None
    # Skip C extensions and bytecode-only files
    if not f.endswith(".py"):
        return None
    name = getattr(mod, "__name__", None)
    if name in (None, "__main__", "__mp_main__"):
        return None
    return f


def _mtime(mod: types.ModuleType | None) -> float | None:
    f = _source_file(mod)
    if f is None:
        return None
    try:
        return os.path.getmtime(f)
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Object patching — adapted from IPython autoreload (BSD-3-Clause)
# ---------------------------------------------------------------------------

def _update_function(old, new) -> None:
    for name in _func_attrs:
        try:
            setattr(old, name, getattr(new, name))
        except (AttributeError, TypeError):
            pass


def _update_instances(old, new) -> None:
    """Swap __class__ on every live instance of old class."""
    for ref in gc.get_referrers(old):
        if type(ref) is old:
            try:
                object.__setattr__(ref, "__class__", new)
            except TypeError:
                pass


def _update_class(old, new) -> None:
    for key in list(old.__dict__.keys()):
        old_obj = getattr(old, key)
        try:
            new_obj = getattr(new, key)
            if (old_obj == new_obj) is True:
                continue
        except AttributeError:
            try:
                delattr(old, key)
            except (AttributeError, TypeError):
                pass
            continue
        except ValueError:
            pass  # can't compare (e.g. numpy arrays)
        if _update_generic(old_obj, new_obj):
            continue
        try:
            setattr(old, key, getattr(new, key))
        except (AttributeError, TypeError):
            pass

    for key in list(new.__dict__.keys()):
        if key not in old.__dict__:
            try:
                setattr(old, key, getattr(new, key))
            except (AttributeError, TypeError):
                pass

    _update_instances(old, new)


def _update_property(old, new) -> None:
    _update_generic(old.fdel, new.fdel)
    _update_generic(old.fget, new.fget)
    _update_generic(old.fset, new.fset)


def _isinstance2(a, b, typ) -> bool:
    return isinstance(a, typ) and isinstance(b, typ)


_UPDATE_RULES = [
    (lambda a, b: _isinstance2(a, b, type), _update_class),
    (lambda a, b: _isinstance2(a, b, types.FunctionType), _update_function),
    (lambda a, b: _isinstance2(a, b, property), _update_property),
    (lambda a, b: _isinstance2(a, b, types.MethodType),
     lambda a, b: _update_function(a.__func__, b.__func__)),
]


def _update_generic(a, b) -> bool:
    for check, update in _UPDATE_RULES:
        if check(a, b):
            update(a, b)
            return True
    return False


def _append_obj(module, old_objects, name, obj) -> bool:
    in_module = hasattr(obj, "__module__") and obj.__module__ == module.__name__
    if not in_module:
        return False
    key = (module.__name__, name)
    try:
        old_objects.setdefault(key, []).append(weakref.ref(obj))
    except TypeError:
        pass
    return True


def _superreload(module, old_objects) -> None:
    """Re-execute `module` while patching existing function/class references in place."""
    # Collect weakrefs to old objects defined in this module.
    # _append_obj handles the weakref bookkeeping internally.
    for name, obj in list(module.__dict__.items()):
        _append_obj(module, old_objects, name, obj)

    # Clear namespace (keep __name__ + __loader__), re-exec module
    old_dict = module.__dict__.copy()
    try:
        old_name = module.__name__
        module.__dict__.clear()
        module.__dict__["__name__"] = old_name
        if "__loader__" in old_dict:
            module.__dict__["__loader__"] = old_dict["__loader__"]
    except (TypeError, AttributeError, KeyError):
        pass

    try:
        module = importlib.reload(module)
    except Exception:
        # Rollback: restore the namespace so module isn't half-dead
        module.__dict__.update(old_dict)
        raise

    # Patch every old reference to point at the new object.
    # Dedupe by id() so a repeatedly-reloaded module doesn't leak weakrefs.
    for name, new_obj in list(module.__dict__.items()):
        key = (module.__name__, name)
        if key not in old_objects:
            continue
        surviving_refs = []
        seen: set[int] = set()
        for old_ref in old_objects[key]:
            old_obj = old_ref()
            if old_obj is None:
                continue
            oid = id(old_obj)
            if oid in seen:
                continue
            seen.add(oid)
            surviving_refs.append(old_ref)
            _update_generic(old_obj, new_obj)
        if surviving_refs:
            old_objects[key] = surviving_refs
        else:
            del old_objects[key]
