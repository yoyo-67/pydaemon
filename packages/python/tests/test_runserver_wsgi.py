"""WSGI middleware unit tests — fake reloader, fake app, no Django involved."""
from __future__ import annotations

from io import BytesIO
from unittest.mock import MagicMock

from pydaemon.runserver.wsgi import ReloadMiddleware


def _fake_environ(path: str = "/"):
    return {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": path,
        "SERVER_NAME": "test",
        "SERVER_PORT": "80",
        "wsgi.input": BytesIO(b""),
        "wsgi.url_scheme": "http",
    }


def _make_capture():
    captured = {}

    def start_response(status, headers, exc_info=None):
        captured["status"] = status
        captured["headers"] = headers
        return lambda _: None

    return captured, start_response


def _fake_app(body=b"hello"):
    def app(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [body]
    return app


def test_middleware_injects_reload_headers():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = (["mymod"], [])
    reloader.snapshot_new_modules = MagicMock()

    mw = ReloadMiddleware(_fake_app(), reloader)
    captured, sr = _make_capture()
    result = b"".join(mw(_fake_environ(), sr))

    assert captured["status"] == "200 OK"
    headers = dict(captured["headers"])
    assert headers.get("X-Pydaemon-Reloaded") == "mymod"
    assert "X-Pydaemon-Reload-Ms" in headers
    assert result == b"hello"
    reloader.snapshot_new_modules.assert_called_once()


def test_middleware_serves_500_on_reload_failure():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = (
        [],
        [{"module": "bad", "phase": "reload", "traceback": "SyntaxError: bad"}],
    )

    mw = ReloadMiddleware(_fake_app(), reloader)
    captured, sr = _make_capture()
    body = b"".join(mw(_fake_environ(), sr))

    assert captured["status"].startswith("500")
    assert b"SyntaxError" in body
    assert b"bad" in body


def test_middleware_serves_500_on_app_exception():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = ([], [])

    def boom(environ, start_response):
        raise RuntimeError("app died")

    mw = ReloadMiddleware(boom, reloader)
    captured, sr = _make_capture()
    body = b"".join(mw(_fake_environ(), sr))

    assert captured["status"].startswith("500")
    assert b"app died" in body


def test_middleware_triggers_nuclear_after_threshold():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = (
        [],
        [{"module": "bad", "phase": "reload", "traceback": "err"}],
    )
    nuclear_calls = []
    mw = ReloadMiddleware(
        _fake_app(),
        reloader,
        on_nuclear=lambda reason: nuclear_calls.append(reason),
        nuclear_threshold=3,
    )
    for _ in range(2):
        captured, sr = _make_capture()
        b"".join(mw(_fake_environ(), sr))
    assert nuclear_calls == []  # below threshold

    captured, sr = _make_capture()
    b"".join(mw(_fake_environ(), sr))
    assert len(nuclear_calls) == 1  # third failure triggers


def test_middleware_resets_failures_on_success():
    reloader = MagicMock()
    reloader.drain_and_apply.side_effect = [
        ([], [{"module": "bad", "phase": "reload", "traceback": "err"}]),
        ([], []),  # success resets
        ([], [{"module": "bad", "phase": "reload", "traceback": "err"}]),
    ]
    nuclear_calls = []
    mw = ReloadMiddleware(_fake_app(), reloader,
                          on_nuclear=lambda r: nuclear_calls.append(r),
                          nuclear_threshold=2)
    for _ in range(3):
        captured, sr = _make_capture()
        b"".join(mw(_fake_environ(), sr))
    assert nuclear_calls == []  # never hit 2 in a row


def test_admin_status_returns_json():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = ([], [])
    reloader.frozen = {"a", "b", "c"}
    reloader.mtimes = {"x": 1.0}
    reloader.importers = {}
    mw = ReloadMiddleware(_fake_app(), reloader)
    captured, sr = _make_capture()
    environ = _fake_environ("/__pyrun__/status")
    body = b"".join(mw(environ, sr))
    import json
    data = json.loads(body)
    assert data["frozen_module_count"] == 3
    assert data["tracked_module_count"] == 1
    assert "uptime_s" in data
    assert captured["status"].startswith("200")


def test_admin_404_unknown_path():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = ([], [])
    mw = ReloadMiddleware(_fake_app(), reloader)
    captured, sr = _make_capture()
    b"".join(mw(_fake_environ("/__pyrun__/unknown"), sr))
    assert captured["status"].startswith("404")


def test_admin_does_not_trigger_reload():
    """Hitting admin should not drain the reloader."""
    reloader = MagicMock()
    reloader.frozen = set()
    reloader.mtimes = {}
    reloader.importers = {}
    mw = ReloadMiddleware(_fake_app(), reloader)
    captured, sr = _make_capture()
    b"".join(mw(_fake_environ("/__pyrun__/status"), sr))
    reloader.drain_and_apply.assert_not_called()


def test_admin_history_records_reloads():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = (["modx"], [])
    reloader.frozen = set()
    reloader.mtimes = {}
    reloader.importers = {}
    mw = ReloadMiddleware(_fake_app(), reloader)
    captured, sr = _make_capture()
    b"".join(mw(_fake_environ("/"), sr))  # trigger reload record

    captured, sr = _make_capture()
    body = b"".join(mw(_fake_environ("/__pyrun__/status"), sr))
    import json
    data = json.loads(body)
    assert len(data["history"]) == 1
    assert data["history"][0]["reloaded"] == ["modx"]


def test_middleware_no_headers_when_nothing_reloaded():
    reloader = MagicMock()
    reloader.drain_and_apply.return_value = ([], [])

    mw = ReloadMiddleware(_fake_app(), reloader)
    captured, sr = _make_capture()
    b"".join(mw(_fake_environ(), sr))

    headers = dict(captured["headers"])
    # Ms header always present (even 0). Reloaded header only if something reloaded.
    assert "X-Pydaemon-Reload-Ms" in headers
    assert "X-Pydaemon-Reloaded" not in headers
