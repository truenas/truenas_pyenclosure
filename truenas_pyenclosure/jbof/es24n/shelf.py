from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from queue import SimpleQueue
from threading import Thread
from types import MappingProxyType
from typing import Any

from truenas_pyenclosure.errors import (
    BadAnswerError,
    JbofError,
    LoginError,
    NotFoundError,
    UnknownJbofError,
    join_errors,
)
from truenas_pyenclosure.jbof.es24n.resolve import MODEL, PRODUCT, is_es24n
from truenas_pyenclosure.jbof.types import ShelfCapture
from truenas_pyenclosure.redfish import RedfishClient

__all__ = ("Answer", "CHASSIS", "DOCUMENTS", "Es24nShelf", "ROOT", "ask_iom", "open_es24n", "read_root")

# The client of an IOM with what `read_root` returned for it, or the reason why it did not work
Answer = tuple[RedfishClient, dict[str, Any]] | Exception

ROOT = "/redfish/v1"
CHASSIS = f"{ROOT}/Chassis/2U24"
# The parts of the shelf that change. `$expand` puts all members of a list into one answer.
DOCUMENTS = MappingProxyType(
    {
        "drives": f"{CHASSIS}/Drives?$expand=*",
        "power": f"{CHASSIS}/PowerSubsystem?$expand=*($levels=2)",
        "sensors": f"{CHASSIS}/Sensors?$expand=*",
        "thermal": f"{CHASSIS}/ThermalSubsystem?$expand=*($levels=2)",
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Es24nShelf:
    """An ES24N. It has two controllers with the name IOM1 and IOM2, and both know everything about the shelf.

    `clients` has one client for each IOM, and the one that answered first is first. `root` is the document that says
    which shelf it is.
    """

    clients: tuple[RedfishClient, ...]
    root: Mapping[str, Any]
    model: str = MODEL

    def read(self) -> ShelfCapture:
        """Read all documents from one IOM. The other one is only asked when the first one does not give all of them.

        The UUID must come from the same IOM as the rest, so that it does not depend on which IOM answered first. We
        expect that an IOM that was replaced can have a different UUID.

        The documents are read one after the other, because the shelf is not faster when it gets several requests at the
        same time.
        """
        errors = []
        for client in self.clients:
            try:
                root = self.root if client is self.clients[0] else read_root(client)
                documents = {"root": root}
                for name, path in DOCUMENTS.items():
                    documents[name] = client.get(path)
            except JbofError as error:
                errors.append(error)
            else:
                return ShelfCapture(
                    model=self.model, identifier=str(root["UUID"]), documents=MappingProxyType(documents)
                )
        raise join_errors(errors)

    def post(self, path: str, values: Mapping[str, Any]) -> None:
        """Send values to the IOM that answered first.

        The other IOM only gets them when the first one refuses the login, because the first one then did nothing. After
        any other error the shelf can have done it already.
        """
        errors = []
        for client in self.clients:
            try:
                client.post(path, values)
                return
            except LoginError as error:
                errors.append(error)
        raise join_errors(errors)

    def set_identify(self, bay: int, *, on: bool) -> None:
        self.post(f"{CHASSIS}/Drives/{bay}", {"LocationIndicatorActive": on})


def read_root(client: RedfishClient) -> dict[str, Any]:
    """Return the first document of an ES24N. It has the UUID and needs no login.

    The model is only read when the product has a name that is not known. Each request takes long, because the shelf
    needs most of the time to make the connection.
    """
    try:
        root = client.get(ROOT)
        chassis = None if root.get("Product") == PRODUCT else client.get(CHASSIS)
    except NotFoundError as error:
        raise UnknownJbofError(f"{client.address}: this is not an {MODEL}") from error
    if chassis is not None and not is_es24n(chassis):
        raise UnknownJbofError(f"{client.address}: this is not an {MODEL} but a {chassis.get('Model')!r}")
    if not root.get("UUID"):
        raise BadAnswerError(f"{client.address}: the shelf has no UUID")
    return root


def ask_iom(client: RedfishClient, answers: SimpleQueue[Answer]) -> None:
    """Ask one IOM which shelf it is and always give an answer, because `open_es24n` waits for it."""
    try:
        answers.put((client, read_root(client)))
    except Exception as error:
        answers.put(error)


def open_es24n(addresses: Sequence[str], user: str, password: str) -> Es24nShelf:
    """Ask all IOMs at the same time and use the one that answers first.

    Nothing joins the thread of an IOM that is dead, because each call would then wait for it. The thread ends by itself
    after the timeout of the client. It is a daemon, so it also does not stop the program from ending.
    """
    clients = tuple(RedfishClient(address=address, user=user, password=password) for address in addresses)
    answers: SimpleQueue[Answer] = SimpleQueue()
    for client in clients:
        Thread(target=ask_iom, args=(client, answers), daemon=True).start()
    errors = []
    for _ in clients:
        answer = answers.get()
        if isinstance(answer, tuple):
            first, root = answer
            others = (client for client in clients if client is not first)
            return Es24nShelf(clients=(first, *others), root=root)
        if not isinstance(answer, JbofError):
            raise answer
        errors.append(answer)
    raise join_errors(errors)
