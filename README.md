# pydaemon

Warm Python daemon for fast script execution across editors. Monorepo with:

- **[packages/python/](packages/python/)** — core library + `pydaemon` CLI
- **[packages/nvim/](packages/nvim/)** — Neovim plugin (thin UI wrapper)
- **[packages/vscode/](packages/vscode/)** — VSCode extension (thin UI wrapper)

## Install CLI

```bash
pipx install ./packages/python
```

Verifies: `pydaemon --help`.

## Configure a project

Drop `.pydaemon.json` at your project root:

```json
{
  "socket_path": "/tmp/myproject.sock",
  "daemon_cmd": "./venv/bin/python scripts/my_daemon.py",
  "python": "./venv/bin/python"
}
```

Fields (all optional):
- `socket_path` — Unix socket path. Default `/tmp/pydaemon.sock`. Use a unique path per project.
- `daemon_cmd` — command `pydaemon serve` `exec`s to start your daemon. If omitted, a generic warm-Python daemon is used.
- `daemon_cwd` — working dir for `daemon_cmd`. Defaults to the config file's directory.
- `python` — path to Python binary for direct-mode runs (when daemon isn't running). Falls back to `$VIRTUAL_ENV/bin/python`, then venv/ auto-detect, then `python3`.
- `args` / `args_options` — optional CLI arg presets for the daemon.

## Three daemon flavors

### 1. Generic warm-Python daemon (no setup)

Skip `daemon_cmd` entirely. Good for plain scripts with heavy imports (pandas, torch, etc.). First run pays the import cost; subsequent runs are instant.

```json
{ "socket_path": "/tmp/plain.sock" }
```

```bash
pydaemon serve
```

### 2. Custom daemon via Python library

Write a script that subclasses `Server` or calls `serve_with_bootstrap()`. Pre-load your framework in `bootstrap()`:

```python
# my_daemon.py
from pydaemon import serve_with_bootstrap

def bootstrap():
    import django
    django.setup()

serve_with_bootstrap("/tmp/my.sock", bootstrap)
```

Or subclass for more control:
```python
from pydaemon import Server

class MyDaemon(Server):
    def bootstrap(self):
        import django; django.setup()
        # connect to DB, load models, warm caches, etc.

MyDaemon("/tmp/my.sock").serve_forever()
```

Then point `.pydaemon.json` at it:
```json
{ "daemon_cmd": "./venv/bin/python my_daemon.py" }
```

### 3. User-provided shell / wrapper

Some projects need env setup before Python (venv activation, AWS creds, SSL certs). Write a shell script that does setup then `exec`s into pydaemon:

```bash
# start_daemon.sh
source .env
exec pydaemon serve
```

```json
{ "daemon_cmd": "./start_daemon.sh" }
```

## Start & run

```bash
pydaemon serve     # foreground (keep in a tab, shows logs)
pydaemon start     # backgrounded (double-fork, PID file)

pydaemon run script.py       # execute via warm daemon (or fall back to python subprocess)
pydaemon status              # {running, socket, pid}
pydaemon info                # resolved config
pydaemon stop                # if started backgrounded
```

## Editor integration

- **Neovim**: add to lazy spec — `{ dir = "~/projects/pydaemon/packages/nvim", ft = "python", config = function() require("pydaemon").setup() end }`
- **VSCode**: `cd packages/vscode && npm install && npm run compile`, then F5 in VSCode to launch Extension Development Host.

Both plugins shell out to the `pydaemon` CLI — install it first.

## Wire protocol

`[4-byte BE length][JSON]` over Unix socket.

Request: `{"script": str, "code"?: str, "argv"?: [str]}`
Response: `{"ok": bool, "output": str, "error"?: str}`

Any daemon implementing this protocol interoperates with any compliant client.
