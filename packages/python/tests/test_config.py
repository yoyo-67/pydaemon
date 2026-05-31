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


def test_resolve_python_prefers_config_over_active_virtualenv(tmp_path, monkeypatch):
    """Bug #2: VIRTUAL_ENV from the caller's shell silently shadows config.python.

    If a project pinned a specific interpreter via .pydaemon.json, an activated
    shell venv should NOT override it — otherwise `pydaemon info` reports a
    python the daemon won't actually use.
    """
    shell_venv = tmp_path / "shell_venv"
    (shell_venv / "bin").mkdir(parents=True)
    (shell_venv / "bin" / "python").touch()
    monkeypatch.setenv("VIRTUAL_ENV", str(shell_venv))

    project_py = tmp_path / "project_venv" / "bin" / "python"
    project_py.parent.mkdir(parents=True)
    project_py.touch()

    cfg = Config(python=str(project_py))
    assert cfg.resolve_python() == str(project_py)


def test_resolve_python_flags_missing_configured_python(tmp_path, monkeypatch):
    """Bug #3: if config.python path doesn't exist, resolve_python silently walks
    upward and returns *some other* venv — user gets no signal their config is broken.
    """
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)

    fallback = tmp_path / "venv" / "bin" / "python"
    fallback.parent.mkdir(parents=True)
    fallback.touch()

    cfg = Config(python=str(tmp_path / "nonexistent" / "bin" / "python"))
    # Expectation: either return the configured path (so caller can see it's broken),
    # or raise. Currently it silently hides the misconfig by returning `fallback`.
    result = cfg.resolve_python(str(tmp_path))
    assert result != str(fallback), (
        "resolve_python silently swapped the configured (missing) python for an "
        "auto-detected venv — the user has no way to see their config is broken."
    )


def test_full_project_like_config(tmp_path):
    (tmp_path / ".pydaemon.json").write_text(json.dumps({
        "socket_path": "/tmp/project.sock",
        "daemon_cmd": "./local_dev/daemon.sh --server",
        "daemon_cwd": ".",
        "args_options": {"local": "--db local", "staging": "--db staging"},
        "args": "--db local",
        "python": "./venv/bin/python",
    }))
    cfg = Config.discover(str(tmp_path))
    assert cfg.socket_path == "/tmp/project.sock"
    assert cfg.daemon_cmd == "./local_dev/daemon.sh --server"
    assert cfg.daemon_cwd == str(tmp_path.resolve())
    assert cfg.args_options == {"local": "--db local", "staging": "--db staging"}
    assert cfg.args == "--db local"
