from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum, auto
from types import MappingProxyType

__all__ = ("Controller", "Jbod", "Order", "PciSlotBays", "SesBays", "Side", "in_order")


class Side(StrEnum):
    """The side of the enclosure on which a bay is."""

    FRONT = "front"
    REAR = "rear"
    TOP = "top"
    INTERNAL = "internal"


class Order(Enum):
    """How to find out which one of several SES devices with the same name comes first."""

    IDENTIFIER = auto()
    """The device with the lowest identifier is first."""

    HBA = auto()
    """The device on the HBA with the lowest PCI address is first. On one HBA, the lowest identifier is first."""


def in_order(bays: range, *, first_slot: int) -> Mapping[int, int]:
    """Return the slot of each bay when the bays and the slots count in the same direction."""
    return MappingProxyType({bay: slot for slot, bay in enumerate(bays, first_slot)})


@dataclass(frozen=True, slots=True, kw_only=True)
class SesBays:
    """Bays that an SES device reports. The slot number gives the drive, the status and the light of a bay.

    `slots` has the slot number of each bay. `names` has each name that the device can have, as `vendor product`.
    `identifier` is only for devices that have one name and a fixed identifier.

    `devices` is how many SES devices with such a name the system has. The bays are not used when the system has more
    or fewer, because the drives could then be in the wrong bays. When there are more than one, `order` says how these
    bays find their device:

    - With an order, the bays are on the device at `position`, and the first device is 0.
    - Without an order, each device reports only its own slots, so a bay is on the device that reports its slot.

    `allow_missing` is true when a missing device does not hide the bays. The devices that are left then have the first
    positions, which can be wrong.
    """

    names: tuple[str, ...]
    slots: Mapping[int, int]
    side: Side
    can_identify: bool = True
    identifier: str | None = None
    devices: int = 1
    order: Order | None = None
    position: int = 0
    allow_missing: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class PciSlotBays:
    """Bays that are PCI slots. They have no SES device, so a bay is OK when it has an NVMe drive and else it is empty.

    `slots` has the name of the PCI slot of each bay. `below` is the ACPI path of the PCI device to which all of these
    bays are connected. A drive at a different place can be in a PCI slot with the same name.

    `counted` is false when only some of the systems of a model have the bays and nothing says which ones. The bays are
    then in the result, but not in the number of bays. The same is true for bays without a `side`.
    """

    slots: Mapping[int, str]
    below: str
    side: Side | None
    counted: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class Controller:
    """A TrueNAS system. The product name in DMI says which one it is.

    `models` has each model that has these bays. The first group in `bays` has bay 1, and its SES device gives the
    enclosure its identifier, its name and its sensors. When the first group is PCI slots, the identifier and the name
    are made from the model, and the enclosure has no sensors.

    `shows_unnamed_elements` is true when `enclosure2.query` shows the elements that have no text.
    """

    models: tuple[str, ...]
    bays: tuple[SesBays | PciSlotBays, ...]
    rackmount: bool = True
    shows_unnamed_elements: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class Jbod:
    """A box with only drives. The name of its SES device says which one it is, and each such device is one JBOD."""

    model: str
    bays: SesBays
