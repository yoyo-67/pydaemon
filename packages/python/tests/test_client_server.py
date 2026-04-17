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


def test_run_script_with_relative_import(server, tmp_path):
    pkg = tmp_path / "mypkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "consts.py").write_text("VALUE = 42\n")
    (pkg / "models.py").write_text("from . import consts\nprint(consts.VALUE)\n")
    client = Client(server)
    result = client.run(script=str(pkg / "models.py"))
    assert result.ok is True, result.error
    assert "42" in result.output


def test_run_code_with_relative_import_in_package(server, tmp_path):
    pkg = tmp_path / "pkg2"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "util.py").write_text("N = 7\n")
    models = pkg / "models.py"
    models.write_text("")
    code = "from . import util\nprint(util.N)\n"
    client = Client(server)
    result = client.run(script=str(models), code=code)
    assert result.ok is True, result.error
    assert "7" in result.output


def test_abort_on_client_disconnect(server):
    """Client closing mid-run should raise KeyboardInterrupt in the script thread."""
    import socket as sk
    import threading

    from pydaemon.protocol import send_msg

    sock = sk.socket(sk.AF_UNIX, sk.SOCK_STREAM)
    sock.settimeout(5)
    sock.connect(server)
    code = "import time\nfor _ in range(200):\n    time.sleep(0.05)\n"
    send_msg(sock, {"script": "/tmp/sleepy.py", "code": code})

    # Close after short delay — daemon should abort the thread.
    def closer():
        time.sleep(0.3)
        try:
            sock.shutdown(sk.SHUT_RDWR)
        except OSError:
            pass
        sock.close()
    threading.Thread(target=closer, daemon=True).start()

    t0 = time.monotonic()
    # Next request should succeed shortly after abort — proving server is still alive.
    time.sleep(1.0)
    client = Client(server)
    result = client.run(script="/tmp/x.py", code="print('alive')\n")
    elapsed = time.monotonic() - t0
    assert result.ok is True
    assert "alive" in result.output
    # Would be ~10s if the abort didn't work (full sleep loop).
    assert elapsed < 5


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
