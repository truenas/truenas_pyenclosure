from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from tests.enclosure2_query import enclosure2_entry
from tests.support import load_snapshot, read_snapshots
from truenas_pyenclosure.bays import SLOT_KIND, Sensor
from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.platforms import CONTROLLERS, JBODS, Controller, PciSlotBays, Side
from truenas_pyenclosure.resolve import Enclosure, model_name, resolve, resolve_controller
from truenas_pyenclosure.ses import Element
from truenas_pyenclosure.snapshot import EnclosureDevice, Snapshot

MODELS = frozenset(
    (*(model for controller in CONTROLLERS for model in controller.models), *(jbod.model for jbod in JBODS))
)


def without(snapshot: Snapshot, address: str) -> Snapshot:
    devices = tuple(device for device in snapshot.devices if device.address != address)
    assert len(devices) == len(snapshot.devices) - 1
    return replace(snapshot, devices=devices)


def change(snapshot: Snapshot, address: str, edit: Callable[[EnclosureDevice], EnclosureDevice]) -> Snapshot:
    assert address in {device.address for device in snapshot.devices}
    devices = tuple(edit(device) if device.address == address else device for device in snapshot.devices)
    return replace(snapshot, devices=devices)


def change_elements(device: EnclosureDevice, edit: Callable[[Element], Element]) -> EnclosureDevice:
    return replace(device, ses=replace(device.ses, elements=tuple(edit(element) for element in device.ses.elements)))


def change_slot(device: EnclosureDevice, slot: int, **values: Any) -> EnclosureDevice:
    return change_elements(device, lambda element: replace(element, **values) if element.slot == slot else element)


def drives(enclosure: Enclosure) -> dict[int, str | None]:
    return {bay.number: bay.drive for bay in enclosure.bays}


def device_of_bays(enclosure: Enclosure) -> dict[int, str]:
    return {bay.number: bay.ses_slot.device.address for bay in enclosure.bays if bay.ses_slot is not None}


def test_each_enclosure_is_the_same_as_in_middleware(capture_path: Path, capture: dict[str, Any]) -> None:
    snapshots = read_snapshots(capture)
    systems = [resolve(snapshot) for snapshot in snapshots]
    before, after = (
        [enclosure2_entry(enclosure, snapshots[0].product_name) for enclosure in system.enclosures]
        for system in systems
    )
    expected = [entry for entry in capture["enclosure2_query"] if entry["model"] in MODELS]
    assert [entry["id"] for entry in before] == [entry["id"] for entry in expected]
    for answer, first, second in zip(expected, before, after, strict=True):
        del answer["label"]
        # INFO can be set in one read and clear in the next one.
        status = set(answer.pop("status")) - {"OK", "INFO"}
        assert status in [set(entry.pop("status")) - {"OK", "INFO"} for entry in (first, second)]
        for kind, rows in answer["elements"].items():
            for number, row in rows.items():
                # An element can change between two reads, so take the read that agrees with middleware.
                if first["elements"][kind][number] != row:
                    first["elements"][kind][number] = second["elements"][kind][number]
        if capture_path.stem == "r60_old_bios":
            # This version of TrueNAS does not know the slot numbers of this BIOS, so it shows each bay as empty.
            for wrong, row in zip(*(entry["elements"]["Array Device Slot"].values() for entry in (answer, first))):
                assert (wrong["dev"], wrong["status"], row["status"]) == (None, "Not installed", "OK")
                wrong |= {key: row[key] for key in ("dev", "status", "value_raw")}
        assert first == answer


def test_an_enclosure_without_a_platform_is_reported(capture: dict[str, Any]) -> None:
    system = resolve(read_snapshots(capture)[0])
    unused = {device.ses.identifier for device in system.unused_devices}
    product_name = capture["files"]["class/dmi/id/product_name"].strip()
    is_known = model_name(product_name) in MODELS
    assert system.problems == (() if is_known else (f"there is no platform for the product name {product_name!r}",))
    for entry in capture["enclosure2_query"]:
        if entry["model"] not in MODELS and "pci" in entry:
            assert entry["id"] in unused


@pytest.mark.parametrize(
    ("product_name", "model"),
    [
        ("TRUENAS-M60-HA", "M60"),
        ("TRUENAS-M40-S", "M40"),
        ("TRUENAS-H10-C", "H10"),
        ("TRUENAS-R60-SC", "R60"),
        ("TRUENAS-R60-PC", "R60"),
        ("FREENAS-MINI-3.0-X+", "MINI-3.0-X+"),
        ("X10DRi", "X10DRi"),
    ],
)
def test_the_model_is_in_the_product_name(product_name: str, model: str) -> None:
    assert model_name(product_name) == model


def test_the_bays_of_an_m60() -> None:
    system = resolve(load_snapshot("m60"))
    m60, es102, es60g2 = system.enclosures
    assert {device.address for device in system.unused_devices} == {"10:0:0:0", "19:0:0:0"}
    assert (m60.model, m60.is_controller, m60.rackmount) == ("M60", True, True)
    assert m60.bay_counts == {Side.FRONT: 24, Side.REAR: 4, Side.TOP: 0, Side.INTERNAL: 0}
    assert [bay.number for bay in m60.bays] == list(range(1, 29))
    front, rear = m60.bays[0], m60.bays[24]
    assert front.ses_slot is not None
    assert (front.side, front.ses_slot.element.slot, front.can_identify, front.light_is_on) == (
        Side.FRONT,
        0,
        True,
        False,
    )
    assert (rear.side, rear.ses_slot, rear.can_identify, rear.light_is_on) == (Side.REAR, None, False, None)
    assert (es102.model, es102.is_controller, len(es102.bays)) == ("ES102", False, 102)
    assert (es60g2.model, es60g2.is_controller, len(es60g2.bays)) == ("ES60G2", False, 60)


def test_a_light_that_is_on() -> None:
    snapshot = change(
        load_snapshot("h30"),
        "0:0:0:0",
        lambda device: change_elements(
            device,
            lambda element: replace(element, status=element.status | 0x200) if element.slot == 3 else element,
        ),
    )
    (h30,) = resolve(snapshot).enclosures
    assert [bay.number for bay in h30.bays if bay.light_is_on] == [4]


def test_the_lower_identifier_is_first_on_one_hba() -> None:
    snapshot = load_snapshot("r40")
    (r40,) = resolve(replace(snapshot, devices=snapshot.devices[::-1])).enclosures
    addresses = device_of_bays(r40)
    assert {addresses[bay] for bay in range(1, 25)} == {"0:0:9:0"}
    assert {addresses[bay] for bay in range(25, 49)} == {"0:0:31:0"}
    assert r40.device is not None
    assert r40.device.address == "0:0:9:0"
    assert r40.identifier == r40.device.ses.identifier


def test_the_first_hba_is_first_when_each_expander_has_its_own() -> None:
    snapshot = change(
        load_snapshot("r40"),
        "0:0:9:0",
        lambda device: replace(device, path="devices/pci0000:64/0000:64:02.0/0000:68:00.0/host13/target13:0:3"),
    )
    (r40,) = resolve(snapshot).enclosures
    addresses = device_of_bays(r40)
    assert {addresses[bay] for bay in range(1, 25)} == {"0:0:31:0"}
    assert {addresses[bay] for bay in range(25, 49)} == {"0:0:9:0"}


@pytest.mark.parametrize(("missing", "left"), [("0:0:9:0", "0:0:31:0"), ("0:0:31:0", "0:0:9:0")])
def test_the_only_expander_of_an_r40_has_the_first_bays(missing: str, left: str) -> None:
    system = resolve(without(load_snapshot("r40"), missing))
    (r40,) = system.enclosures
    assert device_of_bays(r40) == dict.fromkeys(range(1, 25), left)
    assert r40.device is not None
    assert r40.device.address == left
    assert r40.bay_counts[Side.FRONT] == 48
    assert system.problems == (
        "R40: found 1 of 2 SES devices for bay 1 and 23 more",
        "R40: found 1 of 2 SES devices for bay 25 and 23 more",
    )


def test_an_r40_without_expanders_is_not_shown() -> None:
    system = resolve(without(without(load_snapshot("r40"), "0:0:9:0"), "0:0:31:0"))
    assert system.enclosures == ()
    assert len(system.problems) == 3


def test_a_third_expander_of_an_r40_is_a_second_enclosure() -> None:
    snapshot = load_snapshot("r40")
    first = next(device for device in snapshot.devices if device.address == "0:0:9:0")
    third = replace(first, address="9:0:0:0", ses=replace(first.ses, identifier="5b0bd6d0000000ff"))
    system = resolve(replace(snapshot, devices=(*snapshot.devices, third)))
    r40, second = system.enclosures
    assert device_of_bays(r40) == device_of_bays(resolve(snapshot).enclosures[0])
    assert device_of_bays(second) == dict.fromkeys(range(1, 25), "9:0:0:0")
    assert system.problems[0] == "R40: found 3 of 2 SES devices for bay 1 and 23 more"


def test_the_later_one_of_two_expanders_with_one_identifier_has_the_first_bays() -> None:
    snapshot = load_snapshot("r40")
    identifier = next(device.ses.identifier for device in snapshot.devices if device.address == "0:0:9:0")
    snapshot = change(
        snapshot, "0:0:31:0", lambda device: replace(device, ses=replace(device.ses, identifier=identifier))
    )
    expanders = [device.address for device in snapshot.devices if device.vendor != "AHCI"]
    system = resolve(snapshot)
    assert device_of_bays(system.enclosures[0])[1] == expanders[-1]
    assert system.problems[0] == f"R40: the SES devices for bay 1 and 23 more have the same identifier {identifier}"


def test_an_r40_keeps_its_first_expander_when_bay_1_is_not_shown() -> None:
    snapshot = change(load_snapshot("r40"), "0:0:9:0", lambda device: change_slot(device, 0, status=0))
    (r40,) = resolve(snapshot).enclosures
    assert [bay.number for bay in r40.bays] == list(range(2, 49))
    assert r40.device is not None
    assert r40.device.address == "0:0:9:0"


def test_the_slots_of_a_v160_have_no_bays_when_a_front_device_is_missing() -> None:
    snapshot = load_snapshot("v160")
    system = resolve(without(snapshot, "4:1:89:0"))
    (v160,) = system.enclosures
    assert v160.device is not None
    assert v160.device.address != "4:1:89:0"
    assert [bay.number for bay in v160.bays] == list(range(25, 29))
    slots = [sensor for sensor in v160.sensors if sensor.kind == SLOT_KIND]
    assert [int(slot.key) for slot in slots] == [
        element.number
        for element in v160.device.ses.elements
        if element.kind == ElementType.ARRAY_DEVICE_SLOT and element.status >> 24
    ]
    assert slots != []
    assert v160.device not in system.unused_devices
    assert system.problems[0] == "V160: found 1 of 2 SES devices for bay 1 and 11 more"


def test_a_v160_is_two_enclosures_when_a_rear_device_is_missing() -> None:
    snapshot = load_snapshot("v160")
    front, rear = resolve(without(snapshot, "3:0:0:0")).enclosures
    assert [bay.number for bay in front.bays] == [*range(1, 11), 13, 14]
    assert [bay.number for bay in rear.bays] == [11, 12, *range(15, 25)]
    assert rear.device is not None
    assert rear.device.address == "1:0:0:0"
    assert {sensor.kind for sensor in front.sensors}.isdisjoint({SLOT_KIND})
    assert [sensor.key for sensor in rear.sensors if sensor.kind == SLOT_KIND][-4:] == ["1", "2", "3", "4"]


def test_each_device_of_a_v160_that_has_bays_stays_when_bay_1_is_not_shown() -> None:
    snapshot = load_snapshot("v160")
    (v160,) = resolve(snapshot).enclosures
    assert v160.device is not None
    snapshot = change(snapshot, v160.device.address, lambda device: change_slot(device, 0, status=0))
    enclosures = resolve(snapshot).enclosures
    addresses = [enclosure.device.address for enclosure in enclosures if enclosure.device is not None]
    assert sorted(addresses) == sorted(set(device_of_bays(v160).values()))
    assert [enclosure.bays for enclosure in enclosures] == [(), (), ()]


def test_the_slots_of_a_v160_have_no_bays_when_its_hbas_have_one_identifier() -> None:
    snapshot = load_snapshot("v160")
    (first, second) = (device for device in snapshot.devices if device.vendor == "BROADCOM")
    snapshot = change(
        snapshot,
        second.address,
        lambda device: replace(device, ses=replace(device.ses, identifier=first.ses.identifier)),
    )
    enclosures = resolve(snapshot).enclosures
    assert [[bay.number for bay in enclosure.bays] for enclosure in enclosures] == [[], list(range(25, 29))]


def test_a_broken_controller_does_not_hide_a_jbod() -> None:
    snapshot = load_snapshot("m60")
    system = resolve(without(snapshot, "1:0:5:0"))
    m60, es102, es60g2 = system.enclosures
    assert (es102.model, es60g2.model) == ("ES102", "ES60G2")
    # enclosure2.query shows the part of the M60 that has no SES device, but without its bays.
    assert (m60.identifier, m60.device, m60.bays, m60.sensors) == ("m60_nvme_enclosure", None, (), ())
    assert (m60.is_controller, m60.rackmount, m60.bay_counts) == (True, None, {})
    assert system.problems == (
        "M60: found 0 of 1 SES devices for bay 1 and 23 more",
        "M60: no bay is shown, because bay 1 was not found",
    )


def test_a_device_that_is_one_too_many_is_a_second_enclosure() -> None:
    snapshot = load_snapshot("h30")
    second = tuple(replace(device, address="9:0:0:0") for device in snapshot.devices if device.address == "0:0:0:0")
    system = resolve(replace(snapshot, devices=(*snapshot.devices, *second)))
    assert [(enclosure.model, len(enclosure.bays)) for enclosure in system.enclosures] == [("H30", 12), ("H30", 12)]
    assert system.problems[0] == "H30: found 2 of 1 SES devices for bay 1 and 11 more"


def test_the_other_devices_stay_without_bays_when_bay_1_is_not_found() -> None:
    system = resolve(without(load_snapshot("r20"), "0:0:12:0"))
    (r20,) = system.enclosures
    assert (r20.identifier, r20.bays, r20.rackmount) == ("3000000000000001", (), True)
    assert (r20.bay_counts[Side.FRONT], r20.bay_counts[Side.REAR]) == (12, 2)
    assert system.problems == (
        "R20: found 0 of 1 SES devices for bay 1 and 11 more",
        "R20: no bay is shown, because bay 1 was not found",
    )


@pytest.mark.parametrize(
    ("name", "address", "is_shown"),
    [("m60", "2:0:1:0", False), ("r40", "0:0:9:0", False), ("h30", "0:0:0:0", True), ("v160", "1:0:0:0", True)],
)
def test_a_slot_without_a_text_is_shown_only_on_some_platforms(name: str, address: str, is_shown: bool) -> None:
    snapshot = load_snapshot(name)
    before = [bay for enclosure in resolve(snapshot).enclosures for bay in enclosure.bays]
    snapshot = change(snapshot, address, lambda device: change_slot(device, 3, descriptor=None))
    after = [bay for enclosure in resolve(snapshot).enclosures for bay in enclosure.bays]
    assert len(after) == len(before) - (0 if is_shown else 1)


def test_an_enclosure_that_does_not_report_its_slot_numbers() -> None:
    snapshot = load_snapshot("m60")
    positions = change(
        snapshot,
        "2:0:1:0",
        lambda device: change_elements(device, lambda element: replace(element, slot_reported=False)),
    )
    assert drives(resolve(positions).enclosures[1]) == drives(resolve(snapshot).enclosures[1])


def test_a_missing_device_does_not_hide_the_other_bays() -> None:
    system = resolve(without(load_snapshot("r20"), "3:0:0:0"))
    (r20,) = system.enclosures
    assert [bay.number for bay in r20.bays] == list(range(1, 13))
    assert r20.bay_counts[Side.REAR] == 2
    assert system.problems == ("R20: found 0 of 1 SES devices for bay 13 and 1 more",)


def test_a_missing_slot_does_not_hide_the_other_bays() -> None:
    snapshot = change(
        load_snapshot("m60"),
        "2:0:1:0",
        lambda device: replace(
            device, drives={slot: drive for slot, drive in device.drives.items() if slot not in (0, 7)}
        ),
    )
    system = resolve(snapshot)
    es102 = system.enclosures[1]
    assert set(range(1, 103)) - {bay.number for bay in es102.bays} == {1, 8}
    assert system.problems == ("ES102: cannot find slot 0, 7 on 2:0:1:0",)


def test_a_slot_that_is_unsupported_is_not_shown() -> None:
    snapshot = change(
        load_snapshot("m60"),
        "2:0:1:0",
        lambda device: change_elements(
            device, lambda element: replace(element, status=0x00000200) if element.slot == 7 else element
        ),
    )
    es102 = resolve(snapshot).enclosures[1]
    assert set(range(1, 103)) - {bay.number for bay in es102.bays} == {8}


def test_a_slot_that_two_devices_report_is_not_used() -> None:
    snapshot = load_snapshot("v160")
    (v160,) = resolve(snapshot).enclosures
    assert {device_of_bays(v160)[bay] for bay in range(25, 29)} == {"1:0:0:0"}
    system = resolve(
        change(
            snapshot,
            "3:0:0:0",
            lambda device: change_elements(device, lambda element: replace(element, slot_reported=True)),
        )
    )
    # The other device has the slots 0 to 3, so only slot 4 has one owner.
    assert [bay.number for bay in system.enclosures[0].bays] == [*range(1, 25), 28]
    assert system.problems == ("V160: cannot find slot 1, 2, 3 on 1:0:0:0 and 3:0:0:0",)


def test_a_missing_slot_is_not_taken_from_the_other_device() -> None:
    snapshot = change(
        load_snapshot("v160"),
        "1:0:0:0",
        lambda device: replace(device, drives={slot: drive for slot, drive in device.drives.items() if slot != 1}),
    )
    system = resolve(snapshot)
    assert [bay.number for bay in system.enclosures[0].bays] == [*range(1, 25), 26, 27, 28]
    assert system.problems == ("V160: cannot find slot 1 on 1:0:0:0 and 3:0:0:0",)


def test_a_drive_in_a_rear_bay() -> None:
    snapshot = load_snapshot("m50")
    (m50,) = resolve(snapshot).enclosures
    assert [drives(m50)[bay] for bay in range(25, 29)] == ["nvme1n1", "nvme2n1", None, None]
    # The boot drive of an M40 can be in a slot with the name 0-3.
    boot = snapshot.disks["nvme0n1"].split("/")[-4].partition(".")[0]
    (m50,) = resolve(replace(snapshot, pci_slots={**snapshot.pci_slots, "0-3": boot})).enclosures
    assert drives(m50)[27] is None


def test_the_jbods_are_in_the_order_of_their_identifiers() -> None:
    snapshot = load_snapshot("m60")
    es102 = next(device for device in snapshot.devices if device.address == "2:0:1:0")
    others = tuple(
        replace(es102, address=f"9:0:{number}:0", ses=replace(es102.ses, identifier=identifier))
        for number, identifier in enumerate(("6000000000000000", "0000000000000001"))
    )
    _, *jbods = resolve(replace(snapshot, devices=(*others, *snapshot.devices))).enclosures
    assert [(jbod.model, jbod.identifier) for jbod in jbods] == [
        ("ES102", "0000000000000001"),
        ("ES102", es102.ses.identifier),
        ("ES60G2", "5000cca00000000a"),
        ("ES102", "6000000000000000"),
    ]


def test_an_enclosure_without_an_ses_device() -> None:
    slots = MappingProxyType({1: "0-1", 2: "0-2", 3: "0-3"})
    controller = Controller(
        models=("M50",), bays=(PciSlotBays(below=r"\_SB_.PC03.BR3A", side=Side.FRONT, slots=slots),)
    )
    problems: list[str] = []
    (m50,) = resolve_controller(controller, "M50", load_snapshot("m50"), problems)
    assert (m50.identifier, m50.name, m50.conditions) == ("m50_nvme_enclosure", "M50 NVMe Enclosure", ("OK",))
    assert (m50.device, m50.sensors, m50.is_controller) == (None, (), True)
    assert drives(m50) == {1: "nvme1n1", 2: "nvme2n1", 3: None}
    assert m50.bay_counts[Side.FRONT] == 3
    assert problems == []


def test_the_sensors_of_an_es102() -> None:
    es102 = resolve(load_snapshot("m60")).enclosures[1]
    assert next(sensor for sensor in es102.sensors if sensor.kind == "Cooling") == Sensor(
        kind="Cooling",
        key="109",
        name="FAN ENCL 1",
        status=0x01042FA5,
        status_text="OK",
        reading_text="10710 RPM",
        is_false_alarm=False,
    )


def test_an_element_whose_type_has_no_name_is_not_a_sensor() -> None:
    snapshot = load_snapshot("m60")
    before = resolve(snapshot).enclosures[1]
    removed = before.sensors[0]
    after = resolve(
        change(
            snapshot,
            "2:0:1:0",
            lambda device: change_elements(
                device, lambda element: replace(element, kind=0x80) if str(element.number) == removed.key else element
            ),
        )
    ).enclosures[1]
    assert after.sensors == before.sensors[1:]


@pytest.mark.parametrize("product", ["4024J", "4024Jp", "4024Js"])
def test_the_name_of_a_jbod_can_end_with_any_text(product: str) -> None:
    snapshot = change(load_snapshot("m60"), "2:0:1:0", lambda device: replace(device, vendor="iX", product=product))
    es24 = resolve(snapshot).enclosures[1]
    assert (es24.model, es24.name[: 3 + len(product)], len(es24.bays)) == ("ES24", f"iX {product}", 24)


@pytest.mark.parametrize(
    ("version", "identifier", "slots"),
    [
        ("1.0", "3000000000000002", [0, 1, 3, 4, 0, 1, 2]),
        ("0123456789", "3000000000000001", [0, 1, 2, 3, 0, 1, 5]),
        ("", "3000000000000001", [0, 1, 2, 3, 0, 1, 5]),
    ],
)
def test_the_bays_can_depend_on_the_product_version(version: str, identifier: str, slots: list[int]) -> None:
    snapshot = replace(load_snapshot("mini_r"), product_name="TRUENAS-MINI-3.0-X", product_version=version)
    (mini,) = resolve(snapshot).enclosures
    assert mini.identifier == identifier
    assert [bay.ses_slot.element.slot for bay in mini.bays if bay.ses_slot is not None] == slots


def test_the_problems_of_the_snapshot_are_kept() -> None:
    snapshot = replace(load_snapshot("h30"), problems=("9:0:0:0: [Errno 5] Input/output error",))
    assert resolve(snapshot).problems == snapshot.problems


def test_nothing_is_shown_when_the_model_has_no_platform() -> None:
    snapshot = replace(load_snapshot("m60"), product_name="X10DRi")
    system = resolve(snapshot)
    assert system.enclosures == ()
    assert system.unused_devices == snapshot.devices
    assert system.problems == ("there is no platform for the product name 'X10DRi'",)
