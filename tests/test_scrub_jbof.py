from __future__ import annotations

import json
from typing import Any

import pytest

from tools.scrub_jbof import scrub_jbofs

STORED, REPORTED = "aaaaaaaa-1111-2222-3333-444444444444", "bbbbbbbb-1111-2222-3333-444444444444"
DRIVE, POWER_SUPPLY, SHELF = "DRIVE000000123", "POWER00000000000456", "SHELF00000000789"
NQN = f"nqn.2015-11.com.example:nvme.{SHELF.lower()}.01"
MANAGER, PORT = "/redfish/v1/Managers/IOM1/EthernetInterfaces/1", "/redfish/v1/Chassis/IOM1/Ethernet1"


def make_documents(reading: float) -> dict[str, Any]:
    return {
        "root": {"UUID": REPORTED, "Product": "example", "HostName": "shelf-7"},
        "chassis": {"Model": "VDS2249R2-CH-01", "SerialNumber": SHELF, "AssetTag": "rack 7"},
        "drives": {
            "Members": [
                {"Id": "1", "SerialNumber": DRIVE, "Links": {"Endpoints": [{"@odata.id": f"/Endpoints/{NQN}"}]}}
            ]
        },
        "power": {"PowerSupplies": {"Members": [{"Id": "PSU1", "SerialNumber": POWER_SUPPLY}]}},
        "sensors": {"Members": [{"Id": "Temp1", "Reading": reading}]},
        "network": {
            MANAGER: {
                "HostName": "shelf-7",
                "IPv4Addresses": [{"Address": "10.1.2.34", "Gateway": "10.1.2.1"}, {"Address": "10.1.2.3"}],
                "MACAddress": "00:0C:CA:01:02:03",
            },
            PORT: {
                "IPv4Addresses": [{"Address": "169.254.20.1"}, {"Address": "0.0.0.0"}],
                "IPv6Addresses": [{"Address": ":::::::"}],
                "LinkStatus": "LinkUp",
                "MACAddress": "00:0C:CA:01:02:02",
            },
        },
    }


@pytest.fixture
def raw() -> dict[str, Any]:
    psu = {"PSU1": {"descriptor": f"PSU1,EXAMPLE,{POWER_SUPPLY},A02"}}
    return {
        "format": 1,
        "truenas_version": "27.0.0-MASTER-20261222",
        "kernel": "6.18.52",
        "problems": ["10.1.2.3: broken"],
        "files": {
            "class/dmi/id/product_name": "TRUENAS-EXAMPLE\n",
            "class/nvme/nvme0/transport": "pcie\n",
            "class/nvme/nvme1/transport": "rdma\n",
            "class/nvme/nvme1/serial": f"{DRIVE}\n",
            "class/nvme/nvme2/transport": "rdma\n",
            "class/nvme/nvme2/serial": "\n",
        },
        "links": {
            "class/nvme/nvme0": "devices/pci/nvme0",
            "class/nvme/nvme1": "devices/ctl/nvme1",
            "class/nvme/nvme2": "devices/ctl/nvme2",
            "class/block/nvme0n1": "devices/pci/nvme0/nvme0n1",
            "class/block/nvme1n1": "devices/ctl/nvme1/nvme1n1",
        },
        "pages": {"0:0:1:0": {"0x01": "00"}},
        "status_after": {"0:0:1:0": {"0x02": "00"}},
        "jbofs": {STORED: make_documents(25.0)},
        "jbofs_after": {STORED: make_documents(26.0)},
        "enclosure2_query": [
            {"model": "EXAMPLE", "id": "5000000000000001", "name": "Example", "label": "Example"},
            {"model": "ES24N", "id": STORED, "dmi": REPORTED, "name": "Shelf", "label": "rack 7", "elements": psu},
        ],
    }


def test_private_values_of_a_jbof_are_gone(raw: dict[str, Any]) -> None:
    text = json.dumps(scrub_jbofs(raw)).lower()
    for value in (STORED, REPORTED, DRIVE, POWER_SUPPLY, SHELF, "rack 7", "shelf-7", "10.1.2", "00:0c:ca", NQN):
        assert value.lower() not in text, value


def test_a_value_of_a_jbof_has_the_same_replacement_everywhere(raw: dict[str, Any]) -> None:
    result = scrub_jbofs(raw)
    (stored,) = result["jbofs"]
    (entry,) = result["enclosure2_query"]
    assert (entry["id"], entry["label"]) == (stored, "Shelf")
    assert entry["dmi"] == result["jbofs"][stored]["root"]["UUID"] != stored
    (drive,) = result["jbofs"][stored]["drives"]["Members"]
    assert result["files"]["class/nvme/nvme1/serial"] == f"{drive['SerialNumber']}\n" == "X0000000000001\n"
    (power_supply,) = result["jbofs"][stored]["power"]["PowerSupplies"]["Members"]
    assert entry["elements"]["PSU1"]["descriptor"] == f"PSU1,EXAMPLE,{power_supply['SerialNumber']},A02"


def test_the_network_of_a_jbof_has_addresses_for_documentation(raw: dict[str, Any]) -> None:
    (documents,) = scrub_jbofs(raw)["jbofs"].values()
    assert documents["network"] == {
        MANAGER: {
            "IPv4Addresses": [{"Address": "192.0.2.2"}, {"Address": "192.0.2.1"}],
            "MACAddress": "00:00:5E:00:53:02",
        },
        PORT: {
            "IPv4Addresses": [{"Address": "169.254.20.1"}, {"Address": "0.0.0.0"}],
            "LinkStatus": "LinkUp",
            "MACAddress": "00:00:5E:00:53:01",
        },
    }
    (drive,) = documents["drives"]["Members"]
    assert drive["Links"] == {"Endpoints": [{"@odata.id": "/Endpoints/nqn.2014-08.com.example:drive.01"}]}


def test_a_jbof_without_its_network_ports_can_be_scrubbed(raw: dict[str, Any]) -> None:
    del raw["jbofs"][STORED]["network"]
    (documents,) = scrub_jbofs(raw)["jbofs"].values()
    assert documents["network"] == {}


def test_a_serial_number_is_replaced_when_its_document_is_not_kept(raw: dict[str, Any]) -> None:
    raw["jbofs"][STORED]["power"] = raw["jbofs_after"][STORED]["power"] = {"Other": [{"SerialNumber": POWER_SUPPLY}]}
    assert POWER_SUPPLY not in json.dumps(scrub_jbofs(raw))


def test_only_the_jbof_and_its_drives_stay(raw: dict[str, Any]) -> None:
    result = scrub_jbofs(raw)
    assert set(result["files"]) == {f"class/nvme/{path}" for path in ("nvme1/transport", "nvme1/serial")} | {
        f"class/nvme/{path}" for path in ("nvme2/transport", "nvme2/serial")
    }
    assert set(result["links"]) == {"class/nvme/nvme1", "class/nvme/nvme2", "class/block/nvme1n1"}
    assert (result["pages"], result["problems"], result["truenas_version"]) == ({}, [], "27.0.0")
    readings = [result[key][next(iter(result[key]))]["sensors"]["Members"][0] for key in ("jbofs", "jbofs_after")]
    assert readings == [{"Id": "Temp1", "Reading": 25.0}, {"Id": "Temp1", "Reading": 26.0}]


def test_a_second_scrub_of_a_jbof_changes_nothing(raw: dict[str, Any]) -> None:
    result = scrub_jbofs(raw)
    assert scrub_jbofs(result) == result
