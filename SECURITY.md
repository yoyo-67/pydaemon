# Security

pydaemon is a **local developer tool**. It's not intended for multi-tenant or network-exposed use.

## Threat model

The daemon is a warm Python process that executes arbitrary scripts on your local machine with your user privileges. Defending against that is pointless — you ran it yourself. The security perimeter is:

1. **Other local users cannot use your daemon.** On shared machines, another user on the same box shouldn't be able to connect to your socket and execute Python as you.
2. **Untrusted repos cannot auto-exec code.** `cd`-ing into a project with a malicious `.pydaemon.json` shouldn't run shell commands the author put in it.

## Mitigations

### Socket permissions

The Unix socket is created with `0o600` (readable/writable only by the user who started the daemon). The server sets `umask(0o077)` before `bind()` and explicitly `chmod`s after, closing the race window.

See `packages/python/src/pydaemon/server/base.py`.

### `.pydaemon.json` trust allowlist

`pydaemon serve` refuses to execute a config's `daemon_cmd` unless the file is explicitly trusted. Trust is:
- Recorded as `<SHA-256> <abs-path>` in `~/.cache/pydaemon/trusted.txt` (0o600)
- Invalidated whenever the config's content changes — an edit requires re-trusting

Commands:
```
pydaemon trust [path]      # allow
pydaemon untrust [path]    # revoke
```

See `packages/python/src/pydaemon/trust.py`.

### No network exposure

Unix domain sockets are local by definition — no IP/port, no remote reachability.

## What is NOT protected

- **Scripts you run** can do anything you can do. If you `pydaemon run evil.py` and `evil.py` is `import os; os.system("rm -rf ~")`, it runs. This is expected for a dev tool.
- **Modules loaded once persist.** If a script mutates a module-level global, future scripts in the same daemon see the mutation. This is desired behavior (warm imports) but means one script can poison another.
- **Windows.** Unsupported. Unix-only sockets.

## Reporting a vulnerability

Open a GitHub issue at https://github.com/yoyo-67/pydaemon/issues. For anything sensitive, mark the issue as a draft and email the maintainer first (see profile).
