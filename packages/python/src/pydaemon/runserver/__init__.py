"""pyrun — a better Django dev server.

Drop-in replacement for `manage.py runserver` that uses pydaemon's reloader
(cascade, hooks, once) and watchfiles (Rust) instead of Django's or jurigged's
own mechanisms.

Public entry: `pyrun` CLI (see pydaemon.runserver.cli).
"""
