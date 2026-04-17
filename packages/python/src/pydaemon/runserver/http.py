"""Threaded WSGI server wrapper around stdlib wsgiref."""
from __future__ import annotations

import logging
import socketserver
from wsgiref.simple_server import WSGIServer, make_server

log = logging.getLogger("pydaemon.runserver")


class ThreadingWSGIServer(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True


def run(host: str, port: int, app) -> None:
    server = make_server(host, port, app, server_class=ThreadingWSGIServer)
    log.info("pyrun: serving on http://%s:%d", host, port)
    server.serve_forever()
