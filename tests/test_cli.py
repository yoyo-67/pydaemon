"""CLI integration: spawn `pydaemon` as subprocess and parse JSON output."""
import json
import subprocess
import sys


def _run_cli(*args, cwd=None, input=None):
    """Run pydaemon CLI in-process via the module; return parsed JSON stdout."""
    cmd = [sys.executable, "-m", "pydaemon", *args]
    result = subprocess.run(
        cmd,
        cwd=cwd,
        input=input,
        capture_output=True,
        text=True,
        timeout=15,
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
