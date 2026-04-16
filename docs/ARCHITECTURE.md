# How pydaemon works

A plain-English tour of what happens when you run `pydaemon run script.py`. No jargon assumed.

## The problem

Python is slow to start. Not because Python is slow — the **startup** is:

```
$ time python -c "import django; django.setup()"
real    0m2.143s     ← 2 seconds of cold start
```

Every time you run a script that uses Django (or pandas, or PyTorch, or FastAPI), you pay this cost again. If you edit → run → see output → edit → run 50 times a day, that's **2 minutes a day** of staring at nothing.

## The idea

Start Python **once**. Keep it running. Send it scripts to execute. It's already warm, so the imports are already loaded. Each script takes milliseconds instead of seconds.

That's the whole thing. The rest is plumbing.

## The pieces

```
┌──────────────────────────────────────┐
│  YOU                                 │
│  typing in Neovim / VSCode / shell   │
└─────────────────┬────────────────────┘
                  │ "run this script"
                  ▼
┌──────────────────────────────────────┐
│  CLIENT (thin — any language)        │
│  • Neovim plugin                     │
│  • VSCode extension                  │
│  • `pydaemon run` CLI                │
└─────────────────┬────────────────────┘
                  │ Unix socket
                  │ (local, fast)
                  ▼
┌──────────────────────────────────────┐
│  DAEMON (long-lived Python process)  │
│  • Bootstrapped once                 │
│  • Django / FastAPI / etc. loaded    │
│  • Waits for script requests         │
│  • Runs them in-process              │
└──────────────────────────────────────┘
```

### The daemon

A plain Python script that does two things:

1. **Bootstrap** — call `django.setup()`, connect to the DB, load your models, whatever your app needs. Happens once at startup.
2. **Serve** — listen on a socket file (e.g., `/tmp/myproject.sock`). When a request comes in, run the script and send back the output.

You can write your own daemon or use pydaemon's generic one.

### The client

Even thinner. All it does:

1. Open a Unix socket connection to the daemon
2. Send `{"script": "/path/to/script.py"}` as JSON
3. Read back `{"ok": true, "output": "..."}`
4. Print it

No Django imports. No Python startup cost. The client is lightweight by design — it's just a messenger.

### The socket

A **Unix domain socket** is a file on your disk that processes use to talk to each other. Like a phone line between programs on the same machine.

Why a socket instead of HTTP? Because it's:
- **Fast** — no network stack, no TCP overhead
- **Private** — only processes on your machine can connect
- **Simple** — just a file path

## Walk through one `pydaemon run` call

You've got a daemon running. You type:

```bash
pydaemon run hello.py
```

Here's what happens, step by step:

1. **CLI starts** (`pydaemon` binary). Takes ~30ms — just Python startup, no framework.
2. **CLI reads `.pydaemon.json`** from your current dir (walking upward until found). Tells it where the socket lives.
3. **CLI connects to the socket** (`/tmp/myproject.sock` or wherever).
4. **CLI sends the request**: `{"script": "/abs/path/to/hello.py"}` as JSON.
5. **Daemon receives it**, looks at `script`, and runs it via `runpy.run_path(...)` — which behaves exactly like `python hello.py`.
6. **While it runs**, the daemon captures everything `print()`ed into a buffer.
7. **When it finishes**, the daemon sends back `{"ok": true, "output": "Hello, world!\n"}`.
8. **CLI prints the response as JSON** (for machines) or formatted (for you).

Total time: **daemon execution time + ~50ms** of overhead. On a Django project, that's 0.2s instead of 3s.

## What about unsaved editor buffers?

When you hit "Run" in your editor but haven't saved:

- Client adds `"code": "<your buffer content>"` to the request
- Daemon does `exec(...)` on that code instead of reading from disk
- Tracebacks still show the right file path (the daemon sets `__file__` correctly)

This is invisible to you — it just works.

## What if the daemon isn't running?

The CLI falls back to a normal `python script.py` subprocess. You lose the speed benefit but nothing breaks. You'll see `"used_daemon": false` in the output.

## What makes this "editor-agnostic"?

The protocol is simple JSON over a Unix socket. Anyone can implement it:

- The CLI is Python
- The Neovim plugin is Lua (uses libuv for sockets)
- The VSCode extension is TypeScript (shells out to the CLI)
- You could write a Go or Rust client too

As long as it speaks the wire format, it works. That's why we can have three clients without three copies of the daemon logic.

## What makes this "framework-agnostic"?

The daemon doesn't know or care what framework you use. Django, FastAPI, pure Python, PyTorch — all the same from the protocol's perspective:

- **Your daemon** does the bootstrap (`django.setup()`, etc.)
- **Your daemon** uses pydaemon's `Server` class to handle the socket loop
- **pydaemon** never imports your framework

That's why the same binary works for completely different stacks.

## Security model

- **Socket is user-only** (`0o600` permissions) — other users on your machine can't connect.
- **`.pydaemon.json` must be trusted** before `pydaemon serve` will execute its `daemon_cmd`. Prevents malicious repos you `cd` into from running code. Run `pydaemon trust` after reviewing the config.
- **No network exposure.** Unix sockets are local by definition.

## Next steps

- **Use it**: [README.md](../README.md) — install + setup
- **Build a client in another language**: [PROTOCOL.md](PROTOCOL.md) — wire format spec
- **Customize the daemon**: see `serve_with_bootstrap` in [README.md](../README.md#when-you-need-a-custom-daemon)
