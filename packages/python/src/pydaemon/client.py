"""Client: connects to daemon socket, falls back to python subprocess."""
from __future__ import annotations

import os
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from pydaemon.protocol import recv_msg, send_msg


@dataclass
class RunResult:
    ok: bool
    output: str
    error: Optional[str] = None
    duration_ms: int = 0
    used_daemon: bool = False
    python: Optional[str] = None
    script: Optional[str] = None


class Client:
    def __init__(self, socket_path: str):
        self.socket_path = socket_path

    def daemon_is_running(self) -> bool:
        return Path(self.socket_path).exists()

    def ping(self, timeout: float = 0.5) -> bool:
        """Authoritative liveness check: actually connect to the socket.

        A unix socket file can exist on disk with nothing listening (stale,
        crashed daemon), and conversely a live daemon's socket file can be
        unlinked out from under it while it still accepts connections. Only a
        real connect() tells the truth — `Path.exists()` does not.
        """
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(self.socket_path)
            return True
        except OSError:
            return False
        finally:
            sock.close()

    def run(
        self,
        script: str,
        code: Optional[str] = None,
        argv: Optional[list[str]] = None,
        timeout: float = 60.0,
        no_daemon: bool = False,
        python: Optional[str] = None,
    ) -> RunResult:
        start = time.monotonic()
        script_abs = str(Path(script).resolve()) if os.path.isabs(script) or Path(script).exists() else script

        if not no_daemon and self.daemon_is_running():
            try:
                result = self._run_via_daemon(script_abs, code, argv, timeout)
                result.duration_ms = int((time.monotonic() - start) * 1000)
                result.used_daemon = True
                result.script = script_abs
                return result
            except (ConnectionRefusedError, FileNotFoundError, ConnectionError):
                # Socket stale — fall through to direct
                pass

        result = self._run_direct(script_abs, code, python or "python3", timeout)
        result.duration_ms = int((time.monotonic() - start) * 1000)
        result.used_daemon = False
        result.script = script_abs
        result.python = python or "python3"
        return result

    def _run_via_daemon(self, script: str, code: Optional[str], argv: Optional[list[str]], timeout: float) -> RunResult:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(self.socket_path)
            request: dict = {"script": script}
            if code is not None:
                request["code"] = code
            if argv is not None:
                request["argv"] = argv
            send_msg(sock, request)
            try:
                response = recv_msg(sock)
            except KeyboardInterrupt:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                raise
        finally:
            sock.close()

        return RunResult(
            ok=bool(response.get("ok")),
            output=response.get("output", ""),
            error=response.get("error"),
        )

    def _run_direct(self, script: str, code: Optional[str], python: str, timeout: float) -> RunResult:
        """Run via python subprocess. Inject __file__ when code is provided."""
        if code is not None:
            wrapper = (
                "import sys\n"
                f"__file__ = {script!r}\n"
                "exec(compile(sys.stdin.read(), __file__, 'exec'))\n"
            )
            cmd = [python, "-c", wrapper]
            stdin_input: Optional[str] = code
        else:
            cmd = [python, script]
            stdin_input = None

        try:
            proc = subprocess.run(
                cmd,
                input=stdin_input,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return RunResult(ok=False, output="", error=f"timed out after {timeout}s")

        ok = proc.returncode == 0
        return RunResult(
            ok=ok,
            output=proc.stdout,
            error=proc.stderr if not ok else None,
        )
