"""Accept loop + request dispatch. Port of django_daemon.py lines 41-94."""
from __future__ import annotations

import io
import os
import runpy
import socket
import sys
import traceback
from typing import Any

from pydaemon.protocol import recv_msg, send_msg


class Server:
    """Generic socket server. Subclass and override `bootstrap()` to pre-load heavy imports."""

    def __init__(self, socket_path: str):
        self.socket_path = socket_path

    def bootstrap(self) -> None:
        """Override to pre-load heavy modules (Django, FastAPI, etc.) before accepting requests."""
        pass

    def serve_forever(self) -> None:
        self.bootstrap()

        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.socket_path)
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

        result = self._execute(request)
        send_msg(conn, result)

    def _execute(self, request: dict) -> dict[str, Any]:
        code = request.get("code")
        script_path = request.get("script", "<buffer>")
        argv = request.get("argv", [script_path])

        sys.stderr.write(f"pydaemon: >>> {os.path.basename(script_path)}\n")
        sys.stderr.flush()

        old_stdout, old_stderr, old_argv = sys.stdout, sys.stderr, sys.argv
        captured = io.StringIO()
        sys.stdout = captured
        sys.stderr = captured
        sys.argv = argv

        try:
            if code:
                globals_dict = {"__name__": "__main__", "__file__": script_path}
                exec(compile(code, script_path, "exec"), globals_dict)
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
