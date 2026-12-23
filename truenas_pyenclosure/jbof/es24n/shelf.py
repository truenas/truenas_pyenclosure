from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from queue import SimpleQueue
from threading import Thread
from types import MappingProxyType
from typing import Any

from truenas_pyenclosure.errors import BadAnswerError, JbofError, LoginError, join_errors
from truenas_pyenclosure.jbof.es24n.documents import (
    DOCUMENTS,
    bay_path,
    card_path,
    port_path,
    read_drive_names,
    read_management_addresses,
    read_ports,
    read_root,
)
from truenas_pyenclosure.jbof.es24n.resolve import MODEL
from truenas_pyenclosure.jbof.types import Port, ShelfCapture, Workaround
from truenas_pyenclosure.redfish import RedfishClient

__all__ = (
    "Answer",
    "CARD_TIMEOUT",
    "DRIVE_TIMEOUT",
    "Es24nShelf",
    "IOMS",
    "WORKAROUNDS",
    "ask_iom",
    "open_es24n",
)

# The client of an IOM with what `read_root` returned for it, or the reason why it did not work
Answer = tuple[RedfishClient, dict[str, Any]] | Exception

IOMS = ("IOM1", "IOM2")
# The number of seconds to wait for a request that the shelf only answers when the work is done
CARD_TIMEOUT = 90
DRIVE_TIMEOUT = 60
WORKAROUNDS = MappingProxyType(
    {
        Workaround.RESTART_DATA_PATH: (
            "On some ES24N shelves no port answers after the ports got their addresses. A restart of the network cards "
            "in both IOMs helps. See NAS-141173."
        ),
        Workaround.POWER_CYCLE_MISSING_DRIVES: (
            "Some ES24N shelves do not offer all of their drives on the network after they were connected. A drive is "
            "offered again after its power was off and on. See NAS-141173."
        ),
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
    workarounds: Mapping[Workaround, str] = WORKAROUNDS

    def ask[T](self, read: Callable[[RedfishClient], T]) -> T:
        """Return what `read` returns for one IOM. The other one is only asked when the first one fails."""
        errors: list[JbofError] = []
        for client in self.clients:
            try:
                return read(client)
            except JbofError as error:
                errors.append(error)
            except (AttributeError, KeyError, TypeError) as error:
                errors.append(BadAnswerError(f"{client.address}: cannot understand a document: {error!r}"))
        raise join_errors(errors)

    def post(self, path: str, values: Mapping[str, Any], timeout: float | None = None) -> None:
        """Send values to the IOM that answered first.

        The other IOM only gets them when the first one refuses the login, because the first one then did nothing. After
        any other error the shelf can have done it already.
        """
        errors = []
        for client in self.clients:
            try:
                client.post(path, values, timeout)
                return
            except LoginError as error:
                errors.append(error)
        raise join_errors(errors)

    def read_capture(self, client: RedfishClient) -> ShelfCapture:
        """Read all documents from one IOM.

        The UUID must come from the same IOM as the rest, so that it does not depend on which IOM answered first. We
        expect that an IOM that was replaced can have a different UUID.

        The documents are read one after the other, because the shelf is not faster when it gets several requests at the
        same time.
        """
        root = self.root if client is self.clients[0] else read_root(client)
        documents = {"root": root}
        for name, path in DOCUMENTS.items():
            documents[name] = client.get(path)
        return ShelfCapture(model=self.model, identifier=str(root["UUID"]), documents=MappingProxyType(documents))

    def read(self) -> ShelfCapture:
        return self.ask(self.read_capture)

    def set_identify(self, bay: int, *, on: bool) -> None:
        self.post(bay_path(bay), {"LocationIndicatorActive": on})

    def management_addresses(self) -> tuple[str, ...]:
        return self.ask(read_management_addresses)

    def ports(self) -> tuple[Port, ...]:
        return self.ask(read_ports)

    def write_port(self, name: str, address: str, netmask: str, mtu: int, *, dhcp: bool) -> None:
        self.post(
            port_path(name),
            {
                "DHCPv4": {"DHCPEnabled": dhcp},
                "IPv4StaticAddresses": [{"Address": address, "Gateway": "0.0.0.0", "SubnetMask": netmask}],
                "MTUSize": mtu,
                "InterfaceEnabled": True,
            },
        )

    def set_port(self, name: str, *, address: str, netmask: str, mtu: int) -> None:
        self.write_port(name, address, netmask, mtu, dhcp=False)

    def reset_port(self, name: str) -> None:
        self.write_port(name, "0.0.0.0", "255.255.255.0", 1500, dhcp=True)

    def restart_data_path(self) -> None:
        """Restart the network cards of both IOMs at the same time."""
        with ThreadPoolExecutor(len(IOMS)) as pool:
            restarts = [
                pool.submit(
                    self.post,
                    f"{card_path(iom)}/Actions/Oem/VikingEnterpriseSolutions.Reset",
                    {"ResetType": "GracefulRestart"},
                    CARD_TIMEOUT,
                )
                for iom in IOMS
            ]
        errors = []
        for restart in restarts:
            try:
                restart.result()
            except JbofError as error:
                errors.append(error)
        if errors:
            raise join_errors(errors)

    def drive_names(self) -> dict[int, str]:
        return self.ask(read_drive_names)

    def set_drive_power(self, bay: int, *, on: bool) -> None:
        self.post(f"{bay_path(bay)}/Actions/Drive.Reset", {"ResetType": "On" if on else "ForceOff"}, DRIVE_TIMEOUT)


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
