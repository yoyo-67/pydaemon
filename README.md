# pydaemon

**Runs your Python scripts fast by keeping Python warm in the background.**

Normally when you run `python my_script.py`, Python takes 1-5 seconds just to start up (especially with Django, FastAPI, PyTorch, etc. — the "cold start" problem). `pydaemon` runs Python once and keeps it alive, so subsequent scripts run in milliseconds.

Works from the terminal, Neovim, or VSCode.

## Quick demo

```bash
# 1. Install the CLI
pipx install ./packages/python

# 2. Start a daemon (leave this running in a tab)
pydaemon serve

# 3. In another tab, run any script — instantly
pydaemon run hello.py
# {"ok": true, "output": "hello world\n", "duration_ms": 3, "used_daemon": true}
```

First run still pays startup cost. Every run after that uses the warm process.

## How it works

```
  pydaemon run script.py
         │
         ▼
  ┌─────────────┐       ┌──────────────┐
  │ your editor │  ───► │ warm Python  │
  │  or CLI     │       │   daemon     │
  └─────────────┘       └──────────────┘
   (thin client)         (already booted,
                          listens on a
                          Unix socket)
```

The daemon is just a long-running Python process that accepts script paths over a Unix socket, runs them in-process, and returns the output. No framework magic.

## Installation

```bash
pipx install git+https://github.com/yoyo-67/pydaemon.git#subdirectory=packages/python
```

Or from a local clone:

```bash
git clone https://github.com/yoyo-67/pydaemon.git && cd pydaemon
pipx install ./packages/python
```

Check it worked: `pydaemon --help`.

## Your first daemon (no config, no setup)

For simple scripts, you don't need any config file.

```bash
cd ~/my-python-project
pydaemon serve       # starts a generic warm daemon in this tab
```

In another tab:

```bash
pydaemon run script.py
```

That's it. The first run is "cold" (~1s). Edit your script, run it again — now it's instant.

## Project config: `.pydaemon.json`

When you want more control (custom Python, Django bootstrap, etc.), drop a `.pydaemon.json` at your project root:

```json
{
  "socket_path": "/tmp/myproject.sock",
  "python": "./venv/bin/python"
}
```

`pydaemon` walks upward from the current file to find this, so it works from any subdirectory.

**All fields are optional:**

| Field | What it does | Default |
|---|---|---|
| `socket_path` | Where the daemon listens. Use a unique path per project. | `/tmp/pydaemon.sock` |
| `python` | Python binary for "no daemon running" fallback mode. | Auto-detects `venv/`, `.venv/`, or `python3` |
| `daemon_cmd` | Custom command to start your daemon (see below). | Uses built-in generic daemon |
| `daemon_cwd` | Working dir for `daemon_cmd`. | Directory of `.pydaemon.json` |

## When you need a custom daemon

Use the built-in generic daemon unless you need:

- **Heavy framework bootstrap** (Django `django.setup()`, FastAPI startup, PyTorch model loading)
- **Env vars set before Python starts** (secrets, DB connection strings, SSL certs)

Then write a Python file that subclasses pydaemon's `Server` or uses the helper:

```python
# my_daemon.py
from pydaemon import serve_with_bootstrap

def bootstrap():
    # This runs ONCE when the daemon starts.
    # After this, every `pydaemon run` uses the already-loaded state.
    import django
    django.setup()
    print("Django ready")

serve_with_bootstrap("/tmp/my.sock", bootstrap)
```

Point `.pydaemon.json` at it:

```json
{
  "socket_path": "/tmp/my.sock",
  "daemon_cmd": "./venv/bin/python my_daemon.py"
}
```

Now:

```bash
pydaemon serve       # reads .pydaemon.json, runs my_daemon.py
```

## When you need shell setup first

If your project needs env vars or venv activation before Python starts, use a shell wrapper:

```bash
# start_daemon.sh
#!/usr/bin/env bash
source .env                          # load secrets
source venv/bin/activate             # activate venv
exec ./venv/bin/python my_daemon.py  # then hand off
```

```json
{ "daemon_cmd": "./start_daemon.sh" }
```

## Commands

```bash
pydaemon serve         # Start daemon in foreground (blocks this terminal)
pydaemon start         # Start daemon in background (exits; PID tracked in /tmp)
pydaemon stop          # Stop a backgrounded daemon
pydaemon status        # Is the daemon running? {running, socket, pid}
pydaemon info          # Show resolved config (helpful for debugging)

pydaemon run script.py # Run script through daemon (falls back to python if no daemon)
pydaemon run script.py --code-from-stdin < script.py   # Run code piped in (unsaved editors)
```

## Editor integration

Both editor plugins just shell out to the `pydaemon` CLI, so install it first.

**Neovim** (lazy.nvim):
```lua
{
  "yoyo-67/pydaemon.nvim",
  ft = "python",
  config = function() require("pydaemon").setup() end,
}
```
See [packages/nvim/README.md](packages/nvim/README.md) for keybindings.

**VSCode**: install from the [Marketplace](https://marketplace.visualstudio.com/items?itemName=yohaiido.pydaemon), or download `.vsix` from [Releases](https://github.com/yoyo-67/pydaemon/releases):
```bash
code --install-extension yohaiido.pydaemon
```
Use the "▶ Run via daemon" CodeLens or `Cmd+Enter` on a Python file.

**Developing the plugins locally?** See [CONTRIBUTING.md](CONTRIBUTING.md).

## Build your own client or server

pydaemon is a protocol, not a specific implementation. Any daemon that speaks it (written in any language) works with any client. See [docs/PROTOCOL.md](docs/PROTOCOL.md) for the full spec, including working example clients and servers.
