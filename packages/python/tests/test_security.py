"""Security-sensitive behaviors: socket perms, config loading."""
import multiprocessing as mp
import os
import time
import uuid

import pytest

from pydaemon.server.generic import serve_generic


def _serve(sock_path):
    serve_generic(sock_path)


@pytest.fixture
def server_socket():
    sock_path = f"/tmp/pyd-sec-{uuid.uuid4().hex[:8]}.sock"
    proc = mp.Process(target=_serve, args=(sock_path,), daemon=True)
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


def test_socket_is_user_only(server_socket):
    """Unix socket must be 0o600 to prevent other local users from connecting."""
    mode = os.stat(server_socket).st_mode & 0o777
    assert mode == 0o600, f"socket must be 0o600 (user-only), got {oct(mode)}"


def test_socket_cleaned_up_on_restart():
    """Stale regular file at socket path shouldn't block startup."""
    import stat
    sock_path = f"/tmp/pyd-sec-{uuid.uuid4().hex[:8]}.sock"
    open(sock_path, "w").close()  # stale regular file
    assert stat.S_ISREG(os.stat(sock_path).st_mode)

    proc = mp.Process(target=_serve, args=(sock_path,), daemon=True)
    proc.start()
    try:
        for _ in range(40):
            try:
                st = os.stat(sock_path)
                if stat.S_ISSOCK(st.st_mode):
                    break
            except FileNotFoundError:
                pass
            time.sleep(0.1)
        else:
            pytest.fail("server didn't replace stale file with a socket")

        st = os.stat(sock_path)
        assert stat.S_ISSOCK(st.st_mode)
        assert (st.st_mode & 0o777) == 0o600
    finally:
        proc.terminate()
        proc.join(timeout=2)
        try: os.unlink(sock_path)
        except FileNotFoundError: pass
