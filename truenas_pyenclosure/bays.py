from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase

from truenas_pyenclosure.constants import SLOT_IDENTIFY, SLOT_NOT_INSTALLED, SLOT_OK, ElementType
from truenas_pyenclosure.nvme_bays import drives_in_bays
from truenas_pyenclosure.platforms.types import (
    CommandLights,
    Controller,
    NvmeBays,
    Quirk,
    RegisterLights,
    SesBays,
    Side,
)
from truenas_pyenclosure.ses.device import Element
from truenas_pyenclosure.ses.elements import TYPE_NAMES, element_reading, reading_text, status_text
from truenas_pyenclosure.snapshot.types import EnclosureDevice, Snapshot

__all__ = (
    "Bay",
    "Part",
    "SLOT_KIND",
    "Sensor",
    "SesSlot",
    "can_tell_apart",
    "controller_parts",
    "devices_at_position",
    "has_name",
    "have_different_hbas",
    "hba_address",
    "is_unsupported",
    "join_parts",
    "make_sensor",
    "nvme_bays",
    "select_devices",
    "ses_bays",
    "ses_name",
    "ses_parts",
    "slots_by_number",
    "slots_without_bay",
)

SLOT_KIND = TYPE_NAMES[ElementType.ARRAY_DEVICE_SLOT]


@dataclass(frozen=True, slots=True, kw_only=True)
class SesSlot:
    """One slot of an SES device.

    `element` is the slot that has the drive and the light. `status_element` is the slot whose status and text
    `enclosure2.query` shows. It is the same slot, except when a quirk has `status_slots`.
    """

    device: EnclosureDevice
    element: Element
    status_element: Element


@dataclass(frozen=True, slots=True, kw_only=True)
class Bay:
    """One drive bay.

    `number` is the number that the user sees. `side` is `None` when the platform does not say where the bay is. `drive`
    is the name of the drive, such as `sda`, or `None` when the bay is empty.

    `status` is the four status bytes of the slot as one number, and `status_text` gives its text. A PCI slot and a bay
    of a JBOF have no status bytes, so there the number says only if the bay has a drive.

    `can_identify` is true when the bay has an identify light. `light_is_on` is `None` when the light cannot be read.

    `ses_slot` is where the bay is on its SES device. It is `None` for a bay that is a PCI slot. `bmc_lights` says how
    the BMC changes the light of such a bay. It is `None` for each other bay. A bay of a JBOF has neither, and
    `Shelf.set_identify` changes its light.
    """

    number: int
    side: Side | None
    drive: str | None
    status: int
    can_identify: bool
    light_is_on: bool | None
    ses_slot: SesSlot | None
    bmc_lights: CommandLights | RegisterLights | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Sensor:
    """One part of an enclosure that has a status and is not a bay, such as a fan or a temperature sensor.

    `kind` is the name of its type, such as `Cooling`, and `key` is different for each sensor of one kind. `name` is
    what the enclosure calls it, or `None` when the enclosure has no text for it.

    The kind is `SLOT_KIND` for a slot when nothing says which bay it is. An alert must leave these out too.

    `status_text` and `reading_text` are the texts that `enclosure2.query` shows. `reading_text` is `None` when there is
    nothing to show. `status` is the four status bytes as one number, or `None` when they do not exist.

    `is_false_alarm` is true when the status is bad and it is known that nothing is wrong. An alert must leave it out,
    and `enclosure2.query` shows the status without a change.
    """

    kind: str
    key: str
    name: str | None
    status: int | None
    status_text: str
    reading_text: str | None
    is_false_alarm: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Part:
    """One SES device of an enclosure, or all of its bays that have no SES device.

    `slots` has each bay by its number. It has a `Sensor` in place of a bay when nothing says which bay a slot is.
    `is_first` is true when it is known that the part has the first bays, also when bay 1 itself is not in `slots`.
    """

    device: EnclosureDevice | None
    slots: Mapping[int, Bay | Sensor]
    is_first: bool = False

    @property
    def has_first_bay(self) -> bool:
        return self.is_first or 1 in self.slots


def ses_name(device: EnclosureDevice) -> str:
    return f"{device.vendor} {device.product}"


def has_name(device: EnclosureDevice, names: Iterable[str]) -> bool:
    return any(fnmatchcase(ses_name(device), name) for name in names)


def hba_address(device: EnclosureDevice) -> str:
    """Return the PCI address of the HBA, which `enclosure2.query` takes from this place in the path."""
    return "".join(device.path.split("/")[3:4])


def have_different_hbas(group: SesBays, devices: Iterable[EnclosureDevice]) -> bool:
    return group.hbas is not None and len({hba_address(device) for device in devices}) > 1


def select_devices(
    group: SesBays, devices: Iterable[EnclosureDevice], model: str, problems: list[str]
) -> tuple[EnclosureDevice, ...]:
    """Return the devices that can have the bays of `group`, in the order in which the kernel lists them."""
    found = tuple(
        device
        for device in devices
        if has_name(device, group.names) and group.identifier in (None, device.ses.identifier)
    )
    bays = f"bay {min(group.slots)} and {len(group.slots) - 1} more"
    if len(found) != group.devices:
        problems.append(f"{model}: found {len(found)} of {group.devices} SES devices for {bays}")
    elif not can_tell_apart(group, found):
        problems.append(f"{model}: the SES devices for {bays} have the same identifier {found[0].ses.identifier}")
    return found


def can_tell_apart(group: SesBays, devices: Sequence[EnclosureDevice]) -> bool:
    """Tell if it is known which of `devices` has which bays of `group`."""
    if len(devices) != group.devices:
        return False
    if group.position is None or have_different_hbas(group, devices):
        return True
    return len({device.ses.identifier for device in devices}) == len(devices)


def devices_at_position(group: SesBays, devices: Sequence[EnclosureDevice]) -> tuple[EnclosureDevice, ...]:
    """Return the devices that have the bays of `group` when it has a position.

    `enclosure2.query` takes the later one of two devices that have the same identifier. It gives the bays at position 0
    to a device that is one too many. Such a device is first in the result, because the last part with bay 1 gets the
    other bays.
    """
    in_order = list(reversed(devices[: group.devices]))
    if not have_different_hbas(group, in_order):
        in_order.sort(key=lambda device: device.ses.identifier)
    elif group.hbas == tuple(hba_address(device) for device in reversed(in_order)):
        in_order.reverse()
    too_many = devices[group.devices :] if group.position == 0 else ()
    return (*too_many, *(device for position, device in enumerate(in_order) if position == group.position))


def is_unsupported(element: Element) -> bool:
    return element.status >> 24 == 0


def slots_by_number(
    devices: Sequence[EnclosureDevice], status_slots: Mapping[int, int], *, shows_unnamed: bool
) -> dict[int, SesSlot]:
    """Return the slot of each number.

    With more than one device, only a number that exactly one of them reports is in the result. A V160 has two devices
    for its rear bays. One reports the slots, and the other one has only positions with the same numbers.

    A slot is not in the result when its status is "Unsupported", or when it has no text and `shows_unnamed` is false.
    `enclosure2.query` does not show such a bay.

    `status_slots` has each slot that does not show its own status and text, and the slot that gives them.
    """
    candidates: dict[int, list[SesSlot]] = {}
    for device in devices:
        elements = {element.slot: element for element in device.ses.elements if element.slot is not None}
        for element in device.ses.elements:
            if element.slot is None or element.slot not in device.drives:
                continue
            shown = elements.get(status_slots[element.slot]) if element.slot in status_slots else element
            if shown is None or is_unsupported(shown) or (shown.descriptor is None and not shows_unnamed):
                continue
            if element.slot_reported or len(devices) == 1:
                slot = SesSlot(device=device, element=element, status_element=shown)
                candidates.setdefault(element.slot, []).append(slot)
    return {number: found[0] for number, found in candidates.items() if len(found) == 1}


def ses_bays(
    group: SesBays,
    devices: Sequence[EnclosureDevice],
    model: str,
    problems: list[str],
    quirks: Iterable[Quirk],
    *,
    shows_unnamed: bool = False,
) -> list[Bay]:
    """Return the bays of `group` that are on `devices`."""
    status_slots = {
        group.slots[bay]: slot
        for quirk in quirks
        if quirk.status_slots is not None
        for bay, slot in quirk.status_slots.items()
        if bay in group.slots
    }
    slots = slots_by_number(devices, status_slots, shows_unnamed=shows_unnamed)
    if missing := [str(slot) for slot in group.slots.values() if slot not in slots]:
        addresses = " and ".join(device.address for device in devices)
        problems.append(f"{model}: cannot find slot {', '.join(missing)} on {addresses}")
    return [
        Bay(
            number=number,
            side=group.side,
            drive=slots[slot].device.drives[slot],
            status=slots[slot].status_element.status,
            can_identify=group.can_identify,
            light_is_on=bool(slots[slot].element.status & SLOT_IDENTIFY) if group.can_identify else None,
            ses_slot=slots[slot],
            bmc_lights=None,
        )
        for number, slot in group.slots.items()
        if slot in slots
    ]


def nvme_bays(group: NvmeBays, snapshot: Snapshot, model: str, problems: list[str]) -> list[Bay]:
    """Return the bays of `group`, which have no SES device."""
    return [
        Bay(
            number=number,
            side=group.side,
            drive=drive,
            status=SLOT_NOT_INSTALLED if drive is None else SLOT_OK,
            can_identify=group.lights is not None,
            light_is_on=None,
            ses_slot=None,
            bmc_lights=group.lights,
        )
        for number, drive in drives_in_bays(group, snapshot, model, problems).items()
    ]


def make_sensor(kind: str, element: Element, quirks: Iterable[Quirk] = ()) -> Sensor:
    return Sensor(
        kind=kind,
        key=str(element.number),
        name=element.descriptor,
        status=element.status,
        status_text=status_text(element.status),
        reading_text=reading_text(element_reading(element.kind, element.status)),
        is_false_alarm=any(quirk.is_false_alarm(element) for quirk in quirks if quirk.is_false_alarm is not None),
    )


def slots_without_bay(device: EnclosureDevice) -> dict[int, Bay | Sensor]:
    """Return the slots of a device by the number of their element, when nothing says which slot is which bay."""
    return {
        element.number: make_sensor(SLOT_KIND, element)
        for element in device.ses.elements
        if element.kind == ElementType.ARRAY_DEVICE_SLOT and not is_unsupported(element)
    }


def ses_parts(
    controller: Controller, group: SesBays, model: str, snapshot: Snapshot, problems: list[str]
) -> list[Part]:
    """Return one part for each device that has bays of `group`."""
    shows_unnamed = controller.shows_unnamed_slots
    devices = select_devices(group, snapshot.devices, model, problems)
    if group.devices > 1 and not group.allow_missing and not can_tell_apart(group, devices):
        return [Part(device=device, slots=slots_without_bay(device)) for device in devices]
    if group.devices > 1 and group.position is None:
        slots: dict[str, dict[int, Bay]] = {}
        for bay in ses_bays(group, devices, model, problems, controller.quirks, shows_unnamed=shows_unnamed):
            if bay.ses_slot is not None:
                slots.setdefault(bay.ses_slot.device.address, {})[bay.number] = bay
        # A V160 has a device without slots, and enclosure2.query does not show it.
        return [Part(device=device, slots=slots[device.address]) for device in devices if device.address in slots]
    if group.position is not None:
        devices = devices_at_position(group, devices)
    is_first = group.allow_missing and group.position == 0
    parts = []
    for device in devices:
        bays = ses_bays(group, (device,), model, problems, controller.quirks, shows_unnamed=shows_unnamed)
        parts.append(Part(device=device, slots={bay.number: bay for bay in bays}, is_first=is_first))
    return parts


def controller_parts(controller: Controller, model: str, snapshot: Snapshot, problems: list[str]) -> list[Part]:
    """Return a part for each SES device of the system, and then one part for all of its bays without an SES device."""
    parts: dict[str, Part] = {}
    without_device: dict[int, Bay | Sensor] = {}
    for group in controller.bays:
        if isinstance(group, SesBays):
            for part in ses_parts(controller, group, model, snapshot, problems):
                assert part.device is not None
                parts[part.device.address] = part
        else:
            without_device |= {bay.number: bay for bay in nvme_bays(group, snapshot, model, problems)}
    return [*parts.values(), *([Part(device=None, slots=without_device)] if without_device else [])]


def join_parts(parts: Sequence[Part]) -> list[Part]:
    """Join the parts of a system in the same way as `enclosure2.query`.

    The last part that has the first bay gets the slots of each part that does not have it. When no part has the first
    bay, all parts stay and none of them has a slot.
    """
    first = next((part for part in reversed(parts) if part.has_first_bay), None)
    if first is None:
        return [replace(part, slots={}) for part in parts]
    slots = dict(first.slots)
    for part in parts:
        if not part.has_first_bay:
            slots |= part.slots
    return [replace(part, slots=slots) if part is first else part for part in parts if part.has_first_bay]
