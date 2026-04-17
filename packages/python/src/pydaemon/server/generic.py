"""Built-in generic warm-Python daemon. No framework bootstrap."""
from typing import Callable

from pydaemon.server.base import Server


def serve_generic(socket_path: str, reload_enabled: bool = False) -> None:
    """Run a warm daemon with no framework bootstrap."""
    Server(socket_path, reload_enabled=reload_enabled).serve_forever()


def serve_with_bootstrap(
    socket_path: str,
    bootstrap: Callable[[], None],
    reload_enabled: bool = False,
) -> None:
    """Create a custom daemon in one line by passing a warm-up callable.

    Example:
        def warm_up():
            import django
            django.setup()
        serve_with_bootstrap("/tmp/my.sock", warm_up)
    """
    get_server_with_bootstrap(socket_path, bootstrap, reload_enabled).serve_forever()


def get_server_with_bootstrap(
    socket_path: str,
    bootstrap: Callable[[], None],
    reload_enabled: bool = False,
) -> Server:
    """Build a custom server without starting it. Use when you need to
    register reload hooks before accepting connections:

        server = get_server_with_bootstrap("/tmp/my.sock", warm_up, reload_enabled=True)
        from pydaemon.hooks.django import unregister_models
        server.reloader.on_before_drop(unregister_models)
        server.serve_forever()
    """

    class _Custom(Server):
        def bootstrap(self):
            bootstrap()

    return _Custom(socket_path, reload_enabled=reload_enabled)
