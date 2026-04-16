"""Built-in generic warm-Python daemon. No framework bootstrap."""
from typing import Callable

from pydaemon.server.base import Server


def serve_generic(socket_path: str) -> None:
    """Run a warm daemon with no framework bootstrap."""
    Server(socket_path).serve_forever()


def serve_with_bootstrap(socket_path: str, bootstrap: Callable[[], None]) -> None:
    """Create a custom daemon in one line by passing a warm-up callable.

    Example:
        def warm_up():
            import django
            django.setup()
        serve_with_bootstrap("/tmp/my.sock", warm_up)
    """

    class _Custom(Server):
        def bootstrap(self):
            bootstrap()

    _Custom(socket_path).serve_forever()
