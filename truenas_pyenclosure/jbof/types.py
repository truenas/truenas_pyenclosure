from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

from truenas_pyenclosure.resolve import Enclosure

__all__ = ("Port", "Product", "Shelf", "ShelfCapture", "Workaround")


class Workaround(Enum):
    """Something that the caller must do when it connects the drives, because the JBOF does not always work.

    `Shelf.workarounds` says which ones a JBOF needs and why.

    `RESTART_DATA_PATH` is for a system that reaches no port after the ports got their addresses. The caller calls
    `restart_data_path` and tries again. `POWER_CYCLE_MISSING_DRIVES` is for a drive that is in `drive_names` but
    that a system does not find on the network. The caller turns its power off and on.
    """

    RESTART_DATA_PATH = "restart-data-path"
    POWER_CYCLE_MISSING_DRIVES = "power-cycle-missing-drives"


@dataclass(frozen=True, slots=True, kw_only=True)
class Port:
    """A network port of a JBOF through which systems use its drives.

    `name` is for `set_port` and `reset_port`. `addresses` are the IPv4 addresses.
    """

    name: str
    mac_address: str
    addresses: tuple[str, ...]
    link_is_up: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ShelfCapture:
    """What a JBOF said about itself, as it was read.

    Only the code of the product knows what is in `documents`, and `model` says which product it is. `identifier` is the
    UUID that the JBOF reports. It changes when the configuration of the JBOF is reset.
    """

    model: str
    identifier: str
    documents: Mapping[str, Any]


class Shelf(Protocol):
    """What the library can do with a JBOF. Each product has its own class for it.

    A method that cannot do its work raises one of the errors below `JbofError`.
    """

    @property
    def model(self) -> str:
        """The name under which we sell the JBOF."""

    @property
    def workarounds(self) -> Mapping[Workaround, str]:
        """What the caller must do when it connects the drives, with the reason for each."""

    def read(self) -> ShelfCapture:
        """Read everything that `resolve_jbof` needs."""

    def set_identify(self, bay: int, *, on: bool) -> None:
        """Turn the identify light of a bay on or off."""

    def management_addresses(self) -> tuple[str, ...]:
        """Return the IPv4 addresses at which `open_jbof` can reach the JBOF."""

    def ports(self) -> tuple[Port, ...]:
        """Return the ports for the drives, always in the same order, so that the caller can number them."""

    def set_port(self, name: str, *, address: str, netmask: str, mtu: int) -> None:
        """Turn a port on and give it a fixed address."""

    def reset_port(self, name: str) -> None:
        """Take the fixed address and the MTU of a port away."""

    def restart_data_path(self) -> None:
        """Restart everything between the ports and the drives. This can take more than a minute.

        Do not call it while a system uses the drives. When a part does not restart, the other parts still do, and then
        there is an error.
        """

    def drive_names(self) -> dict[int, str]:
        """Return the NVMe name (NQN) of the drive in each bay that has a drive which is on."""

    def set_drive_power(self, bay: int, *, on: bool) -> None:
        """Turn the power of the drive in a bay on or off. Do not turn it off while a system uses the drive."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Product:
    """One kind of JBOF.

    `open` gets the addresses, the user name and the password of a JBOF. It raises an error when the JBOF is not this
    product.

    `resolve` gets the documents of a `ShelfCapture`, the drives by their serial number and the identifier of the
    enclosure. It does no I/O.
    """

    model: str
    open: Callable[[Sequence[str], str, str], Shelf]
    resolve: Callable[[Mapping[str, Any], Mapping[str, str | None], str], Enclosure]
