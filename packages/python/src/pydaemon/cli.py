"""pydaemon CLI. One JSON object to stdout, human logs to stderr."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

from pydaemon.client import Client
from pydaemon.config import Config


def _pid_file_for(socket_path: str) -> Path:
    h = hashlib.sha1(socket_path.encode()).hexdigest()[:10]
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pydaemon"
    cache.mkdir(parents=True, exist_ok=True)
    return cache / f"daemon-{h}.pid"


# How long `start` waits for a freshly forked daemon to begin accepting
# connections. Heavy bootstraps (Django + cloud auth + model loading) can take
# a while, so this is generous; the parent reports ok=false if it expires.
START_TIMEOUT = 120.0


def _daemon_alive(socket_path: str) -> bool:
    """True iff a daemon is actually accepting connections on this socket."""
    return Client(socket_path).ping()


def _daemon_pid(socket_path: str) -> int | None:
    """Return the recorded daemon pid for this socket, or None.

    Best-effort: reads the pid file (written by the daemon itself) and confirms
    the process is alive. Liveness of the *service* is `_daemon_alive`; this is
    only for reporting which process to signal.
    """
    pid_file = _pid_file_for(socket_path)
    if not pid_file.exists():
        return None
    try:
        pid = int(pid_file.read_text())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return None
    return pid


def _emit(payload: dict[str, Any], exit_code: int = 0) -> None:
    print(json.dumps(payload))
    sys.exit(exit_code)


def _load_config(args: argparse.Namespace) -> Config:
    cfg = Config.discover(getattr(args, "cwd", None))
    if getattr(args, "socket", None):
        cfg.socket_path = args.socket
    return cfg


# --- run ---

def cmd_run(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    code = None
    if args.code_from_stdin:
        code = sys.stdin.read()

    client = Client(cfg.socket_path)
    python = cfg.resolve_python(args.script)
    result = client.run(
        script=args.script,
        code=code,
        timeout=args.timeout,
        no_daemon=args.no_daemon,
        python=python,
    )

    _emit({
        "ok": result.ok,
        "script": result.script,
        "output": result.output,
        "error": result.error,
        "duration_ms": result.duration_ms,
        "used_daemon": result.used_daemon,
        "python": result.python or python,
    })


# --- serve ---

def cmd_serve(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    if cfg.daemon_cmd:
        # Safety: daemon_cmd is executed via shell. Require the user to explicitly
        # `pydaemon trust` this config file first so `cd`-ing into an untrusted repo
        # can't silently execute attacker-controlled code.
        if cfg.config_file:
            from pydaemon.trust import is_trusted
            if not is_trusted(Path(cfg.config_file)):
                sys.stderr.write(
                    f"pydaemon: REFUSING to exec daemon_cmd from untrusted config:\n"
                    f"  {cfg.config_file}\n"
                    f"Review the file, then run:\n"
                    f"  pydaemon trust {cfg.config_file}\n"
                )
                sys.exit(2)
        sys.stderr.write(f"pydaemon: exec'ing {cfg.daemon_cmd} in {cfg.daemon_cwd}\n")
        if cfg.daemon_cwd:
            os.chdir(cfg.daemon_cwd)
        os.execvp("/bin/sh", ["/bin/sh", "-c", cfg.daemon_cmd])
    else:
        from pydaemon.server.generic import serve_generic
        serve_generic(cfg.socket_path)


# --- start (backgrounded) ---

def cmd_start(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    pid_file = _pid_file_for(cfg.socket_path)

    # Real singleton: ask the socket, not the pid file. The pid file can be
    # stale or (historically) point at the wrong process; a live daemon is one
    # that actually answers a connect().
    if _daemon_alive(cfg.socket_path):
        existing = _daemon_pid(cfg.socket_path)
        _emit({"ok": False, "error": f"already running (pid {existing})"}, 2)

    # Nothing is listening — clear any leftover pid file from a dead daemon.
    pid_file.unlink(missing_ok=True)

    # Double-fork to detach
    pid = os.fork()
    if pid > 0:
        # Parent: wait until the daemon actually accepts connections, then
        # report the *daemon's* pid (written by the grandchild below) — not
        # this short-lived intermediate child, which exits immediately.
        client = Client(cfg.socket_path)
        deadline = time.monotonic() + START_TIMEOUT
        alive = False
        while time.monotonic() < deadline:
            if client.ping():
                alive = True
                break
            time.sleep(0.25)
        real_pid = _daemon_pid(cfg.socket_path)
        _emit(
            {"ok": alive, "pid": real_pid, "socket": cfg.socket_path},
            0 if alive else 1,
        )

    # Child
    os.setsid()
    pid2 = os.fork()
    if pid2 > 0:
        os._exit(0)

    # Grandchild: the actual daemon. Record OUR pid before serving. This
    # survives the execvp in cmd_serve (exec keeps the pid), so `status` and
    # `stop` track the real daemon instead of the intermediate child that the
    # parent could see.
    pid_file.write_text(str(os.getpid()))
    with open("/dev/null", "r") as f:
        os.dup2(f.fileno(), 0)
    log_path = pid_file.with_suffix(".log")
    with open(log_path, "a") as f:
        os.dup2(f.fileno(), 1)
        os.dup2(f.fileno(), 2)

    try:
        cmd_serve(args)
    except SystemExit:
        raise
    except BaseException:
        import traceback
        traceback.print_exc()
        os._exit(1)


def _stop_daemon(cfg: Config) -> dict[str, Any]:
    """Stop the daemon for this socket. Returns a result dict (does not emit)."""
    pid_file = _pid_file_for(cfg.socket_path)
    if not pid_file.exists():
        return {"ok": True, "stopped": False, "reason": "not running"}

    try:
        pid = int(pid_file.read_text())
        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            try:
                os.kill(pid, 0)
                time.sleep(0.25)
            except OSError:
                break
        else:
            os.kill(pid, signal.SIGKILL)
        pid_file.unlink(missing_ok=True)
        if Path(cfg.socket_path).exists():
            Path(cfg.socket_path).unlink()
        return {"ok": True, "stopped": True, "pid": pid}
    except (OSError, ValueError) as e:
        pid_file.unlink(missing_ok=True)
        return {"ok": True, "stopped": False, "reason": str(e)}


def cmd_stop(args: argparse.Namespace) -> None:
    _emit(_stop_daemon(_load_config(args)))


def cmd_restart(args: argparse.Namespace) -> None:
    # Stop any running daemon (best-effort), then start a fresh one. cmd_start
    # emits the final JSON and exits.
    _stop_daemon(_load_config(args))
    cmd_start(args)


def cmd_status(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    running = _daemon_alive(cfg.socket_path)
    _emit({
        "running": running,
        "socket": cfg.socket_path,
        "pid": _daemon_pid(cfg.socket_path) if running else None,
    })


def cmd_info(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    data = cfg.to_dict()
    data["python_resolved"] = cfg.resolve_python(getattr(args, "cwd", None))
    data["socket_running"] = _daemon_alive(cfg.socket_path)
    _emit(data)


def cmd_args_list(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    _emit({"options": cfg.args_options, "current": cfg.args})


def _resolve_trust_target(args: argparse.Namespace) -> Path:
    """Return absolute path to the .pydaemon.json to trust/untrust.

    If a positional `path` was given, use it directly (resolving to a file if a dir).
    Otherwise discover via the normal walk.
    """
    given = getattr(args, "path", None)
    if given:
        p = Path(given).expanduser().resolve()
        if p.is_dir():
            p = p / ".pydaemon.json"
        if not p.is_file():
            _emit({"ok": False, "error": f"not a file: {p}"}, exit_code=2)
        return p

    cfg = _load_config(args)
    if not cfg.config_file:
        _emit({"ok": False, "error": "no .pydaemon.json found (pass path explicitly or --cwd)"}, exit_code=2)
    return Path(cfg.config_file)


def cmd_trust(args: argparse.Namespace) -> None:
    from pydaemon.trust import trust
    target = _resolve_trust_target(args)
    trust(target)
    _emit({"ok": True, "trusted": str(target)})


def cmd_untrust(args: argparse.Namespace) -> None:
    from pydaemon.trust import revoke
    target = _resolve_trust_target(args)
    revoke(target)
    _emit({"ok": True, "revoked": str(target)})


# --- main ---

def main() -> None:
    # Common args live only on subparsers (argparse parent-parser default
    # otherwise overrides when placed before the subcommand).
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--cwd", help="Start directory for config discovery")
    common.add_argument("--socket", help="Override socket path")

    parser = argparse.ArgumentParser(prog="pydaemon")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", parents=[common], help="Run a Python script")
    p_run.add_argument("script")
    p_run.add_argument("--code-from-stdin", action="store_true")
    p_run.add_argument("--no-daemon", action="store_true")
    p_run.add_argument("--timeout", type=float, default=60.0)
    p_run.set_defaults(func=cmd_run)

    sub.add_parser("serve", parents=[common], help="Run daemon in foreground").set_defaults(func=cmd_serve)
    sub.add_parser("start", parents=[common], help="Start backgrounded daemon").set_defaults(func=cmd_start)
    sub.add_parser("stop", parents=[common], help="Stop backgrounded daemon").set_defaults(func=cmd_stop)
    sub.add_parser("restart", parents=[common], help="Stop then start the backgrounded daemon").set_defaults(func=cmd_restart)
    sub.add_parser("status", parents=[common], help="Daemon status").set_defaults(func=cmd_status)
    sub.add_parser("info", parents=[common], help="Show resolved config").set_defaults(func=cmd_info)
    p_trust = sub.add_parser("trust", parents=[common], help="Mark .pydaemon.json as trusted (required to exec daemon_cmd)")
    p_trust.add_argument("path", nargs="?", help="Path to .pydaemon.json or its directory (default: walk up from --cwd)")
    p_trust.set_defaults(func=cmd_trust)

    p_untrust = sub.add_parser("untrust", parents=[common], help="Revoke trust on .pydaemon.json")
    p_untrust.add_argument("path", nargs="?", help="Path to .pydaemon.json or its directory")
    p_untrust.set_defaults(func=cmd_untrust)

    p_args = sub.add_parser("args", parents=[common], help="Args presets")
    args_sub = p_args.add_subparsers(dest="args_cmd", required=True)
    args_sub.add_parser("list", parents=[common]).set_defaults(func=cmd_args_list)

    parsed = parser.parse_args()
    parsed.func(parsed)


if __name__ == "__main__":
    main()
