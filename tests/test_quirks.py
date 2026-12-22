from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from tests.support import load_snapshot
from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.platforms import CONTROLLERS, JBODS, Quirk, quirks
from truenas_pyenclosure.platforms.jbods import ES60G2
from truenas_pyenclosure.platforms.r_series import R60
from truenas_pyenclosure.resolve import Enclosure, find_controller, resolve, resolve_controller, resolve_jbods
from truenas_pyenclosure.ses import Element
from truenas_pyenclosure.snapshot import Snapshot


def change_elements(snapshot: Snapshot, edit: Callable[[Element], Element]) -> Snapshot:
    devices = tuple(
        replace(device, ses=replace(device.ses, elements=tuple(edit(element) for element in device.ses.elements)))
        for device in snapshot.devices
    )
    return replace(snapshot, devices=devices)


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
        assert (quirk.change_snapshot is None) != (quirk.is_false_alarm is None)


def addresses_of_bays(snapshot: Snapshot, r60: Enclosure | None) -> dict[int, str]:
    assert r60 is not None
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
    r60 = resolve_controller(replace(R60, quirks=()), "R60", snapshot, [])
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
    assert without_quirk is not None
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
