from __future__ import annotations

import argparse
import ctypes
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import TypedDict

__all__ = (
    "ACPI_FILES",
    "ALLOCATION_LENGTH",
    "COMPONENT_FILES",
    "Capture",
    "DISK_NAME",
    "DMI_FILES",
    "ENCLOSURE_FILES",
    "FORMAT",
    "HOST_FILES",
    "NO_SENSE",
    "PAGES",
    "PCI_FILES",
    "RECEIVE_DIAGNOSTIC",
    "RECOVERED_ERROR",
    "SCSI_FILES",
    "SCSI_SENSE_BUFFERSIZE",
    "SG_DXFER_FROM_DEV",
    "SG_INFO_OK_MASK",
    "SG_IO",
    "STATUS_PAGE",
    "SenseError",
    "SgIoHdr",
    "SysfsReader",
    "TIMEOUT_MS",
    "TYPE_ENCLOSURE",
    "UNIT_ATTENTION",
    "ask_middleware",
    "main",
    "read_page",
    "read_pages",
    "read_ses_devices",
    "read_sysfs",
    "sense_key",
    "take_capture",
)

FORMAT = 1

# From include/scsi/sg.h, scsi_device.h, scsi_proto.h and scsi_sense.h of the kernel.
SG_IO = 0x2285
SG_DXFER_FROM_DEV = -3
SG_INFO_OK_MASK = 0x1
SCSI_SENSE_BUFFERSIZE = 96
RECEIVE_DIAGNOSTIC = 0x1C
NO_SENSE = 0x0
RECOVERED_ERROR = 0x1
UNIT_ATTENTION = 0x6
TYPE_ENCLOSURE = "13"

TIMEOUT_MS = 30000
# libsg3 asks for this length, so the capture has the same bytes that middleware gets today.
ALLOCATION_LENGTH = 64 * 1024 - 4
STATUS_PAGE = 0x02
PAGES = (0x00, 0x01, STATUS_PAGE, 0x07, 0x0A)

# Serial numbers, UUIDs and asset tags are left out because nothing needs them. The address of an NVMe controller is
# left out because it is an IP address when the controller is on the network.
DMI_FILES = (
    "bios_date",
    "bios_vendor",
    "bios_version",
    "board_name",
    "board_vendor",
    "board_version",
    "product_family",
    "product_name",
    "product_version",
    "sys_vendor",
)
ENCLOSURE_FILES = ("components", "id")
COMPONENT_FILES = ("locate", "slot", "type")
SCSI_FILES = ("model", "rev", "type", "vendor")
HOST_FILES = ("board_name", "proc_name", "version_fw")
PCI_FILES = ("class", "device", "firmware_node/path", "subsystem_device", "subsystem_vendor", "vendor")
ACPI_FILES = ("path",)
DISK_NAME = re.compile(r"sd[a-z]+|nvme\d+(c\d+)?n\d+")


class SgIoHdr(ctypes.Structure):
    """struct sg_io_hdr from include/scsi/sg.h."""

    _fields_ = (
        ("interface_id", ctypes.c_int),
        ("dxfer_direction", ctypes.c_int),
        ("cmd_len", ctypes.c_ubyte),
        ("mx_sb_len", ctypes.c_ubyte),
        ("iovec_count", ctypes.c_ushort),
        ("dxfer_len", ctypes.c_uint),
        ("dxferp", ctypes.c_void_p),
        ("cmdp", ctypes.c_void_p),
        ("sbp", ctypes.c_void_p),
        ("timeout", ctypes.c_uint),
        ("flags", ctypes.c_uint),
        ("pack_id", ctypes.c_int),
        ("usr_ptr", ctypes.c_void_p),
        ("status", ctypes.c_ubyte),
        ("masked_status", ctypes.c_ubyte),
        ("msg_status", ctypes.c_ubyte),
        ("sb_len_wr", ctypes.c_ubyte),
        ("host_status", ctypes.c_ushort),
        ("driver_status", ctypes.c_ushort),
        ("resid", ctypes.c_int),
        ("duration", ctypes.c_uint),
        ("info", ctypes.c_uint),
    )


class Capture(TypedDict):
    format: int
    truenas_version: str | None
    kernel: str
    problems: list[str]
    files: dict[str, str]
    links: dict[str, str]
    pages: dict[str, dict[str, str]]
    status_after: dict[str, dict[str, str]]
    enclosure2_query: object


class SenseError(OSError):
    """The device, the HBA or the driver refused a command."""


class SysfsReader:
    """Copies files and link targets out of sysfs. Each path is relative to the root of sysfs."""

    def __init__(self, root: Path, problems: list[str]) -> None:
        self.root = os.path.realpath(root)
        self.problems = problems
        self.files: dict[str, str] = {}
        self.links: dict[str, str] = {}

    def names(self, path: str) -> list[str]:
        """Return the names in a directory in the order of the kernel.

        middleware uses this order when two slots of an enclosure have the same number.
        """
        try:
            with os.scandir(f"{self.root}/{path}") as entries:
                return [entry.name for entry in entries]
        except FileNotFoundError:
            return []

    def read(self, directory: str, names: tuple[str, ...]) -> None:
        for name in names:
            path = f"{directory}/{name}"
            try:
                data = Path(self.root, path).read_bytes()
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as error:
                self.problems.append(f"{path}: {error.strerror}")
                continue
            self.files[path] = data.decode(errors="surrogateescape")

    def follow(self, path: str) -> bool:
        """Save the target of a link and tell if the link exists."""
        full_path = f"{self.root}/{path}"
        if not os.path.exists(full_path):
            return False
        self.links[path] = os.path.relpath(os.path.realpath(full_path), self.root)
        return True


def read_sysfs(sysfs: SysfsReader) -> None:
    sysfs.read("class/dmi/id", DMI_FILES)
    for name in sysfs.names("class/scsi_host"):
        sysfs.read(f"class/scsi_host/{name}", HOST_FILES)
    for name in sysfs.names("class/enclosure"):
        enclosure = f"class/enclosure/{name}"
        sysfs.follow(enclosure)
        sysfs.read(enclosure, ENCLOSURE_FILES)
        for component in sysfs.names(enclosure):
            path = f"{enclosure}/{component}"
            if os.path.exists(f"{sysfs.root}/{path}/slot"):
                sysfs.read(path, COMPONENT_FILES)
                sysfs.follow(f"{path}/device")
    for name in sysfs.names("class/block"):
        if DISK_NAME.fullmatch(name):
            sysfs.follow(f"class/block/{name}")
    for name in sysfs.names("class/nvme"):
        sysfs.follow(f"class/nvme/{name}")
        sysfs.read(f"class/nvme/{name}", ("transport",))
    for name in sysfs.names("bus/pci/slots"):
        sysfs.read(f"bus/pci/slots/{name}", ("address",))
    for name in sysfs.names("bus/pci/devices"):
        sysfs.follow(f"bus/pci/devices/{name}")
        sysfs.read(f"bus/pci/devices/{name}", PCI_FILES)
    for name in sysfs.names("bus/acpi/devices"):
        if sysfs.follow(f"bus/acpi/devices/{name}/physical_node"):
            sysfs.read(f"bus/acpi/devices/{name}", ACPI_FILES)


def read_ses_devices(sysfs: SysfsReader) -> dict[str, str]:
    """Return the sg name of each SES device, also of a device that the ses driver of the kernel did not accept."""
    devices = {}
    enclosures = sysfs.names("class/enclosure")
    for name in sysfs.names("bus/scsi/devices"):
        path = f"bus/scsi/devices/{name}"
        try:
            is_ses = Path(sysfs.root, path, "type").read_text().strip() == TYPE_ENCLOSURE
        except OSError:
            continue
        if not is_ses and name not in enclosures:
            continue
        sysfs.follow(path)
        sysfs.read(path, SCSI_FILES)
        if generic := sysfs.names(f"{path}/scsi_generic"):
            sysfs.follow(f"class/scsi_generic/{generic[0]}")
            devices[name] = generic[0]
        else:
            sysfs.problems.append(f"{name}: no sg device")
    return devices


def sense_key(sense: bytes) -> int | None:
    if len(sense) > 2 and sense[0] & 0x7F in (0x70, 0x71):
        return sense[2] & 0x0F
    if len(sense) > 1 and sense[0] & 0x7F in (0x72, 0x73):
        return sense[1] & 0x0F
    return None


def read_page(fd: int, page: int) -> bytes:
    """Read one diagnostic page. The command only reads and does not change the enclosure."""
    command = ctypes.create_string_buffer(
        bytes((RECEIVE_DIAGNOSTIC, 1, page, ALLOCATION_LENGTH >> 8, ALLOCATION_LENGTH & 0xFF, 0)), 6
    )
    sense = ctypes.create_string_buffer(SCSI_SENSE_BUFFERSIZE)
    data = ctypes.create_string_buffer(ALLOCATION_LENGTH)
    header = SgIoHdr(
        interface_id=ord("S"),
        dxfer_direction=SG_DXFER_FROM_DEV,
        cmd_len=len(command),
        mx_sb_len=SCSI_SENSE_BUFFERSIZE,
        dxfer_len=ALLOCATION_LENGTH,
        dxferp=ctypes.addressof(data),
        cmdp=ctypes.addressof(command),
        sbp=ctypes.addressof(sense),
        timeout=TIMEOUT_MS,
    )
    fcntl.ioctl(fd, SG_IO, header)
    if sense_key(sense.raw[: header.sb_len_wr]) == UNIT_ATTENTION:
        fcntl.ioctl(fd, SG_IO, header)
    written = sense.raw[: header.sb_len_wr]
    if header.info & SG_INFO_OK_MASK and (header.host_status or sense_key(written) not in (NO_SENSE, RECOVERED_ERROR)):
        raise SenseError(
            f"status {header.status:#04x}, host status {header.host_status:#x}, driver status "
            f"{header.driver_status:#x}, sense {written.hex()}"
        )
    return data.raw[: ALLOCATION_LENGTH - header.resid]


def read_pages(path: Path, name: str, pages: tuple[int, ...], problems: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as error:
        problems.append(f"{name}: {error}")
        return result
    try:
        for page in pages:
            try:
                data = read_page(fd, page)
            except OSError as error:
                problems.append(f"{name}: page {page:#04x}: {error}")
                continue
            if data[:1] != bytes((page,)):
                problems.append(f"{name}: page {page:#04x}: the device sent a different page")
            result[f"{page:#04x}"] = data.hex()
    finally:
        os.close(fd)
    return result


def ask_middleware(problems: list[str]) -> object:
    """Return what `enclosure2.query` says now, or `None` when middleware does not answer."""
    try:
        reply = subprocess.run(
            ("midclt", "call", "enclosure2.query"), capture_output=True, check=True, text=True, timeout=300
        )
        return json.loads(reply.stdout)
    except subprocess.CalledProcessError as error:
        problems.append(f"enclosure2.query: {error.stderr.strip()}")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        problems.append(f"enclosure2.query: {error}")
    return None


def take_capture(root: Path) -> Capture:
    problems: list[str] = []
    sysfs = SysfsReader(root / "sys", problems)
    read_sysfs(sysfs)
    devices = read_ses_devices(sysfs)
    pages = {name: read_pages(root / "dev" / sg, name, PAGES, problems) for name, sg in devices.items()}
    answer = ask_middleware(problems)
    # A fan or a sensor can change between the first read and the answer of middleware. With the status from before
    # and after the answer, a test can accept both values.
    status_after = {name: read_pages(root / "dev" / sg, name, (STATUS_PAGE,), problems) for name, sg in devices.items()}
    try:
        version = (root / "etc/version").read_text().strip()
    except OSError:
        version = None
    return {
        "format": FORMAT,
        "truenas_version": version,
        "kernel": os.uname().release,
        "problems": problems,
        "files": sysfs.files,
        "links": sysfs.links,
        "pages": pages,
        "status_after": status_after,
        "enclosure2_query": answer,
    }


def main(arguments: list[str] | None = None, root: Path = Path("/")) -> int:
    parser = argparse.ArgumentParser(
        description="Save what the enclosures of this TrueNAS system report and what enclosure2.query says. "
        "It only reads. The file has SAS addresses and labels, so do not make it public."
    )
    parser.add_argument("output", type=Path, help="the JSON file to write, for example m60.json")
    output: Path = parser.parse_args(arguments).output
    if os.geteuid() != 0:
        print("Run this as root.", file=sys.stderr)
        return 1

    capture = take_capture(root)
    output.write_text(json.dumps(capture, indent=1) + "\n")

    answer = capture["enclosure2_query"]
    print(f"Model: {capture['files'].get('class/dmi/id/product_name', 'unknown').strip()}")
    for name, saved in capture["pages"].items():
        print(f"SES device {name}: pages {' '.join(saved) or 'none'}")
    print(f"enclosure2.query: {len(answer) if isinstance(answer, list) else 'no'} enclosures")
    for problem in capture["problems"]:
        print(f"Problem: {problem}")
    print(f"Wrote {output}")
    return 0 if isinstance(answer, list) else 1


if __name__ == "__main__":
    sys.exit(main())
