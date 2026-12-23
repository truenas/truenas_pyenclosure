from __future__ import annotations

from base64 import b64encode
from collections.abc import Iterator
import contextlib
from functools import partial
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ssl
from threading import Barrier, Event, Thread
from typing import Any

import pytest

from tests.support import JBOF_CAPTURES
from truenas_pyenclosure import redfish
from truenas_pyenclosure.jbof.es24n.documents import CHASSIS, DOCUMENTS, ROOT

__all__ = (
    "FIRST",
    "FakeConnection",
    "Iom",
    "IomHandler",
    "IomServer",
    "Network",
    "PASSWORD",
    "SECOND",
    "SILENCE",
    "USER",
    "fake_network",
    "read_documents",
)

FIRST, SECOND = "192.0.2.1", "192.0.2.2"
USER, PASSWORD = "Admin", "secret"
# The number of seconds until a request to a silent address fails. A test that waits for it is too slow.
SILENCE = 5


def read_documents(name: str = "es24n_ch") -> dict[str, Any]:
    """Return the documents of the shelf in a capture."""
    (path,) = (path for path in JBOF_CAPTURES if path.stem == name)
    (documents,) = json.loads(path.read_text())["jbofs"].values()
    result: dict[str, Any] = documents
    return result


class Iom:
    """One address of a shelf. `answers` has the raw answers that a test wants in place of the documents.

    With `together`, a POST is only answered when as many of them are waiting as the barrier needs.
    """

    def __init__(self, documents: dict[str, Any]) -> None:
        paths = {"root": ROOT, "chassis": CHASSIS} | dict(DOCUMENTS)
        self.documents = {paths[name]: document for name, document in documents.items() if name in paths}
        self.documents |= documents.get("network", {})
        self.password = PASSWORD
        self.answers: dict[str, tuple[int, bytes]] = {}
        self.requests: list[tuple[str, str, Any]] = []
        self.together = Barrier(1)

    def answer(self, method: str, path: str, login: str | None, body: bytes) -> tuple[int, bytes]:
        self.requests.append((method, path, json.loads(body) if body else None))
        if path in self.answers:
            return self.answers[path]
        if path != ROOT and login != "Basic " + b64encode(f"{USER}:{self.password}".encode("latin-1")).decode():
            return 401, b"{}"
        if method == "POST":
            self.together.wait(SILENCE)
            return 200, b""
        if path in self.documents:
            return 200, json.dumps(self.documents[path]).encode()
        return 404, b"{}"

    @contextlib.contextmanager
    def serve(self) -> Iterator[int]:
        """Answer requests on a port of this computer."""
        with IomServer(("127.0.0.1", 0), IomHandler) as server:
            server.iom = self
            Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
            yield server.server_port
            server.shutdown()


class IomServer(ThreadingHTTPServer):
    iom: Iom


class IomHandler(BaseHTTPRequestHandler):
    server: IomServer

    def do_GET(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        status, answer = self.server.iom.answer(self.command, self.path, self.headers.get("Authorization"), body)
        self.send_response(status)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    do_POST = do_GET

    def log_message(self, format: str, *args: Any) -> None:
        pass


class Network:
    """Takes the place of the network. An address in `silent` takes a connection and never answers."""

    def __init__(self, exit_stack: contextlib.ExitStack[bool | None]) -> None:
        self.exit_stack = exit_stack
        self.ports: dict[str, int] = {}
        self.silent: set[str] = set()
        self.contexts: list[ssl.SSLContext] = []
        self.timeouts: list[float] = []
        self.done = Event()

    def add(self, address: str, documents: dict[str, Any] | None = None) -> Iom:
        iom = Iom(read_documents() if documents is None else documents)
        self.ports[address] = self.exit_stack.enter_context(iom.serve())
        return iom


class FakeConnection(http.client.HTTPConnection):
    """A connection without TLS, because the standard library cannot make a certificate."""

    def __init__(self, network: Network, host: str, port: int, *, timeout: float, context: ssl.SSLContext) -> None:
        assert port == 443
        network.contexts.append(context)
        network.timeouts.append(timeout)
        self.network = network
        self.address = host
        super().__init__("127.0.0.1", network.ports.get(host, 0), timeout=timeout)

    def connect(self) -> None:
        if self.address in self.network.silent:
            self.network.done.wait(SILENCE)
            raise TimeoutError("timed out")
        if self.address not in self.network.ports:
            raise ConnectionRefusedError("refused")
        super().connect()


@contextlib.contextmanager
def fake_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[Network]:
    with contextlib.ExitStack() as exit_stack:
        network = Network(exit_stack)
        monkeypatch.setattr(redfish, "HTTPSConnection", partial(FakeConnection, network))
        monkeypatch.setattr(http.client, "HTTPSConnection", partial(FakeConnection, network))
        yield network
        network.done.set()
