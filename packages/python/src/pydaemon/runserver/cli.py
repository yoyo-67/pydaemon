"""pyrun — CLI entry point. `pyrun [--port 7000] [--settings dotted.path]`."""
from __future__ import annotations

import argparse
import errno
import json
import logging
import os
import socket
import sys
from pathlib import Path

from pydaemon.config import Config
from pydaemon.reloader import Reloader
from pydaemon.runserver.django_app import load_django_wsgi
from pydaemon.runserver.http import run as run_http
from pydaemon.runserver.restart import restart as nuclear_restart
from pydaemon.runserver.wsgi import ReloadMiddleware
from pydaemon.watcher import Watcher


def main() -> None:
    parser = argparse.ArgumentParser(prog="pyrun", description="Django dev server with pydaemon reload.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--settings", help="DJANGO_SETTINGS_MODULE override")
    parser.add_argument("--watch", action="append", default=[],
                        help="Directory to watch (repeatable). Default: cwd.")
    parser.add_argument("--reload-include", action="append", default=[],
                        help="Glob of files to watch (repeatable). Default: *.py")
    parser.add_argument("--reload-exclude", action="append", default=[],
                        help="Glob of files to skip (repeatable). Default: migrations, pycache, etc.")
    parser.add_argument("--nuclear-on", action="append", default=[],
                        help="Glob that triggers os.execv full restart (repeatable).")
    parser.add_argument("--nuclear-threshold", type=int, default=3,
                        help="Consecutive reload failures before nuclear restart (default 3).")
    parser.add_argument("--nuclear-slow-ms", type=int, default=2000,
                        help="Reload taking more than N ms triggers nuclear restart "
                             "(heap/gc slowness recovery; default 2000).")
    parser.add_argument("--cwd", help="Start directory for config discovery")
    parser.add_argument("--no-reload", action="store_true", help="Disable hot reload")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s  %(message)s",
        datefmt="%H:%M:%S",
    )

    cfg = Config.discover(args.cwd)
    rs_cfg = _runserver_config_raw(cfg)

    port = args.port or rs_cfg.get("port") or 8000
    settings_module = args.settings or rs_cfg.get("settings_module")
    watch_dirs = args.watch or rs_cfg.get("watch") or [os.path.abspath(os.getcwd())]
    include = args.reload_include or rs_cfg.get("reload_include") or ["*.py"]
    exclude = args.reload_exclude or rs_cfg.get("reload_exclude") or [
        "**/__pycache__/**", "**/.git/**", "**/.venv/**", "**/venv/**",
        "**/site-packages/**", "**/migrations/**", "**/node_modules/**",
    ]
    nuclear_patterns = args.nuclear_on or rs_cfg.get("nuclear_on") or [
        "**/__init__.py", "**/settings.py", "**/settings/*.py", "**/urls.py",
    ]

    base = Path(cfg.config_file).parent if cfg.config_file else Path(os.getcwd())
    resolved_watch = [str((base / d).resolve()) for d in watch_dirs]

    _check_port_available(args.host, port)
    _banner(settings_module, args.host, port, resolved_watch, bool(args.no_reload))

    app, hooks = load_django_wsgi(settings_module)

    reloader = Reloader()
    reloader.freeze_bootstrap()
    for hook in hooks:
        reloader.on_before_drop(hook)

    if args.no_reload:
        wrapped = app
    else:
        watcher = Watcher(
            reloader,
            watch_dirs=resolved_watch,
            include=include,
            exclude=exclude,
            nuclear_patterns=nuclear_patterns,
            on_nuclear=lambda path: nuclear_restart(f"nuclear file changed: {path}"),
        )
        watcher.start()
        wrapped = ReloadMiddleware(
            app,
            reloader,
            on_nuclear=nuclear_restart,
            nuclear_threshold=args.nuclear_threshold,
            nuclear_slow_ms=args.nuclear_slow_ms,
        )

    try:
        run_http(args.host, port, wrapped)
    except KeyboardInterrupt:
        sys.stderr.write("\npyrun: shutting down\n")


def _runserver_config_raw(cfg: Config) -> dict:
    if not cfg.config_file:
        return {}
    try:
        with open(cfg.config_file) as fh:
            return json.load(fh).get("runserver") or {}
    except (OSError, ValueError):
        return {}


def _check_port_available(host: str, port: int) -> None:
    """Fail fast with a friendly message if port is taken."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
    except OSError as e:
        err_map = {
            errno.EACCES: "permission denied (try a port above 1024)",
            errno.EADDRINUSE: f"port {port} is already in use",
        }
        msg = err_map.get(e.errno or 0, str(e))
        sys.stderr.write(f"pyrun: can't bind {host}:{port} — {msg}\n")
        sys.exit(1)
    finally:
        s.close()


def _banner(settings: str | None, host: str, port: int, watch_dirs: list, reload_off: bool) -> None:
    import platform
    quit_cmd = "Ctrl+Break" if platform.system() == "Windows" else "Ctrl+C"
    reload_text = "off" if reload_off else f"watching {len(watch_dirs)} dir{'s' if len(watch_dirs) > 1 else ''}"
    sys.stderr.write(
        "\n"
        "╭─ pyrun (pydaemon) ─────────────────────────────\n"
        f"│ Django settings: {settings or '(from env)'}\n"
        f"│ Serving:         http://{host}:{port}/\n"
        f"│ Hot reload:      {reload_text}\n"
        f"│ Quit:            {quit_cmd}\n"
        "╰────────────────────────────────────────────────\n\n"
    )
    sys.stderr.flush()


if __name__ == "__main__":
    main()
