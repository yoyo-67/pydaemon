"""WSGI middleware: drain reloader before each request, snapshot after,
surface reload info via response headers.
"""
from __future__ import annotations

import html
import json
import logging
import sys
import time
import traceback
from typing import Callable

log = logging.getLogger("pydaemon.runserver")

ADMIN_PREFIX = "/__pyrun__"


class ReloadMiddleware:
    """Wraps a WSGI app. Before each request:
      1. drain_and_apply() — reload any changed modules
      2. dispatch to app
      3. snapshot_new_modules() for next request

    Headers added:
      X-Pydaemon-Reloaded: csv of reloaded module names
      X-Pydaemon-Reload-Ms: ms spent in reload step
      X-Pydaemon-Reload-Errors: count (only if >0)

    If reload fails `nuclear_threshold` times in a row, invokes
    `on_nuclear(reason)` — typically os.execv-based process restart.
    """

    def __init__(
        self,
        app: Callable,
        reloader,
        on_nuclear: Callable[[str], None] | None = None,
        nuclear_threshold: int = 3,
        nuclear_slow_ms: int = 2000,
        admin_enabled: bool = True,
    ) -> None:
        self.app = app
        self.reloader = reloader
        self.on_nuclear = on_nuclear
        self.nuclear_threshold = nuclear_threshold
        self.nuclear_slow_ms = nuclear_slow_ms
        self.admin_enabled = admin_enabled
        self._consecutive_failures = 0
        self._history: list[dict] = []
        self._started_at = time.time()

    def __call__(self, environ, start_response):
        if self.admin_enabled and environ.get("PATH_INFO", "").startswith(ADMIN_PREFIX):
            return self._admin(environ, start_response)

        t0 = time.monotonic()
        try:
            reloaded, errors = self.reloader.drain_and_apply()
        except Exception:
            return self._error_page(start_response, "reload crashed", traceback.format_exc())
        reload_ms = int((time.monotonic() - t0) * 1000)

        if reloaded or errors:
            self._history.append({
                "at": time.time(),
                "reloaded": reloaded,
                "errors": [{"module": e["module"], "phase": e["phase"]} for e in errors],
                "ms": reload_ms,
            })
            self._history = self._history[-50:]

            # Auto-nuclear on slowness: heap accumulates dead refs over many
            # reloads; gc.get_referrers scan becomes the bottleneck. Fresh
            # Python process fixes it.
            if (reloaded and reload_ms > self.nuclear_slow_ms and self.on_nuclear):
                self.on_nuclear(f"reload took {reload_ms}ms (> {self.nuclear_slow_ms}ms budget)")

        if errors:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.nuclear_threshold and self.on_nuclear:
                self.on_nuclear(f"reload failed {self._consecutive_failures}x")
                # on_nuclear does not return if it execs; fall through defensively.
            # Surface the first reload error as a 500. Keeps old code loaded;
            # next edit (fixing the error) will try again on the next request.
            first = errors[0]
            return self._error_page(
                start_response,
                f"reload failed: {first['module']} ({first['phase']})",
                first["traceback"],
                extra_headers=_reload_headers(reloaded, reload_ms, errors),
            )
        self._consecutive_failures = 0

        extra = _reload_headers(reloaded, reload_ms, errors)

        def _start(status, headers, exc_info=None):
            return start_response(status, list(headers) + extra, exc_info)

        try:
            result = self.app(environ, _start)
        except Exception:
            return self._error_page(
                start_response,
                "app raised",
                traceback.format_exc(),
                extra_headers=extra,
            )

        # Snapshot any newly imported modules for next request
        try:
            self.reloader.snapshot_new_modules()
        except Exception:
            log.exception("snapshot_new_modules crashed (non-fatal)")

        return result

    def _admin(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path == ADMIN_PREFIX + "/status" or path == ADMIN_PREFIX + "/":
            body = json.dumps({
                "uptime_s": int(time.time() - self._started_at),
                "consecutive_failures": self._consecutive_failures,
                "frozen_module_count": len(self.reloader.frozen),
                "tracked_module_count": len(self.reloader.mtimes),
                "importers": len(self.reloader.importers),
                "history": self._history[-20:],
                "python": sys.version.split()[0],
            }, indent=2).encode()
            start_response("200 OK", [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(body))),
            ])
            return [body]
        start_response("404 Not Found", [("Content-Type", "text/plain")])
        return [f"{ADMIN_PREFIX}/status is the only endpoint\n".encode()]

    @staticmethod
    def _error_page(start_response, title: str, tb: str, extra_headers=None):
        body = (
            "<!doctype html><meta charset=utf-8>"
            "<style>body{font:14px/1.5 ui-monospace,monospace;background:#111;color:#eee;padding:24px}"
            "h1{color:#f88;margin:0 0 12px}pre{background:#000;padding:16px;border-radius:6px;"
            "white-space:pre-wrap;border:1px solid #333}</style>"
            f"<h1>pydaemon: {html.escape(title)}</h1>"
            f"<pre>{html.escape(tb)}</pre>"
        ).encode("utf-8")
        headers = [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", str(len(body))),
        ]
        if extra_headers:
            headers.extend(extra_headers)
        start_response("500 Internal Server Error", headers)
        return [body]


def _reload_headers(reloaded, ms, errors) -> list:
    hdrs = [("X-Pydaemon-Reload-Ms", str(ms))]
    if reloaded:
        hdrs.append(("X-Pydaemon-Reloaded", ",".join(reloaded)[:4000]))
    if errors:
        hdrs.append(("X-Pydaemon-Reload-Errors", str(len(errors))))
    return hdrs
