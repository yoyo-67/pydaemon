import socket
import threading

from pydaemon.protocol import send_msg, recv_msg


def _paired_sockets():
    """Return (client, server) TCP pair for in-process round-trip."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]

    srv_box = {}

    def accept():
        srv_box["sock"], _ = listener.accept()

    t = threading.Thread(target=accept)
    t.start()
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client.connect(("127.0.0.1", port))
    t.join()
    listener.close()
    return client, srv_box["sock"]


def test_round_trip_simple():
    client, server = _paired_sockets()
    try:
        send_msg(client, {"hello": "world"})
        assert recv_msg(server) == {"hello": "world"}
    finally:
        client.close()
        server.close()


def test_round_trip_multiple_messages():
    client, server = _paired_sockets()
    try:
        send_msg(client, {"n": 1})
        send_msg(client, {"n": 2})
        assert recv_msg(server) == {"n": 1}
        assert recv_msg(server) == {"n": 2}
    finally:
        client.close()
        server.close()


def test_large_payload():
    client, server = _paired_sockets()
    try:
        big = {"data": "x" * 100_000}
        send_msg(client, big)
        assert recv_msg(server) == big
    finally:
        client.close()
        server.close()


def test_run_request_shape():
    """Matches the contract used by the Neovim plugin + django_daemon.py."""
    client, server = _paired_sockets()
    try:
        send_msg(client, {"script": "/tmp/foo.py", "code": "print(1)\n", "argv": ["/tmp/foo.py"]})
        got = recv_msg(server)
        assert got["script"] == "/tmp/foo.py"
        assert got["code"] == "print(1)\n"
    finally:
        client.close()
        server.close()
