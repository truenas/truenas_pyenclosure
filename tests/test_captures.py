from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tools.scrub import scrub
from truenas_pyenclosure.ses import (
    SesDevice,
    element_reading,
    parse_device,
    reading_text,
    status_text,
    type_name,
)

CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))


@pytest.fixture(params=CAPTURES, ids=lambda path: path.stem)
def capture(request: pytest.FixtureRequest) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(request.param.read_text())
    return data


def read_device(pages: dict[str, str]) -> SesDevice:
    return parse_device({int(page, 16): bytes.fromhex(data) for page, data in pages.items()})


def read_statuses(capture: dict[str, Any], device: str) -> tuple[SesDevice, SesDevice]:
    """Return the device from before and from after the answer of middleware, because a status can change."""
    pages = capture["pages"][device]
    return read_device(pages), read_device(pages | capture["status_after"][device])


def read_drives(capture: dict[str, Any], device: str) -> dict[int, set[str]]:
    """Return the drives that the kernel links to each slot number."""
    disks = {
        name.rsplit("/", 1)[1]: target for name, target in capture["links"].items() if name.startswith("class/block/")
    }
    drives: dict[int, set[str]] = {}
    prefix = f"class/enclosure/{device}/"
    for name, value in capture["files"].items():
        if name.startswith(prefix) and name.endswith("/slot"):
            target = capture["links"].get(name.removesuffix("slot") + "device")
            found = {disk for disk, path in disks.items() if target and path.startswith(f"{target}/")}
            drives.setdefault(int(value), set()).update(found)
    return drives


def test_a_capture_has_no_private_values(capture: dict[str, Any]) -> None:
    assert scrub(capture) == capture


def test_a_capture_has_no_problems(capture: dict[str, Any]) -> None:
    assert capture["problems"] == []
    assert capture["enclosure2_query"]
    for device, pages in capture["pages"].items():
        assert list(pages) == ["0x00", "0x01", "0x02", "0x07", "0x0a"], device


def test_one_slot_number_gives_the_status_and_the_drive_of_each_bay(capture: dict[str, Any]) -> None:
    for enclosure in capture["enclosure2_query"]:
        for bay, row in enclosure["elements"]["Array Device Slot"].items():
            original = row["original"]
            if original["enclosure_bsg"] is None:
                continue
            device, slot = original["enclosure_bsg"].removeprefix("/dev/bsg/"), original["slot"]
            where = f"{enclosure['model']} bay {bay}"
            statuses = {
                element.status
                for state in read_statuses(capture, device)
                for element in state.elements
                if element.slot == slot
            }
            assert row["value_raw"] in statuses, where
            assert read_drives(capture, device)[slot] == ({row["dev"]} if row["dev"] else set()), where


def test_the_slot_numbers_are_the_numbers_of_the_kernel(capture: dict[str, Any]) -> None:
    for device, pages in capture["pages"].items():
        numbers = [element.slot for element in read_device(pages).elements if element.slot is not None]
        assert len(numbers) == len(set(numbers)), device
        assert set(numbers) == set(read_drives(capture, device)), device


def test_each_element_is_the_same_as_in_middleware(capture: dict[str, Any]) -> None:
    for enclosure in capture["enclosure2_query"]:
        if enclosure.get("pci") not in capture["pages"]:
            continue
        before, after = read_statuses(capture, enclosure["pci"])
        assert before.identifier == enclosure["id"]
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
