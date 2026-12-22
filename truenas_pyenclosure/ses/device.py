from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from truenas_pyenclosure.constants import (
    ADDITIONAL_STATUS_PAGE,
    CONFIGURATION_PAGE,
    DESCRIPTOR_PAGE,
    STATUS_PAGE,
    ElementType,
)
from truenas_pyenclosure.errors import PageError
from truenas_pyenclosure.ses.pages import (
    AdditionalStatus,
    ElementGroup,
    parse_additional_status,
    parse_configuration,
    parse_descriptors,
    parse_status,
)

__all__ = ("SLOT_TYPES", "Element", "SesDevice", "parse_device", "slots_by_element")

SLOT_TYPES = frozenset((ElementType.DEVICE_SLOT, ElementType.ARRAY_DEVICE_SLOT))


@dataclass(frozen=True, slots=True, kw_only=True)
class Element:
    """One part of an enclosure that has a status, such as a slot, a fan or a temperature sensor.

    `number` is the position of the element in the pages, and `enclosure2.query` shows it. `is_overall` is true for the
    element that stands for all elements of a type. `status` is the four status bytes as one number.

    `slot` is the slot number that the kernel also uses. It is `None` when the element is not a slot, or when its number
    belongs to a different slot. `slot_reported` is true when the enclosure reports the number, and false when the
    number is only the position of the slot.
    """

    number: int
    kind: int
    is_overall: bool
    status: int
    descriptor: str | None
    slot: int | None
    slot_reported: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class SesDevice:
    """One device that reports the status of an enclosure. An enclosure can have more than one of them."""

    identifier: str
    conditions: tuple[str, ...]
    elements: tuple[Element, ...]


def slots_by_element(
    groups: Sequence[ElementGroup], descriptors: Sequence[AdditionalStatus]
) -> tuple[dict[int, int], dict[int, int]]:
    """Return the slot number of each slot element, first the reported numbers and then the positions.

    A slot without a valid number in page 0x0A gets its position among the slots, as in ses.c and enclosure.c of the
    kernel. An X20 marks each empty bay as invalid. A valid number wins over a position, because an H-series HBA and one
    half of a V260 have both kinds and the positions repeat valid numbers.
    """
    every_element: list[int] = []
    without_overall: list[int] = []
    slots: list[int] = []
    for group in groups:
        first = len(every_element) + 1
        numbers = range(first, first + group.count)
        every_element.extend((first - 1, *numbers))
        without_overall.extend(numbers)
        if group.kind in SLOT_TYPES:
            slots.extend(numbers)

    reported: dict[int, int] = {}
    for descriptor in descriptors:
        numbered = every_element if descriptor.counts_overall else without_overall
        if descriptor.index >= len(numbered):
            raise PageError(f"SES page 0x0a has element {descriptor.index} but page 0x01 has only {len(numbered)}")
        number = numbered[descriptor.index]
        if descriptor.slot is None or number not in slots:
            continue
        if descriptor.slot in reported.values():
            raise PageError(f"SES page 0x0a has two elements for slot {descriptor.slot}")
        reported[number] = descriptor.slot

    taken = frozenset(reported.values())
    positions = {
        number: position for position, number in enumerate(slots) if number not in reported and position not in taken
    }
    return reported, positions


def parse_device(pages: Mapping[int, bytes]) -> SesDevice:
    """Return the device from the pages that `read_pages` read. Pages 0x07 and 0x0A are optional."""
    for page in (CONFIGURATION_PAGE, STATUS_PAGE):
        if page not in pages:
            raise PageError(f"SES page {page:#04x} is missing")
    configuration = parse_configuration(pages[CONFIGURATION_PAGE])
    kinds = [
        (group.kind, is_overall) for group in configuration.groups for is_overall in (True, *(False,) * group.count)
    ]
    status = parse_status(pages[STATUS_PAGE], len(kinds))
    texts: tuple[str | None, ...] = (None,) * len(kinds)
    if DESCRIPTOR_PAGE in pages:
        texts = parse_descriptors(pages[DESCRIPTOR_PAGE], len(kinds))
    descriptors: tuple[AdditionalStatus, ...] = ()
    if ADDITIONAL_STATUS_PAGE in pages:
        descriptors = parse_additional_status(pages[ADDITIONAL_STATUS_PAGE])
    reported, positions = slots_by_element(configuration.groups, descriptors)
    return SesDevice(
        identifier=configuration.identifier,
        conditions=status.conditions,
        elements=tuple(
            Element(
                number=number,
                kind=kind,
                is_overall=is_overall,
                status=value,
                descriptor=text,
                slot=reported.get(number, positions.get(number)),
                slot_reported=number in reported,
            )
            for number, ((kind, is_overall), value, text) in enumerate(zip(kinds, status.values, texts, strict=True))
        ),
    )
