# Wire protocol

`pydaemon` is a protocol, not a specific implementation. Any client that speaks it (editor plugin, CLI, custom script) works with any server that speaks it (built-in generic, your Django bootstrap, a FastAPI wrapper, something written in another language).

This doc specifies the protocol so you can build your own client or server.

## Transport

- **Unix domain socket** (`AF_UNIX`, `SOCK_STREAM`).
- Path configurable per project via `.pydaemon.json` `socket_path` field.
- **One request per connection.** The server closes the connection after sending the reply.
- The server listens with `listen(1)` — it processes one request at a time. For concurrency, run multiple daemons on different sockets.

## Framing

Every message is a single frame:

```
┌─────────────────────────────┬────────────────────────┐
│ 4 bytes                     │ N bytes                │
│ message length (big-endian, │ JSON payload (UTF-8)   │
│ unsigned 32-bit integer)    │                        │
└─────────────────────────────┴────────────────────────┘
```

**Encoding example** (Python):
```python
import struct, json
payload = json.dumps({"script": "/tmp/x.py"}).encode()
frame = struct.pack("!I", len(payload)) + payload
sock.sendall(frame)
```

**Decoding example** (TypeScript):
```ts
const header = await readExact(sock, 4);
const length = header.readUInt32BE(0);
const body = await readExact(sock, length);
const message = JSON.parse(body.toString("utf-8"));
```

**Decoding example** (Lua / libuv):
```lua
-- 4-byte big-endian uint32, no string.unpack in LuaJIT 5.1
local b1, b2, b3, b4 = header:byte(1, 4)
local length = b1 * 0x1000000 + b2 * 0x10000 + b3 * 0x100 + b4
```

## Request

Client sends a JSON object with these fields:

```json
{
  "script": "/absolute/path/to/script.py",
  "code":   "optional python source — run this instead of reading script from disk",
  "argv":   ["optional", "list", "overriding", "sys.argv"]
}
```

- **`script`** *(required, string)* — Absolute path. Used for `__file__`, tracebacks, and reading from disk when `code` is omitted.
- **`code`** *(optional, string)* — Source code to execute. Overrides reading from disk. Useful for unsaved editor buffers. When present, the server does `exec(compile(code, script, 'exec'))` with `__name__="__main__"` and `__file__=script`.
- **`argv`** *(optional, list of strings)* — Overrides `sys.argv` during execution. Defaults to `[script]`.

## Response

Server replies with a JSON object:

```json
{
  "ok":     true,
  "output": "captured stdout + stderr",
  "error":  null
}
```

- **`ok`** *(boolean)* — `true` if script completed without an unhandled exception, `false` otherwise. Scripts calling `sys.exit(0)` are `ok=true`; non-zero exit codes are `ok=false`.
- **`output`** *(string)* — All captured stdout + stderr from the script run. Captured via `sys.stdout = sys.stderr = StringIO()` in the server.
- **`error`** *(string or null)* — Traceback if `ok=false`, otherwise `null`.

## Execution semantics

### With `code`
```python
exec(compile(code, script_path, 'exec'), {'__name__': '__main__', '__file__': script_path})
```
This matches `python -c` semantics with correct `__file__` for tracebacks.

### Without `code`
```python
runpy.run_path(script_path, run_name='__main__')
```
This matches `python script.py` exactly — respects `if __name__ == "__main__":` guards, loads the module properly, etc.

### Isolation
The server swaps `sys.stdout`, `sys.stderr`, `sys.argv` before each run and restores them after. Scripts cannot pollute the daemon's own streams or argv. Imported modules ARE cached across runs — that's the point. If your scripts import something that mutates global state, that mutation persists.

## Error handling

| Scenario | Response |
|---|---|
| Script runs cleanly | `{ok: true, output: "...", error: null}` |
| Script raises exception | `{ok: false, output: "partial stdout", error: "traceback"}` |
| Script calls `sys.exit(0)` | `{ok: true, output: "...", error: null}` |
| Script calls `sys.exit(N)` where N != 0 | `{ok: false, output: "...", error: "SystemExit: N"}` |
| Malformed request JSON | Connection closes; no reply |
| Script file not found (no `code`) | `{ok: false, error: "FileNotFoundError: ..."}` |

Infrastructure errors (socket dead, CLI crash) are signaled through the CLI layer, not the protocol — `pydaemon run` exits with code 2 and a `{ok: false, fatal: true}` JSON to stdout.

## Building a custom server

The simplest compliant server in Python:

```python
import json, socket, struct, io, sys, runpy, traceback, os

SOCK = "/tmp/my.sock"
if os.path.exists(SOCK): os.unlink(SOCK)

srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(SOCK)
srv.listen(1)

while True:
    conn, _ = srv.accept()
    try:
        header = conn.recv(4, socket.MSG_WAITALL)
        length = struct.unpack("!I", header)[0]
        request = json.loads(conn.recv(length, socket.MSG_WAITALL))

        captured = io.StringIO()
        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = captured
        try:
            if code := request.get("code"):
                exec(compile(code, request["script"], "exec"),
                     {"__name__": "__main__", "__file__": request["script"]})
            else:
                runpy.run_path(request["script"], run_name="__main__")
            reply = {"ok": True, "output": captured.getvalue()}
        except Exception:
            reply = {"ok": False, "output": captured.getvalue(), "error": traceback.format_exc()}
        finally:
            sys.stdout, sys.stderr = old_out, old_err

        body = json.dumps(reply).encode()
        conn.sendall(struct.pack("!I", len(body)) + body)
    finally:
        conn.close()
```

Or in any language — Go, Rust, Node. As long as you speak the protocol, clients don't care.

## Building a custom client

```python
import json, socket, struct

def run(script, code=None, socket_path="/tmp/my.sock"):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(socket_path)
    req = {"script": script}
    if code: req["code"] = code
    body = json.dumps(req).encode()
    sock.sendall(struct.pack("!I", len(body)) + body)
    header = sock.recv(4, socket.MSG_WAITALL)
    length = struct.unpack("!I", header)[0]
    return json.loads(sock.recv(length, socket.MSG_WAITALL))

print(run("/tmp/hello.py", code="print('hi')"))
# {'ok': True, 'output': 'hi\n', 'error': None}
```

## Versioning

The protocol is v1 and currently unversioned — there's no version field in the JSON. Additive changes (new optional request/response fields) are backward-compatible and land without a bump. A breaking change would introduce a handshake (e.g., `"v": 2` in requests; v1 servers would reject it naturally because they don't know the field).
