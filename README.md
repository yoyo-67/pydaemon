# pydaemon

Warm Python daemon for fast script execution across editors. Monorepo with:

- **[packages/python/](packages/python/)** — core library + `pydaemon` CLI (`pipx install ./packages/python`)
- **[packages/nvim/](packages/nvim/)** — Neovim plugin (thin UI wrapper)
- **[packages/vscode/](packages/vscode/)** — VSCode extension (thin UI wrapper)

## Quick start

```bash
cd packages/python && pipx install .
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
