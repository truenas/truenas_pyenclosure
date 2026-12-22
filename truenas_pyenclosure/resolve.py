from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import re
from types import MappingProxyType

from truenas_pyenclosure.constants import SLOT_IDENTIFY, SLOT_NOT_INSTALLED, SLOT_OK
from truenas_pyenclosure.platforms.catalog import (
    CONTROLLERS,
    PRODUCT_NAME_PREFIXES,
    PRODUCT_NAME_SUFFIXES,
    SHELVES,
)
from truenas_pyenclosure.platforms.types import Controller, Order, PciSlotBays, SesBays, Side
from truenas_pyenclosure.ses.device import SLOT_TYPES, Element
from truenas_pyenclosure.snapshot.parse import drives_by_device
from truenas_pyenclosure.snapshot.types import EnclosureDevice, Snapshot

__all__ = (
    "NVME_CONTROLLER",
    "Bay",
    "Enclosure",
    "SesSlot",
    "System",
    "count_bays",
    "make_enclosure",
    "model_name",
    "order_key",
    "pci_slot_bays",
    "resolve",
    "resolve_controller",
    "select_devices",
    "ses_bays",
    "ses_name",
    "slots_by_number",
)

# The directory of an NVMe controller in /sys is below its PCI address. The group leaves out the function number, as in
# the address of a PCI slot.
NVME_CONTROLLER = re.compile(r"/([^/.]+)\.\d/nvme/nvme\d+$")


@dataclass(frozen=True, slots=True, kw_only=True)
class SesSlot:
    """One slot of an SES device."""

    device: EnclosureDevice
    element: Element


@dataclass(frozen=True, slots=True, kw_only=True)
class Bay:
    """One drive bay.

    `number` is the number that the user sees. `side` is `None` when the platform does not say where the bay is. `drive`
    is the name of the drive, such as `sda`, or `None` when the bay is empty.

    `status` is the four status bytes of the slot as one number, and `status_text` gives its text. A PCI slot has no
    status bytes, so there the number says only if the bay has a drive.

    `can_identify` is true when the bay has an identify light. `light_is_on` is `None` when the light cannot be read.

    `ses_slot` is where the bay is on its SES device. It is `None` for a bay that is a PCI slot.
    """

    number: int
    side: Side | None
    drive: str | None
    status: int
    can_identify: bool
    light_is_on: bool | None
    ses_slot: SesSlot | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Enclosure:
    """One box with drive bays, which is the TrueNAS system itself or a shelf.

    `device` is the SES device that has bay 1. It gives the enclosure its identifier, its name and its status.
    `elements` has the parts of that device that are not bays, such as fans and temperature sensors.

    `bay_counts` has the number of bays on each side. It also counts a bay that is not in `bays` because its device did
    not answer, and it does not count the bays that only some systems of a model have. A bay without a side is not
    counted either.
    """

    model: str
    is_controller: bool
    rackmount: bool
    device: EnclosureDevice
    bays: tuple[Bay, ...]
    bay_counts: Mapping[Side, int]
    elements: tuple[Element, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class System:
    """The enclosures of one machine. The system itself is first, and the shelves come after it by their identifier.

    `unused_devices` has each SES device that has no bay. `problems` says what could not be read or found and why.
    """

    enclosures: tuple[Enclosure, ...]
    unused_devices: tuple[EnclosureDevice, ...]
    problems: tuple[str, ...]


def model_name(product_name: str) -> str:
    """Return the model from the product name in DMI."""
    for prefix in PRODUCT_NAME_PREFIXES:
        product_name = product_name.removeprefix(prefix)
    for suffix in PRODUCT_NAME_SUFFIXES:
        product_name = product_name.removesuffix(suffix)
    return product_name


def ses_name(device: EnclosureDevice) -> str:
    return f"{device.vendor} {device.product}"


def order_key(device: EnclosureDevice, order: Order) -> tuple[str, str]:
    """Return what comes first when devices are sorted. All addresses and identifiers have the same length."""
    hba = device.path.partition("/host")[0].rpartition("/")[2] if order is Order.HBA else ""
    return hba, device.ses.identifier


def select_devices(
    group: SesBays, devices: Iterable[EnclosureDevice], model: str, problems: list[str]
) -> tuple[EnclosureDevice, ...]:
    """Return the devices that have the bays of `group`, or nothing when it is not certain which devices these are."""
    found = [
        device
        for device in devices
        if ses_name(device) in group.names and group.identifier in (None, device.ses.identifier)
    ]
    bays = f"bay {min(group.slots)} and {len(group.slots) - 1} more"
    if len(found) != group.devices:
        problems.append(f"{model}: found {len(found)} of {group.devices} SES devices for {bays}")
        if not group.allow_missing or not group.position < len(found) < group.devices:
            return ()
    if group.order is None:
        return tuple(found)
    keys = {order_key(device, group.order): device for device in found}
    if len(keys) != len(found):
        problems.append(f"{model}: the SES devices for {bays} have the same identifier {found[0].ses.identifier}")
        return ()
    return (keys[sorted(keys)[group.position]],)


def slots_by_number(devices: Sequence[EnclosureDevice]) -> dict[int, SesSlot]:
    """Return the slot of each number.

    With more than one device, only a number that exactly one of them reports is in the result. A V160 has two devices
    for its rear bays. One reports the slots, and the other one has only positions with the same numbers.
    """
    candidates: dict[int, list[SesSlot]] = {}
    for device in devices:
        for element in device.ses.elements:
            if element.slot is None or element.slot not in device.drives:
                continue
            if element.slot_reported or len(devices) == 1:
                candidates.setdefault(element.slot, []).append(SesSlot(device=device, element=element))
    return {number: found[0] for number, found in candidates.items() if len(found) == 1}


def ses_bays(group: SesBays, devices: Sequence[EnclosureDevice], model: str, problems: list[str]) -> list[Bay]:
    """Return the bays of `group` that are on `devices`."""
    if not devices:
        return []
    slots = slots_by_number(devices)
    if missing := [str(slot) for slot in group.slots.values() if slot not in slots]:
        addresses = " and ".join(device.address for device in devices)
        problems.append(f"{model}: cannot find slot {', '.join(missing)} on {addresses}")
    return [
        Bay(
            number=number,
            side=group.side,
            drive=slots[slot].device.drives[slot],
            status=slots[slot].element.status,
            can_identify=group.can_identify,
            light_is_on=bool(slots[slot].element.status & SLOT_IDENTIFY) if group.can_identify else None,
            ses_slot=slots[slot],
        )
        for number, slot in group.slots.items()
        if slot in slots
    ]


def pci_slot_bays(group: PciSlotBays, snapshot: Snapshot) -> list[Bay]:
    """Return the bays of `group`.

    A PCI slot that does not exist is an empty bay. An M30 and an M50 without rear drives do not have the slots.
    """
    roots = tuple(f"{device.path}/" for device in snapshot.pci_devices.values() if device.acpi_path == group.below)
    drives = {
        match[1]: drive
        for path, drive in drives_by_device(snapshot.disks).items()
        if path.startswith(roots) and (match := NVME_CONTROLLER.search(path))
    }
    bays = []
    for number, slot in group.slots.items():
        drive = drives.get(snapshot.pci_slots.get(slot, ""))
        bays.append(
            Bay(
                number=number,
                side=group.side,
                drive=drive,
                status=SLOT_NOT_INSTALLED if drive is None else SLOT_OK,
                can_identify=False,
                light_is_on=None,
                ses_slot=None,
            )
        )
    return bays


def count_bays(groups: Iterable[SesBays | PciSlotBays]) -> Mapping[Side, int]:
    counts = dict.fromkeys(Side, 0)
    for group in groups:
        if group.side is not None and (isinstance(group, SesBays) or group.counted):
            counts[group.side] += len(group.slots)
    return MappingProxyType(counts)


def make_enclosure(
    model: str,
    groups: Sequence[SesBays | PciSlotBays],
    bays: Iterable[Bay],
    problems: list[str],
    controller: Controller | None = None,
) -> Enclosure | None:
    """Return the enclosure with these bays. A shelf has no `controller`.

    The result is `None` without the SES device of bay 1, because nothing else identifies the enclosure.
    """
    in_order = tuple(sorted(bays, key=lambda bay: bay.number))
    first = next((bay.ses_slot for bay in in_order if bay.number in groups[0].slots), None)
    if first is None:
        problems.append(f"{model}: the enclosure is not shown, because the SES device of bay 1 was not found")
        return None
    device = first.device
    shows_unnamed = controller is not None and controller.shows_unnamed_elements
    return Enclosure(
        model=model,
        is_controller=controller is not None,
        rackmount=controller is None or controller.rackmount,
        device=device,
        bays=in_order,
        bay_counts=count_bays(groups),
        elements=tuple(
            element
            for element in device.ses.elements
            # The status is "Unsupported" when the first byte is 0.
            if element.kind not in SLOT_TYPES
            and element.status >> 24
            and (element.descriptor is not None or shows_unnamed)
        ),
    )


def resolve_controller(controller: Controller, model: str, snapshot: Snapshot, problems: list[str]) -> Enclosure | None:
    """Return the TrueNAS system itself."""
    bays: list[Bay] = []
    for group in controller.bays:
        if isinstance(group, SesBays):
            bays += ses_bays(group, select_devices(group, snapshot.devices, model, problems), model, problems)
        else:
            bays += pci_slot_bays(group, snapshot)
    return make_enclosure(model, controller.bays, bays, problems, controller)


def resolve(snapshot: Snapshot) -> System:
    """Return the enclosures of the machine from which `snapshot` was taken. This function does no I/O.

    A machine whose model has no entry has no enclosures, and its shelves are not shown either. `enclosure2.query` does
    the same.
    """
    problems = list(snapshot.problems)
    model = model_name(snapshot.product_name)
    controller = next((controller for controller in CONTROLLERS if model in controller.models), None)
    if controller is None:
        problems.append(f"there is no platform for the product name {snapshot.product_name!r}")
        return System(enclosures=(), unused_devices=snapshot.devices, problems=tuple(problems))
    found = [resolve_controller(controller, model, snapshot, problems)]
    found += [
        make_enclosure(shelf.model, (shelf.bays,), ses_bays(shelf.bays, (device,), shelf.model, problems), problems)
        for device in sorted(snapshot.devices, key=lambda device: device.ses.identifier)
        for shelf in SHELVES
        if ses_name(device) in shelf.bays.names
    ]
    enclosures = tuple(enclosure for enclosure in found if enclosure is not None)
    used = {
        bay.ses_slot.device.address for enclosure in enclosures for bay in enclosure.bays if bay.ses_slot is not None
    }
    return System(
        enclosures=enclosures,
        unused_devices=tuple(device for device in snapshot.devices if device.address not in used),
        problems=tuple(problems),
    )
