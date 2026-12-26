"""One request against a server in this process, on TCP and on a Unix socket."""

from __future__ import annotations

import socketserver
import tempfile
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from vivarium_agent import web
from vivarium_agent.channel import HttpAnswer


class Echo(BaseHTTPRequestHandler):
    """Answers with what it was asked; `/gone` is a 404 and `/moved` a redirect to nowhere."""

    def _answer(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        self.send_response({"/gone": 404, "/moved": 302}.get(self.path, 200))
        self.send_header("X-Asked", f"{self.command} {self.path} {self.headers.get('x-mine')}")
        self.send_header("Location", "http://127.0.0.1:1/")
        self.end_headers()
        self.wfile.write(b"said " + body)

    do_GET = do_POST = _answer  # noqa: N815 -- http.server's names

    def log_message(self, format: str, *args: object) -> None: ...

    def address_string(self) -> str:
        return "unix"


class UnixServer(socketserver.UnixStreamServer): ...


@contextmanager
def serving(server: socketserver.BaseServer) -> Generator[None]:
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def ask(url: str, method: str = "GET", body: bytes | None = None, unix: str | None = None) -> HttpAnswer:
    return web.request(url, method, {"X-Mine": "yes"}, body, unix, None, 5)


def test_an_answer_has_its_status_headers_and_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    server = HTTPServer(("127.0.0.1", 0), Echo)
    base = f"http://127.0.0.1:{server.server_port}"
    with serving(server):
        found = ask(f"{base}/a?b=c", "POST", b"hello")
        assert (found["status"], found["body"]) == (200, b"said hello")
        assert found["headers"]["x-asked"] == "POST /a?b=c yes"
        assert ask(base)["headers"]["x-asked"] == "GET / yes"
        assert ask(f"{base}/gone")["status"] == 404
        assert ask(f"{base}/moved")["status"] == 302


def test_a_unix_socket_is_asked_in_place_of_the_host() -> None:
    # Not `tmp_path`: a socket's path is at most 107 bytes.
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "http.sock")
        with serving(UnixServer(path, Echo)):
            assert ask("http://nowhere/x", unix=path)["headers"]["x-asked"] == "GET /x yes"


@pytest.mark.parametrize("url", ["http://127.0.0.1:1/", "https://127.0.0.1:1/"])
def test_a_refusal_is_a_builtin_with_its_reason(url: str) -> None:
    with pytest.raises(ConnectionError, match="refused") as raised:
        ask(url)
    assert type(raised.value).__module__ == "builtins"
    assert "refused" in raised.value.args[1]


def test_only_http_is_asked() -> None:
    with pytest.raises(ValueError, match="no http or https URL"):
        ask("file:///etc/passwd")
