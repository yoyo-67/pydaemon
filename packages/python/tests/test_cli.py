"""CLI integration: spawn `pydaemon` as subprocess and parse JSON output."""
import json
import os
import subprocess
import sys
import uuid

import pytest


def _run_cli(*args, cwd=None, input=None, env=None):
    """Run pydaemon CLI in-process via the module; return parsed JSON stdout."""
    cmd = [sys.executable, "-m", "pydaemon", *args]
    result = subprocess.run(
        cmd,
        cwd=cwd,
        input=input,
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
    )
    return result


@pytest.fixture
def started_daemon(tmp_path):
    """Start a real backgrounded generic daemon; yield (env, cwd, socket). Stops on teardown.

    macOS AF_UNIX paths cap at 104 chars and pytest tmpdir is long, so the
    socket lives in /tmp; the pid file is isolated via XDG_CACHE_HOME.
    """
    sock = f"/tmp/pyd-clitest-{uuid.uuid4().hex[:8]}.sock"
    cache = tmp_path / "cache"
    cache.mkdir()
    (tmp_path / ".pydaemon.json").write_text(json.dumps({"socket_path": sock}))
    env = {**os.environ, "XDG_CACHE_HOME": str(cache)}
    cwd = str(tmp_path)
    try:
        yield env, cwd, sock
    finally:
        _run_cli("stop", "--cwd", cwd, env=env)


def test_start_reports_the_live_daemon_pid(started_daemon):
    """Regression: start double-forks, and the daemon is the grandchild. The
    reported pid must be that live grandchild — not the intermediate child that
    exits immediately (which made `status` say not-running)."""
    env, cwd, _sock = started_daemon
    r = _run_cli("start", "--cwd", cwd, env=env)
    data = json.loads(r.stdout)
    assert data["ok"] is True
    assert data["pid"] is not None
    os.kill(data["pid"], 0)  # raises OSError if the reported pid is dead

    s = json.loads(_run_cli("status", "--cwd", cwd, env=env).stdout)
    assert s["running"] is True
    assert s["pid"] == data["pid"]


def test_start_refuses_duplicate(started_daemon):
    env, cwd, _sock = started_daemon
    assert json.loads(_run_cli("start", "--cwd", cwd, env=env).stdout)["ok"] is True

    r2 = _run_cli("start", "--cwd", cwd, env=env)
    assert r2.returncode == 2
    d2 = json.loads(r2.stdout)
    assert d2["ok"] is False
    assert "already running" in d2["error"]


def test_stop_then_status_not_running(started_daemon):
    env, cwd, _sock = started_daemon
    assert json.loads(_run_cli("start", "--cwd", cwd, env=env).stdout)["ok"] is True
    _run_cli("stop", "--cwd", cwd, env=env)
    assert json.loads(_run_cli("status", "--cwd", cwd, env=env).stdout)["running"] is False


def test_restart_starts_when_not_running(started_daemon):
    env, cwd, _sock = started_daemon
    r = _run_cli("restart", "--cwd", cwd, env=env)
    data = json.loads(r.stdout)
    assert data["ok"] is True
    assert data["pid"] is not None
    os.kill(data["pid"], 0)


def test_restart_replaces_running_daemon(started_daemon):
    env, cwd, _sock = started_daemon
    first = json.loads(_run_cli("start", "--cwd", cwd, env=env).stdout)
    assert first["ok"] is True

    r = _run_cli("restart", "--cwd", cwd, env=env)
    data = json.loads(r.stdout)
    assert data["ok"] is True
    assert data["pid"] is not None
    assert data["pid"] != first["pid"], "restart should spawn a new daemon process"
    assert json.loads(_run_cli("status", "--cwd", cwd, env=env).stdout)["pid"] == data["pid"]


def test_status_false_for_stale_socket_file(tmp_path):
    """status must connect, not stat: a leftover socket file is not a daemon."""
    stale = tmp_path / "stale.sock"
    stale.touch()
    (tmp_path / ".pydaemon.json").write_text(json.dumps({"socket_path": str(stale)}))
    r = _run_cli("status", "--cwd", str(tmp_path))
    assert json.loads(r.stdout)["running"] is False


def test_info_no_config(tmp_path):
    result = _run_cli("info", "--cwd", str(tmp_path))
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["config_file"] is None
    assert data["socket_path"] == "/tmp/pydaemon.sock"


def test_info_with_config(tmp_path):
    (tmp_path / ".pydaemon.json").write_text(json.dumps({
        "socket_path": "/tmp/x.sock",
        "args": "--db local",
    }))
    result = _run_cli("info", "--cwd", str(tmp_path))
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["socket_path"] == "/tmp/x.sock"
    assert data["args"] == "--db local"
    assert data["socket_running"] is False


def test_info_socket_running_false_for_stale_socket_file(tmp_path):
    """Bug #1: `socket_running` is just `Path(sock).exists()` — a stale socket file
    from a crashed daemon causes info to falsely report the daemon is up.
    """
    stale_sock = tmp_path / "stale.sock"
    stale_sock.touch()  # plain file, nothing listening

    (tmp_path / ".pydaemon.json").write_text(json.dumps({
        "socket_path": str(stale_sock),
    }))

    result = _run_cli("info", "--cwd", str(tmp_path))
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["socket_running"] is False, (
        "info reported the daemon as running because the socket file exists on "
        "disk — but nothing is listening. cmd_status already cross-checks via "
        "pid-file; cmd_info should too."
    )


def test_run_direct_fallback(tmp_path):
    script = tmp_path / "s.py"
    script.write_text("print('cli-test-output')\n")
    result = _run_cli("run", str(script), "--no-daemon")
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["ok"] is True
    assert "cli-test-output" in data["output"]
    assert data["used_daemon"] is False


def test_run_from_stdin(tmp_path):
    result = _run_cli(
        "run", str(tmp_path / "virtual.py"),
        "--code-from-stdin", "--no-daemon",
        input="print(1 + 1)\n",
    )
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["ok"] is True
    assert data["output"].strip() == "2"


def test_run_error_infra_success():
    """Script error = exit 0 (tool worked), ok=false."""
    result = _run_cli(
        "run", "/tmp/nope.py",
        "--code-from-stdin", "--no-daemon",
        input="raise ValueError('boom')\n",
    )
    assert result.returncode == 0  # tool worked
    data = json.loads(result.stdout)
    assert data["ok"] is False
    assert "ValueError" in data["error"]


def test_serve_refuses_untrusted_daemon_cmd(tmp_path):
    """`pydaemon serve` must NOT exec daemon_cmd unless the config is trusted."""
    cache = tmp_path / "cache"
    cache.mkdir()
    (tmp_path / ".pydaemon.json").write_text(json.dumps({
        "daemon_cmd": "touch /tmp/should-not-exist-from-test.txt",
    }))
    env = {**os.environ, "XDG_CACHE_HOME": str(cache)}
    result = _run_cli("serve", "--cwd", str(tmp_path), env=env)
    assert result.returncode == 2
    assert "REFUSING" in result.stderr
    assert "pydaemon trust" in result.stderr


def test_trust_then_untrust_cycle(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (tmp_path / ".pydaemon.json").write_text(json.dumps({"daemon_cmd": "echo hi"}))
    env = {**os.environ, "XDG_CACHE_HOME": str(cache)}

    r = _run_cli("trust", "--cwd", str(tmp_path), env=env)
    assert r.returncode == 0
    assert json.loads(r.stdout)["ok"] is True

    r = _run_cli("untrust", "--cwd", str(tmp_path), env=env)
    assert r.returncode == 0
    assert json.loads(r.stdout)["ok"] is True


def test_args_list(tmp_path):
    (tmp_path / ".pydaemon.json").write_text(json.dumps({
        "args_options": {"a": "--foo", "b": "--bar"},
        "args": "--foo",
    }))
    result = _run_cli("args", "list", "--cwd", str(tmp_path))
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["options"] == {"a": "--foo", "b": "--bar"}
    assert data["current"] == "--foo"
