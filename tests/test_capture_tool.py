from __future__ import annotations

import ctypes
import fcntl
import json
import os
from pathlib import Path
import subprocess

import pytest

from tests.fake_shelf import FIRST, PASSWORD, SECOND, USER, Network, read_documents
from tools.capture import ALLOCATION_LENGTH, JBOF_DOCUMENTS, JBOF_MANAGERS, SgIoHdr, main, take_capture
from truenas_pyenclosure.jbof import open_jbof
from truenas_pyenclosure.jbof.es24n.documents import CHASSIS, DOCUMENTS, ROOT

ENCLOSURE = "devices/pci0000:00/0000:00:01.0/host0/target0:0:8/0:0:8:0"
DISK = "devices/pci0000:00/0000:00:01.0/host0/target0:0:1/0:0:1:0"
NVME = "devices/pci0000:80/0000:80:01.0/nvme/nvme0"
ILLEGAL_REQUEST = bytes.fromhex("720524000000000000")
UNIT_ATTENTION = bytes.fromhex("700006000000000a00000000290000000000")
ANSWER = [{"id": "5000000000000001", "model": "M60"}]


class FakeSystem:
    """Takes the place of sysfs, of the ioctls of /dev/sgN and of midclt."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.pages: dict[tuple[str, int], bytes] = {}
        self.attention: set[str] = set()
        self.commands: list[bytes] = []
        self.answer = json.dumps(ANSWER)
        self.jbofs: list[dict[str, str | None]] = []

    def write(self, path: str, text: str) -> None:
        full_path = self.root / path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(text)

    def link(self, path: str, target: str) -> None:
        full_path = self.root / "sys" / path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.symlink_to(os.path.relpath(self.root / "sys" / target, full_path.parent))

    def add_ses_device(self, name: str, sg: str, device: str) -> None:
        for file, text in (("type", "13\n"), ("vendor", "ECStream\n"), ("model", "4024Sp\n"), ("rev", "0001\n")):
            self.write(f"sys/{device}/{file}", text)
        (self.root / "sys" / device / "scsi_generic" / sg).mkdir(parents=True)
        self.link(f"bus/scsi/devices/{name}", device)
        self.link(f"class/scsi_generic/{sg}", f"{device}/scsi_generic/{sg}")
        self.write(f"dev/{sg}", "")
        for page in (0x00, 0x01, 0x02, 0x07, 0x0A):
            self.pages[sg, page] = bytes((page, 0, 0, 1, 0xAB))

    def ioctl(self, fd: int, number: int, header: SgIoHdr) -> int:
        assert number == 0x2285
        sg = next(path.name for path in (self.root / "dev").iterdir() if os.path.samestat(path.stat(), os.fstat(fd)))
        command = ctypes.string_at(header.cmdp, header.cmd_len)
        self.commands.append(command)
        data = self.pages.get((sg, command[2]))
        sense = b""
        if sg in self.attention:
            self.attention.remove(sg)
            sense = UNIT_ATTENTION
        elif data is None:
            sense = ILLEGAL_REQUEST
        header.sb_len_wr = len(sense)
        header.status = 2 if sense else 0
        header.info = 1 if sense else 0
        if sense:
            ctypes.memmove(header.sbp, sense, len(sense))
        elif data is not None:
            ctypes.memmove(header.dxferp, data, len(data))
            header.resid = header.dxfer_len - len(data)
        return 0

    def run(self, command: tuple[str, ...], **kwargs: object) -> subprocess.CompletedProcess[str]:
        answers = {"enclosure2.query": self.answer, "jbof.query": json.dumps(self.jbofs)}
        assert command[:2] == ("midclt", "call")
        if not self.answer:
            raise subprocess.CalledProcessError(1, command, stderr="no middleware\n")
        return subprocess.CompletedProcess(command, 0, stdout=answers[command[2]], stderr="")


@pytest.fixture
def system(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeSystem:
    fake = FakeSystem(tmp_path)
    monkeypatch.setattr(fcntl, "ioctl", fake.ioctl)
    monkeypatch.setattr(subprocess, "run", fake.run)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    fake.write("etc/version", "25.10.1\n")
    fake.write("sys/class/dmi/id/product_name", "TRUENAS-M60-S\n")
    fake.add_ses_device("0:0:8:0", "sg8", ENCLOSURE)
    enclosure = f"{ENCLOSURE}/enclosure/0:0:8:0"
    fake.write(f"sys/{enclosure}/id", "0x5000000000000001\n")
    for slot, name in ((1, "slot00       "), (2, "Disk #01")):
        fake.write(f"sys/{enclosure}/{name}/slot", f"{slot}\n")
        fake.write(f"sys/{enclosure}/{name}/locate", "0\n")
    fake.link("class/enclosure/0:0:8:0", enclosure)
    fake.write(f"sys/{DISK}/type", "0\n")
    (tmp_path / "sys" / DISK / "block/sda/sda1").mkdir(parents=True)
    fake.link("bus/scsi/devices/0:0:1:0", DISK)
    fake.link("class/block/sda", f"{DISK}/block/sda")
    fake.link("class/block/sda1", f"{DISK}/block/sda/sda1")
    fake.link(f"{enclosure}/slot00       /device", DISK)
    return fake


def test_header_has_the_size_of_the_kernel_structure() -> None:
    assert ctypes.sizeof(SgIoHdr) == 88
    assert (SgIoHdr.dxferp.offset, SgIoHdr.status.offset, SgIoHdr.info.offset) == (16, 64, 80)


def test_slots_and_their_drives_are_saved(system: FakeSystem) -> None:
    capture = take_capture(system.root)
    slot = "class/enclosure/0:0:8:0/slot00       "
    assert capture["files"][f"{slot}/slot"] == "1\n"
    assert capture["files"][f"{slot}/locate"] == "0\n"
    assert capture["links"][f"{slot}/device"] == DISK
    assert capture["links"]["class/block/sda"] == f"{DISK}/block/sda"
    assert "class/enclosure/0:0:8:0/Disk #01/device" not in capture["links"]
    assert "class/block/sda1" not in capture["links"]
    assert capture["files"]["bus/scsi/devices/0:0:8:0/vendor"] == "ECStream\n"
    assert capture["links"]["class/scsi_generic/sg8"] == f"{ENCLOSURE}/scsi_generic/sg8"
    assert (capture["truenas_version"], capture["enclosure2_query"]) == ("25.10.1", ANSWER)


def test_pages_are_saved_before_and_after_the_answer(system: FakeSystem) -> None:
    capture = take_capture(system.root)
    assert capture["pages"] == {
        "0:0:8:0": {
            "0x00": "00000001ab",
            "0x01": "01000001ab",
            "0x02": "02000001ab",
            "0x07": "07000001ab",
            "0x0a": "0a000001ab",
        }
    }
    assert capture["status_after"] == {"0:0:8:0": {"0x02": "02000001ab"}}
    assert capture["problems"] == []


def test_only_the_read_command_is_sent(system: FakeSystem) -> None:
    take_capture(system.root)
    length = ALLOCATION_LENGTH.to_bytes(2)
    assert system.commands == [bytes((0x1C, 1, page)) + length + b"\0" for page in (0, 1, 2, 7, 10, 2)]


def test_a_refused_page_does_not_hide_the_others(system: FakeSystem) -> None:
    del system.pages["sg8", 0x01]
    capture = take_capture(system.root)
    assert list(capture["pages"]["0:0:8:0"]) == ["0x00", "0x02", "0x07", "0x0a"]
    assert len(capture["problems"]) == 1
    assert capture["problems"][0].startswith("0:0:8:0: page 0x01: status 0x02")
    assert ILLEGAL_REQUEST.hex() in capture["problems"][0]


def test_a_broken_enclosure_does_not_hide_the_others(system: FakeSystem) -> None:
    system.add_ses_device("0:0:9:0", "sg9", ENCLOSURE.replace("0:8", "0:9"))
    (system.root / "dev/sg9").unlink()
    capture = take_capture(system.root)
    assert capture["pages"]["0:0:9:0"] == {}
    assert len(capture["pages"]["0:0:8:0"]) == 5


def test_a_unit_attention_is_sent_again(system: FakeSystem) -> None:
    system.attention.add("sg8")
    capture = take_capture(system.root)
    assert capture["pages"]["0:0:8:0"]["0x00"] == "00000001ab"
    assert capture["problems"] == []


def test_a_wrong_page_is_saved_and_reported(system: FakeSystem) -> None:
    system.pages["sg8", 0x07] = b"\x02\0\0\0"
    capture = take_capture(system.root)
    assert capture["pages"]["0:0:8:0"]["0x07"] == "02000000"
    assert capture["problems"] == ["0:0:8:0: page 0x07: the device sent a different page"]


def test_nvme_pci_and_acpi_paths_are_saved(system: FakeSystem) -> None:
    (system.root / "sys" / NVME / "nvme0n1").mkdir(parents=True)
    system.link("class/block/nvme0n1", f"{NVME}/nvme0n1")
    system.link("class/nvme/nvme0", NVME)
    port = "devices/pci0000:80/0000:80:01.0"
    system.write(f"sys/{port}/vendor", "0x10b5\n")
    system.link("bus/pci/devices/0000:80:01.0", port)
    system.write("sys/bus/pci/slots/0-1/address", "0000:80:01\n")
    system.write("sys/devices/acpi/device:01/path", "\\_SB_.PC03.BR3A\n")
    system.link("devices/acpi/device:01/physical_node", port)
    system.link(f"{port}/firmware_node", "devices/acpi/device:01")
    system.link("bus/acpi/devices/device:01", "devices/acpi/device:01")
    capture = take_capture(system.root)
    assert capture["links"]["class/block/nvme0n1"] == f"{NVME}/nvme0n1"
    assert capture["links"]["bus/pci/devices/0000:80:01.0"] == port
    assert capture["files"]["bus/pci/devices/0000:80:01.0/vendor"] == "0x10b5\n"
    assert capture["files"]["bus/pci/devices/0000:80:01.0/firmware_node/path"] == "\\_SB_.PC03.BR3A\n"
    assert capture["files"]["bus/pci/slots/0-1/address"] == "0000:80:01\n"
    assert capture["files"]["bus/acpi/devices/device:01/path"] == "\\_SB_.PC03.BR3A\n"
    assert capture["links"]["bus/acpi/devices/device:01/physical_node"] == port


def test_private_values_are_left_out(system: FakeSystem) -> None:
    for path in ("class/dmi/id/product_serial", "class/dmi/id/product_uuid", f"{NVME}/address", f"{NVME}/serial"):
        system.write(f"sys/{path}", "PRIVATE\n")
    system.link("class/nvme/nvme0", NVME)
    assert "PRIVATE" not in json.dumps(take_capture(system.root))


def test_main_writes_the_file(system: FakeSystem, capsys: pytest.CaptureFixture[str]) -> None:
    output = system.root / "m60.json"
    assert main([str(output)], system.root) == 0
    assert json.loads(output.read_text())["enclosure2_query"] == ANSWER
    assert "Model: TRUENAS-M60-S\nSES device 0:0:8:0: pages 0x00 0x01" in capsys.readouterr().out


def test_main_saves_the_rest_when_middleware_does_not_answer(system: FakeSystem) -> None:
    system.answer = ""
    output = system.root / "m60.json"
    assert main([str(output)], system.root) == 1
    capture = json.loads(output.read_text())
    assert capture["problems"] == ["jbof.query: no middleware", "enclosure2.query: no middleware"]
    assert len(capture["pages"]["0:0:8:0"]) == 5


@pytest.fixture
def jbof(system: FakeSystem) -> dict[str, str | None]:
    row: dict[str, str | None] = {"uuid": "stored", "mgmt_username": USER, "mgmt_password": PASSWORD}
    row |= {"mgmt_ip1": FIRST, "mgmt_ip2": SECOND}
    system.jbofs.append(row)
    return row


def test_the_documents_of_a_jbof_are_the_ones_that_the_library_reads() -> None:
    assert JBOF_DOCUMENTS == {"root": ROOT, "chassis": CHASSIS} | dict(DOCUMENTS)


def test_a_jbof_is_saved_before_and_after_the_answer(
    system: FakeSystem, jbof: dict[str, str | None], network: Network
) -> None:
    iom = network.add(FIRST)
    capture = take_capture(system.root)
    documents = read_documents()
    assert capture["jbofs"] == capture["jbofs_after"] == {"stored": documents}
    assert iom.requests == [("GET", path, None) for path in (*JBOF_DOCUMENTS.values(), *documents["network"])] * 2
    assert capture["problems"] == []
    assert PASSWORD not in json.dumps(capture)


def test_the_network_ports_in_a_capture_are_the_ones_that_the_library_reads(network: Network) -> None:
    iom = network.add(FIRST)
    shelf = open_jbof((FIRST,), USER, PASSWORD)
    iom.requests.clear()
    shelf.management_addresses()
    shelf.ports()
    assert {path for _, path, _ in iom.requests} == set(read_documents()["network"])


@pytest.mark.parametrize("answer", ((500, b""), (200, b"{}"), (200, b"<html>")))
def test_a_jbof_is_saved_when_its_network_ports_cannot_be_read(
    answer: tuple[int, bytes], system: FakeSystem, jbof: dict[str, str | None], network: Network
) -> None:
    network.add(FIRST).answers[JBOF_MANAGERS] = answer
    capture = take_capture(system.root)
    documents = read_documents()
    del documents["network"]
    assert capture["jbofs"] == {"stored": documents}
    assert len(capture["problems"]) == 2
    assert all(problem.startswith("JBOF 1: mgmt_ip1: network ports: ") for problem in capture["problems"])


def test_the_second_address_of_a_jbof_is_used_when_the_first_one_is_dead(
    system: FakeSystem, jbof: dict[str, str | None], network: Network
) -> None:
    network.add(SECOND)
    assert take_capture(system.root)["jbofs"] == {"stored": read_documents()}
    jbof["mgmt_ip2"] = None
    capture = take_capture(system.root)
    assert capture["jbofs"] == {}
    assert all(problem.startswith("JBOF 1: mgmt_ip1: ConnectionRefused") for problem in capture["problems"])
    assert len(capture["problems"]) == 2


def test_the_serial_number_of_a_drive_on_rdma_is_saved(system: FakeSystem) -> None:
    for name, transport in (("nvme0", "pcie"), ("nvme1", "rdma")):
        system.write(f"sys/devices/{name}/transport", f"{transport}\n")
        system.write(f"sys/devices/{name}/serial", "SERIAL\n")
        system.link(f"class/nvme/{name}", f"devices/{name}")
    files = take_capture(system.root)["files"]
    assert files["class/nvme/nvme1/serial"] == "SERIAL\n"
    assert "class/nvme/nvme0/serial" not in files
