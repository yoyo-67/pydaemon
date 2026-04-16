"""End-to-end: generic server + client over a real Unix socket."""
import multiprocessing as mp
import os
import time
import uuid

import pytest

from pydaemon.client import Client
from pydaemon.server.generic import serve_generic


def _serve(sock_path):
    serve_generic(sock_path)


@pytest.fixture
def server():
    # macOS AF_UNIX paths capped at 104 chars; pytest tmpdir too long.
    sock_path = f"/tmp/pyd-test-{uuid.uuid4().hex[:8]}.sock"
    proc = mp.Process(target=_serve, args=(sock_path,), daemon=True)
    proc.start()
    # Wait for socket
    for _ in range(40):
        if os.path.exists(sock_path):
            break
        time.sleep(0.1)
    else:
        proc.terminate()
        pytest.fail("server didn't start")
    yield sock_path
    proc.terminate()
    proc.join(timeout=2)


def test_run_code_via_daemon(server):
    client = Client(server)
    result = client.run(script="/tmp/test.py", code="print(2 + 2)\n")
    assert result.ok is True
    assert result.output.strip() == "4"
    assert result.used_daemon is True


def test_run_script_via_daemon(server, tmp_path):
    script = tmp_path / "hello.py"
    script.write_text("print('hello from script')\n")
    client = Client(server)
    result = client.run(script=str(script))
    assert result.ok is True
    assert "hello from script" in result.output


def test_run_error_captured(server):
    client = Client(server)
    result = client.run(script="/tmp/bad.py", code="raise ValueError('boom')\n")
    assert result.ok is False
    assert "ValueError: boom" in result.error


def test_run_file_attribute_preserved(server):
    client = Client(server)
    code = "print(__file__)\n"
    result = client.run(script="/my/fake/path.py", code=code)
    assert result.ok is True
    assert "/my/fake/path.py" in result.output


def test_direct_fallback_no_daemon():
    """No server running — falls back to python subprocess."""
    client = Client("/tmp/nonexistent-pydaemon.sock")
    result = client.run(script="/tmp/x.py", code="print('direct')\n", python="python3")
    assert result.ok is True
    assert result.used_daemon is False
    assert "direct" in result.output


def test_direct_fallback_traceback_has_file_attr():
    client = Client("/tmp/nonexistent-pydaemon.sock")
    result = client.run(
        script="/tmp/myname.py",
        code="raise RuntimeError('x')\n",
        python="python3",
    )
    assert result.ok is False
    assert result.used_daemon is False
    assert "/tmp/myname.py" in result.error
