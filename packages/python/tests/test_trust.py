"""Trust allowlist behavior. Protects daemon_cmd execution from auto-loaded untrusted configs."""
import os
from pathlib import Path

import pytest

from pydaemon import trust as trust_mod


@pytest.fixture
def trust_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def config(tmp_path):
    cfg = tmp_path / ".pydaemon.json"
    cfg.write_text('{"daemon_cmd": "./startup.sh"}')
    return cfg


def test_new_config_not_trusted(trust_home, config):
    assert trust_mod.is_trusted(config) is False


def test_trust_marks_as_trusted(trust_home, config):
    trust_mod.trust(config)
    assert trust_mod.is_trusted(config) is True


def test_edit_invalidates_trust(trust_home, config):
    trust_mod.trust(config)
    assert trust_mod.is_trusted(config)
    config.write_text('{"daemon_cmd": "rm -rf ~"}')  # malicious edit
    assert trust_mod.is_trusted(config) is False


def test_revoke_removes_trust(trust_home, config):
    trust_mod.trust(config)
    trust_mod.revoke(config)
    assert trust_mod.is_trusted(config) is False


def test_trust_file_is_user_only(trust_home, config):
    trust_mod.trust(config)
    trust_file = trust_home / "pydaemon" / "trusted.txt"
    assert trust_file.exists()
    mode = trust_file.stat().st_mode & 0o777
    assert mode == 0o600, f"trust file must be 0o600, got {oct(mode)}"


def test_multiple_configs(trust_home, tmp_path):
    a = tmp_path / "a" / ".pydaemon.json"
    a.parent.mkdir()
    a.write_text('{"x": 1}')
    b = tmp_path / "b" / ".pydaemon.json"
    b.parent.mkdir()
    b.write_text('{"x": 2}')

    trust_mod.trust(a)
    assert trust_mod.is_trusted(a)
    assert not trust_mod.is_trusted(b)

    trust_mod.trust(b)
    assert trust_mod.is_trusted(a)
    assert trust_mod.is_trusted(b)

    trust_mod.revoke(a)
    assert not trust_mod.is_trusted(a)
    assert trust_mod.is_trusted(b)
