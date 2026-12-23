from __future__ import annotations

from collections.abc import Callable
from operator import methodcaller
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest

from tests.fake_shelf import FIRST, PASSWORD, SECOND, USER, Iom, Network, read_documents
from tests.support import ES24N_CAPTURES
from truenas_pyenclosure.errors import BadAnswerError, LoginError, NoAnswerError, RequestRefusedError
from truenas_pyenclosure.jbof import Port, Shelf, Workaround, open_jbof
from truenas_pyenclosure.jbof.es24n.documents import DOCUMENTS, MANAGERS, port_path
from truenas_pyenclosure.redfish import TIMEOUT

PORT_NAMES = ("IOM1/Ethernet1", "IOM1/Ethernet2", "IOM2/Ethernet1", "IOM2/Ethernet2")
CARD_RESETS = tuple(
    f"/redfish/v1/Chassis/{iom}/NetworkAdapters/1/Actions/Oem/VikingEnterpriseSolutions.Reset"
    for iom in ("IOM1", "IOM2")
)


@pytest.fixture
def iom(network: Network) -> Iom:
    return network.add(FIRST)


@pytest.fixture
def shelf(iom: Iom) -> Shelf:
    """Return a shelf with a second IOM that does not answer."""
    shelf = open_jbof((FIRST, SECOND), USER, PASSWORD)
    iom.requests.clear()
    return shelf


@pytest.mark.parametrize("path", ES24N_CAPTURES, ids=lambda path: path.stem)
def test_the_ports_of_a_shelf(path: Path, network: Network) -> None:
    documents = read_documents(path.stem)
    network.add(FIRST, documents)
    ports = open_jbof((FIRST,), USER, PASSWORD).ports()
    # middleware gave these addresses to the ports, and each IOM has a cable in its first port.
    assert [(port.name, port.addresses, port.link_is_up) for port in ports] == [
        ("IOM1/Ethernet1", ("169.254.20.1",), True),
        ("IOM1/Ethernet2", ("169.254.20.5",), False),
        ("IOM2/Ethernet1", ("169.254.20.9",), True),
        ("IOM2/Ethernet2", ("169.254.20.13",), False),
    ]
    assert [port.mac_address for port in ports] == [
        documents["network"][port_path(name)]["MACAddress"] for name in PORT_NAMES
    ]


def test_the_order_of_the_ports_does_not_depend_on_the_iom(iom: Iom, shelf: Shelf) -> None:
    ports = shelf.ports()
    iom.documents[MANAGERS]["Members"].reverse()
    assert shelf.ports() == ports


@pytest.mark.parametrize("rows", (None, [], [{}], [{"Address": ""}], [{"Address": "0.0.0.0"}]))
def test_a_port_without_an_address(rows: list[dict[str, str]] | None, iom: Iom, shelf: Shelf) -> None:
    interface = iom.documents[port_path(PORT_NAMES[1])]
    interface["IPv4Addresses"] = rows
    del interface["LinkStatus"]
    mac = interface["MACAddress"]
    assert shelf.ports()[1] == Port(name=PORT_NAMES[1], mac_address=mac, addresses=(), link_is_up=False)
    del interface["IPv4Addresses"]
    assert shelf.ports()[1].addresses == ()


def test_the_management_addresses_come_from_both_ioms(iom: Iom, shelf: Shelf) -> None:
    assert shelf.management_addresses() == ("192.0.2.1", "192.0.2.2")
    assert not [path for _, path, _ in iom.requests if "$expand" in path]


def test_a_port_gets_an_address(iom: Iom, shelf: Shelf) -> None:
    shelf.set_port("IOM2/Ethernet1", address="169.254.21.9", netmask="255.255.255.252", mtu=5000)
    shelf.reset_port("IOM1/Ethernet2")
    end = "NetworkAdapters/1/NetworkDeviceFunctions"
    assert iom.requests == [
        (
            "POST",
            f"/redfish/v1/Chassis/IOM2/{end}/Ethernet1/EthernetInterfaces/1",
            {
                "DHCPv4": {"DHCPEnabled": False},
                "IPv4StaticAddresses": [
                    {"Address": "169.254.21.9", "Gateway": "0.0.0.0", "SubnetMask": "255.255.255.252"}
                ],
                "MTUSize": 5000,
                "InterfaceEnabled": True,
            },
        ),
        (
            "POST",
            f"/redfish/v1/Chassis/IOM1/{end}/Ethernet2/EthernetInterfaces/1",
            {
                "DHCPv4": {"DHCPEnabled": True},
                "IPv4StaticAddresses": [{"Address": "0.0.0.0", "Gateway": "0.0.0.0", "SubnetMask": "255.255.255.0"}],
                "MTUSize": 1500,
                "InterfaceEnabled": True,
            },
        ),
    ]


def test_both_cards_restart_at_the_same_time(network: Network, iom: Iom, shelf: Shelf) -> None:
    network.timeouts.clear()
    iom.together = Barrier(2)
    shelf.restart_data_path()
    assert sorted(iom.requests) == [("POST", path, {"ResetType": "GracefulRestart"}) for path in CARD_RESETS]
    assert network.timeouts == [90, 90]


@pytest.mark.parametrize("broken", CARD_RESETS)
def test_one_card_restarts_when_the_other_one_does_not(broken: str, iom: Iom, shelf: Shelf) -> None:
    iom.answers[broken] = (500, b'{"error": "no"}')
    with pytest.raises(RequestRefusedError, match=broken):
        shelf.restart_data_path()
    assert sorted(path for _, path, _ in iom.requests) == list(CARD_RESETS)


def test_a_drive_has_its_name_only_when_it_is_on(iom: Iom, shelf: Shelf) -> None:
    bays = iom.documents[DOCUMENTS["drives"]]["Members"]
    assert (len(bays), shelf.drive_names()) == (24, {})
    for number, state in ((3, "Enabled"), (7, "Enabled"), (8, "StandbyOffline"), (9, "Enabled"), (10, "Enabled")):
        bays[number - 1]["Status"]["State"] = state
    bays[8]["Links"]["Endpoints"] = []
    del bays[9]["Links"]
    assert shelf.drive_names() == {
        3: "nqn.2014-08.com.example:drive.03",
        7: "nqn.2014-08.com.example:drive.07",
    }


def test_the_power_of_a_drive(network: Network, iom: Iom, shelf: Shelf) -> None:
    network.timeouts.clear()
    shelf.set_drive_power(7, on=False)
    shelf.set_drive_power(7, on=True)
    path = "/redfish/v1/Chassis/2U24/Drives/7/Actions/Drive.Reset"
    assert iom.requests == [("POST", path, {"ResetType": "ForceOff"}), ("POST", path, {"ResetType": "On"})]
    assert network.timeouts == [60, 60]


def test_only_slow_requests_have_a_long_timeout(network: Network, shelf: Shelf) -> None:
    shelf.ports()
    shelf.reset_port(PORT_NAMES[0])
    assert set(network.timeouts) == {TIMEOUT}


@pytest.mark.parametrize(
    "change",
    (
        methodcaller("reset_port", PORT_NAMES[0]),
        methodcaller("set_drive_power", 7, on=True),
        methodcaller("restart_data_path"),
    ),
)
def test_a_change_is_never_sent_twice(
    change: Callable[[Shelf], None], network: Network, iom: Iom, shelf: Shelf
) -> None:
    other = network.add(SECOND)
    change(shelf)
    paths = [path for _, path, _ in iom.requests]
    assert len(set(paths)) == len(paths)
    iom.answers |= dict.fromkeys(paths, (500, b""))
    iom.requests.clear()
    with pytest.raises(RequestRefusedError):
        change(shelf)
    assert (sorted(path for _, path, _ in iom.requests), other.requests) == (sorted(paths), [])
    # An IOM that refuses the login did nothing, so the other one can do it.
    iom.answers.clear()
    iom.password = "changed"
    change(shelf)
    assert sorted(path for _, path, _ in other.requests) == sorted(paths)


READS = tuple(methodcaller(name) for name in ("ports", "management_addresses", "drive_names"))


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize(
    "answer", ((500, b""), (200, b"{}"), (200, b'{"Members": [{}, 1]}'), (200, b'{"Members": [1]}'))
)
def test_the_other_iom_is_read_when_one_does_not_work(
    read: Callable[[Shelf], Any], answer: tuple[int, bytes], network: Network, iom: Iom, shelf: Shelf
) -> None:
    iom.documents[DOCUMENTS["drives"]]["Members"][6]["Status"]["State"] = "Enabled"
    expected = read(shelf)
    assert expected
    iom.answers |= {MANAGERS: answer, DOCUMENTS["drives"]: answer}
    with pytest.raises((RequestRefusedError, BadAnswerError), match=f"{FIRST}.*{SECOND}"):
        read(shelf)
    network.add(SECOND).documents = iom.documents
    assert read(shelf) == expected


@pytest.mark.parametrize("read", READS)
def test_a_wrong_password_is_found(read: Callable[[Shelf], Any], iom: Iom, shelf: Shelf, network: Network) -> None:
    iom.password = "changed"
    with pytest.raises(LoginError):
        read(shelf)
    network.ports.clear()
    with pytest.raises(NoAnswerError):
        read(shelf)


def test_the_caller_knows_why_it_needs_a_workaround(shelf: Shelf) -> None:
    assert set(shelf.workarounds) == set(Workaround)
    assert all("NAS-" in reason for reason in shelf.workarounds.values())
