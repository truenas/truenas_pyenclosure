from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path

import pytest
from truenas_pyipmi import i2c
from truenas_pyipmi.constants import CC_INSUFFICIENT_PRIVILEGE, CMD_MASTER_WRITE_READ, NETFN_APP
from truenas_pyipmi.errors import CompletionError

from tests.support import CAPTURES, build_machine, load_snapshot
from truenas_pyenclosure import identify
from truenas_pyenclosure.bays import Bay
from truenas_pyenclosure.errors import LightRefusedError, NoLightError
from truenas_pyenclosure.identify import set_identify
from truenas_pyenclosure.resolve import resolve

NODE_BUSY = 0xC0


class Bmc:
    """A BMC that keeps the registers of its I2C devices and each command that it gets."""

    def __init__(self) -> None:
        self.commands: list[tuple[int, int, bytes]] = []
        self.registers: dict[tuple[int, int, int], int] = {}
        self.refusal: int | None = None
        self.fds: list[int] = []

    def send_command(self, fd: int, netfn: int, command: int, data: bytes = b"", *, timeout: float = 10.0) -> bytes:
        os.fstat(fd)
        self.fds.append(fd)
        self.commands.append((netfn, command, data))
        if self.refusal is not None:
            raise CompletionError(netfn, command, self.refusal)
        if (netfn, command) != (NETFN_APP, CMD_MASTER_WRITE_READ):
            return b""
        bus, address, count, register, *value = data
        if value:
            (self.registers[bus, address, register],) = value
        return bytes((self.registers.get((bus, address, register), 0),))[:count]

    def writes(self) -> list[tuple[int, ...]]:
        """Return the bus, the address, the register and the value of each write to an I2C device."""
        return [(data[0], data[1], *data[3:]) for _, _, data in self.commands if data[2] == 0]


@pytest.fixture
def bmc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bmc:
    fake = Bmc()
    (tmp_path / "dev").mkdir()
    (tmp_path / "dev/ipmi0").touch()
    monkeypatch.setattr(i2c, "send_command", fake.send_command)
    monkeypatch.setattr(identify, "send_command", fake.send_command)
    return fake


def find_bays(name: str) -> dict[int, Bay]:
    """Return the bays of the system itself."""
    return {bay.number: bay for bay in resolve(load_snapshot(name)).enclosures[0].bays}


def lights_on(root: Path) -> set[tuple[str, str]]:
    """Return the address and the directory of each slot whose light is on."""
    files = (root / "sys/class/enclosure").glob("*/*/locate")
    return {(file.parts[-3], file.parts[-2]) for file in files if file.read_text() == "1"}


@pytest.fixture
def machine(tmp_path: Path) -> Callable[[str], dict[int, Bay]]:
    """Build the machine of a capture with all lights off, and return the bays of the system."""

    def build(name: str) -> dict[int, Bay]:
        (path,) = (path for path in CAPTURES if path.stem == name)
        build_machine(tmp_path, json.loads(path.read_text()))
        for file in (tmp_path / "sys/class/enclosure").glob("*/*/slot"):
            file.with_name("locate").write_text("0")
        return find_bays(name)

    return build


@pytest.mark.parametrize("path", CAPTURES, ids=lambda path: path.stem)
def test_the_light_is_on_the_slot_of_the_drive(
    path: Path, tmp_path: Path, machine: Callable[[str], dict[int, Bay]]
) -> None:
    machine(path.stem)
    for enclosure in resolve(load_snapshot(path.stem)).enclosures:
        for bay in enclosure.bays:
            if bay.ses_slot is None or not bay.can_identify:
                continue
            set_identify(bay, on=True, root=tmp_path)
            ((address, directory),) = lights_on(tmp_path)
            slot = tmp_path / "sys/class/enclosure" / address / directory
            assert address == bay.ses_slot.device.address
            assert int((slot / "slot").read_text()) == bay.ses_slot.element.slot
            if bay.drive is not None:
                # The kernel gives no drive to a slot that the enclosure marks as invalid.
                drive = (tmp_path / "sys/class/block" / bay.drive).resolve()
                assert drive.is_relative_to((slot / "device").resolve())
            set_identify(bay, on=False, root=tmp_path)
            assert lights_on(tmp_path) == set()


@pytest.mark.parametrize(
    ("name", "bay", "slot"),
    (
        ("h10", 4, ("0:0:0:0", "11")),
        ("h20", 5, ("0:0:0:0", "12")),
        ("h30", 8, ("0:0:0:0", "15")),
        ("h30", 9, ("0:0:0:0", "0")),
        ("r40", 1, ("0:0:9:0", "slot00       ")),
        ("r40", 25, ("0:0:31:0", "slot00       ")),
        ("v260", 10, ("0:0:0:0", "slot12")),
        ("v260", 11, ("3:0:0:0", "slot13")),
    ),
)
def test_the_slot_of_a_bay(
    name: str, bay: int, slot: tuple[str, str], tmp_path: Path, machine: Callable[[str], dict[int, Bay]]
) -> None:
    set_identify(machine(name)[bay], on=True, root=tmp_path)
    assert lights_on(tmp_path) == {slot}


def test_an_enclosure_that_went_away_is_an_error(tmp_path: Path) -> None:
    bay = find_bays("h20")[1]
    with pytest.raises(FileNotFoundError):
        set_identify(bay, on=True, root=tmp_path)
    (slot := tmp_path / "sys/class/enclosure/0:0:0:0/8").mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        set_identify(bay, on=True, root=tmp_path)
    assert list(slot.iterdir()) == []


@pytest.mark.parametrize(("name", "bay"), (("r20", 13), ("m60", 25), ("mini_r", 1)))
def test_a_bay_without_a_light_is_an_error(name: str, bay: int, tmp_path: Path, bmc: Bmc) -> None:
    with pytest.raises(NoLightError, match=f"bay {bay} "):
        set_identify(find_bays(name)[bay], on=True, root=tmp_path)
    assert bmc.commands == []


def test_the_commands_of_an_f_series(tmp_path: Path, bmc: Bmc) -> None:
    bay = find_bays("f100")[24]
    set_identify(bay, on=True, root=tmp_path)
    assert bmc.commands == [(0x3C, 0x22, bytes((1, 24, 1)))]
    bmc.commands.clear()
    set_identify(bay, on=False, root=tmp_path)
    assert bmc.commands == [(0x3C, 0x22, bytes((1, 24, 0))), (0x3C, 0x39, bytes((1, 24, 0)))]


def test_a_refusal_for_this_controller_has_its_own_error(tmp_path: Path, bmc: Bmc) -> None:
    bay = find_bays("f60")[3]
    bmc.refusal = CC_INSUFFICIENT_PRIVILEGE
    with pytest.raises(LightRefusedError, match="bay 3"):
        set_identify(bay, on=True, root=tmp_path)
    bmc.refusal = NODE_BUSY
    with pytest.raises(CompletionError):
        set_identify(bay, on=True, root=tmp_path)


def test_the_registers_of_an_r30(tmp_path: Path, bmc: Bmc) -> None:
    bays = find_bays("r30")
    bmc.registers[0x07, 0xC0, 0x42] = 0x40
    set_identify(bays[7], on=True, root=tmp_path)
    assert bmc.writes() == [(0x07, 0xE6, 0x04, 0x04), (0x07, 0xC0, 0x3C, 0x42), (0x07, 0xC0, 0x42, 0x42)]
    bmc.commands.clear()
    set_identify(bays[7], on=False, root=tmp_path)
    assert bmc.writes() == [(0x07, 0xE6, 0x04, 0x04), (0x07, 0xC0, 0x42, 0x40), (0x07, 0xC0, 0x3C, 0x40)]


def test_the_registers_of_an_r60(tmp_path: Path, bmc: Bmc) -> None:
    bays = find_bays("r60")
    bmc.registers[0x11, 0xF0, 0x61] = 0x03
    set_identify(bays[9], on=True, root=tmp_path)
    assert bmc.writes() == [(0x11, 0x20, 0xD1, 0x01), (0x11, 0xF0, 0x61, 0x0F)]
    bmc.commands.clear()
    set_identify(bays[3], on=False, root=tmp_path)
    assert bmc.writes() == [(0x11, 0x20, 0xD1, 0x01), (0x11, 0xF0, 0x61, 0x0C)]


@pytest.mark.parametrize(
    ("name", "full"),
    (
        ("r30", {(0xC0, 0x42): 0xFF, (0xC2, 0x42): 0x0F, (0xC4, 0x42): 0x0F}),
        ("r60", {(0xF0, 0x60): 0xFF, (0xF0, 0x61): 0xFF, (0xF0, 0x62): 0xFF}),
    ),
)
def test_all_lights_can_be_on(name: str, full: dict[tuple[int, int], int], tmp_path: Path, bmc: Bmc) -> None:
    bays = find_bays(name)
    for bay in bays.values():
        set_identify(bay, on=True, root=tmp_path)
    assert {key[1:]: value for key, value in bmc.registers.items() if key[1:] in full} == full
    for bay in bays.values():
        set_identify(bay, on=False, root=tmp_path)
    assert {value for key, value in bmc.registers.items() if key[1:] in full} == {0}


@pytest.mark.parametrize("refusal", (None, NODE_BUSY))
def test_the_bmc_is_closed(refusal: int | None, tmp_path: Path, bmc: Bmc) -> None:
    bmc.refusal = refusal
    try:
        set_identify(find_bays("f60")[1], on=True, root=tmp_path)
    except CompletionError:
        pass
    (fd,) = bmc.fds
    with pytest.raises(OSError):
        os.fstat(fd)
