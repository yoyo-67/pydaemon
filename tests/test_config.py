import json
import os
from pathlib import Path

from pydaemon.config import Config


def test_discover_missing(tmp_path):
    cfg = Config.discover(str(tmp_path))
    assert cfg.config_file is None
    assert cfg.socket_path == "/tmp/pydaemon.sock"


def test_discover_walks_upward(tmp_path):
    (tmp_path / ".pydaemon.json").write_text(json.dumps({"socket_path": "/tmp/x.sock"}))
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    cfg = Config.discover(str(deep))
    assert cfg.socket_path == "/tmp/x.sock"
    assert cfg.config_file == str(tmp_path / ".pydaemon.json")


def test_relative_daemon_cwd_resolved(tmp_path):
    (tmp_path / ".pydaemon.json").write_text(json.dumps({"daemon_cwd": "."}))
    cfg = Config.discover(str(tmp_path))
    assert cfg.daemon_cwd == str(tmp_path.resolve())


def test_relative_python_preserves_symlink(tmp_path):
    """Critical: resolving venv python symlink breaks site-packages discovery."""
    (tmp_path / ".pydaemon.json").write_text(json.dumps({"python": "./venv/bin/python"}))
    # Don't actually create the venv — we're testing path assembly, not executability.
    cfg = Config.discover(str(tmp_path))
    assert cfg.python == str(tmp_path / "venv" / "bin" / "python")


def test_resolve_python_virtualenv_wins(tmp_path, monkeypatch):
    fake_venv = tmp_path / "fake_venv"
    (fake_venv / "bin").mkdir(parents=True)
    (fake_venv / "bin" / "python").touch()
    monkeypatch.setenv("VIRTUAL_ENV", str(fake_venv))
    cfg = Config()
    assert cfg.resolve_python() == str(fake_venv / "bin" / "python")


def test_resolve_python_auto_detect_venv(tmp_path, monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    (tmp_path / "venv" / "bin").mkdir(parents=True)
    (tmp_path / "venv" / "bin" / "python").touch()
    cfg = Config()
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert cfg.resolve_python(str(deep)) == str(tmp_path / "venv" / "bin" / "python")


def test_resolve_python_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    cfg = Config()
    assert cfg.resolve_python(str(tmp_path)) == "python3"


def test_full_buildots_like_config(tmp_path):
    (tmp_path / ".pydaemon.json").write_text(json.dumps({
        "socket_path": "/tmp/buildots.sock",
        "daemon_cmd": "./local_dev/daemon.sh --server",
        "daemon_cwd": ".",
        "args_options": {"local": "--db local", "staging": "--db staging"},
        "args": "--db local",
        "python": "./venv/bin/python",
    }))
    cfg = Config.discover(str(tmp_path))
    assert cfg.socket_path == "/tmp/buildots.sock"
    assert cfg.daemon_cmd == "./local_dev/daemon.sh --server"
    assert cfg.daemon_cwd == str(tmp_path.resolve())
    assert cfg.args_options == {"local": "--db local", "staging": "--db staging"}
    assert cfg.args == "--db local"
