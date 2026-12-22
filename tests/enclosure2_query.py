from __future__ import annotations

from typing import Any

from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.platforms import Side
from truenas_pyenclosure.resolve import Bay, Enclosure
from truenas_pyenclosure.ses import element_reading, reading_text, status_text, type_name


def row(kind: int, status: int, descriptor: str | None) -> dict[str, Any]:
    return {
        "descriptor": "<empty>" if descriptor is None else descriptor,
        "status": status_text(status),
        "value": reading_text(element_reading(kind, status)),
        "value_raw": status,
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
        slot, descriptor = element.slot, element.descriptor
        origin = {
            "enclosure_id": device.ses.identifier,
            "enclosure_sg": f"/dev/{device.sg}",
            "enclosure_bsg": f"/dev/bsg/{device.address}",
        }
    return row(ElementType.ARRAY_DEVICE_SLOT, bay.status, descriptor) | {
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
    device = enclosure.device
    pci_slots = [bay.number for bay in enclosure.bays if bay.ses_slot is None]
    elements = {
        "Array Device Slot": {str(bay.number): bay_row(bay, enclosure.model, pci_slots) for bay in enclosure.bays}
    }
    for element in enclosure.elements:
        kind = type_name(element.kind)
        assert kind is not None
        elements.setdefault(kind, {})[str(element.number)] = row(element.kind, element.status, element.descriptor)
    return {
        "name": f"{device.vendor} {device.product} {device.revision}",
        "model": enclosure.model,
        "controller": enclosure.is_controller,
        "dmi": product_name,
        "status": list(device.ses.conditions),
        "id": device.ses.identifier,
        "vendor": device.vendor,
        "product": device.product,
        "revision": device.revision,
        "bsg": f"/dev/bsg/{device.address}",
        "sg": f"/dev/{device.sg}",
        "pci": device.address,
        "rackmount": enclosure.rackmount,
        "top_loaded": enclosure.bay_counts[Side.TOP] > 0,
        "top_slots": enclosure.bay_counts[Side.TOP],
        "front_loaded": enclosure.bay_counts[Side.FRONT] > 0,
        "front_slots": enclosure.bay_counts[Side.FRONT],
        "rear_slots": enclosure.bay_counts[Side.REAR],
        "internal_slots": enclosure.bay_counts[Side.INTERNAL],
        "elements": elements,
    }
