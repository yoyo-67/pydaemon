"""Project config discovery + python resolution. Port of config.lua."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


CONFIG_FILE = ".pydaemon.json"
DEFAULT_SOCKET = "/tmp/pydaemon.sock"
VENV_CANDIDATES = ("venv", ".venv", "env")


@dataclass
class Config:
    socket_path: str = DEFAULT_SOCKET
    daemon_cmd: Optional[str] = None
    daemon_cwd: Optional[str] = None
    python: Optional[str] = None
    args: Optional[str] = None
    args_options: dict = field(default_factory=dict)
    config_file: Optional[str] = None  # path to .pydaemon.json if found

    @classmethod
    def discover(cls, start: Optional[str] = None) -> "Config":
        """Walk upward from `start` (or cwd) looking for .pydaemon.json."""
        start_path = Path(start or os.getcwd()).resolve()
        if start_path.is_file():
            start_path = start_path.parent

        for directory in [start_path, *start_path.parents]:
            candidate = directory / CONFIG_FILE
            if candidate.is_file():
                return cls._from_file(candidate)
        return cls()

    @classmethod
    def _from_file(cls, path: Path) -> "Config":
        with path.open() as f:
            parsed = json.load(f)

        config_dir = path.parent

        # Resolve relative paths against config dir.
        # Use Path(...).resolve() equivalent BUT preserve symlinks for python binary
        # (python uses symlink location to find site-packages — resolving breaks venv).
        def _resolve_dir(value: str) -> str:
            p = Path(value)
            if p.is_absolute():
                return str(p.resolve())
            return str((config_dir / p).resolve())

        def _resolve_path_keep_symlink(value: str) -> str:
            p = Path(value)
            if p.is_absolute():
                return str(p)
            return os.path.normpath(str(config_dir / p))

        daemon_cwd = parsed.get("daemon_cwd")
        if daemon_cwd:
            daemon_cwd = _resolve_dir(daemon_cwd)

        python = parsed.get("python")
        if python:
            python = _resolve_path_keep_symlink(python)

        return cls(
            socket_path=parsed.get("socket_path", DEFAULT_SOCKET),
            daemon_cmd=parsed.get("daemon_cmd"),
            daemon_cwd=daemon_cwd,
            python=python,
            args=parsed.get("args"),
            args_options=parsed.get("args_options") or {},
            config_file=str(path),
        )

    def resolve_python(self, start: Optional[str] = None) -> str:
        """Resolution order: config.python > VIRTUAL_ENV > auto-detect venv > python3.

        When `config.python` is set, it wins — even if the path doesn't exist on
        disk. That surfaces broken config (wrong path, deleted venv) instead of
        silently swapping to an unrelated interpreter found up the directory tree.
        """
        if self.python:
            return self.python

        venv = os.environ.get("VIRTUAL_ENV")
        if venv:
            bin_path = Path(venv) / "bin" / "python"
            if bin_path.exists():
                return str(bin_path)

        found = _find_venv_python(start)
        if found:
            return found

        return "python3"

    def to_dict(self) -> dict:
        return {
            "config_file": self.config_file,
            "socket_path": self.socket_path,
            "daemon_cmd": self.daemon_cmd,
            "daemon_cwd": self.daemon_cwd,
            "python": self.python,
            "args": self.args,
            "args_options": self.args_options,
        }


def _find_venv_python(start: Optional[str] = None) -> Optional[str]:
    start_path = Path(start or os.getcwd()).resolve()
    if start_path.is_file():
        start_path = start_path.parent

    for directory in [start_path, *start_path.parents]:
        for name in VENV_CANDIDATES:
            bin_path = directory / name / "bin" / "python"
            if bin_path.exists():
                return str(bin_path)
    return None
