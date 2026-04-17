# Hot reload — what it does, what it doesn't

**Status: opt-in, experimental in v0.1.**

Pydaemon keeps one Python interpreter alive so Django (or any framework) boots once. Without reload, the daemon also caches every module you ever imported — edits to your code aren't picked up until you restart the daemon.

Hot reload invalidates changed modules between runs, so edits are visible on the next `pydaemon run`. It sounds simple. It isn't. This document tells you exactly where the feature works, where it doesn't, and why.

Read this before enabling reload. If you don't have time, don't enable it.

## The one-paragraph summary

Reload **works** for editing **function bodies, method implementations, and adding new methods/functions**. Reload **breaks down** around **object identity, module-level side effects, and framework registrations**. Use it for fast iteration on logic, not as a production hot-patch system.

## Enabling

Off by default. Two ways to turn on:

**Config** — `.pydaemon.json`:
```json
{
  "reload": {
    "enabled": true
  }
}
```

**Per-invocation** — `pydaemon run --reload script.py` (overrides config).

**Override off** — `pydaemon run --no-reload script.py` even if config enabled.

## What works

### ✅ Editing a function body

```python
# utils.py
def format_price(n):
    return f"${n}"           # edit to "${n:.2f}"
```
Next run sees new formatting. Existing function references (variables bound to `format_price` before reload) also see new code — pydaemon swaps the function's `__code__` object in-place, keeps the function object identity.

### ✅ Editing a method body

```python
class Pricer:
    def calc(self, n):
        return n * 1.1       # edit multiplier
```
Works on all existing instances too. `old_pricer.calc(100)` sees new multiplier without recreating `old_pricer`.

### ✅ Adding new functions / methods / attributes

New names appear in the module. Old instances of edited classes get the new method.

### ✅ Editing a class body (with caveats — see below)

Changing method implementations, adding methods, changing docstrings — all fine. Instances keep working because pydaemon swaps their `__class__` pointer.

## What partially works

### ⚠️ Changing `__init__`

New instances get the new init. Old instances keep their original attribute set. If you *remove* a field from `__init__`, old instances still have it as an attribute.

```python
class User:
    def __init__(self):
        self.name = ""
        self.email = ""       # delete this line
```
`old_user.email` still returns `""`. `new_user.email` raises `AttributeError`. Confusing.

### ⚠️ Changing class attributes / defaults

```python
class Config:
    timeout = 30              # change to 60
```
Class-level attribute updates. Instance-level overrides (`self.timeout = 30` set in `__init__` on old instances) don't change.

### ✅ `from X import Y` in another file (cascade)

```python
# a.py
from b import func

# b.py  — edit func here
```
Pydaemon tracks `from X import Y` statements via AST scan and reloads modules in topological order. Editing `b.py` automatically also reloads `a.py` so its bound name `func` points at the new code. Deep chains (A ← B ← C) work the same way: A reloads first, then B, then C.

Cycle in the import graph? Pydaemon orders what it can, then reloads the rest in arbitrary order. No deadlock.

### ⚠️ `__init__.py` files

Package `__init__.py` files are loaded by Django/FastAPI/etc. during **bootstrap**, before pydaemon starts watching. They are permanently frozen — edits are silently ignored.

Workaround: move code out of `__init__.py` into a submodule, import it from `__init__.py`.

## What doesn't work

### ❌ Enum identity

```python
class Color(Enum):
    RED = 1
```
Reload the module → `Color.RED` is a new object.

```python
c = Color.RED        # before reload
# ... reload ...
c is Color.RED       # False
c == Color.RED       # True
```
`is` comparisons break. Sets/dicts using Enum members as keys → lookup misses. Not fixable by pydaemon; Python's Enum creates new members on each class creation.

**Workaround:** restart daemon after editing an Enum, or use `==` only.

### ❌ Pickled objects

Serialize an instance before reload, deserialize after reload — may break. Pickle encodes class path + attribute list; reload changes class identity and possibly attributes. AttributeError or silent wrong unpickle.

**Workaround:** don't pickle across reloads. If you have pickled state in a cache/DB, restart daemon when schema changes.

### ❌ Module-level side effects

Any code that runs at module top level and *registers something globally* will re-register on reload, duplicating itself.

```python
# worker.py — top level
logging.getLogger("app").addHandler(FileHandler("log"))     # 2× after reload
signal.signal(SIGINT, my_handler)                            # chain broken
atexit.register(cleanup)                                     # runs twice at exit
threading.Thread(target=bg_worker, daemon=True).start()      # extra thread each reload
requests.Session.request = patched_request                   # monkey-patch re-applied
```

**Rule of thumb:** if your module has side effects at import, those side effects will fire *every time* the module reloads. Within 5–10 edits you'll have duplicated state that's hard to debug.

**Fix — `pydaemon.reloader.once()`**

Wrap module-level side effects so they run exactly once per daemon process, not once per reload:

```python
from pydaemon.reloader import once

if once():
    logging.getLogger("app").addHandler(FileHandler("log"))
    signal.signal(SIGINT, cleanup)
    atexit.register(shutdown)
    threading.Thread(target=bg_worker, daemon=True).start()
```

`once()` uses the caller's file + line as a default key. State persists across reloads; resets only on daemon restart. Pass a custom key if you have multiple independent side-effect blocks in one file.

Move side effects into explicit setup functions called from `bootstrap()` when practical — even cleaner than `once()`.

### ❌ Framework class registrations

Django models, SQLAlchemy declarative classes, Pydantic models, Celery tasks — all use metaclass magic to register the class in a global registry at class-creation time. Reloading the module re-registers.

**Django**: "Model class X was already registered" warning, unless pydaemon unregisters first. Bootstrap hook handles this (see [hooks](#framework-cleanup-hooks) below).

**SQLAlchemy**: duplicate mappers raise `InvalidRequestError`. Needs similar hook.

**Celery**: re-registers task by name — mostly fine because registry is keyed by name.

**Pydantic v2**: model re-validation should work; field class identity may confuse `isinstance` checks on schemas.

### ❌ ABC `register()` calls

```python
from abc import ABC
class Readable(ABC): ...
Readable.register(FileWrapper)   # module top level
```
Reload clears `Readable._abc_registry`. Instances of `FileWrapper` stop being `isinstance` of `Readable`.

**Workaround:** use `class FileWrapper(Readable)` inheritance instead of `register()`.

### ❌ C extensions

`.so` / `.pyd` files have no Python source. Pydaemon skips them — same as IPython's `%autoreload`. If you're developing a C extension, reload can't help; rebuild + daemon restart.

### ❌ `__slots__` changes

```python
class Point:
    __slots__ = ("x", "y")    # add "z"
```
Memory layout of existing instances is fixed at class creation. Reload swaps `__class__` but underlying storage still has 2 slots. Access to `new.z` on old instance → AttributeError.

## Framework cleanup hooks

Some frameworks need explicit cleanup when a module reloads. Pydaemon's core is framework-agnostic — cleanup is registered by the user via a plugin hook.

### Shipped plugins

- `pydaemon.hooks.django.unregister_models` — removes Django model classes from the app registry before the module is dropped.

More can be added under `pydaemon.hooks.*`. Each plugin guards its framework import, so importing it is safe even when the framework isn't installed (no-op in that case).

### Example: Django

```python
# local_dev/django_daemon.py
from pydaemon.server import get_server_with_bootstrap
from pydaemon.hooks.django import unregister_models


def bootstrap_django():
    import django
    django.setup()


server = get_server_with_bootstrap(
    "/tmp/buildots-django-daemon.sock",
    bootstrap_django,
    reload_enabled=True,
)
server.reloader.on_before_drop(unregister_models)
server.serve_forever()
```

### Writing your own plugin

A plugin is just a callable that takes a module and cleans up whatever state that module registered globally:

```python
def unregister_sqlalchemy_mappers(mod):
    try:
        from sqlalchemy.orm import DeclarativeBase
    except ImportError:
        return
    for obj in vars(mod).values():
        if isinstance(obj, type) and issubclass(obj, DeclarativeBase):
            # dispose the class's mapper from the registry
            ...

server.reloader.on_before_drop(unregister_sqlalchemy_mappers)
```

Register as many hooks as you need. Each runs in registration order before `sys.modules[name]` is dropped.

The hook runs *before* each module is dropped from `sys.modules`. Use it to unregister from framework registries, close resources, or log the event.

**Hook safety contract:**
- Hooks run on the daemon's main thread (blocks next `run` until they finish). Keep them fast.
- Exceptions in one hook don't stop others. Logged to stderr.
- Don't do I/O or blocking calls.
- Don't capture the passed-in module in a long-lived closure — it prevents GC.

## Acceptance criteria

Pydaemon v0.1 reload is considered "working" if:

1. Edit a function body → next run prints new output. ✅
2. Edit a method → existing instances see new behavior. ✅
3. Add a new function → callable after reload. ✅
4. Edit a file with syntax error → reload logs error, old module stays, daemon survives. ✅
5. Edit a `from X import Y` dependency → caller sees new code (**cascade: v0.3**).
6. Edit `__init__.py` → silently skipped, documented limitation.
7. Edit an Enum → next run uses new Enum class, `is` comparisons from old values break (documented).
8. Edit a Django model → hook unregisters, no "already registered" warning (when hook installed).
9. Reload takes <50ms for typical project (200-500 modules).
10. Watcher idle CPU <1%.

## When to restart instead of relying on reload

Restart the daemon (kill + re-start) when you:

- Change an `__init__.py`
- Add a new Django app to `INSTALLED_APPS`
- Change database schema (migration applied)
- Edit settings / config that was read at bootstrap
- Change a C extension
- Edit an Enum or dataclass that's heavily used
- See confusing behavior you can't explain

Restart takes 4 seconds. Debugging reload edge cases takes hours. Pick the cheaper option.

## How pydaemon's reload compares

| | pydaemon | IPython `%autoreload` | jurigged | Django `runserver` |
|---|---|---|---|---|
| In-process | ✓ | ✓ | ✓ | ✗ (restarts) |
| Editor-integrated | ✓ | ✗ (REPL only) | ✗ | ✗ |
| Function identity preserved | ✓ | ✓ | ✓ | n/a |
| Instance class swap | ✓ | ✓ | ✗ | n/a |
| Cascade (A imports B) | v0.3 | Partial (mode 3) | ✗ | ✓ (full restart) |
| Framework hooks | ✓ (user-registered) | ✗ | ✗ | n/a |
| Battle-tested | ✗ (new) | ✓ (15+ years) | ~3 years | Django's age |

Pydaemon's reload engine is a pragmatic extraction of IPython's core algorithm — same core mechanism, less magic around it, no IPython coupling. IPython remains the gold standard; pydaemon aims for "good enough for an editor daemon."

## One more time: the trade

**You get**: 4 seconds of Django bootstrap amortized across a dev session; edits visible in the next `pydaemon run` without leaving your editor.

**You pay**: a list of caveats that requires knowing this document's content. The longer the daemon runs, the more subtle state drift accumulates. Restart hourly if you feel something's off — it's cheap.

If that trade sounds fine for your dev loop, enable reload. If it sounds like a debugging headache waiting to happen, leave it off and restart the daemon when you need changes.
