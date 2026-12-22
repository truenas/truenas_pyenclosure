from __future__ import annotations

import pytest

from truenas_pyenclosure.errors import PageError
from truenas_pyenclosure.ses import Element, parse_device
from truenas_pyenclosure.ses.device import slots_by_element
from truenas_pyenclosure.ses.pages import AdditionalStatus, ElementGroup

COOLING = ElementGroup(kind=0x03, count=2)
SLOTS = ElementGroup(kind=0x17, count=3)
# One fan and two slots.
CONFIGURATION = bytes.fromhex(
    "01000034 00000000 11000224 5000000000000001" + "00" * 28 + "03010000 17020000",
)
STATUS = bytes.fromhex("02000018 00000000 00000000 01012c00 00000000 01000000 05000200")
DESCRIPTORS = bytes.fromhex("0700001d 00000000 00000000 00000005 46616e2031 00000000 00000000 00000000")
ADDITIONAL = bytes.fromhex("0a000014 00000000 16060001 00000005 16060002 00000006")


def address(index: int, slot: int | None, *, counts_overall: bool = False) -> AdditionalStatus:
    return AdditionalStatus(index=index, counts_overall=counts_overall, slot=slot)


def test_a_device_with_all_pages() -> None:
    device = parse_device({0x01: CONFIGURATION, 0x02: STATUS, 0x07: DESCRIPTORS, 0x0A: ADDITIONAL})
    assert device.identifier == "5000000000000001"
    assert device.conditions == ("OK",)
    assert [element.number for element in device.elements] == [0, 1, 2, 3, 4]
    assert [element.is_overall for element in device.elements] == [True, False, True, False, False]
    assert device.elements[1] == Element(
        number=1, kind=0x03, is_overall=False, status=0x01012C00, descriptor="Fan 1", slot=None, slot_reported=False
    )
    assert device.elements[4] == Element(
        number=4, kind=0x17, is_overall=False, status=0x05000200, descriptor=None, slot=6, slot_reported=True
    )


def test_a_device_without_the_optional_pages() -> None:
    device = parse_device({0x01: CONFIGURATION, 0x02: STATUS})
    assert [element.slot for element in device.elements] == [None, None, None, 0, 1]
    assert {element.descriptor for element in device.elements} == {None}
    assert not any(element.slot_reported for element in device.elements)


@pytest.mark.parametrize("page", [0x01, 0x02])
def test_a_device_without_a_necessary_page_is_an_error(page: int) -> None:
    pages = {0x01: CONFIGURATION, 0x02: STATUS}
    del pages[page]
    with pytest.raises(PageError, match=f"page {page:#04x} is missing"):
        parse_device(pages)


def test_both_ways_to_count_the_elements_find_the_same_slot() -> None:
    expected = ({4: 7}, {5: 1, 6: 2})
    assert slots_by_element((COOLING, SLOTS), (address(2, 7),)) == expected
    assert slots_by_element((COOLING, SLOTS), (address(4, 7, counts_overall=True),)) == expected


def test_a_slot_that_is_not_valid_gets_its_position() -> None:
    descriptors = (address(0, 0), address(1, None), address(2, 2))
    assert slots_by_element((SLOTS,), descriptors) == ({1: 0, 3: 2}, {2: 1})


def test_a_reported_number_wins_over_a_position() -> None:
    descriptors = (address(0, None), address(1, None), address(2, 0))
    assert slots_by_element((SLOTS,), descriptors) == ({3: 0}, {2: 1})


@pytest.mark.parametrize("kind", [0x01, 0x17])
def test_both_types_of_slot_get_a_number(kind: int) -> None:
    groups = (COOLING, ElementGroup(kind=kind, count=1))
    assert slots_by_element(groups, (address(2, 9),)) == ({4: 9}, {})


def test_the_position_goes_on_in_the_next_group_of_slots() -> None:
    assert slots_by_element((SLOTS, COOLING, SLOTS), ()) == ({}, {1: 0, 2: 1, 3: 2, 8: 3, 9: 4, 10: 5})


def test_an_element_that_is_not_a_slot_gets_no_slot_number() -> None:
    expander = ElementGroup(kind=0x18, count=1)
    assert slots_by_element((SLOTS, expander), (address(3, 0),)) == ({}, {1: 0, 2: 1, 3: 2})


def test_two_elements_with_one_slot_number_are_an_error() -> None:
    with pytest.raises(PageError, match="two elements for slot 4"):
        slots_by_element((SLOTS,), (address(0, 4), address(1, 4)))


@pytest.mark.parametrize(("index", "counts_overall"), [(3, False), (4, True)])
def test_an_index_after_the_last_element_is_an_error(index: int, counts_overall: bool) -> None:
    with pytest.raises(PageError, match="page 0x01 has only"):
        slots_by_element((SLOTS,), (address(index, 0, counts_overall=counts_overall),))
