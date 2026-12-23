from __future__ import annotations

from dataclasses import replace

import pytest

from tests.support import load_snapshot
from truenas_pyenclosure.platforms import Side
from truenas_pyenclosure.resolve import System, resolve
from truenas_pyenclosure.snapshot import PciDevice, Snapshot


def without_drives(snapshot: Snapshot) -> Snapshot:
    return replace(snapshot, disks={name: path for name, path in snapshot.disks.items() if "/nvme/" not in path})


def with_drive(snapshot: Snapshot, directory: str, name: str) -> Snapshot:
    controller = name.removesuffix("n1")
    return replace(snapshot, disks={**snapshot.disks, name: f"{directory}/nvme/{controller}/{name}"})


def nvme_drives(system: System) -> dict[int, str]:
    """Return the drive of each bay that has one and that is not on an SES device."""
    return {
        bay.number: bay.drive for bay in system.enclosures[0].bays if bay.ses_slot is None and bay.drive is not None
    }


def test_a_system_with_only_nvme_drives() -> None:
    system = resolve(load_snapshot("f60"))
    (f60,) = system.enclosures
    assert (f60.identifier, f60.name, f60.device) == ("f60_nvme_enclosure", "F60 NVMe Enclosure", None)
    assert [bay.number for bay in f60.bays] == list(range(1, 25))
    assert {(bay.side, bay.can_identify, bay.light_is_on) for bay in f60.bays} == {(Side.FRONT, True, None)}
    assert (f60.bays[8].drive, f60.bays[9].drive) == ("nvme9n1", None)
    assert system.problems == ()


@pytest.mark.parametrize("names", [("5", "5-1"), ("5-1", "5"), ("5-2", "5-1")])
def test_the_slot_with_a_drive_is_the_bay_when_two_slots_have_one_number(names: tuple[str, str]) -> None:
    snapshot = load_snapshot("f60")
    slots = {name: address for name, address in snapshot.pci_slots.items() if name != "5"}
    slots |= {names[0]: snapshot.pci_slots["5"], names[1]: "0000:ff:00"}
    assert nvme_drives(resolve(replace(snapshot, pci_slots=slots))) == nvme_drives(resolve(snapshot))


@pytest.mark.parametrize(("names", "drive"), [(("10", "10-1"), "nvme5n1"), (("10-1", "10"), "nvme7n1")])
def test_the_last_slot_is_the_bay_when_two_slots_with_its_number_have_a_drive(
    names: tuple[str, str], drive: str
) -> None:
    snapshot = load_snapshot("f60")
    addresses = {"10": snapshot.pci_slots["5"], "10-1": snapshot.pci_slots["6"]}
    slots = {name: address for name, address in snapshot.pci_slots.items() if name != "10"}
    system = resolve(replace(snapshot, pci_slots={**slots, **{name: addresses[name] for name in names}}))
    assert nvme_drives(system)[10] == drive
    assert system.problems == ("F60: the drives nvme5n1 and nvme7n1 can both be in bay 10",)


@pytest.mark.parametrize(
    ("name", "empty", "shown"),
    [
        ("r50", 51, []),
        ("r50", 49, [51]),
        ("r50", 50, [49, 51]),
        ("r50b", 49, []),
        ("r50b", 50, [49]),
    ],
)
def test_the_bays_after_an_empty_acpi_bay_are_shown_as_empty(name: str, empty: int, shown: list[int]) -> None:
    snapshot = load_snapshot(name)
    drives = nvme_drives(resolve(snapshot))
    address = snapshot.disks[drives[empty]].split("/")[-4]
    # An empty bay has no PCI device.
    devices = {key: device for key, device in snapshot.pci_devices.items() if key != address}
    disks = {key: path for key, path in snapshot.disks.items() if key != drives[empty]}
    system = resolve(replace(snapshot, pci_devices=devices, disks=disks))
    assert nvme_drives(system) == {bay: drives[bay] for bay in shown}
    assert [bay.number for bay in system.enclosures[0].bays if bay.side is Side.REAR] == list(drives)


def test_the_drive_with_the_lowest_address_in_an_acpi_bay_is_used() -> None:
    snapshot = load_snapshot("r50")
    bay = "/".join(snapshot.disks["nvme0n1"].split("/")[:-3])
    snapshot = with_drive(without_drives(snapshot), f"{bay}/0000:03:00.0", "nvme8n1")
    snapshot = with_drive(snapshot, f"{bay}/0000:02:00.0", "nvme9n1")
    assert nvme_drives(resolve(snapshot)) == {51: "nvme9n1"}


@pytest.mark.parametrize("more_ports", [0, 1, 2])
def test_the_bays_are_on_the_last_ports_of_the_switch(more_ports: int) -> None:
    snapshot = without_drives(load_snapshot("r50bm"))
    (switch,) = (device.path for address, device in snapshot.pci_devices.items() if address == "0000:b3:00.0")
    port = snapshot.pci_devices["0000:b4:01.0"]
    more = {
        f"0000:b4:0{number}.0": replace(port, path=f"{switch}/0000:b4:0{number}.0")
        for number in range(2, 2 + more_ports)
    }
    snapshot = replace(snapshot, pci_devices={**more, **snapshot.pci_devices})
    for number, name in ((1, "nvme1n1"), (4, "nvme4n1"), (5, "nvme5n1"), (6, "nvme6n1"), (7, "nvme7n1")):
        snapshot = with_drive(snapshot, f"{switch}/0000:b4:0{number}.0/0000:c{number}:00.0", name)
    assert nvme_drives(resolve(snapshot)) == {49: "nvme4n1", 50: "nvme6n1", 51: "nvme5n1", 52: "nvme7n1"}


def test_the_bays_are_empty_when_the_switch_is_not_there() -> None:
    snapshot = load_snapshot("r50bm")
    for devices in (
        {address: device for address, device in snapshot.pci_devices.items() if address != "0000:b3:00.0"},
        # A different switch, and the switch at a different place.
        {**snapshot.pci_devices, "0000:b3:00.0": replace(snapshot.pci_devices["0000:b3:00.0"], device=0x8747)},
        {**snapshot.pci_devices, "0000:b2:00.0": replace(snapshot.pci_devices["0000:b2:00.0"], acpi_path=None)},
    ):
        system = resolve(replace(snapshot, pci_devices=devices))
        assert nvme_drives(system) == {}
        assert [bay.number for bay in system.enclosures[0].bays if bay.side is Side.REAR] == [49, 50, 51, 52]


def test_a_switch_with_fewer_ports_has_fewer_bays_with_a_drive() -> None:
    snapshot = without_drives(load_snapshot("r50bm"))
    removed = ("0000:b4:01.0", "0000:b4:04.0", "0000:b4:05.0")
    devices: dict[str, PciDevice] = {
        address: device for address, device in snapshot.pci_devices.items() if address not in removed
    }
    snapshot = replace(snapshot, pci_devices=devices)
    for number in (6, 7):
        snapshot = with_drive(snapshot, f"{devices[f'0000:b4:0{number}.0'].path}/0000:c0:00.0", f"nvme{number}n1")
    assert nvme_drives(resolve(snapshot)) == {50: "nvme6n1", 52: "nvme7n1"}
