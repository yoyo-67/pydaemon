"""CLI integration: spawn `pydaemon` as subprocess and parse JSON output."""
import json
import os
import subprocess
import sys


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
