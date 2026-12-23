from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum, auto
from types import MappingProxyType

from truenas_pyenclosure.ses.device import Element
from truenas_pyenclosure.snapshot.types import Snapshot

__all__ = (
    "AcpiBays",
    "CommandLights",
    "Controller",
    "Jbod",
    "NvmeBays",
    "Order",
    "PciSlotBays",
    "Quirk",
    "RegisterLights",
    "SesBays",
    "Side",
    "SwitchPortBays",
    "in_order",
)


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
    """The HBAs in `SesBays.hbas` say which device is first. On one HBA, the lowest identifier is first."""


def in_order(bays: range, *, first_slot: int) -> Mapping[int, int]:
    """Return the slot of each bay when the bays and the slots count in the same direction."""
    return MappingProxyType({bay: slot for slot, bay in enumerate(bays, first_slot)})


@dataclass(frozen=True, slots=True, kw_only=True)
class SesBays:
    """Bays that an SES device reports. The slot number gives the drive, the status and the light of a bay.

    `slots` has the slot number of each bay. `names` has each name that the device can have, as `vendor product`. A `*`
    at the end of a name stands for any text. `identifier` is only for devices that have one name and a fixed
    identifier.

    `devices` is how many SES devices with such a name the system has. When there are more than one, `order` says how
    these bays find their device:

    - With an order, the bays are on the device at `position`, and the first device is 0.
    - Without an order, each device reports only its own slots, so a bay is on the device that reports its slot.

    `hbas` is for `Order.HBA`. It has the PCI addresses of the HBAs of the first and the second device. With any other
    two HBAs, the device that the kernel lists last is first.

    When the system does not have this number of devices, nothing says which slot is which bay. The slots are then in
    the result without a bay. When `allow_missing` is true, a device that is alone has the bays at position 0, which can
    be wrong.
    """

    names: tuple[str, ...]
    slots: Mapping[int, int]
    side: Side
    can_identify: bool = True
    identifier: str | None = None
    devices: int = 1
    order: Order | None = None
    hbas: tuple[str, str] | None = None
    position: int = 0
    allow_missing: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class CommandLights:
    """Lights that the BMC changes with its own IPMI commands.

    `netfn` is the group of these commands. `identify` is the command for the blue light of a bay, and `fault` is the
    command for its yellow light. The data of both commands is 1, the number of the bay, and 1 for on or 0 for off.
    """

    netfn: int
    identify: int
    fault: int


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisterLights:
    """Lights that are bits in the registers of a light controller, which the BMC reaches through an I2C bus.

    `registers` has the address of the controller, the register and the bits of each bay. A bit is 1 when the light is
    on. `prepare` has the address, the register and the value that must be written before the controller can be used.

    `takeover_register` is for a light that the drive can control too. The same bits in this register are 1 when the BMC
    controls the light and 0 when the drive controls it.
    """

    bus: int
    prepare: tuple[int, int, int]
    registers: Mapping[int, tuple[int, int, int]]
    takeover_register: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class NvmeBays:
    """Bays that have no SES device. A bay is OK when it has an NVMe drive, and else it is empty.

    Each kind of these bays has a class of its own, and `slots` says where each bay is.

    `lights` says how the BMC changes the lights of the bays, and it is `None` when they have no light.
    `enclosure2.query` does not show if such a light is on.

    `counted` is false when only some of the systems of a model have the bays and nothing says which ones. The bays are
    then in the result, but not in the number of bays. The same is true for bays without a `side`.
    """

    slots: Mapping[int, str | int]
    side: Side | None
    lights: CommandLights | RegisterLights | None = None
    counted: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class PciSlotBays(NvmeBays):
    """Bays that are PCI slots. `slots` has the name of the PCI slot of each bay.

    `below` is the ACPI path of the PCI device to which all of these bays are connected. It is necessary when a drive at
    a different place can be in a PCI slot with the same name.
    """

    slots: Mapping[int, str]
    below: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class AcpiBays(NvmeBays):
    """Bays that have a name in the BIOS. `slots` has the ACPI path of each bay, and the drive is that PCI device or is
    below it."""

    slots: Mapping[int, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class SwitchPortBays(NvmeBays):
    """Bays that are ports of a PCIe switch. The ports are always the same, and the names of the PCI slots are not.

    `switch` is the PCI vendor and the PCI device of the switch, and `below` is the ACPI path of the PCI device to which
    the switch is connected. `slots` has the port of each bay, counted from the end. The port with the highest address
    is -1, and the one before it is -2.
    """

    slots: Mapping[int, int]
    below: str
    switch: tuple[int, int]


@dataclass(frozen=True, slots=True, kw_only=True)
class Quirk:
    """Something about a platform that its entry cannot say, and what to do about it.

    Most quirks are for hardware or firmware that reports something wrong. The other ones are for a layout from the
    platform team that one slot number for each bay cannot describe.

    `reason` says why the platform needs the quirk.

    `change_snapshot` returns the snapshot that the platform needs. Only the platforms that list the quirk get the
    changed snapshot. `is_false_alarm` says that the bad status of an element means nothing.

    `status_slots` is for a bay that shows the status and the text of a different slot of the same SES device. It has
    the number of that slot by the number of the bay. The drive and the light still come from the slot of the bay.
    """

    name: str
    reason: str
    change_snapshot: Callable[[Snapshot], Snapshot] | None = None
    is_false_alarm: Callable[[Element], bool] | None = None
    status_slots: Mapping[int, int] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Controller:
    """A TrueNAS system. The product name in DMI says which one it is.

    `models` has each model that has these bays. `version` is the product version in DMI. It is only for a model whose
    versions have different bays, and an entry without a version is for each version that has no entry.

    The first group in `bays` has bay 1, and its SES device gives the enclosure its identifier, its name and its
    sensors. When the first group has no SES device, the identifier and the name are made from the model, and the
    enclosure has no sensors.

    `shows_unnamed_slots` is true when `enclosure2.query` shows a slot that has no text, and `shows_unnamed_sensors` is
    the same for all other elements.
    """

    models: tuple[str, ...]
    bays: tuple[SesBays | NvmeBays, ...]
    version: str | None = None
    rackmount: bool = True
    shows_unnamed_slots: bool = False
    shows_unnamed_sensors: bool = False
    quirks: tuple[Quirk, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Jbod:
    """A box with only drives. The name of its SES device says which one it is, and each such device is one JBOD."""

    model: str
    bays: SesBays
    quirks: tuple[Quirk, ...] = ()
