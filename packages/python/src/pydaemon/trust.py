"""Allowlist for .pydaemon.json files.

Since .pydaemon.json can specify `daemon_cmd` (arbitrary shell), auto-loading one
from any directory you `cd` into is a footgun. This mirrors direnv's `direnv allow`
workflow: the user must explicitly trust a config file before it's honored for
daemon startup. Once trusted, the SHA-256 of the file is pinned — any edit
requires re-trusting.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path


def _trust_file() -> Path:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pydaemon"
    cache.mkdir(parents=True, exist_ok=True)
    return cache / "trusted.txt"


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load() -> dict[str, str]:
    """Map absolute config path → trusted SHA-256."""
    trust = _trust_file()
    if not trust.exists():
        return {}
    out: dict[str, str] = {}
    for line in trust.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            sha, path = line.split(" ", 1)
            out[path] = sha
        except ValueError:
            continue
    return out


def _save(entries: dict[str, str]) -> None:
    trust = _trust_file()
    trust.write_text("\n".join(f"{sha} {path}" for path, sha in sorted(entries.items())) + "\n")
    os.chmod(trust, 0o600)


def is_trusted(config_path: Path) -> bool:
    entries = _load()
    key = str(config_path.resolve())
    if key not in entries:
        return False
    return entries[key] == _hash(config_path)


def trust(config_path: Path) -> None:
    """Mark this config (at its current content) as trusted."""
    entries = _load()
    entries[str(config_path.resolve())] = _hash(config_path)
    _save(entries)


def revoke(config_path: Path) -> None:
    entries = _load()
    entries.pop(str(config_path.resolve()), None)
    _save(entries)
