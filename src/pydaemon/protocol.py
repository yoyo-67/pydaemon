"""Wire protocol: 4-byte big-endian length prefix + JSON payload."""
import json
import socket as _socket
import struct
from typing import Any


def send_msg(sock: _socket.socket, payload: Any) -> None:
    data = json.dumps(payload).encode()
    sock.sendall(struct.pack("!I", len(data)) + data)


def recv_msg(sock: _socket.socket) -> Any:
    header = _recv_exact(sock, 4)
    if header is None:
        raise ConnectionError("connection closed before length header")
    length = struct.unpack("!I", header)[0]
    body = _recv_exact(sock, length)
    if body is None:
        raise ConnectionError("connection closed mid-message")
    return json.loads(body.decode())


def _recv_exact(sock: _socket.socket, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf
