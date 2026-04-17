"""Nuclear restart via os.execv — replaces current process with fresh Python.

Adapted from Tornado's autoreload.py. Used as fallback when in-process reload
can't handle a change (__init__.py edits, settings changes, repeated failures).
"""
from __future__ import annotations

import logging
import os
import signal
import sys

log = logging.getLogger("pydaemon.runserver")


def restart(reason: str = "unspecified") -> None:
    """Replace current process with fresh Python running same command.

    Does not return. Sockets bound with SO_REUSEADDR release cleanly on exec;
    new process rebinds. File descriptors with FD_CLOEXEC are closed by the
    kernel during exec (default on python >= 3.4 for most socket ops).
    """
    # Clear any interval timers so the new process doesn't inherit a stale one.
    try:
        signal.setitimer(signal.ITIMER_REAL, 0)
    except (AttributeError, OSError):
        pass

    # Reconstruct argv. If invoked as `python -m pkg`, Python strips the `-m`
    # but sets __spec__ on __main__. Put `-m pkg.name` back so re-exec runs
    # the same entry point.
    main = sys.modules.get("__main__")
    spec = getattr(main, "__spec__", None)
    if spec is not None and spec.name != "__main__":
        argv = [sys.executable, "-m", spec.name, *sys.argv[1:]]
    else:
        argv = [sys.executable, *sys.argv]

    sys.stderr.write(f"\npyrun: nuclear restart — {reason}\n")
    sys.stderr.flush()
    try:
        os.execv(argv[0], argv)
    except OSError as e:
        log.critical("execv failed: %s", e)
        os._exit(1)
