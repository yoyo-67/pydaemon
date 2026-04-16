# Contributing

Thanks for your interest. pydaemon is small — the whole Python package is ~500 lines — and contributions should stay in that spirit.

## Repo layout

```
packages/
├── python/   # CLI + library (source of truth for protocol)
├── nvim/     # Lua plugin (thin shell-out to CLI)
└── vscode/   # TypeScript extension (thin shell-out to CLI)
```

The Python package is the only place protocol/config/daemon logic lives. Editor plugins should only do UI + `child_process.spawn("pydaemon", ...)`.

## Development loop

### Python

```bash
cd packages/python
python3 -m venv venv
./venv/bin/pip install -e ".[dev]"
./venv/bin/pytest    # 34 tests, <1s
```

### Neovim

Point your lazy spec at the local checkout:

```lua
{ dir = "~/path/to/pydaemon/packages/nvim", ft = "python",
  config = function() require("pydaemon").setup() end }
```

### VSCode

```bash
cd packages/vscode
npm install
code .        # then press F5 → Extension Development Host
```

## Adding a new editor

1. Install `pydaemon` CLI (`pipx install ...`)
2. Write a thin plugin that spawns `pydaemon run <file>` per action
3. Parse the JSON on stdout, render as your editor prefers
4. Read `.pydaemon.json` directly for status-bar socket existence (avoid spawning `pydaemon info` on every tick)

No daemon logic belongs in the editor plugin.

## Protocol changes

The wire protocol ([docs/PROTOCOL.md](docs/PROTOCOL.md)) is the contract every client and server speaks. Breaking changes require a version bump and a handshake. Additive changes (new optional fields) are backward compatible — clients should ignore unknown fields.

## Running the full check

```bash
cd packages/python && ./venv/bin/pytest
cd packages/vscode && npm run compile
```

Both must pass. CI runs these on every PR.

## Style

- Python: no framework (no Django/FastAPI imports in the core library)
- Keep modules small and single-purpose
- Prefer stdlib over dependencies (we rely only on stdlib for the server)
- Every security-sensitive behavior must have a test

## Questions

Open an issue.
