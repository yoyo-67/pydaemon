"""Django WSGI app loader + plugin wiring."""
from __future__ import annotations

import logging
import os
import sys

log = logging.getLogger("pydaemon.runserver")


def load_django_wsgi(settings_module: str | None = None) -> tuple:
    """Boot Django, return (wsgi_app, reload_hooks_to_register).

    Caller (CLI) sets DJANGO_SETTINGS_MODULE before calling this if needed.
    """
    if settings_module:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", settings_module)

    if "DJANGO_SETTINGS_MODULE" not in os.environ:
        sys.stderr.write(
            "pyrun: DJANGO_SETTINGS_MODULE not set. "
            "Set it in the env, or via `--settings=dotted.path`, "
            "or in .pydaemon.json runserver.settings_module.\n"
        )
        sys.exit(2)

    try:
        import django
        from django.core.wsgi import get_wsgi_application
    except ImportError as e:
        sys.stderr.write(f"pyrun: Django not importable — {e}\n")
        sys.exit(2)

    django.setup()
    app = get_wsgi_application()

    # Auto-register Django reload hook
    from pydaemon.hooks.django import unregister_models
    return app, [unregister_models]
