"""Optional framework-specific reload hooks.

Each submodule guards framework imports, so `pydaemon.hooks.django` can be
imported even without Django installed — it will no-op.

Usage pattern:

    from pydaemon.reloader import Reloader
    from pydaemon.hooks.django import unregister_models

    reloader = Reloader()
    reloader.on_before_drop(unregister_models)
"""
