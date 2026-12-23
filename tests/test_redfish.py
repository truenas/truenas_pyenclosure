from __future__ import annotations

import socket
import ssl
from threading import Event, Thread
import time

import pytest

from tests.fake_shelf import FIRST, PASSWORD, USER, Network
from truenas_pyenclosure import redfish
from truenas_pyenclosure.errors import (
    BadAnswerError,
    LoginError,
    NoAnswerError,
    NotFoundError,
    RequestRefusedError,
)
from truenas_pyenclosure.jbof.es24n.documents import CHASSIS, ROOT
from truenas_pyenclosure.redfish import MESSAGE_LENGTH, RedfishClient

LIGHT = f"{CHASSIS}/Drives/7"


@pytest.fixture
def client() -> RedfishClient:
    return RedfishClient(address=FIRST, user=USER, password=PASSWORD)


def test_a_document_is_read(network: Network, client: RedfishClient) -> None:
    iom = network.add(FIRST)
    assert client.get(CHASSIS) == iom.documents[CHASSIS]
    assert iom.requests == [("GET", CHASSIS, None)]


def test_the_certificate_is_not_checked(network: Network, client: RedfishClient) -> None:
    network.add(FIRST)
    client.get(ROOT)
    (context,) = network.contexts
    assert (context.verify_mode, context.check_hostname) == (ssl.CERT_NONE, False)


def test_values_are_sent_once(network: Network, client: RedfishClient) -> None:
    iom = network.add(FIRST)
    client.post(LIGHT, {"LocationIndicatorActive": True})
    assert iom.requests == [("POST", LIGHT, {"LocationIndicatorActive": True})]
    iom.requests.clear()
    iom.answers[LIGHT] = (500, b"")
    with pytest.raises(RequestRefusedError):
        client.post(LIGHT, {"LocationIndicatorActive": True})
    assert len(iom.requests) == 1


@pytest.mark.parametrize("password", ("p\u00e4ss", "a:b c"))
def test_the_password_can_have_other_characters(password: str, network: Network) -> None:
    network.add(FIRST).password = password
    assert RedfishClient(address=FIRST, user=USER, password=password).get(CHASSIS)["Id"] == "2U24"


@pytest.mark.parametrize("password", ("wrong", "\u043f\u0430\u0440\u043e\u043b\u044c"))
def test_a_wrong_password_has_its_own_error(password: str, network: Network) -> None:
    network.add(FIRST)
    with pytest.raises(LoginError, match=FIRST):
        RedfishClient(address=FIRST, user=USER, password=password).get(CHASSIS)


def test_the_password_is_not_in_the_text_of_the_client(client: RedfishClient) -> None:
    assert PASSWORD not in repr(client)


def test_a_missing_part_has_its_own_error(network: Network, client: RedfishClient) -> None:
    network.add(FIRST)
    with pytest.raises(NotFoundError, match="HTTP 404"):
        client.get(f"{CHASSIS}/Nothing")


def test_a_refusal_has_the_reason_of_the_device(network: Network, client: RedfishClient) -> None:
    iom = network.add(FIRST)
    iom.answers[CHASSIS] = (400, b'{"error": "the value is not allowed"' + b" " * 2 * MESSAGE_LENGTH + b"}")
    with pytest.raises(RequestRefusedError, match="HTTP 400 .*the value is not allowed") as refusal:
        client.get(CHASSIS)
    assert not isinstance(refusal.value, NotFoundError)
    assert len(str(refusal.value)) < MESSAGE_LENGTH + 100
    iom.answers[CHASSIS] = (302, b"<html>a web page</html>")
    with pytest.raises(RequestRefusedError, match="HTTP 302$"):
        client.get(CHASSIS)


@pytest.mark.parametrize("answer", (b"", b"<html>", b"[]", b"\xff"))
def test_an_answer_that_is_not_a_document_is_an_error(answer: bytes, network: Network, client: RedfishClient) -> None:
    network.add(FIRST).answers[CHASSIS] = (200, answer)
    with pytest.raises(BadAnswerError, match=CHASSIS):
        client.get(CHASSIS)


def test_an_address_without_a_device_is_an_error(network: Network, client: RedfishClient) -> None:
    with pytest.raises(NoAnswerError, match="refused"):
        client.get(ROOT)


def answer_once(server: socket.socket, answer: bytes | None, done: Event) -> None:
    """Take one connection and send `answer`, or send nothing until the test is done."""
    connection, _ = server.accept()
    with connection:
        connection.recv(65536)
        if answer is None:
            done.wait()
        else:
            connection.sendall(answer)


@pytest.mark.parametrize("answer", (b"", b"garbage\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n{}", None))
def test_a_broken_answer_is_an_error(
    answer: bytes | None, network: Network, client: RedfishClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The device closes the connection too early, or it does not answer at all."""
    monkeypatch.setattr(redfish, "TIMEOUT", 0.2 if answer is None else 5)
    with socket.create_server(("127.0.0.1", 0)) as server:
        network.ports[FIRST] = server.getsockname()[1]
        thread = Thread(target=answer_once, args=(server, answer, network.done))
        thread.start()
        start = time.monotonic()
        with pytest.raises(NoAnswerError, match=f"{FIRST}: GET {ROOT}: ."):
            client.get(ROOT)
        assert time.monotonic() - start < 4
        network.done.set()
        thread.join()
