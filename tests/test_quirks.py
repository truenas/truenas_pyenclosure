from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.support import CAPTURES, load_snapshot
from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.platforms import CONTROLLERS, JBODS, Controller, Quirk, SesBays, quirks
from truenas_pyenclosure.platforms.ahci import SECOND_AHCI
from truenas_pyenclosure.platforms.jbods import ES60G2
from truenas_pyenclosure.platforms.r_series import R60
from truenas_pyenclosure.resolve import Enclosure, find_controller, resolve, resolve_controller, resolve_jbods
from truenas_pyenclosure.ses import Element
from truenas_pyenclosure.snapshot import EnclosureDevice, Snapshot


def change_elements(snapshot: Snapshot, edit: Callable[[Element], Element]) -> Snapshot:
    devices = tuple(
        replace(device, ses=replace(device.ses, elements=tuple(edit(element) for element in device.ses.elements)))
        for device in snapshot.devices
    )
    return replace(snapshot, devices=devices)


def change_slot(device: EnclosureDevice, slot: int, **values: Any) -> EnclosureDevice:
    elements = tuple(replace(element, **values) if element.slot == slot else element for element in device.ses.elements)
    return replace(device, ses=replace(device.ses, elements=elements))


def without_current(element: Element) -> Element:
    """Return the element as an ES60G2 reports it when no drive takes current from the 5 V supply."""
    is_5v = element.descriptor in ("CURR IOM A 5V", "CURR IOM B 5V")
    return replace(element, status=0x02400000) if is_5v else element


def false_alarms(enclosure: Enclosure) -> list[str | None]:
    return [sensor.name for sensor in enclosure.sensors if sensor.is_false_alarm]


def test_each_quirk_has_a_name_and_a_reason_and_is_used() -> None:
    defined = [value for value in vars(quirks).values() if isinstance(value, Quirk)]
    used = [quirk for entry in (*CONTROLLERS, *JBODS) for quirk in entry.quirks]
    assert {quirk.name for quirk in defined} == {quirk.name for quirk in used}
    assert len(defined) == len({quirk.name for quirk in defined})
    for quirk in defined:
        assert quirk.reason
        kinds = (quirk.change_snapshot, quirk.is_false_alarm, quirk.status_slots)
        assert sum(kind is not None for kind in kinds) == 1


def test_a_status_slot_is_for_a_bay_of_its_entry_and_is_not_its_own_slot() -> None:
    for entry in (*CONTROLLERS, *JBODS):
        groups = entry.bays if isinstance(entry, Controller) else (entry.bays,)
        slots = {bay: slot for group in groups if isinstance(group, SesBays) for bay, slot in group.slots.items()}
        for quirk in entry.quirks:
            for bay, slot in (quirk.status_slots or {}).items():
                assert slots[bay] != slot


def addresses_of_bays(snapshot: Snapshot, r60: Enclosure) -> dict[int, str]:
    return {bay.number: snapshot.disks[bay.drive].split("/")[-4] for bay in r60.bays if bay.drive is not None}


def test_a_bay_of_an_r60_has_the_same_address_with_each_bios() -> None:
    old, new = load_snapshot("r60_old_bios"), load_snapshot("r60")
    assert ("51" in old.pci_slots, "51" in new.pci_slots) == (False, True)
    with_old, with_new = (addresses_of_bays(snapshot, resolve(snapshot).enclosures[0]) for snapshot in (old, new))
    assert len(with_old) == 12
    # Bay 5 of this R60 is empty, but its slot has an address.
    assert with_new == {bay: address for bay, address in with_old.items() if bay != 5}
    assert f"{new.pci_slots['59']}.0" == with_old[5]


def test_an_r60_with_an_old_bios_has_no_drives_without_the_quirk() -> None:
    snapshot = load_snapshot("r60_old_bios")
    (r60,) = resolve_controller(replace(R60, quirks=()), "R60", snapshot, [])
    assert addresses_of_bays(snapshot, r60) == {}


def test_the_slots_of_a_new_bios_do_not_change() -> None:
    snapshot = load_snapshot("r60")
    # Slot 3 of this BIOS is not a bay.
    snapshot = replace(snapshot, pci_slots={**snapshot.pci_slots, "3": "0000:ff:00", "59-1": "0000:fe:00"})
    assert quirks.add_50_to_r60_slots(snapshot) is snapshot


def test_only_the_slots_of_the_bays_get_a_new_number() -> None:
    snapshot = replace(
        load_snapshot("r60_old_bios"),
        pci_slots={
            name: f"0000:{number:02x}:00" for number, name in enumerate(("0", "1", "9", "9-1", "12", "13", "J1"))
        },
    )
    assert tuple(quirks.add_50_to_r60_slots(snapshot).pci_slots) == ("0", "51", "59", "59-1", "62", "13", "J1")


def test_a_quirk_changes_only_its_own_platform() -> None:
    f60 = replace(load_snapshot("r60_old_bios"), product_name="TRUENAS-F60")
    assert {bay.number for bay in resolve(f60).enclosures[0].bays if bay.drive is not None} == set(range(1, 13))
    controller = find_controller("F60", "")
    assert controller is not None
    assert controller.quirks == ()


def with_marked_slots(snapshot: Snapshot) -> Snapshot:
    """Return the snapshot with a different status, text and drive in each slot of an SES device."""
    snapshot = change_elements(
        snapshot,
        lambda element: (
            element
            if element.slot is None
            else replace(element, status=0x01000000 | element.slot, descriptor=f"text {element.slot}")
        ),
    )
    devices = tuple(
        replace(device, drives={slot: f"{device.address} {slot}" for slot in device.drives})
        for device in snapshot.devices
    )
    return replace(snapshot, devices=devices)


def status_slots_of_bays(enclosure: Enclosure) -> dict[int, int]:
    """Return the slot that gives the status of each bay that does not show the status of its own slot."""
    found = {}
    for bay in enclosure.bays:
        if bay.ses_slot is not None:
            slot = bay.ses_slot.element.slot
            assert bay.drive == f"{bay.ses_slot.device.address} {slot}"
            assert bay.ses_slot.status_element.descriptor == f"text {bay.status & 0xFFFFFF}"
            if bay.status & 0xFFFFFF != slot:
                found[bay.number] = bay.status & 0xFFFFFF
    return found


@pytest.mark.parametrize("path", CAPTURES, ids=lambda path: path.stem)
def test_only_a_quirk_gives_a_bay_the_status_of_a_different_slot(path: Path) -> None:
    for enclosure in resolve(with_marked_slots(load_snapshot(path.stem))).enclosures:
        expected = {4: 6, 8: 7} if enclosure.model in ("V140", "V160") else {}
        assert status_slots_of_bays(enclosure) == expected


@pytest.mark.parametrize(("version", "slot", "expected"), [("0123456789", 5, {7: 3}), ("1.0", 2, {})])
def test_bay_7_of_a_mini_3_0_x_has_the_drive_and_the_status_of_different_slots(
    version: str, slot: int, expected: dict[int, int]
) -> None:
    snapshot = replace(load_snapshot("mini_r"), product_name="TRUENAS-MINI-3.0-X", product_version=version)
    (mini,) = resolve(with_marked_slots(snapshot)).enclosures
    assert [bay.number for bay in mini.bays] == list(range(1, 8))
    assert status_slots_of_bays(mini) == expected
    assert mini.bays[6].ses_slot is not None
    assert mini.bays[6].ses_slot.element.slot == slot


@pytest.mark.parametrize("name", ["v140", "v160"])
@pytest.mark.parametrize(("slot", "bay_with_light", "bay_with_status"), [(6, 8, 4), (7, 4, 8)])
def test_the_light_of_bays_4_and_8_of_a_v1xx_is_on_the_slot_of_the_drive(
    name: str, slot: int, bay_with_light: int, bay_with_status: int
) -> None:
    snapshot = load_snapshot(name)
    enclosure = resolve(snapshot).enclosures[0]
    assert enclosure.device is not None
    address = enclosure.device.address
    devices = tuple(
        change_slot(device, slot, status=0x01000200) if device.address == address else device
        for device in snapshot.devices
    )
    enclosure = resolve(replace(snapshot, devices=devices)).enclosures[0]
    assert [bay.number for bay in enclosure.bays if bay.light_is_on] == [bay_with_light]
    assert [bay.number for bay in enclosure.bays if bay.status == 0x01000200] == [bay_with_status]


@pytest.mark.parametrize(("slot", "hidden"), [(6, 4), (7, 8)])
def test_a_bay_is_not_shown_when_the_slot_of_its_status_is_unsupported(slot: int, hidden: int) -> None:
    snapshot = load_snapshot("v160")
    (v160,) = resolve(snapshot).enclosures
    assert v160.device is not None
    address = v160.device.address
    devices = tuple(
        change_slot(device, slot, status=0) if device.address == address else device for device in snapshot.devices
    )
    (after,) = resolve(replace(snapshot, devices=devices)).enclosures
    assert {bay.number for bay in v160.bays} - {bay.number for bay in after.bays} == {hidden}


def test_a_bay_is_not_shown_when_the_slot_of_its_status_does_not_exist() -> None:
    snapshot = replace(load_snapshot("mini_r"), product_name="TRUENAS-MINI-3.0-X", product_version="")
    devices = tuple(
        replace(device, ses=replace(device.ses, elements=tuple(e for e in device.ses.elements if e.slot != 3)))
        if device.ses.identifier == SECOND_AHCI
        else device
        for device in snapshot.devices
    )
    (mini,) = resolve(replace(snapshot, devices=devices)).enclosures
    assert [bay.number for bay in mini.bays] == list(range(1, 7))


@pytest.mark.parametrize("capture_name", ["h20", "m60"])
def test_no_current_from_5_v_is_a_false_alarm_on_an_es60g2(capture_name: str) -> None:
    snapshot = load_snapshot(capture_name)
    assert [false_alarms(enclosure) for enclosure in resolve(snapshot).enclosures if false_alarms(enclosure)] == []
    snapshot = change_elements(snapshot, without_current)
    # An ES102 has sensors with the same names, and there the alarm is real.
    assert {enclosure.model: false_alarms(enclosure) for enclosure in resolve(snapshot).enclosures} == {
        enclosure.model: ["CURR IOM A 5V", "CURR IOM B 5V"] if enclosure.model == "ES60G2" else []
        for enclosure in resolve(snapshot).enclosures
    }
    es60g2 = next(enclosure for enclosure in resolve(snapshot).enclosures if enclosure.model == "ES60G2")
    sensor = next(sensor for sensor in es60g2.sensors if sensor.name == "CURR IOM A 5V")
    assert (sensor.status, sensor.status_text, sensor.reading_text) == (0x02400000, "Critical", "0.0A, Fail on")
    (without_quirk,) = resolve_jbods(replace(ES60G2, quirks=()), snapshot, [])
    assert false_alarms(without_quirk) == []


@pytest.mark.parametrize(
    ("name", "kind", "status"),
    [
        ("CURR IOM A 5V", ElementType.CURRENT_SENSOR, 0x02400001),
        ("CURR IOM A 5V", ElementType.CURRENT_SENSOR, 0x02000000),
        ("CURR IOM A 5V", ElementType.CURRENT_SENSOR, 0x03400000),
        ("CURR IOM A 5V", ElementType.VOLTAGE_SENSOR, 0x02400000),
        ("CURR PSU A OUT", ElementType.CURRENT_SENSOR, 0x02400000),
    ],
)
def test_other_alarms_of_an_es60g2_are_real(name: str, kind: int, status: int) -> None:
    snapshot = change_elements(
        load_snapshot("h20"),
        lambda element: replace(element, kind=kind, status=status) if element.descriptor == name else element,
    )
    es60g2 = resolve(snapshot).enclosures[1]
    assert status in {sensor.status for sensor in es60g2.sensors if sensor.name == name}
    assert false_alarms(es60g2) == []
