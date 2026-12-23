from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
import errno
import fcntl
import json
import os
from pathlib import Path
import shutil
import threading
from typing import Any

import pytest
from truenas_pydisk.errors import CommandError

from tests.support import build_machine
from tools import capture as tool
from truenas_pyenclosure.ses import read
from truenas_pyenclosure.snapshot import (
    Capture,
    PciDevice,
    Snapshot,
    capture_from_json,
    capture_to_json,
    parse,
    parse_capture,
    rdma_drives,
    read_capture,
    store,
)
from truenas_pyenclosure.snapshot.take import SysfsReader

CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))
HBA = "0:0:0:0"
SES = "5:0:0:0"


def send_command(fd: int, cdb: bytes, *, data_in_length: int, timeout_ms: int) -> bytes:
    pages = json.loads(os.pread(fd, 1 << 24, 0))
    if (page := f"{cdb[2]:#04x}") not in pages:
        raise CommandError("the device refused the command", status=2, reservation_conflict=False)
    return bytes.fromhex(pages[page])


@pytest.fixture(autouse=True)
def fake_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(read, "send_command", send_command)


@pytest.fixture
def h30() -> dict[str, Any]:
    """A system with two SES devices, the HBA at `HBA` and an AHCI device at `SES`."""
    data: dict[str, Any] = json.loads((Path(__file__).parent / "captures" / "h30.json").read_text())
    return data


@pytest.fixture
def take(tmp_path: Path, h30: dict[str, Any]) -> Callable[[], Snapshot]:
    """Build the H30 as the test changed it and take a snapshot of it."""

    def build_and_read() -> Snapshot:
        build_machine(tmp_path, h30)
        return parse_capture(read_capture(tmp_path))

    return build_and_read


def in_order(snapshot: Snapshot) -> Snapshot:
    return replace(snapshot, devices=tuple(sorted(snapshot.devices, key=lambda device: device.address)))


@pytest.mark.parametrize("path", CAPTURES, ids=lambda path: path.stem)
def test_a_machine_and_its_capture_give_the_same_snapshot(path: Path, tmp_path: Path) -> None:
    saved = capture_from_json(path.read_text())
    build_machine(tmp_path, json.loads(path.read_text()))
    capture = read_capture(tmp_path)
    assert capture.problems == ()
    assert capture.files.items() <= saved.files.items()
    assert capture.links.items() <= saved.links.items()
    assert in_order(parse_capture(capture)) == in_order(parse_capture(saved))


def test_the_values_of_an_m60() -> None:
    snapshot = parse_capture(capture_from_json((Path(__file__).parent / "captures" / "m60.json").read_text()))
    assert (snapshot.product_name, snapshot.product_version, snapshot.bios_version) == (
        "TRUENAS-M60-HA",
        "3.0",
        "3.3aV3",
    )
    assert snapshot.disks["nvme0n1"] == "devices/pci0000:00/0000:00:1c.0/0000:01:00.0/nvme/nvme0/nvme0n1"
    assert snapshot.pci_slots["0-4"] == "0000:63:00"
    assert snapshot.pci_devices["0000:00:17.0"] == PciDevice(
        path="devices/pci0000:00/0000:00:17.0", vendor=0x8086, device=0xA182, acpi_path="\\_SB_.PC00.SAT1"
    )
    assert snapshot.pci_devices["0000:3b:00.0"].acpi_path is None


def test_only_disks_are_saved_from_the_block_devices(tmp_path: Path, h30: dict[str, Any]) -> None:
    disks = {path for path in h30["links"] if path.startswith("class/block/")}
    for name in ("sda1", "nvme0n1p1", "zd0", "dm-0", "sr0"):
        h30["links"][f"class/block/{name}"] = f"devices/virtual/block/{name}"
    build_machine(tmp_path, h30)
    assert {path for path in read_capture(tmp_path).links if path.startswith("class/block/")} == disks


def test_each_device_is_opened_for_reading_and_closed(
    tmp_path: Path, h30: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = set()

    def send(fd: int, cdb: bytes, **lengths: int) -> bytes:
        opened.add(fd)
        assert fcntl.fcntl(fd, fcntl.F_GETFL) & (os.O_ACCMODE | os.O_NONBLOCK) == os.O_RDONLY | os.O_NONBLOCK
        return send_command(fd, cdb, **lengths)

    monkeypatch.setattr(read, "send_command", send)
    build_machine(tmp_path, h30)
    del h30["pages"][HBA]["0x02"]
    read_capture(tmp_path)
    assert opened
    for fd in opened:
        with pytest.raises(OSError) as error:
            os.fstat(fd)
        assert error.value.errno == errno.EBADF


def test_the_devices_are_read_at_the_same_time(
    tmp_path: Path, h30: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    both_devices = threading.Barrier(2, timeout=5)

    def send(fd: int, cdb: bytes, **lengths: int) -> bytes:
        both_devices.wait()
        return send_command(fd, cdb, **lengths)

    monkeypatch.setattr(read, "send_command", send)
    build_machine(tmp_path, h30)
    assert set(read_capture(tmp_path).pages) == {HBA, SES}


def test_the_devices_have_the_order_of_the_kernel_when_the_first_one_answers_last(
    tmp_path: Path, h30: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    build_machine(tmp_path, h30)
    listed = os.listdir(tmp_path / "sys/class/enclosure")
    first = next((tmp_path / "sys/bus/scsi/devices" / listed[0] / "scsi_generic").iterdir()).name
    other_is_done = threading.Event()

    def read_device(path: Path) -> dict[int, bytes]:
        if path.name == first:
            assert other_is_done.wait(timeout=5)
        else:
            other_is_done.set()
        return {}

    monkeypatch.setattr("truenas_pyenclosure.snapshot.take.read_device", read_device)
    assert len(listed) == 2
    assert list(read_capture(tmp_path).pages) == listed


def test_each_file_of_sysfs_is_closed(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("1\n")
    (tmp_path / "directory").mkdir()
    sysfs = SysfsReader(tmp_path)
    before = os.listdir("/dev/fd")
    assert sysfs.read("file")
    assert not sysfs.read("directory")
    assert len(os.listdir("/dev/fd")) == len(before)
    assert (sysfs.files, sysfs.problems) == ({"file": "1\n"}, ["directory: Is a directory"])


def test_the_light_of_a_slot_is_not_read(tmp_path: Path, h30: dict[str, Any]) -> None:
    build_machine(tmp_path, h30)
    assert any(path.endswith("/locate") for path in h30["files"])
    assert not any(path.endswith("/locate") for path in read_capture(tmp_path).files)


def test_a_machine_without_enclosures(tmp_path: Path) -> None:
    snapshot = parse_capture(read_capture(tmp_path))
    assert (snapshot.product_name, snapshot.devices, snapshot.problems) == ("", (), ())


@pytest.mark.parametrize(
    ("page", "contents", "problem"),
    [
        ("0x00", None, "the device refused the command"),
        ("0x02", None, "the device refused the command"),
        ("0x00", "0000", "SES page 0x00"),
        ("0x02", "02000004ffff", "SES page 0x02"),
    ],
)
def test_a_broken_device_does_not_hide_the_others(
    take: Callable[[], Snapshot], h30: dict[str, Any], page: str, contents: str | None, problem: str
) -> None:
    if contents is None:
        del h30["pages"][HBA][page]
    else:
        h30["pages"][HBA][page] = contents
    snapshot = take()
    assert [device.address for device in snapshot.devices] == [SES]
    assert len(snapshot.problems) == 1
    assert snapshot.problems[0].startswith(f"{HBA}: {problem}")


def test_a_device_without_a_file_in_dev_does_not_hide_the_others(tmp_path: Path, h30: dict[str, Any]) -> None:
    build_machine(tmp_path, h30)
    generic = next((tmp_path / "sys/bus/scsi/devices" / HBA / "scsi_generic").iterdir()).name
    (tmp_path / "dev" / generic).unlink()
    snapshot = parse_capture(read_capture(tmp_path))
    assert [device.address for device in snapshot.devices] == [SES]
    assert len(snapshot.problems) == 1
    assert snapshot.problems[0].startswith(f"{HBA}: [Errno 2]")


def test_a_device_without_an_sg_name_does_not_hide_the_others(
    take: Callable[[], Snapshot], h30: dict[str, Any]
) -> None:
    for path, target in tuple(h30["links"].items()):
        if path.startswith("class/scsi_generic/") and f"/{HBA}/" in target:
            del h30["links"][path]
    snapshot = take()
    assert [device.address for device in snapshot.devices] == [SES]
    assert snapshot.problems == (f"{HBA}: there is no sg device",)


def test_a_path_that_cannot_be_read_is_a_problem_and_does_not_stop_the_reader(
    tmp_path: Path, h30: dict[str, Any]
) -> None:
    build_machine(tmp_path, h30)
    sysfs = tmp_path / "sys"
    (sysfs / "class/dmi/id/bios_version").unlink()
    (sysfs / "class/dmi/id/bios_version").mkdir()
    (sysfs / "class/block/sdzz").mkdir()
    shutil.rmtree(sysfs / "bus/pci/slots")
    (sysfs / "bus/pci/slots").touch()
    (sysfs / "class/enclosure/9:0:0:0/SLOT 1").mkdir(parents=True)
    (sysfs / "class/enclosure/9:0:0:0/SLOT 1/slot").write_text("1\n")
    snapshot = parse_capture(read_capture(tmp_path))
    assert [problem.partition(":")[0] for problem in snapshot.problems] == [
        "class/dmi/id/bios_version",
        "class/block/sdzz",
        "bus/pci/slots",
        "class/enclosure/9",
        "9",
    ]
    assert (snapshot.bios_version, snapshot.pci_slots, len(snapshot.devices)) == ("", {}, 2)


def test_text_that_is_not_utf_8_does_not_stop_the_reader(tmp_path: Path, h30: dict[str, Any]) -> None:
    build_machine(tmp_path, h30)
    (tmp_path / "sys/bus/scsi/devices" / HBA / "rev").write_bytes(b"\xff 1 \n")
    devices = {device.address: device for device in parse_capture(read_capture(tmp_path)).devices}
    assert devices[HBA].revision == "\udcff1"


def test_two_drives_with_one_slot_number_are_a_problem(h30: dict[str, Any]) -> None:
    prefix = f"class/enclosure/{HBA}/"
    first, second = sorted(path for path in h30["links"] if path.startswith(prefix))[:2]
    slots = [int(h30["files"][path.removesuffix("device") + "slot"]) for path in (first, second)]
    before = parse_capture(capture_from_json(json.dumps(h30)))
    h30["files"][second.removesuffix("device") + "slot"] = f"{slots[0]}\n"
    after = parse_capture(capture_from_json(json.dumps(h30)))
    drives = [next(device for device in state.devices if device.address == HBA).drives for state in (before, after)]
    names = sorted(str(drives[0][slot]) for slot in slots)
    assert drives[1][slots[0]] is None
    assert after.problems == (f"{HBA}: slot {slots[0]} has more than one drive: {', '.join(names)}",)


def test_the_first_disk_of_an_nvme_controller_is_the_drive() -> None:
    controller = "devices/pci0000:00/0000:00:01.0/nvme/nvme1"
    disks = {name: f"{controller}/{name}" for name in ("nvme1n10", "nvme1n2", "nvme1n3")}
    assert parse.drives_by_device(disks) == {controller: "nvme1n2"}


def test_a_pci_device_that_went_away_during_the_read_is_left_out(h30: dict[str, Any]) -> None:
    before = parse_capture(capture_from_json(json.dumps(h30))).pci_devices
    gone, half_gone = tuple(before)[:2]
    del h30["files"][f"bus/pci/devices/{gone}/vendor"], h30["files"][f"bus/pci/devices/{half_gone}/device"]
    after = parse_capture(capture_from_json(json.dumps(h30))).pci_devices
    assert after == {address: device for address, device in before.items() if address not in (gone, half_gone)}


def test_a_saved_capture_is_the_same_when_it_is_loaded(tmp_path: Path, h30: dict[str, Any]) -> None:
    del h30["pages"][HBA]["0x01"]
    h30["files"]["class/dmi/id/product_name"] = "TRUENAS-H30-\udcff\n"
    capture = capture_from_json(json.dumps(h30))
    capture = replace(capture, problems=(f"{HBA}: page 0x01 is missing",))
    file = tmp_path / "h30.json"
    file.write_text(capture_to_json(capture))
    assert capture_from_json(file.read_text()) == capture


def test_a_capture_with_a_different_format_is_refused(h30: dict[str, Any]) -> None:
    assert store.FORMAT == tool.FORMAT
    with pytest.raises(ValueError, match="format 2"):
        capture_from_json(json.dumps(h30 | {"format": 2}))


def test_the_problems_of_a_capture_are_in_the_snapshot() -> None:
    capture = Capture(files={}, links={}, pages={}, problems=("something is wrong",))
    assert parse_capture(capture).problems == ("something is wrong",)


@pytest.mark.parametrize("name", ("h30", "v260"))
def test_the_order_of_two_directories_with_one_number_does_not_matter(name: str) -> None:
    capture = capture_from_json((Path(__file__).parent / "captures" / f"{name}.json").read_text())
    turned = replace(capture, files=dict(reversed(tuple(capture.files.items()))))
    expected = {device.address: device.directories for device in parse_capture(capture).devices}
    assert {device.address: device.directories for device in parse_capture(turned).devices} == expected


def test_a_slot_whose_directory_is_not_certain_has_no_directory(h30: dict[str, Any]) -> None:
    h30["files"][f"class/enclosure/{HBA}/a different name/slot"] = "4\n"
    (hba,) = (device for device in parse_capture(capture_from_json(json.dumps(h30))).devices if device.address == HBA)
    assert 4 not in hba.directories
    assert set(hba.drives) - set(hba.directories) == {4}


@pytest.fixture
def nvme(tmp_path: Path) -> Callable[..., None]:
    """Add an NVMe controller to a machine."""

    def add(name: str, serial: str, transport: str = "rdma", disk: str | None = None) -> None:
        directory = tmp_path / "sys/devices/ctl" / name
        disk = f"{name}n1" if disk is None else disk
        (directory / disk).mkdir(parents=True)
        (directory / "serial").write_text(f"{serial}  \n")
        (directory / "transport").write_text(f"{transport}\n")
        for path, target in ((f"class/nvme/{name}", directory), (f"class/block/{disk}", directory / disk)):
            link = tmp_path / "sys" / path
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(os.path.relpath(target, link.parent))

    return add


def test_only_drives_on_rdma_are_found_by_their_serial_number(tmp_path: Path, nvme: Callable[..., None]) -> None:
    assert rdma_drives(tmp_path) == {}
    nvme("nvme0", "LOCAL", transport="pcie")
    nvme("nvme1", "")
    nvme("nvme2", "S2")
    nvme("nvme10", "S10")
    nvme("nvme3", "S3", disk="nvme3n2")
    assert rdma_drives(tmp_path) == {"S2": "nvme2n1", "S10": "nvme10n1", "S3": None}


def test_a_disk_of_another_controller_is_not_the_drive(tmp_path: Path, nvme: Callable[..., None]) -> None:
    """With NVMe multipath the number in the name of a disk is not the number of its controller."""
    nvme("nvme2", "S2", disk="nvme5n1")
    nvme("nvme5", "S5", disk="nvme2n1")
    assert rdma_drives(tmp_path) == {"S2": None, "S5": None}


def test_a_drive_that_cannot_be_read_is_an_error(
    tmp_path: Path, nvme: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    nvme("nvme2", "S2")
    (tmp_path / "sys/devices/ctl/nvme2/serial").unlink()
    (tmp_path / "sys/devices/ctl/nvme2/serial").mkdir()
    with pytest.raises(OSError, match="class/nvme/nvme2/serial"):
        rdma_drives(tmp_path)
