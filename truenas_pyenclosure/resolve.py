from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from truenas_pyenclosure.bays import (
    Bay,
    Part,
    Sensor,
    controller_parts,
    has_name,
    is_unsupported,
    join_parts,
    make_sensor,
    ses_bays,
    ses_name,
)
from truenas_pyenclosure.platforms.catalog import (
    CONTROLLERS,
    JBODS,
    PRODUCT_NAME_PREFIXES,
    PRODUCT_NAME_SUFFIXES,
)
from truenas_pyenclosure.platforms.types import Controller, Jbod, NvmeBays, Quirk, SesBays, Side
from truenas_pyenclosure.ses.device import SLOT_TYPES
from truenas_pyenclosure.ses.elements import type_name
from truenas_pyenclosure.snapshot.types import EnclosureDevice, Snapshot

__all__ = (
    "Enclosure",
    "System",
    "count_bays",
    "find_controller",
    "make_enclosure",
    "model_name",
    "resolve",
    "resolve_controller",
    "resolve_jbods",
    "ses_sensors",
    "with_quirks",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Enclosure:
    """One box with drive bays, which is the TrueNAS system itself, a JBOD or a JBOF.

    `identifier` is different for each enclosure of a machine. `conditions` is what the enclosure says about itself as a
    whole, such as `OK` or `CRIT`.

    `device` is the SES device that has bay 1. The identifier, the name, the conditions and the sensors come from it.
    It is `None` for a JBOF and when bay 1 is a PCI slot.

    A system whose SES device with bay 1 does not answer can be more than one enclosure. `enclosure2.query` then shows
    what is left of it, and most of these enclosures have no bays. `rackmount` is `None` and `bay_counts` is empty for
    the part of such a system that has no SES device.

    `bay_counts` has the number of bays on each side. It also counts a bay that is not in `bays` because its device did
    not answer, and it does not count the bays that only some systems of a model have. A bay without a side is not
    counted either.
    """

    model: str
    identifier: str
    name: str
    conditions: tuple[str, ...]
    is_controller: bool
    rackmount: bool | None
    device: EnclosureDevice | None
    bays: tuple[Bay, ...]
    bay_counts: Mapping[Side, int]
    sensors: tuple[Sensor, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class System:
    """The enclosures of one machine. The system itself is first, and the JBODs come after it by their identifier.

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


def find_controller(model: str, version: str) -> Controller | None:
    """Return the entry of a model. The entry for one version comes before the entry for all other versions."""
    entries = {entry.version: entry for entry in CONTROLLERS if model in entry.models}
    return entries.get(version) or entries.get(None)


def with_quirks(snapshot: Snapshot, quirks: Iterable[Quirk]) -> Snapshot:
    """Return the snapshot after each of the quirks changed it."""
    for quirk in quirks:
        if quirk.change_snapshot is not None:
            snapshot = quirk.change_snapshot(snapshot)
    return snapshot


def count_bays(groups: Iterable[SesBays | NvmeBays]) -> Mapping[Side, int]:
    counts = dict.fromkeys(Side, 0)
    for group in groups:
        if group.side is not None and (isinstance(group, SesBays) or group.counted):
            counts[group.side] += len(group.slots)
    return MappingProxyType(counts)


def ses_sensors(device: EnclosureDevice, quirks: Iterable[Quirk] = (), *, shows_unnamed: bool) -> tuple[Sensor, ...]:
    """Return the elements of `device` that `enclosure2.query` shows and that are not slots.

    It does not show an element whose type has no name.
    """
    return tuple(
        make_sensor(kind, element, quirks)
        for element in device.ses.elements
        if element.kind not in SLOT_TYPES
        and not is_unsupported(element)
        and (element.descriptor is not None or shows_unnamed)
        and (kind := type_name(element.kind)) is not None
    )


def make_enclosure(model: str, entry: Controller | Jbod, part: Part) -> Enclosure:
    """Return the enclosure of `entry` with the slots of `part`."""
    controller = entry if isinstance(entry, Controller) else None
    groups = entry.bays if isinstance(entry, Controller) else (entry.bays,)
    slots = [slot for _, slot in sorted(part.slots.items())]
    bays = tuple(slot for slot in slots if isinstance(slot, Bay))
    sensors = tuple(slot for slot in slots if isinstance(slot, Sensor))
    rackmount: bool | None = controller is None or controller.rackmount
    bay_counts = count_bays(groups)
    if (device := part.device) is not None:
        identifier, name = device.ses.identifier, f"{ses_name(device)} {device.revision}"
        conditions = device.ses.conditions
        shows_unnamed = controller is not None and controller.shows_unnamed_sensors
        sensors += ses_sensors(device, entry.quirks, shows_unnamed=shows_unnamed)
    else:
        # API users know an enclosure without an SES device by these values.
        identifier, name = f"{model.lower()}_nvme_enclosure", f"{model} NVMe Enclosure"
        conditions = ("OK",)
        if any(isinstance(group, SesBays) for group in groups):
            rackmount, bay_counts = None, MappingProxyType({})
    return Enclosure(
        model=model,
        identifier=identifier,
        name=name,
        conditions=conditions,
        is_controller=controller is not None,
        rackmount=rackmount,
        device=device,
        bays=bays,
        bay_counts=bay_counts,
        sensors=sensors,
    )


def resolve_controller(controller: Controller, model: str, snapshot: Snapshot, problems: list[str]) -> list[Enclosure]:
    """Return the TrueNAS system itself. It is more than one enclosure when an SES device of it does not answer."""
    parts = controller_parts(controller, model, with_quirks(snapshot, controller.quirks), problems)
    if not any(part.has_first_bay for part in parts):
        problems.append(f"{model}: no bay is shown, because bay 1 was not found")
    return [make_enclosure(model, controller, part) for part in join_parts(parts)]


def resolve_jbods(jbod: Jbod, snapshot: Snapshot, problems: list[str]) -> list[Enclosure]:
    """Return each JBOD of one kind."""
    return [
        make_enclosure(
            jbod.model,
            jbod,
            Part(
                device=device,
                slots={bay.number: bay for bay in ses_bays(jbod.bays, (device,), jbod.model, problems, jbod.quirks)},
            ),
        )
        for device in with_quirks(snapshot, jbod.quirks).devices
        if has_name(device, jbod.bays.names)
    ]


def resolve(snapshot: Snapshot) -> System:
    """Return the enclosures of the machine from which `snapshot` was taken. This function does no I/O.

    A machine whose model has no entry has no enclosures, and its JBODs are not shown either. `enclosure2.query` does
    the same.
    """
    problems = list(snapshot.problems)
    model = model_name(snapshot.product_name)
    controller = find_controller(model, snapshot.product_version)
    if controller is None:
        problems.append(f"there is no platform for the product name {snapshot.product_name!r}")
        return System(enclosures=(), unused_devices=snapshot.devices, problems=tuple(problems))
    found = resolve_controller(controller, model, snapshot, problems)
    for jbod in JBODS:
        found += resolve_jbods(jbod, snapshot, problems)
    enclosures = tuple(sorted(found, key=lambda enclosure: (not enclosure.is_controller, enclosure.identifier)))
    used = {enclosure.device.address for enclosure in enclosures if enclosure.device is not None}
    used |= {
        bay.ses_slot.device.address for enclosure in enclosures for bay in enclosure.bays if bay.ses_slot is not None
    }
    return System(
        enclosures=enclosures,
        unused_devices=tuple(device for device in snapshot.devices if device.address not in used),
        problems=tuple(problems),
    )
