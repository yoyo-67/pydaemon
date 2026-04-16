# pydaemon

Warm Python daemon for fast script execution. Editor-neutral CLI + library.

## Install

```bash
pipx install pydaemon
```

## Use

```bash
# Run a script via warm daemon (or direct python if no daemon)
pydaemon run script.py

# Start generic daemon (or exec user's daemon_cmd from .pydaemon.json)
pydaemon serve

# Inspect resolved config
pydaemon info
```

## Project config: `.pydaemon.json`

Place at your project root. Walks upward from cwd.

```json
{
  "socket_path": "/tmp/myproject.sock",
  "daemon_cmd": "./scripts/start_daemon.sh",
  "daemon_cwd": ".",
  "python": "./venv/bin/python",
  "args_options": {
    "local": "--db local",
    "staging": "--db staging"
  },
  "args": "--db local"
}
```

All fields optional. Without `daemon_cmd`, the built-in generic warm-Python daemon is used.

## Wire protocol

Unix socket. `[4-byte big-endian length][JSON payload]` frames.

Request: `{"script": str, "code"?: str, "argv"?: [str]}`
Response: `{"ok": bool, "output": str, "error"?: str}`

Any compliant server (generic, Django, FastAPI, custom) works with any compliant client.
