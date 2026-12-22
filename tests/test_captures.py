from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tools.scrub import scrub

DEVICE_SLOT_TYPES = (0x01, 0x17)
SCSI_PROTOCOL_ATA = 0x8
CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))


@pytest.fixture(params=CAPTURES, ids=lambda path: path.stem)
def capture(request: pytest.FixtureRequest) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(request.param.read_text())
    return data


def read_types(configuration: bytes) -> list[tuple[int, int]]:
    """Return each element type with the number of its elements."""
    offset, count = 8, 0
    for _ in range(configuration[1] + 1):
        count += configuration[offset + 2]
        offset += configuration[offset + 3] + 4
    return [(configuration[header], configuration[header + 1]) for header in range(offset, offset + 4 * count, 4)]


def read_elements(configuration: bytes, status: bytes) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Return the type and the status of each element, first with and then without the overall elements."""
    everything, elements = [], []
    offset = 8
    for kind, count in read_types(configuration):
        for number in range(count + 1):
            element = (kind, int.from_bytes(status[offset : offset + 4]))
            everything.append(element)
            if number:
                elements.append(element)
            offset += 4
    return everything, elements


def read_slots(pages: dict[str, str], status: bytes) -> dict[int, int]:
    """Return the status of the bay for each slot number.

    The number comes from page 0x0A. When the page marks a slot as invalid, the number is the position of the slot, as
    in ses.c and enclosure.c of the kernel. An X20 marks each empty bay as invalid. A valid number wins over a position,
    because an H-series HBA and one half of a V260 have both kinds and the positions repeat valid numbers.
    """
    everything, elements = read_elements(bytes.fromhex(pages["0x01"]), status)
    page = bytes.fromhex(pages["0x0a"])
    slots: dict[int, int] = {}
    positions: dict[int, int] = {}
    offset, end = 8, 4 + int.from_bytes(page[2:4])
    while offset < end:
        descriptor = page[offset : offset + page[offset + 1] + 2]
        offset += len(descriptor)
        if not descriptor[0] & 0x10:
            continue
        counts_overall = descriptor[2] & 0x03 == 1
        kind, value = (everything if counts_overall else elements)[descriptor[3]]
        if kind not in DEVICE_SLOT_TYPES:
            continue
        if descriptor[0] & 0x80:
            positions[len(slots) + len(positions)] = value
            continue
        is_ata = descriptor[0] & 0x0F == SCSI_PROTOCOL_ATA
        slot = int.from_bytes(descriptor[4:8]) if is_ata else descriptor[7]
        assert slot not in slots
        slots[slot] = value
    return positions | slots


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
    before: dict[str, dict[int, int]] = {}
    after: dict[str, dict[int, int]] = {}
    for device, pages in capture["pages"].items():
        before[device] = read_slots(pages, bytes.fromhex(pages["0x02"]))
        after[device] = read_slots(pages, bytes.fromhex(capture["status_after"][device]["0x02"]))
    for enclosure in capture["enclosure2_query"]:
        for bay, row in enclosure["elements"]["Array Device Slot"].items():
            original = row["original"]
            if original["enclosure_bsg"] is None:
                continue
            device, slot = original["enclosure_bsg"].removeprefix("/dev/bsg/"), original["slot"]
            where = f"{enclosure['model']} bay {bay}"
            assert row["value_raw"] in (before[device][slot], after[device][slot]), where
            assert read_drives(capture, device)[slot] == ({row["dev"]} if row["dev"] else set()), where
