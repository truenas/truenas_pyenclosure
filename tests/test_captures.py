from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tools.scrub import scrub
from truenas_pyenclosure.ses import Element, element_reading, reading_text, status_text, type_name
from truenas_pyenclosure.snapshot import EnclosureDevice, Snapshot, capture_from_json, parse_capture

CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))


@pytest.fixture(params=CAPTURES, ids=lambda path: path.stem)
def capture(request: pytest.FixtureRequest) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(request.param.read_text())
    return data


def read_snapshots(capture: dict[str, Any]) -> tuple[Snapshot, Snapshot]:
    """Return the snapshot with the status from before and from after the answer of middleware.

    The status of an element can change between the two.
    """
    pages = {device: pages | capture["status_after"][device] for device, pages in capture["pages"].items()}
    before, after = (
        parse_capture(capture_from_json(json.dumps(data))) for data in (capture, capture | {"pages": pages})
    )
    return before, after


def read_devices(capture: dict[str, Any]) -> dict[str, tuple[EnclosureDevice, EnclosureDevice]]:
    before, after = read_snapshots(capture)
    return {first.address: (first, second) for first, second in zip(before.devices, after.devices, strict=True)}


def find_slot(device: EnclosureDevice, slot: int) -> Element:
    (element,) = (element for element in device.ses.elements if element.slot == slot)
    return element


def test_a_capture_has_no_private_values(capture: dict[str, Any]) -> None:
    assert scrub(capture) == capture


def test_a_capture_has_no_problems(capture: dict[str, Any]) -> None:
    assert capture["enclosure2_query"]
    for snapshot in read_snapshots(capture):
        assert snapshot.problems == ()
        assert [device.address for device in snapshot.devices] == list(capture["pages"])
    for device, pages in capture["pages"].items():
        assert list(pages) == ["0x00", "0x01", "0x02", "0x07", "0x0a"], device


def test_one_slot_number_gives_the_status_and_the_drive_of_each_bay(capture: dict[str, Any]) -> None:
    devices = read_devices(capture)
    for enclosure in capture["enclosure2_query"]:
        for bay, row in enclosure["elements"]["Array Device Slot"].items():
            original = row["original"]
            if original["enclosure_bsg"] is None:
                continue
            before, after = devices[original["enclosure_bsg"].removeprefix("/dev/bsg/")]
            slot = original["slot"]
            where = f"{enclosure['model']} bay {bay}"
            assert row["value_raw"] in (find_slot(before, slot).status, find_slot(after, slot).status), where
            assert row["dev"] == before.drives[slot], where


def test_the_slot_numbers_are_the_numbers_of_the_kernel(capture: dict[str, Any]) -> None:
    for address, (device, _) in read_devices(capture).items():
        numbers = [element.slot for element in device.ses.elements if element.slot is not None]
        assert len(numbers) == len(set(numbers)), address
        assert set(numbers) == set(device.drives), address


def test_the_names_of_each_device_are_the_same_as_in_middleware(capture: dict[str, Any]) -> None:
    devices = read_devices(capture)
    for enclosure in capture["enclosure2_query"]:
        if enclosure.get("pci") not in devices:
            continue
        device, _ = devices[enclosure["pci"]]
        assert (device.ses.identifier, f"/dev/{device.sg}") == (enclosure["id"], enclosure["sg"])
        for name in ("vendor", "product", "revision"):
            assert getattr(device, name) == enclosure[name]


def test_each_element_is_the_same_as_in_middleware(capture: dict[str, Any]) -> None:
    devices = read_devices(capture)
    for enclosure in capture["enclosure2_query"]:
        if enclosure.get("pci") not in devices:
            continue
        before, after = (device.ses for device in devices[enclosure["pci"]])
        # INFO can be set in one read and clear in the next one. This was seen on an M40, an M60, an R10 and an R20.
        conditions = [set(state.conditions) - {"OK", "INFO"} for state in (before, after)]
        assert set(enclosure["status"]) - {"OK", "INFO"} in conditions
        for name, rows in enclosure["elements"].items():
            for key, row in rows.items():
                where = f"{enclosure['model']} {name} {key}"
                kind = 0x17
                if name != "Array Device Slot":
                    element = before.elements[int(key)]
                    kind = element.kind
                    assert element.number == int(key), where
                    assert row["value_raw"] in (element.status, after.elements[int(key)].status), where
                    assert row["descriptor"] == ("<empty>" if element.descriptor is None else element.descriptor), where
                assert type_name(kind) == name, where
                assert status_text(row["value_raw"]) == row["status"], where
                assert reading_text(element_reading(kind, row["value_raw"])) == row["value"], where
