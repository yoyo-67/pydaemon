"""pydaemon — warm Python daemon for fast script execution across editors.

## Creating a custom daemon

For heavy frameworks (Django, FastAPI, PyTorch), subclass Server and override
`bootstrap()` to pre-load expensive imports once, before any script runs:

    from pydaemon import Server

    class MyDaemon(Server):
        def bootstrap(self):
            import django
            django.setup()
            # Any other warm-up

    if __name__ == "__main__":
        MyDaemon("/tmp/mydaemon.sock").serve_forever()

Or one-liner via serve_with_bootstrap:

    from pydaemon import serve_with_bootstrap

    def warm_up():
        import django
        django.setup()

    serve_with_bootstrap("/tmp/mydaemon.sock", warm_up)
"""
from pydaemon import trust
from pydaemon.client import Client, RunResult
from pydaemon.config import Config
from pydaemon.server import Server, serve_generic, serve_with_bootstrap

__version__ = "0.1.0"
__all__ = [
    "Client",
    "Config",
    "RunResult",
    "Server",
    "serve_generic",
    "serve_with_bootstrap",
]
