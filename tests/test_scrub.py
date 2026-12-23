from __future__ import annotations

import json
from typing import Any

import pytest

from tools.scrub import format_json, scrub

ADDRESS = "5000c500aabbccdd"
LATER_ADDRESS = "5000c500aabbccde"
SERIAL = "4YHABCDH"
MAC = "00:0C:CA:01:02:03"
SHELF = {"root": {"SerialNumber": "shelf-7"}, "network": {"/redfish/v1/Managers": {"Address": "10.1.2.3"}}}


def make_page(code: int, body: bytes, padding: int = 0) -> str:
    return (bytes((code, 0)) + len(body).to_bytes(2) + body + bytes(padding)).hex()


def make_configuration(address: str) -> str:
    enclosure = bytes((0x11, 0, 1, 40)) + bytes.fromhex(address) + b"HGST    " + b"H4060-J         " + b"4011" + b"PART"
    return make_page(1, bytes(4) + enclosure + bytes((0x17, 1, 0, 5)) + b"Slots", padding=100)


def make_descriptors(*texts: str) -> str:
    return make_page(7, bytes(4) + b"".join(bytes(2) + len(text).to_bytes(2) + text.encode() for text in texts))


@pytest.fixture
def raw() -> dict[str, Any]:
    slot_name = f"SLOT 001,{SERIAL}"
    additional = bytes((0x16, 0x22, 0, 0, 1, 0, 0, 9)) + bytes(4) + bytes.fromhex(ADDRESS) + bytes(16)
    return {
        "format": 1,
        "truenas_version": "27.0.0-INTERNAL.7",
        "kernel": "6.18.52",
        "problems": [],
        "files": {
            "class/dmi/id/board_version": "03000300\n",
            "class/enclosure/0:0:1:0/id": f"0x{LATER_ADDRESS}\n",
            "class/enclosure/1:0:0:0/id": "0x3000000000000001\n",
            f"class/enclosure/0:0:1:0/{slot_name}/slot": "9\n",
            "bus/scsi/devices/0:0:1:0/vendor": "CELESTIC\n",
            "bus/acpi/devices/device:01/path": "\\_SB_\n",
            "bus/pci/devices/0000:01:00.0/class": "0x060400\n",
            "bus/pci/devices/0000:02:00.0/class": "0x020000\n",
            "bus/pci/devices/0000:02:00.0/vendor": "0x8086\n",
        },
        "links": {"bus/pci/devices/0000:01:00.0": "devices/a", "bus/pci/devices/0000:02:00.0": "devices/b"},
        "pages": {
            "0:0:1:0": {
                "0x01": make_configuration(LATER_ADDRESS),
                "0x07": make_descriptors("", slot_name, f"ESCE,{ADDRESS.upper()},{MAC},ENCLOSURE"),
                "0x0a": make_page(10, bytes(4) + additional),
            }
        },
        "status_after": {"0:0:1:0": {"0x02": make_page(2, bytes(12))}},
        "jbofs": {"cb29fce1": SHELF},
        "jbofs_after": {"cb29fce1": SHELF},
        "enclosure2_query": [
            {
                "model": "ES60",
                "id": LATER_ADDRESS,
                "name": "CELESTIC P3217-B",
                "label": "rack 7",
                "descriptor": slot_name,
            },
            {"model": "MINI-R", "id": "3000000000000001", "name": "AHCI", "label": "AHCI"},
            {"model": "ES24N", "id": "cb29fce1", "name": "ES24N", "label": "ES24N"},
        ],
    }


def read_descriptors(capture: dict[str, Any]) -> bytes:
    return bytes.fromhex(capture["pages"]["0:0:1:0"]["0x07"])


def test_private_values_are_gone(raw: dict[str, Any]) -> None:
    result = scrub(raw)
    pages = b"".join(bytes.fromhex(page) for page in result["pages"]["0:0:1:0"].values())
    for value in (ADDRESS, LATER_ADDRESS, SERIAL, MAC, "rack 7", "PART", "shelf-7", "10.1.2.3", "cb29fce1"):
        assert value.lower() not in json.dumps(result).lower()
        assert value.lower().encode() not in pages.lower()
    assert bytes.fromhex(ADDRESS) not in pages
    assert bytes.fromhex(LATER_ADDRESS) not in pages


def test_a_value_has_the_same_replacement_everywhere(raw: dict[str, Any]) -> None:
    result = scrub(raw)
    query = result["enclosure2_query"][0]
    assert query["id"] == "5000c50000000002"
    assert query["descriptor"] == "SLOT 001,X0000001"
    assert result["files"]["class/enclosure/0:0:1:0/id"] == "0x5000c50000000002\n"
    assert result["files"]["class/enclosure/0:0:1:0/SLOT 001,X0000001/slot"] == "9\n"
    assert bytes.fromhex(result["pages"]["0:0:1:0"]["0x01"])[12:20].hex() == "5000c50000000002"
    assert b"SLOT 001,X0000001" in read_descriptors(result)
    assert b"ESCE,5000C50000000001,02:00:00:00:00:01,ENCLOSURE" in read_descriptors(result)


def test_the_structure_of_the_pages_stays(raw: dict[str, Any]) -> None:
    before, after = raw["pages"]["0:0:1:0"], scrub(raw)["pages"]["0:0:1:0"]
    assert len(after["0x07"]) == len(before["0x07"])
    assert len(after["0x01"]) == len(before["0x01"]) - 2 * 96
    assert after["0x01"].endswith(b"Slots".hex() + "00" * 4)
    assert after["0x0a"] == before["0x0a"][:32] + "00" * 28


def test_values_that_are_not_private_stay(raw: dict[str, Any]) -> None:
    result = scrub(raw)
    assert result["files"]["class/dmi/id/board_version"] == "03000300\n"
    assert result["files"]["class/enclosure/1:0:0:0/id"] == "0x3000000000000001\n"
    assert result["enclosure2_query"][1]["id"] == "3000000000000001"
    assert result["files"]["bus/scsi/devices/0:0:1:0/vendor"] == "CELESTIC\n"
    assert result["enclosure2_query"][0]["name"] == "CELESTIC P3217-B"


def test_parts_that_the_library_does_not_need_are_dropped(raw: dict[str, Any]) -> None:
    result = scrub(raw)
    assert [enclosure["model"] for enclosure in result["enclosure2_query"]] == ["ES60", "MINI-R"]
    assert result["enclosure2_query"][0]["label"] == "CELESTIC P3217-B"
    assert result["truenas_version"] == "27.0.0"
    assert list(result["links"]) == ["bus/pci/devices/0000:01:00.0"]
    assert not [name for name in result["files"] if name.startswith("bus/acpi/") or "0000:02:00.0" in name]


def test_a_second_scrub_changes_nothing(raw: dict[str, Any]) -> None:
    result = scrub(raw)
    assert scrub(result) == result


def test_formatted_json_has_the_same_data(raw: dict[str, Any]) -> None:
    text = format_json(raw)
    assert json.loads(text) == raw
    assert '\n"kernel": "6.18.52",\n' in text
