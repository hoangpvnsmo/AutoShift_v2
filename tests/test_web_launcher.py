"""The launcher must not start a second API lifespan on an occupied port."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
import json
import socket
import sys

import pytest

import run_web


@contextmanager
def occupied_port(*, autoshift):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            payload = (
                {"status": "ok"}
                if self.path == "/api/health"
                else {
                    "info": {
                        "title": "AutoShift Web v1" if autoshift else "Another app"
                    }
                }
            )
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_existing_autoshift_returns_address_without_startup(monkeypatch, capsys):
    # Any accidental access to Uvicorn would fail this test.
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace())
    with occupied_port(autoshift=True) as port:
        assert run_web.main(["--port", str(port)]) == 0
        assert f"already running: http://127.0.0.1:{port}" in capsys.readouterr().out


def test_other_application_is_not_mistaken_for_autoshift(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace())
    with occupied_port(autoshift=False) as port:
        assert run_web.main(["--port", str(port)]) == 1
        assert "another application" in capsys.readouterr().out


def test_port_is_reserved_before_api_startup(monkeypatch, tmp_path, capsys):
    called = []
    monkeypatch.setattr(run_web, "ROOT", tmp_path)

    class Server:
        def __init__(self, config):
            pass

        def run(self, *, sockets):
            listener = sockets[0]
            with socket.socket() as duplicate:
                with pytest.raises(OSError):
                    duplicate.bind(listener.getsockname())
            called.append(listener.getsockname())

    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        SimpleNamespace(Config=lambda *a, **kw: kw, Server=Server),
    )
    assert run_web.main(["--port", "0"]) == 0
    assert len(called) == 1
    assert "python setup_web.py" in capsys.readouterr().out
