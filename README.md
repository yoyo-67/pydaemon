# pydaemon

Warm Python daemon for fast script execution across editors. Monorepo with:

- **[python/](python/)** — core library + `pydaemon` CLI (`pipx install ./python`)
- **[vscode/](vscode/)** — VSCode extension (thin UI wrapper around the CLI)
- Neovim plugin lives at `~/.config/nvim/lua/plugins/pydaemon.nvim/` (also a thin wrapper)

## Quick start

```bash
cd python && pipx install .
```

Then in your project, drop a `.pydaemon.json`:

```json
{
  "socket_path": "/tmp/myproject.sock",
  "daemon_cmd": "./venv/bin/python scripts/my_daemon.py",
  "python": "./venv/bin/python"
}
```

Start the daemon:
```bash
pydaemon serve
```

Run scripts instantly (from Neovim, VSCode, or CLI):
```bash
pydaemon run script.py
```

## Wire protocol

`[4-byte BE length][JSON]` over Unix socket.

Request: `{"script": str, "code"?: str, "argv"?: [str]}`
Response: `{"ok": bool, "output": str, "error"?: str}`

Any compliant daemon (generic, Django, FastAPI, custom) works with any compliant client.
