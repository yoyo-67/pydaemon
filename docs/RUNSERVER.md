# pyrun — Django dev server with pydaemon reload

A drop-in replacement for `manage.py runserver` that tries to be **better than `runserver + jurigged`**:

- In-process reload (cascade, Django model hooks, object-identity preservation) as the fast path
- `os.execv` nuclear restart as the fallback when in-process reload can't handle a change
- Observability: `X-Pydaemon-Reloaded` / `X-Pydaemon-Reload-Ms` response headers, JSON admin endpoint
- Watchfiles (Rust) file watcher — low idle CPU, event-driven, proper debounce

## Why not runserver+jurigged?

Jurigged patches function code objects in place — fast and clever, but:
- No cascade: editing `b.py` doesn't refresh modules that did `from b import X`.
- No Django hook: reloading a `models.py` trips "model already registered."
- No observability: you can't tell from a response whether reload happened.
- No nuclear fallback: if something goes wrong, you restart the server manually.

pyrun keeps jurigged's in-process speed, fixes the gaps, and adds an escape hatch when in-process is the wrong answer.

## Install

`pyrun` ships with `yoyo-pydaemon`, but needs watchfiles:

```bash
pip install yoyo-pydaemon watchfiles
# or
pip install "yoyo-pydaemon[runserver]"
```

## Minimal run

```bash
DJANGO_SETTINGS_MODULE=myproj.settings pyrun --port 8000
```

Or with `.pydaemon.json`:

```json
{
  "runserver": {
    "port": 7001,
    "settings_module": "myproj.settings",
    "watch": ["src"],
    "reload_exclude": ["**/migrations/**"],
    "nuclear_on": ["**/__init__.py", "**/settings.py"]
  }
}
```

Then:

```bash
pyrun
```

## Flags

| Flag | Default | Notes |
|---|---|---|
| `--host` | `127.0.0.1` | Bind address |
| `--port` | `8000` | (from config if present) |
| `--settings` | — | Sets `DJANGO_SETTINGS_MODULE` |
| `--watch DIR` | cwd | Repeatable — directories to watch |
| `--reload-include GLOB` | `*.py` | Repeatable |
| `--reload-exclude GLOB` | migrations/pycache/git/venv/site-packages | Repeatable |
| `--nuclear-on GLOB` | `__init__.py`, `settings.py`, `urls.py` | Triggers full os.execv restart |
| `--nuclear-threshold N` | `3` | Consecutive reload failures before nuclear restart |
| `--no-reload` | off | Disables hot reload entirely |

## Two-tier reload

### Fast path: in-process

On each HTTP request, middleware runs before the Django WSGI dispatch:

1. Watchfiles thread has queued any modules whose source changed
2. Middleware drains the queue via `Reloader.drain_and_apply()`
3. Reload cascades: changes to `utils.py` also reload anything that does `from utils import X`
4. Django model classes are removed from `apps.all_models` before the module re-imports, so the re-import registers cleanly

Cost: ~5-50ms per reload event. Zero cost when nothing changed.

### Nuclear path: os.execv

Some changes can't be reloaded in-process:
- `__init__.py` — frozen at Django bootstrap, pydaemon never touches those
- `settings.py` — Django reads it once at boot
- `urls.py` — changes there don't always propagate to existing URL resolvers
- Repeated reload failures — something's stuck

In those cases, pyrun replaces itself with a fresh Python process via `os.execv`. Same command line, fresh interpreter, 4s Django bootstrap. Sockets with `SO_REUSEADDR` rebind cleanly on the new process. User experience: you see the startup banner again, next request works.

The nuclear trigger logic:
- Any changed file matches `nuclear_on` globs → restart immediately
- Three consecutive reload errors → restart

## Response headers

Every response includes:

```
X-Pydaemon-Reload-Ms: 12
X-Pydaemon-Reloaded: myapp.views,myapp.utils
X-Pydaemon-Reload-Errors: 1
```

Inspect in DevTools / Postman to confirm a reload happened. Teams with a browser extension can surface this automatically.

## Admin endpoint

`GET /__pyrun__/status` returns runtime state as JSON:

```json
{
  "uptime_s": 123,
  "consecutive_failures": 0,
  "frozen_module_count": 1847,
  "tracked_module_count": 42,
  "importers": 18,
  "history": [
    { "at": 1713358800.12, "reloaded": ["myapp.views"], "errors": [], "ms": 12 }
  ],
  "python": "3.11.8"
}
```

Admin path is always `/__pyrun__/` — prefixed so it can't collide with your app routes.

## Reload error page

If a module fails to reload (syntax error in edit), the next HTTP request gets a 500 with the traceback. Your old code stays loaded — the next edit (fixing syntax) triggers a fresh reload attempt, and the next request after that works.

## Which reload engine owns which file type?

| File type | Handled by | Notes |
|---|---|---|
| View / model / util `.py` | In-process reload | Fast path |
| `__init__.py` | Nuclear restart | Loaded at bootstrap, frozen |
| `settings*.py` | Nuclear restart | Boot-time config |
| `urls.py` | Nuclear restart (by default) | URL resolvers cache |
| `migrations/*.py` | Ignored | Excluded by default |
| `.html` / `.css` / `.js` | Nothing | Django template cache auto-invalidates |
| C extensions | Skipped | Can't reload .so in-process |

## Limitations

See [RELOAD.md](./RELOAD.md) for the full list of what in-process reload cannot handle. pyrun inherits those caveats. The nuclear fallback catches most of them automatically — but some (Enum identity across reload, pickled state, removed class attributes on old instances) require a restart you may not know you need. When in doubt, kill + restart.

## Security

- Admin endpoint (`/__pyrun__/`) is enabled by default. Do not expose pyrun on a public network.
- pyrun is dev-only. Don't deploy to production. Use gunicorn/uwsgi for that.
- Watching code directories means pyrun has read access to anything in the watched tree. Keep secrets out.

## Comparison with other dev servers

| | pyrun | Django runserver | runserver + jurigged | Uvicorn `--reload` |
|---|---|---|---|---|
| Framework | Django (WSGI) | Django | Django | ASGI (any) |
| Reload model | In-process + execv fallback | Full process restart | In-process function patch | Full process restart |
| Cascade | ✓ | — | ✗ | — (restart moots it) |
| Django hook | ✓ (auto-registered) | n/a | ✗ | n/a |
| Reload observability | Headers + admin JSON | — | — | — |
| Avoids 4s bootstrap on edit | ✓ (fast path) | ✗ | ✓ | ✗ |
| Handles __init__.py edits | ✓ (via nuclear) | ✓ | ✗ (silent stale) | ✓ |

## Troubleshooting

**"port is already in use"** — something else is bound. `lsof -i :7001` to find it.

**pyrun starts but reload never happens** — check `--watch` is pointing at your source dir. The admin endpoint (`/__pyrun__/status`) shows the tracked module count — should grow after you hit endpoints.

**Every save triggers nuclear restart** — `nuclear_on` globs are probably matching too broadly. Narrow them.

**Reload errors keep happening but nuclear never fires** — check `--nuclear-threshold` (default 3). Drop to 1 if you want immediate fallback.

**Syntax errors don't show up in headers** — if the watcher never matched the file (outside `watch` dirs), pydaemon doesn't know it changed. Add the dir to `--watch`.

## Development flow

Typical session:

```bash
# Morning
cd myproj
pyrun
# [pyrun boots Django, 4s]
# [web app loads, you start editing]

# Edit a view
# [watchfiles fires, next HTTP request reloads that module, ~20ms]

# Edit models.py
# [Django hook unregisters, module re-imports cleanly, next ORM query works]

# Edit settings.py  
# [nuclear restart, 4s, ready]

# Made a syntax error?
# [next request shows error page with traceback]
# Fix, hit refresh — fresh code

# End of day
# Ctrl+C
```
