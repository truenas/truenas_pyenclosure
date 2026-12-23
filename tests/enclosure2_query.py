from __future__ import annotations

from typing import Any

from truenas_pyenclosure.bays import SLOT_KIND, Bay
from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.platforms import Side
from truenas_pyenclosure.resolve import Enclosure
from truenas_pyenclosure.ses import element_reading, reading_text, status_text


def row(name: str | None, status: str, value: str | None, value_raw: int | None) -> dict[str, Any]:
    return {
        "descriptor": "<empty>" if name is None else name,
        "status": status,
        "value": value,
        "value_raw": value_raw,
    }


def bay_row(bay: Bay, model: str, pci_slots: list[int]) -> dict[str, Any]:
    if bay.ses_slot is None:
        # middleware has a second enclosure for these bays, with its own numbers, and then joins it with the first one.
        slot = pci_slots.index(bay.number) + 1
        descriptor: str | None = f"Disk #{slot}"
        origin = {"enclosure_id": f"{model.lower()}_nvme_enclosure", "enclosure_sg": None, "enclosure_bsg": None}
    else:
        device, element = bay.ses_slot.device, bay.ses_slot.element
        assert element.slot is not None
        slot, descriptor = element.slot, bay.ses_slot.status_element.descriptor
        origin = {
            "enclosure_id": device.ses.identifier,
            "enclosure_sg": f"/dev/{device.sg}",
            "enclosure_bsg": f"/dev/bsg/{device.address}",
        }
    value = reading_text(element_reading(ElementType.ARRAY_DEVICE_SLOT, bay.status))
    return row(descriptor, status_text(bay.status), value, bay.status) | {
        "dev": bay.drive,
        "supports_identify_light": bay.can_identify,
        "drive_bay_light_status": None if bay.light_is_on is None else "ON" if bay.light_is_on else "OFF",
        "is_front": bay.side is Side.FRONT,
        "is_rear": bay.side is Side.REAR,
        "is_top": bay.side is Side.TOP,
        "is_internal": bay.side is Side.INTERNAL,
        "original": origin | {"descriptor": f"slot{slot}", "slot": slot},
    }


def enclosure2_entry(enclosure: Enclosure, product_name: str) -> dict[str, Any]:
    """Return the enclosure as `enclosure2.query` shows it, without the label of the user."""
    pci_slots = [bay.number for bay in enclosure.bays if bay.ses_slot is None]
    elements: dict[str, dict[str, Any]] = {}
    if enclosure.bays:
        elements[SLOT_KIND] = {str(bay.number): bay_row(bay, enclosure.model, pci_slots) for bay in enclosure.bays}
    for sensor in enclosure.sensors:
        elements.setdefault(sensor.kind, {})[sensor.key] = row(
            sensor.name, sensor.status_text, sensor.reading_text, sensor.status
        )
    entry = {
        "name": enclosure.name,
        "model": enclosure.model,
        "controller": enclosure.is_controller,
        # middleware uses the identifier in place of the product name when an enclosure has no SES device.
        "dmi": enclosure.identifier if enclosure.device is None else product_name,
        "status": list(enclosure.conditions),
        "id": enclosure.identifier,
        "bsg": None,
        "sg": None,
        "elements": elements,
    }
    if enclosure.rackmount is None:
        return entry
    entry |= {
        "rackmount": enclosure.rackmount,
        "top_loaded": enclosure.bay_counts[Side.TOP] > 0,
        "front_loaded": enclosure.bay_counts[Side.FRONT] > 0,
        "front_slots": enclosure.bay_counts[Side.FRONT],
        "rear_slots": enclosure.bay_counts[Side.REAR],
        "internal_slots": enclosure.bay_counts[Side.INTERNAL],
    }
    if (device := enclosure.device) is None:
        return entry
    return entry | {
        "vendor": device.vendor,
        "product": device.product,
        "revision": device.revision,
        "bsg": f"/dev/bsg/{device.address}",
        "sg": f"/dev/{device.sg}",
        "pci": device.address,
        "top_slots": enclosure.bay_counts[Side.TOP],
    }


def take_equal_rows(first: dict[str, Any], second: dict[str, Any], answer: dict[str, Any]) -> None:
    """Replace each row of `first` that is not in the answer of middleware with the row of `second`.

    An element can change between two reads, so a test takes the read that agrees with middleware.
    """
    for kind, rows in answer["elements"].items():
        for key, expected in rows.items():
            if first["elements"][kind][key] != expected:
                first["elements"][kind][key] = second["elements"][kind][key]


def jbof_entry(enclosure: Enclosure, reported_identifier: str) -> dict[str, Any]:
    """Return a JBOF as `enclosure2.query` shows it, without the label of the user."""
    numbers = [bay.number for bay in enclosure.bays]
    elements: dict[str, dict[str, Any]] = {SLOT_KIND: {}}
    for bay in enclosure.bays:
        shown = bay_row(bay, enclosure.model, numbers)
        shown["original"]["enclosure_id"] = enclosure.identifier
        elements[SLOT_KIND][str(bay.number)] = shown
    for sensor in enclosure.sensors:
        shown = row(sensor.name, sensor.status_text, sensor.reading_text, sensor.status)
        elements.setdefault(sensor.kind, {})[sensor.key] = shown | {"descriptor": sensor.name}
    return {
        "name": enclosure.name,
        "model": enclosure.model,
        "controller": enclosure.is_controller,
        "dmi": reported_identifier,
        "status": list(enclosure.conditions),
        "id": enclosure.identifier,
        "bsg": None,
        "sg": None,
        "elements": elements,
        "rackmount": enclosure.rackmount,
        "top_loaded": enclosure.bay_counts[Side.TOP] > 0,
        "front_slots": enclosure.bay_counts[Side.FRONT],
        "rear_slots": enclosure.bay_counts[Side.REAR],
        "internal_slots": enclosure.bay_counts[Side.INTERNAL],
    }
