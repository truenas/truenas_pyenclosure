from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any

import pytest

from tests.enclosure2_query import jbof_entry, take_equal_rows
from tests.fake_shelf import FIRST, PASSWORD, USER, Network
from tests.support import JBOF_CAPTURES
from tools.scrub_jbof import scrub_jbofs
import truenas_pyenclosure
from truenas_pyenclosure.bays import Bay
from truenas_pyenclosure.constants import SLOT_OK
from truenas_pyenclosure.errors import (
    JBOF_ERRORS,
    BadAnswerError,
    JbofError,
    LoginError,
    NoAnswerError,
    NotFoundError,
    UnknownJbofError,
    join_errors,
)
from truenas_pyenclosure.jbof import (
    PRODUCTS,
    Port,
    Product,
    ShelfCapture,
    Workaround,
    open_jbof,
    products,
    resolve_jbof,
)
from truenas_pyenclosure.jbof.es24n.documents import ROOT
from truenas_pyenclosure.platforms import Side
from truenas_pyenclosure.resolve import Enclosure
from truenas_pyenclosure.snapshot import capture_from_json
from truenas_pyenclosure.snapshot.parse import parse_rdma_drives

PACKAGE = Path(truenas_pyenclosure.__file__).parent
OTHER_ADDRESS = "192.0.2.9"


@dataclass(frozen=True, slots=True, kw_only=True)
class OtherShelf:
    """A JBOF that has one address, one port, two bays on its top and no Redfish."""

    model: str = "OTHER"
    workarounds: Mapping[Workaround, str] = MappingProxyType({})
    lights: dict[int, bool] = field(default_factory=dict)
    bays_off: set[int] = field(default_factory=set)
    port_addresses: list[str] = field(default_factory=list)

    def read(self) -> ShelfCapture:
        documents = {"bays": "S1 S2", "lights": dict(self.lights)}
        return ShelfCapture(model=self.model, identifier="other", documents=documents)

    def set_identify(self, bay: int, *, on: bool) -> None:
        self.lights[bay] = on

    def management_addresses(self) -> tuple[str, ...]:
        return (OTHER_ADDRESS,)

    def ports(self) -> tuple[Port, ...]:
        addresses = tuple(self.port_addresses)
        return (Port(name="data", mac_address="00:00:5E:00:53:01", addresses=addresses, link_is_up=True),)

    def set_port(self, name: str, *, address: str, netmask: str, mtu: int) -> None:
        self.port_addresses[:] = [address]

    def reset_port(self, name: str) -> None:
        self.port_addresses.clear()

    def restart_data_path(self) -> None:
        pass

    def drive_names(self) -> dict[int, str]:
        return {bay: f"nqn.2014-08.com.example:{bay}" for bay in {1, 2} - self.bays_off}

    def set_drive_power(self, bay: int, *, on: bool) -> None:
        (self.bays_off.discard if on else self.bays_off.add)(bay)


def open_other(addresses: Sequence[str], user: str, password: str) -> OtherShelf:
    if addresses != (OTHER_ADDRESS,):
        raise NoAnswerError("this address is not the other shelf")
    if password != PASSWORD:
        raise LoginError("the other shelf does not know this password")
    return OtherShelf()


def resolve_other(documents: Mapping[str, Any], drives: Mapping[str, str | None], identifier: str) -> Enclosure:
    bays = tuple(
        Bay(
            number=number,
            side=Side.TOP,
            drive=drives.get(serial),
            status=SLOT_OK,
            can_identify=True,
            light_is_on=documents["lights"].get(number, False),
            ses_slot=None,
            bmc_lights=None,
        )
        for number, serial in enumerate(documents["bays"].split(), 1)
    )
    return Enclosure(
        model="OTHER",
        identifier=identifier,
        name="Other",
        conditions=("OK",),
        is_controller=False,
        rackmount=True,
        device=None,
        bays=bays,
        bay_counts=MappingProxyType(dict.fromkeys(Side, 0) | {Side.TOP: len(bays)}),
        sensors=(),
    )


@pytest.fixture(autouse=True)
def other_product(monkeypatch: pytest.MonkeyPatch) -> None:
    other = Product(model="OTHER", open=open_other, resolve=resolve_other)
    monkeypatch.setattr(products, "PRODUCTS", (*PRODUCTS, other))


def test_a_jbof_without_redfish_can_be_added(network: Network) -> None:
    """This test fails when the shared code expects something that only the first product has."""
    shelf = open_jbof((OTHER_ADDRESS,), USER, PASSWORD)
    shelf.set_identify(2, on=True)
    capture = shelf.read()
    enclosure = resolve_jbof(capture, {"S2": "nvme2n1"}, identifier="stored")
    assert (enclosure.model, enclosure.identifier, capture.identifier) == ("OTHER", "stored", "other")
    assert [(bay.number, bay.drive, bay.light_is_on) for bay in enclosure.bays] == [
        (1, None, False),
        (2, "nvme2n1", True),
    ]
    entry = jbof_entry(enclosure, capture.identifier)
    assert (entry["id"], entry["dmi"], entry["top_loaded"], entry["front_slots"]) == ("stored", "other", True, 0)


def test_a_jbof_without_redfish_can_be_connected(network: Network) -> None:
    shelf = open_jbof((OTHER_ADDRESS,), USER, PASSWORD)
    assert (shelf.management_addresses(), dict(shelf.workarounds)) == ((OTHER_ADDRESS,), {})
    (port,) = shelf.ports()
    shelf.set_port(port.name, address="192.0.2.100", netmask="255.255.255.0", mtu=9000)
    assert shelf.ports()[0].addresses == ("192.0.2.100",)
    shelf.reset_port(port.name)
    shelf.restart_data_path()
    shelf.set_drive_power(1, on=False)
    assert (shelf.ports()[0].addresses, list(shelf.drive_names())) == ((), [2])


def test_the_first_product_still_works_with_a_second_one(network: Network) -> None:
    network.add(FIRST)
    shelf = open_jbof((FIRST,), USER, PASSWORD)
    assert shelf.model == PRODUCTS[0].model
    assert resolve_jbof(shelf.read(), {}, identifier="stored").model == shelf.model


def test_the_error_of_the_right_product_is_the_one_that_is_raised(network: Network) -> None:
    network.add(FIRST).documents[ROOT] = {"Product": "New name"}
    with pytest.raises(LoginError, match=FIRST):
        open_jbof((FIRST,), USER, "wrong")
    with pytest.raises(LoginError, match="the other shelf"):
        open_jbof((OTHER_ADDRESS,), USER, "wrong")


def test_the_error_that_helps_most_has_the_text_of_all() -> None:
    error = join_errors((NoAnswerError("a"), UnknownJbofError("b"), LoginError("c"), NoAnswerError("a")))
    assert (type(error), str(error)) == (LoginError, "a, b, c")
    assert type(join_errors((UnknownJbofError("a"), NoAnswerError("b")))) is UnknownJbofError
    assert type(join_errors((NoAnswerError("a"), NotFoundError("b")))) is NotFoundError


def test_each_error_of_a_jbof_has_a_place_in_the_order() -> None:
    kinds = {JbofError}
    while more := {kind for each in kinds for kind in each.__subclasses__()} - kinds:
        kinds |= more
    assert set(JBOF_ERRORS) == kinds - {JbofError}


def test_a_document_of_a_product_that_is_broken_is_an_error() -> None:
    with pytest.raises(BadAnswerError, match="OTHER stored: .*lights"):
        resolve_jbof(ShelfCapture(model="OTHER", identifier="other", documents={"bays": "S1"}), {}, identifier="stored")


@pytest.mark.parametrize("path", JBOF_CAPTURES, ids=lambda path: path.stem)
def test_a_jbof_is_the_same_as_in_middleware(path: Path) -> None:
    capture = json.loads(path.read_text())
    drives = parse_rdma_drives(capture_from_json(path.read_text()))
    (expected,) = capture["enclosure2_query"]
    del expected["label"]
    before, after = (
        ShelfCapture(model=expected["model"], identifier=expected["dmi"], documents=capture[key][expected["id"]])
        for key in ("jbofs", "jbofs_after")
    )
    first, second = (
        jbof_entry(resolve_jbof(shelf, drives, identifier=expected["id"]), shelf.identifier)
        for shelf in (before, after)
    )
    take_equal_rows(first, second, expected)
    assert first == expected


@pytest.mark.parametrize("path", JBOF_CAPTURES, ids=lambda path: path.stem)
def test_a_capture_of_a_jbof_has_no_private_values(path: Path) -> None:
    capture = json.loads(path.read_text())
    assert scrub_jbofs(capture) == capture


def test_each_product_is_in_a_capture() -> None:
    entries = [entry for path in JBOF_CAPTURES for entry in json.loads(path.read_text())["enclosure2_query"]]
    assert {entry["model"] for entry in entries} == {product.model for product in PRODUCTS}


def test_only_the_directory_of_a_product_knows_it() -> None:
    names = "|".join(product.model for product in PRODUCTS)
    for path in PACKAGE.rglob("*.py"):
        place = path.relative_to(PACKAGE).as_posix()
        if place == "redfish.py" or place.startswith("platforms/") or place.count("/") > 1:
            continue
        text = path.read_text()
        assert not re.search(r"redfish|\bIOM\d?\b|2U24", text, re.IGNORECASE), place
        if place != "jbof/products.py":
            assert not re.search(names, text, re.IGNORECASE), place
