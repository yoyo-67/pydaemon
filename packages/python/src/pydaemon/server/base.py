"""Accept loop + request dispatch. Port of django_daemon.py lines 41-94."""
from __future__ import annotations

import ctypes
import io
import os
import runpy
import select
import socket
import sys
import threading
import traceback
from typing import Any

from pydaemon.protocol import recv_msg, send_msg
from pydaemon.reloader import Reloader


class Server:
    """Generic socket server. Subclass and override `bootstrap()` to pre-load heavy imports."""

    def __init__(self, socket_path: str, reload_enabled: bool = False):
        self.socket_path = socket_path
        self.reload_enabled = reload_enabled
        self.reloader = Reloader()

    def bootstrap(self) -> None:
        """Override to pre-load heavy modules (Django, FastAPI, etc.) before accepting requests."""
        pass

    def serve_forever(self) -> None:
        self.bootstrap()
        self.reloader.freeze_bootstrap()

        # Ensure parent dir exists with user-only perms if we're creating it
        parent = os.path.dirname(self.socket_path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, mode=0o700, exist_ok=True)

        try:
            os.unlink(self.socket_path)
        except FileNotFoundError:
            pass

        # Pre-restrict umask so the socket is created with 0o600, closing the
        # window where another local user could connect before chmod.
        old_umask = os.umask(0o077)
        try:
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(self.socket_path)
        finally:
            os.umask(old_umask)
        os.chmod(self.socket_path, 0o600)
        srv.listen(1)

        sys.stderr.write(f"pydaemon: listening on {self.socket_path}\n")
        sys.stderr.flush()

        try:
            while True:
                conn, _ = srv.accept()
                try:
                    self._handle(conn)
                finally:
                    conn.close()
        finally:
            if os.path.exists(self.socket_path):
                os.unlink(self.socket_path)

    def _handle(self, conn: socket.socket) -> None:
        try:
            request = recv_msg(conn)
        except ConnectionError:
            return

        reload_active = self.reload_enabled and not request.get("no_reload")
        reloaded: list[str] = []
        reload_errors: list[dict] = []
        if reload_active:
            reloaded, reload_errors = self.reloader.drain_and_apply()

        result = self._run_with_abort(conn, request)
        if result is None:
            return  # aborted / client gone

        # Snapshot any modules imported during this run for next drain.
        if self.reload_enabled:
            self.reloader.snapshot_new_modules()

        if reload_active:
            result["reloaded"] = reloaded
            if reload_errors:
                result["reload_errors"] = reload_errors

        try:
            send_msg(conn, result)
        except (ConnectionError, BrokenPipeError, OSError):
            pass

    def _run_with_abort(self, conn: socket.socket, request: dict) -> dict | None:
        """Run _execute on a worker thread; poll conn for client disconnect to abort."""
        holder: dict[str, Any] = {}

        def target() -> None:
            holder["tid"] = threading.get_ident()
            holder["result"] = self._execute(request)

        t = threading.Thread(target=target, daemon=True)
        t.start()

        old_blocking = conn.getblocking()
        conn.setblocking(False)
        try:
            while t.is_alive():
                ready, _, _ = select.select([conn], [], [], 0.1)
                if not ready:
                    continue
                # Any activity on the conn while we're busy = abort signal.
                tid = holder.get("tid")
                if tid is not None:
                    _raise_in_thread(tid, KeyboardInterrupt)
                t.join(timeout=2)
                sys.stderr.write("pydaemon: aborted (client disconnected)\n")
                sys.stderr.flush()
                return None
            return holder.get("result")
        finally:
            try:
                conn.setblocking(old_blocking)
            except OSError:
                pass

    def _execute(self, request: dict) -> dict[str, Any]:
        code = request.get("code")
        script_path = request.get("script", "<buffer>")
        argv = request.get("argv", [script_path])

        sys.stderr.write(f"pydaemon: >>> {os.path.basename(script_path)}\n")
        sys.stderr.flush()

        old_stdout, old_stderr, old_argv = sys.stdout, sys.stderr, sys.argv
        old_syspath = sys.path[:]
        captured = io.StringIO()
        sys.stdout = captured
        sys.stderr = captured
        sys.argv = argv

        pkg_root, module_name, package = _package_context(script_path)
        if pkg_root:
            sys.path.insert(0, pkg_root)

        try:
            if code:
                name = module_name if module_name else "__main__"
                globals_dict: dict[str, Any] = {"__name__": name, "__file__": script_path}
                if package:
                    globals_dict["__package__"] = package
                exec(compile(code, script_path, "exec"), globals_dict)
            elif module_name:
                # Use dotted run_name so frameworks (Django, SQLAlchemy) that inspect
                # a class's __module__ can resolve its package. If we set "__main__"
                # here, Django rejects models with "doesn't declare an explicit app_label".
                # Side effect: `if __name__ == "__main__":` blocks don't fire for package files.
                runpy.run_module(module_name, run_name=module_name, alter_sys=True)
            else:
                runpy.run_path(script_path, run_name="__main__")
            return {"ok": True, "output": captured.getvalue()}
        except SystemExit as e:
            # Scripts calling sys.exit(0) are success; non-zero is failure.
            ok = e.code in (None, 0)
            return {"ok": ok, "output": captured.getvalue(), "error": None if ok else f"SystemExit: {e.code}"}
        except Exception:
            return {"ok": False, "output": captured.getvalue(), "error": traceback.format_exc()}
        finally:
            sys.stdout, sys.stderr, sys.argv = old_stdout, old_stderr, old_argv
            sys.path[:] = old_syspath


def _raise_in_thread(tid: int, exc_type: type) -> None:
    """Inject an exception into a running thread. Fires on next Python bytecode boundary."""
    res = ctypes.pythonapi.PyThreadState_SetAsyncExc(
        ctypes.c_ulong(tid), ctypes.py_object(exc_type)
    )
    if res > 1:
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(tid), None)


def _package_context(script_path: str) -> tuple[str | None, str | None, str | None]:
    """If script sits inside a package, return (package_root, dotted_module, package)."""
    if not script_path or not os.path.isfile(script_path):
        return None, None, None
    d = os.path.dirname(os.path.abspath(script_path))
    parts: list[str] = []
    while os.path.isfile(os.path.join(d, "__init__.py")):
        parts.insert(0, os.path.basename(d))
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    if not parts:
        return None, None, None
    stem = os.path.splitext(os.path.basename(script_path))[0]
    return d, ".".join(parts + [stem]), ".".join(parts)
