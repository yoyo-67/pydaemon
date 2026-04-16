# Wire protocol

This doc is for people building their own **client** (something that triggers scripts — like a new editor plugin) or their own **server** (a daemon for a framework we haven't thought of).

If you just want to use pydaemon, skip this. Start with [README.md](../README.md).

## The one-sentence version

Send a JSON message over a Unix socket saying "run this script", get back JSON saying "here's the output".

## The two-sentence version

Each message starts with a 4-byte header saying how long the message is, followed by the JSON itself. The socket is a file (Unix domain socket) — the client connects, sends one request, reads one response, and hangs up.

That's it. The rest is fill-in-the-blanks.

## What's sent over the wire

Every message looks like this:

```
┌────────┬────────────────────┐
│ 4 bytes│  the JSON          │
│ length │  (bytes of UTF-8)  │
└────────┴────────────────────┘
```

The 4 bytes encode the JSON length as an unsigned 32-bit integer, big-endian (most significant byte first).

**Why a length prefix?** Because TCP/socket reads come in arbitrary chunks. Without the prefix, you can't tell where one message ends and the next begins. With it, you know "read 4 bytes → that number says N → read N more bytes → you have one complete message."

This applies to **both directions** — client → server and server → client. Same format for requests and responses.

## Request: what the client sends

```json
{
  "script": "/absolute/path/to/script.py"
}
```

That's the simplest valid request. The server reads the file from disk and runs it. Done.

**Optional fields:**

- `code` — a string of Python source code. If present, the server runs *this* instead of reading the file. Used when your editor has unsaved changes. The `script` field still matters — it becomes `__file__` for tracebacks.

  ```json
  { "script": "/tmp/foo.py", "code": "print(1 + 1)\n" }
  ```

- `argv` — list of strings overriding `sys.argv`. Defaults to `[script]`.

  ```json
  { "script": "/tmp/foo.py", "argv": ["/tmp/foo.py", "--verbose"] }
  ```

## Response: what the server sends back

```json
{
  "ok": true,
  "output": "Hello, world!\n"
}
```

- `ok` — `true` if the script completed without an unhandled exception, `false` otherwise.
- `output` — everything the script printed to stdout and stderr, combined into one string.

**If the script crashed**, there's also an `error` field with the traceback:

```json
{
  "ok": false,
  "output": "printed this before crashing",
  "error": "Traceback (most recent call last):\n  File..."
}
```

## A concrete round trip

You want to run `print(2 + 2)`. Your client does:

```python
import json, socket, struct

sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.connect("/tmp/my.sock")

# Build the request
body = json.dumps({"script": "/fake.py", "code": "print(2 + 2)\n"}).encode()
header = struct.pack("!I", len(body))  # "!I" = network byte order, 4-byte unsigned int

# Send it
sock.sendall(header + body)

# Read the response header
resp_header = sock.recv(4)
resp_length = struct.unpack("!I", resp_header)[0]

# Read that many bytes of body
resp_body = sock.recv(resp_length)
print(json.loads(resp_body))
# {'ok': True, 'output': '4\n', 'error': None}
```

All of pydaemon's 3 clients (CLI, Neovim plugin, VSCode extension) do exactly this. Just in different languages.

## Building a client in a different language

The logic is:

1. Connect to the socket file
2. Serialize your request to JSON
3. Send: 4-byte big-endian length, then the JSON bytes
4. Read 4 bytes, decode as big-endian uint32 = N
5. Read N more bytes = the JSON response
6. Parse and done

**Language-specific gotchas:**

- **Python / Node / Go**: use their built-in unix socket support. Easy.
- **Lua / Neovim**: use libuv (`vim.uv.new_pipe`). LuaJIT doesn't have `struct.pack` — pack/unpack u32 manually with bit ops.
- **TypeScript (Node)**: `net.createConnection(socketPath)`. Use `Buffer.readUInt32BE` / `writeUInt32BE`.

## Building a server in a different language

Same pattern, in reverse:

1. Create a Unix socket, `bind()` it to a file path, `listen()`
2. In a loop: `accept()` a connection
3. Read 4-byte length header → N
4. Read N bytes → parse as JSON
5. Run the Python code (you'll need a Python interpreter embedded, or call out to one)
6. Send response: 4-byte length + JSON
7. Close the connection

**But why would I build a server in another language?** Probably you wouldn't — the whole point of pydaemon is that Python is already running. The server in pydaemon IS a Python process that keeps your imports warm. Most custom servers are still Python, they just subclass `Server` and override `bootstrap()`. See the `serve_with_bootstrap` example in the [README](../README.md).

## A complete minimal server (Python)

```python
import json, socket, struct, io, sys, runpy, traceback, os

SOCK = "/tmp/my.sock"

# Clean up stale socket, bind new one
if os.path.exists(SOCK): os.unlink(SOCK)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(SOCK)
srv.listen(1)

while True:
    conn, _ = srv.accept()

    # Receive one request
    header = conn.recv(4, socket.MSG_WAITALL)
    length = struct.unpack("!I", header)[0]
    request = json.loads(conn.recv(length, socket.MSG_WAITALL))

    # Capture everything the script prints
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

    # Send response
    body = json.dumps(reply).encode()
    conn.sendall(struct.pack("!I", len(body)) + body)
    conn.close()
```

That's a full working pydaemon-compatible server in ~30 lines. Any client speaking the protocol will talk to it.

## Execution details (for people writing servers)

### With `code` (unsaved buffer)
```python
exec(compile(code, script_path, 'exec'),
     {'__name__': '__main__', '__file__': script_path})
```
Setting `__file__` correctly means tracebacks point to the right file, even though we're `exec`ing code from a string.

### Without `code` (just the script path)
```python
runpy.run_path(script_path, run_name='__main__')
```
This is the same thing `python script.py` does. `if __name__ == "__main__":` guards work.

### Isolating stdout/stderr/argv per run
The server should swap `sys.stdout`, `sys.stderr`, `sys.argv` for each request so scripts can't leak into the daemon's own streams. Restore them after. Captured output goes into the `output` field of the response.

### What about `sys.exit()`?
- `sys.exit(0)` or `sys.exit()` → treated as success (`ok: true`)
- `sys.exit(42)` → `ok: false, error: "SystemExit: 42"`

### What persists across runs?
- **Imported modules** — that's the whole point. `import pandas` is fast on the second run because `pandas` is already in `sys.modules`.
- **Global state changes** — if your script mutates a module-level var, the mutation persists. This is normal Python behavior but worth knowing.

## Connection lifecycle

One connection = one request = one response. The server closes the connection after sending the reply. If you want to run 10 scripts, open 10 connections. This is simpler than multiplexing and fast enough — opening a Unix socket is microseconds.

If you need concurrency (two scripts at once), run multiple daemons on different socket paths. The server itself is single-threaded.

## Error cases

| Situation | What happens |
|---|---|
| Script runs cleanly | `{ok: true, output: "...", error: null}` |
| Script raises an exception | `{ok: false, output: "anything printed before error", error: "traceback"}` |
| Script calls `sys.exit(0)` | `{ok: true, ...}` |
| Script calls `sys.exit(N)` where N != 0 | `{ok: false, error: "SystemExit: N"}` |
| Request is malformed JSON | Server closes the connection without replying. Client sees socket closed. |
| Script file doesn't exist (no `code` sent) | `{ok: false, error: "FileNotFoundError: ..."}` |
| Socket doesn't exist | `connect()` raises `FileNotFoundError` or `ConnectionRefusedError` — your client decides how to handle (pydaemon's CLI falls back to direct `python`). |

## Security

The socket file should be `0o600` permissions so only you can connect. The reference server does this automatically via `umask(0o077)` + `chmod(0o600)`. If you write your own server, do the same.

## Versioning

There's no version field in the protocol today (it's v1 by convention). Backward-compatible changes (adding optional request/response fields) will land without a version bump. A breaking change would add a handshake.

If you're building a client/server, just ignore unknown fields. That keeps you forward-compatible.
