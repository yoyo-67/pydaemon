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


def _serve_with_reload(sock_path):
    serve_generic(sock_path, reload_enabled=True)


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


@pytest.fixture
def server_with_reload():
    sock_path = f"/tmp/pyd-reload-{uuid.uuid4().hex[:8]}.sock"
    proc = mp.Process(target=_serve_with_reload, args=(sock_path,), daemon=True)
    proc.start()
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


def test_reload_picks_up_edit(server_with_reload, tmp_path):
    """End-to-end: daemon with reload enabled picks up file edit on second run."""
    pkg = tmp_path / "e2e_pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    util = pkg / "util.py"
    util.write_text("VALUE = 100\n")
    script = pkg / "probe.py"
    script.write_text("from . import util\nprint(util.VALUE)\n")

    client = Client(server_with_reload)
    r1 = client.run(script=str(script))
    assert r1.ok, r1.error
    assert r1.output.strip() == "100"

    util.write_text("VALUE = 200\n")
    st = os.stat(util)
    os.utime(util, (st.st_atime, st.st_mtime + 2))

    r2 = client.run(script=str(script))
    assert r2.ok, r2.error
    assert r2.output.strip() == "200"
    # Either util or probe was reloaded
    assert r2.reloaded and any("util" in n or "probe" in n for n in r2.reloaded)


def test_no_reload_flag_skips(server_with_reload, tmp_path):
    pkg = tmp_path / "e2e_skip"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    util = pkg / "u.py"
    util.write_text("V = 1\n")
    script = pkg / "p.py"
    script.write_text("from . import u\nprint(u.V)\n")

    client = Client(server_with_reload)
    r1 = client.run(script=str(script))
    assert r1.output.strip() == "1"

    util.write_text("V = 2\n")
    st = os.stat(util)
    os.utime(util, (st.st_atime, st.st_mtime + 2))

    # --no-reload: stale value returned
    r2 = client.run(script=str(script), no_reload=True)
    assert r2.output.strip() == "1"
    assert r2.reloaded is None  # server did not run reloader

    # Without the flag: fresh value
    r3 = client.run(script=str(script))
    assert r3.output.strip() == "2"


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
