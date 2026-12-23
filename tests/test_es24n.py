from __future__ import annotations

from collections.abc import Callable, Mapping
import copy
from functools import partial
import json
from pathlib import Path
from threading import Thread
import time
from typing import Any

import pytest

from tests.enclosure2_query import jbof_entry
from tests.fake_shelf import FIRST, PASSWORD, SECOND, SILENCE, USER, Network, read_documents
from tests.support import JBOF_CAPTURES
from tools.scrub_jbof import scrub_jbofs
from truenas_pyenclosure.bays import Bay, Sensor
from truenas_pyenclosure.errors import (
    BadAnswerError,
    LoginError,
    NoAnswerError,
    RequestRefusedError,
    UnknownJbofError,
)
from truenas_pyenclosure.jbof import Shelf, ShelfCapture, open_jbof, resolve_jbof
from truenas_pyenclosure.jbof.es24n import shelf as es24n
from truenas_pyenclosure.jbof.es24n.resolve import is_es24n
from truenas_pyenclosure.jbof.es24n.shelf import CHASSIS, DOCUMENTS, ROOT
from truenas_pyenclosure.redfish import RedfishClient
from truenas_pyenclosure.resolve import Enclosure
from truenas_pyenclosure.snapshot import capture_from_json
from truenas_pyenclosure.snapshot.parse import parse_rdma_drives

SERIAL = "X001"


def resolve(documents: Mapping[str, Any], drives: Mapping[str, str | None] | None = None) -> Enclosure:
    capture = ShelfCapture(model="ES24N", identifier="reported", documents=documents)
    return resolve_jbof(capture, drives or {}, identifier="shelf")


def make_capture(documents: Mapping[str, Any]) -> ShelfCapture:
    """Return what `read` gives for the documents of a shelf."""
    return ShelfCapture(model="ES24N", identifier=documents["root"]["UUID"], documents=documents)


def find_bays(documents: Mapping[str, Any], drives: Mapping[str, str | None] | None = None) -> dict[int, Bay]:
    return {bay.number: bay for bay in resolve(documents, drives).bays}


def find_sensors(documents: Mapping[str, Any]) -> dict[str, Sensor]:
    return {sensor.key: sensor for sensor in resolve(documents).sensors}


@pytest.fixture
def documents() -> dict[str, Any]:
    return read_documents()


@pytest.mark.parametrize("path", JBOF_CAPTURES, ids=lambda path: path.stem)
def test_a_jbof_is_the_same_as_in_middleware(path: Path) -> None:
    capture = json.loads(path.read_text())
    drives = parse_rdma_drives(capture_from_json(path.read_text()))
    (expected,) = capture["enclosure2_query"]
    del expected["label"]
    before, after = (
        jbof_entry(
            resolve_jbof(shelf, drives, identifier=expected["id"]),
            shelf.identifier,
        )
        for shelf in (make_capture(capture[key][expected["id"]]) for key in ("jbofs", "jbofs_after"))
    )
    for kind, rows in expected["elements"].items():
        for key, row in rows.items():
            # A sensor can change between two reads, so take the read that agrees with middleware.
            if before["elements"][kind][key] != row:
                before["elements"][kind][key] = after["elements"][kind][key]
    assert before == expected


@pytest.mark.parametrize("path", JBOF_CAPTURES, ids=lambda path: path.stem)
def test_a_capture_has_no_private_values(path: Path) -> None:
    capture = json.loads(path.read_text())
    assert scrub_jbofs(capture) == capture


def test_a_bay_has_the_drive_with_the_same_serial_number(documents: dict[str, Any]) -> None:
    documents["drives"]["Members"][6] |= {"SerialNumber": SERIAL, "Status": {"State": "Enabled"}}
    bays = find_bays(documents, {"X002": "nvme1n1", SERIAL: "nvme2n1"})
    assert {number: bay.drive for number, bay in bays.items() if bay.drive} == {7: "nvme2n1"}
    assert {number for number, bay in bays.items() if bay.status == 0x01000000} == {7}
    assert {bay.status for number, bay in bays.items() if number != 7} == {0x05000000}


@pytest.mark.parametrize(
    ("part", "drives"),
    (
        ({"SerialNumber": SERIAL, "Status": {"State": "Absent"}}, {SERIAL: "nvme2n1"}),
        ({"SerialNumber": SERIAL, "Status": {}}, {SERIAL: "nvme2n1"}),
        ({"SerialNumber": SERIAL, "Status": {"State": "Enabled"}}, {}),
        ({"SerialNumber": SERIAL, "Status": {"State": "Enabled"}}, {SERIAL: None}),
        ({"Status": {"State": "Enabled"}}, {SERIAL: "nvme2n1"}),
    ),
)
def test_a_bay_is_empty_when_this_system_does_not_use_its_drive(
    part: dict[str, Any], drives: dict[str, str | None], documents: dict[str, Any]
) -> None:
    documents["drives"]["Members"][6] |= part
    bay = find_bays(documents, drives)[7]
    assert (bay.drive, bay.status) == (None, 0x05000000)


def test_the_light_of_a_bay(documents: dict[str, Any]) -> None:
    members = documents["drives"]["Members"]
    members[0]["LocationIndicatorActive"] = True
    members[1]["LocationIndicatorActive"] = None
    del members[2]["LocationIndicatorActive"]
    bays = find_bays(documents)
    assert [bays[number].light_is_on for number in (1, 2, 3, 4)] == [True, None, None, False]
    assert all(bay.can_identify for bay in bays.values())


def test_the_bays_do_not_depend_on_the_order_of_the_answer(documents: dict[str, Any]) -> None:
    documents["drives"]["Members"][6]["LocationIndicatorActive"] = True
    documents["drives"]["Members"].reverse()
    bays = resolve(documents).bays
    assert [bay.number for bay in bays] == list(range(1, 25))
    assert [bay.number for bay in bays if bay.light_is_on] == [7]


def test_a_bay_without_a_number_stays_empty(documents: dict[str, Any]) -> None:
    """middleware counts the bays and shows each number, also when the shelf does not say which bay it is."""
    documents["drives"]["Members"][6] |= {"Id": "x", "LocationIndicatorActive": True}
    bays = find_bays(documents)
    assert (len(bays), bays[7].light_is_on) == (24, None)


@pytest.mark.parametrize(
    ("status", "text"),
    (
        ({"State": "Enabled", "Health": "OK"}, "OK"),
        ({"State": "Enabled", "Health": "Warning"}, "Noncritical"),
        ({"State": "Enabled", "Health": "Critical"}, "Critical"),
        ({"State": "Absent", "Health": "Critical"}, "Not installed"),
        ({"State": "Enabled", "Health": "Other"}, "Unknown"),
        ({}, "Unknown"),
    ),
)
def test_the_status_has_the_words_of_middleware(status: dict[str, str], text: str, documents: dict[str, Any]) -> None:
    documents["thermal"]["Fans"]["Members"][0]["Status"] = status
    assert find_sensors(documents)["Fan1"].status_text == text


def test_the_texts_of_the_sensors(documents: dict[str, Any]) -> None:
    fans, readings = documents["thermal"]["Fans"]["Members"], documents["sensors"]["Members"]
    fans[0] |= {"SpeedPercent": {"SpeedRPM": 9920.0}, "LocationIndicatorActive": True}
    fans[1] |= {"SpeedPercent": None}
    values = {reading["Id"]: reading for reading in readings}
    values["TempSensMidplane1"] |= {"Reading": 26.0, "ReadingUnits": "C"}
    values["TempSensMidplane2"] |= {"Reading": 0.0, "ReadingUnits": "C"}
    values["VoltPS1Vin"] |= {"Reading": 206.0}
    documents["power"]["PowerSupplies"]["Members"] = [
        {"Id": "PSU1", "Name": "PSU1", "Model": "M", "PowerCapacityWatts": 1600, "Status": {}},
        {"Id": "PSU2", "Manufacturer": "V", "LineInputStatus": "Normal", "Status": {}},
        {"Name": "PSU3"},
    ]
    sensors = find_sensors(documents)
    texts = {key: sensors[key].reading_text for key in ("Fan1", "Fan2", *list(values)[-2:], "VoltPS1Vin")}
    assert texts == {
        "Fan1": "SpeedRPM=9920.0, LocationIndicatorActive",
        "Fan2": None,
        "TempSensMidplane1": "26.0 C",
        "TempSensMidplane2": None,
        "VoltPS1Vin": "206.0",
    }
    power_supplies = [(i.name, i.reading_text) for i in sensors.values() if i.kind == "Power Supply"]
    assert power_supplies == [("PSU1,M,,,,1600W", None), (",,,,V", "Normal")]


def remove(documents: dict[str, Any], *, keys: tuple[str, ...]) -> None:
    for key in keys[:-1]:
        documents = documents[key]
    del documents[keys[-1]]


def add_a_bay(documents: dict[str, Any]) -> None:
    documents["drives"]["Members"].append({"Id": "25"})


def remove_a_status(documents: dict[str, Any]) -> None:
    del documents["thermal"]["Fans"]["Members"][0]["Status"]


@pytest.mark.parametrize(
    "edit",
    (
        partial(remove, keys=("drives", "Members")),
        partial(remove, keys=("power", "PowerSupplies")),
        partial(remove, keys=("thermal", "Fans", "Members")),
        partial(remove, keys=("sensors",)),
        add_a_bay,
        remove_a_status,
    ),
)
def test_a_document_with_a_missing_part_is_an_error(
    edit: Callable[[dict[str, Any]], None], documents: dict[str, Any]
) -> None:
    edit(documents)
    with pytest.raises(BadAnswerError, match="ES24N"):
        resolve(documents)


@pytest.mark.parametrize(
    ("model", "is_ours"),
    (
        ("VDS2249R2-CH-01", True),
        ("VDS2249R-WA-01", True),
        ("vds2249r3", True),
        ("X-VDS2249R2", True),
        ("X-VDS2249R-WA-01", False),
        ("VDS2249", False),
        ("", False),
        (None, False),
    ),
)
def test_the_vendor_has_more_than_one_name_for_the_shelf(model: str | None, is_ours: bool) -> None:
    assert is_es24n({"Model": model}) is is_ours


def open_shelf(*addresses: str) -> Shelf:
    return open_jbof(addresses or (FIRST, SECOND), USER, PASSWORD)


def test_a_shelf_is_opened_and_read(network: Network, documents: dict[str, Any]) -> None:
    ioms = [network.add(address) for address in (FIRST, SECOND)]
    shelf = open_shelf()
    assert shelf.model == "ES24N"
    del documents["chassis"]
    assert shelf.read() == make_capture(documents)
    requests = [request for iom in ioms for request in iom.requests]
    assert {method for method, _, _ in requests} == {"GET"}
    assert [path for _, path, _ in requests if path in DOCUMENTS.values()] == list(DOCUMENTS.values())


@pytest.mark.parametrize(("silent", "alive"), ((FIRST, SECOND), (SECOND, FIRST)))
def test_nothing_waits_for_a_dead_iom(silent: str, alive: str, network: Network) -> None:
    network.silent.add(silent)
    iom = network.add(alive)
    start = time.monotonic()
    shelf = open_shelf()
    shelf.read()
    shelf.set_identify(7, on=True)
    assert time.monotonic() - start < SILENCE
    assert len(iom.requests) == 1 + len(DOCUMENTS) + 1


def test_the_other_iom_gives_all_documents_when_one_fails(network: Network, documents: dict[str, Any]) -> None:
    other = copy.deepcopy(documents)
    other["root"]["UUID"] = "other"
    other["sensors"]["Members"][0]["Reading"] = 1.0
    other["drives"]["Members"][0]["LocationIndicatorActive"] = True
    first = network.add(FIRST)
    shelf = open_shelf(FIRST, SECOND)
    first.answers[DOCUMENTS["thermal"]] = (500, b"")
    network.add(SECOND, other)
    del other["chassis"]
    assert shelf.read() == make_capture(other)
    network.ports.clear()
    with pytest.raises(NoAnswerError, match=f"(?s){FIRST}.*{SECOND}"):
        shelf.read()


def test_a_light_is_changed_once(network: Network) -> None:
    iom, other = network.add(FIRST), network.add(SECOND)
    network.silent.add(SECOND)
    shelf = open_shelf()
    network.silent.clear()
    iom.requests.clear()
    shelf.set_identify(7, on=True)
    shelf.set_identify(8, on=False)
    assert iom.requests == [
        ("POST", "/redfish/v1/Chassis/2U24/Drives/7", {"LocationIndicatorActive": True}),
        ("POST", "/redfish/v1/Chassis/2U24/Drives/8", {"LocationIndicatorActive": False}),
    ]
    iom.answers["/redfish/v1/Chassis/2U24/Drives/7"] = (500, b"")
    with pytest.raises(RequestRefusedError):
        shelf.set_identify(7, on=True)
    assert (len(iom.requests), other.requests) == (3, [])


def test_a_dead_shelf_and_a_wrong_password_are_different_errors(network: Network) -> None:
    with pytest.raises(NoAnswerError, match=f"(?s){FIRST}.*{SECOND}|{SECOND}.*{FIRST}"):
        open_shelf()
    network.add(SECOND).password = "changed"
    shelf = open_shelf(SECOND)
    with pytest.raises(LoginError):
        shelf.read()
    with pytest.raises(LoginError):
        shelf.set_identify(7, on=True)


def test_nothing_comes_from_an_iom_that_refuses_the_login(network: Network, documents: dict[str, Any]) -> None:
    replaced = network.add(FIRST, documents | {"root": documents["root"] | {"UUID": "replaced"}})
    replaced.password = "factory"
    shelf = open_shelf(FIRST, SECOND)
    iom = network.add(SECOND)
    del documents["chassis"]
    assert shelf.read() == make_capture(documents)
    assert [path for _, path, _ in iom.requests] == [ROOT, *DOCUMENTS.values()]
    iom.requests.clear()
    shelf.set_identify(7, on=True)
    assert iom.requests == [("POST", f"{CHASSIS}/Drives/7", {"LocationIndicatorActive": True})]


def test_another_device_is_not_an_es24n(network: Network, documents: dict[str, Any]) -> None:
    del documents["root"]["Product"]
    for known in ({}, {"root": documents["root"]}):
        network.add(FIRST, known)
        with pytest.raises(UnknownJbofError, match="not an ES24N"):
            open_shelf(FIRST)
    network.add(FIRST, documents | {"chassis": {"Model": "Other"}})
    with pytest.raises(UnknownJbofError, match="Other"):
        open_shelf(FIRST)


@pytest.mark.parametrize("product", ("New name", None))
def test_a_shelf_with_a_new_product_name_is_known_by_its_model(
    product: str | None, network: Network, documents: dict[str, Any]
) -> None:
    documents["root"]["Product"] = product
    iom = network.add(FIRST, documents)
    assert open_shelf(FIRST).model == "ES24N"
    assert [path for _, path, _ in iom.requests] == [ROOT, CHASSIS]
    iom.password = "changed"
    with pytest.raises(LoginError):
        open_shelf(FIRST)


@pytest.mark.parametrize("path", JBOF_CAPTURES, ids=lambda path: path.stem)
def test_a_shelf_with_the_known_product_name_is_opened_with_one_request(path: Path, network: Network) -> None:
    documents = read_documents(path.stem)
    assert is_es24n(documents["chassis"])
    iom = network.add(FIRST, documents)
    open_shelf(FIRST)
    assert iom.requests == [("GET", ROOT, None)]


def test_a_shelf_without_an_identifier_is_an_error(network: Network, documents: dict[str, Any]) -> None:
    del documents["root"]["UUID"]
    network.add(FIRST, documents)
    with pytest.raises(BadAnswerError, match="UUID"):
        open_shelf(FIRST)


def fail(client: RedfishClient) -> dict[str, Any]:
    raise RuntimeError("a bug")


def open_and_save_error(errors: list[str]) -> None:
    try:
        open_shelf(FIRST)
    except RuntimeError as error:
        errors.append(str(error))


def test_a_bug_does_not_stop_the_caller_forever(network: Network, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(es24n, "read_root", fail)
    network.add(FIRST)
    errors: list[str] = []
    thread = Thread(target=open_and_save_error, args=(errors,), daemon=True)
    thread.start()
    thread.join(SILENCE)
    assert errors == ["a bug"]
