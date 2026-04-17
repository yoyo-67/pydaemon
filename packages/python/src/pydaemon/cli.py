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
        no_reload=args.no_reload,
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
        "reloaded": result.reloaded,
        "reload_errors": result.reload_errors,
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
        reload_flag = getattr(args, "reload", None)
        enabled = cfg.reload_enabled if reload_flag is None else reload_flag
        serve_generic(cfg.socket_path, reload_enabled=enabled)


# --- start (backgrounded) ---

def cmd_start(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    pid_file = _pid_file_for(cfg.socket_path)

    if pid_file.exists():
        try:
            existing = int(pid_file.read_text())
            os.kill(existing, 0)
            _emit({"ok": False, "error": f"already running (pid {existing})"}, 2)
        except (OSError, ValueError):
            pid_file.unlink(missing_ok=True)

    # Double-fork to detach
    pid = os.fork()
    if pid > 0:
        # Parent waits briefly for socket
        for _ in range(60):
            if Path(cfg.socket_path).exists():
                break
            time.sleep(0.25)
        pid_file.write_text(str(pid))
        _emit({"ok": True, "pid": pid, "socket": cfg.socket_path})

    # Child
    os.setsid()
    pid2 = os.fork()
    if pid2 > 0:
        os._exit(0)

    # Grandchild: the actual daemon
    with open("/dev/null", "r") as f:
        os.dup2(f.fileno(), 0)
    log_path = _pid_file_for(cfg.socket_path).with_suffix(".log")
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


def cmd_stop(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    pid_file = _pid_file_for(cfg.socket_path)
    if not pid_file.exists():
        _emit({"ok": True, "stopped": False, "reason": "not running"})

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
        _emit({"ok": True, "stopped": True, "pid": pid})
    except (OSError, ValueError) as e:
        pid_file.unlink(missing_ok=True)
        _emit({"ok": True, "stopped": False, "reason": str(e)})


def cmd_status(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    socket_exists = Path(cfg.socket_path).exists()
    pid_file = _pid_file_for(cfg.socket_path)
    pid = None
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text())
            os.kill(pid, 0)  # still alive?
        except (OSError, ValueError):
            pid = None

    _emit({
        "running": socket_exists,
        "socket": cfg.socket_path,
        "pid": pid,
    })


def cmd_info(args: argparse.Namespace) -> None:
    cfg = _load_config(args)
    data = cfg.to_dict()
    data["python_resolved"] = cfg.resolve_python(getattr(args, "cwd", None))
    data["socket_running"] = Path(cfg.socket_path).exists()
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
    p_run.add_argument("--no-reload", action="store_true", help="Skip reload for this run")
    p_run.add_argument("--timeout", type=float, default=60.0)
    p_run.set_defaults(func=cmd_run)

    p_serve = sub.add_parser("serve", parents=[common], help="Run daemon in foreground")
    p_serve.add_argument("--reload", dest="reload", action="store_true", default=None,
                         help="Enable hot reload (overrides config)")
    p_serve.add_argument("--no-reload", dest="reload", action="store_false",
                         help="Disable hot reload (overrides config)")
    p_serve.set_defaults(func=cmd_serve)
    sub.add_parser("start", parents=[common], help="Start backgrounded daemon").set_defaults(func=cmd_start)
    sub.add_parser("stop", parents=[common], help="Stop backgrounded daemon").set_defaults(func=cmd_stop)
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
