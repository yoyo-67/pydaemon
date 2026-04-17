"""File watcher thread that feeds the Reloader's pending queue.

Wraps watchfiles (Rust notify backend) in a daemon thread. Zero idle cost —
events arrive via inotify/FSEvents/ReadDirectoryChangesW.

Features:
- include/exclude glob patterns (uvicorn-style)
- nuclear trigger callback: if a changed file matches a "must restart" glob
  (e.g. __init__.py, settings.py), invoke the callback instead of reloading
"""
from __future__ import annotations

import fnmatch
import logging
import os
import threading
from typing import Callable, Iterable

log = logging.getLogger("pydaemon.watcher")


class Watcher:
    """Background file watcher. Populates `reloader.pending` on each change event.

    nuclear_patterns: globs that, when matched, trigger `on_nuclear(path)` instead
    of enqueueing the change. Use for files that cannot be reloaded in-process
    (__init__.py, settings.py, etc.) — the caller should os.execv-restart.
    """

    def __init__(
        self,
        reloader,
        watch_dirs: Iterable[str],
        include: Iterable[str] | None = None,
        exclude: Iterable[str] | None = None,
        nuclear_patterns: Iterable[str] | None = None,
        on_nuclear: Callable[[str], None] | None = None,
        debounce_ms: int = 400,
    ) -> None:
        self.reloader = reloader
        self.watch_dirs = [d for d in watch_dirs if d]
        self.include = list(include or ["*.py"])
        self.exclude = list(exclude or ["**/__pycache__/**", "**/.git/**", "**/.venv/**",
                                        "**/site-packages/**", "**/migrations/**"])
        self.nuclear_patterns = list(nuclear_patterns or [])
        self.on_nuclear = on_nuclear
        self.debounce_ms = debounce_ms
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if not self.watch_dirs:
            log.warning("no watch dirs configured; watcher disabled")
            return
        self._thread = threading.Thread(
            target=self._loop, name="pydaemon-watcher", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _matches(self, path: str, patterns: Iterable[str]) -> bool:
        return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(os.path.basename(path), p)
                   for p in patterns)

    def _should_watch(self, path: str) -> bool:
        if self._matches(path, self.exclude):
            return False
        if not self._matches(path, self.include):
            return False
        return True

    def _loop(self) -> None:
        from watchfiles import watch
        try:
            for changes in watch(
                *self.watch_dirs,
                watch_filter=lambda _change, path: self._should_watch(path),
                debounce=self.debounce_ms,
                stop_event=self._stop,
                raise_interrupt=False,
            ):
                paths = {path for _, path in changes}
                if not paths:
                    continue

                nuclear_hit = next(
                    (p for p in paths if self._matches(p, self.nuclear_patterns)),
                    None,
                )
                if nuclear_hit and self.on_nuclear:
                    self.on_nuclear(nuclear_hit)
                    return  # nuclear callback should replace the process; stop the loop

                self.reloader.enqueue_paths(paths)
        except Exception:
            log.exception("watcher crashed; file reloads will be mtime-only")
