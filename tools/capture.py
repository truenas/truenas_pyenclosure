from __future__ import annotations

import argparse
from base64 import b64encode
import ctypes
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
from typing import Any, TypedDict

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
    "JBOF_DOCUMENTS",
    "JBOF_MANAGERS",
    "JBOF_TIMEOUT",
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
    "list_members",
    "main",
    "read_document",
    "read_jbofs",
    "read_network",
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
# From truenas_pyenclosure/jbof. This tool sends only GET requests to a JBOF.
JBOF_DOCUMENTS = {
    "root": "/redfish/v1",
    "chassis": "/redfish/v1/Chassis/2U24",
    "drives": "/redfish/v1/Chassis/2U24/Drives?$expand=*",
    "power": "/redfish/v1/Chassis/2U24/PowerSubsystem?$expand=*($levels=2)",
    "sensors": "/redfish/v1/Chassis/2U24/Sensors?$expand=*",
    "thermal": "/redfish/v1/Chassis/2U24/ThermalSubsystem?$expand=*($levels=2)",
}
JBOF_MANAGERS = "/redfish/v1/Managers"
JBOF_TIMEOUT = 10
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
    jbofs: dict[str, dict[str, Any]]
    jbofs_after: dict[str, dict[str, Any]]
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
        # A drive in a JBOF has no other sign of its bay than its serial number.
        if sysfs.files.get(f"class/nvme/{name}/transport", "").strip() == "rdma":
            sysfs.read(f"class/nvme/{name}", ("serial",))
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


def ask_middleware(method: str, problems: list[str]) -> Any:
    """Return what `method` says now, or `None` when middleware does not answer."""
    try:
        reply = subprocess.run(("midclt", "call", method), capture_output=True, check=True, text=True, timeout=300)
        return json.loads(reply.stdout)
    except subprocess.CalledProcessError as error:
        problems.append(f"{method}: {error.stderr.strip()}")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        problems.append(f"{method}: {error}")
    return None


def read_document(address: str, login: str, path: str) -> Any:
    """Read one document of a JBOF. Its certificate is not checked, because the JBOF made it itself."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    connection = http.client.HTTPSConnection(address, 443, timeout=JBOF_TIMEOUT, context=context)
    try:
        connection.request("GET", path, headers={"Authorization": f"Basic {b64encode(login.encode()).decode()}"})
        response = connection.getresponse()
        data = response.read()
    finally:
        connection.close()
    if response.status != http.client.OK:
        raise OSError(f"HTTP {response.status}")
    return json.loads(data)


def list_members(document: Any) -> list[str]:
    return [member["@odata.id"] for member in document["Members"]]


def read_network(address: str, login: str) -> dict[str, Any]:
    """Return the documents of the network ports of a JBOF by their paths."""
    documents = {JBOF_MANAGERS: read_document(address, login, JBOF_MANAGERS)}
    for manager in list_members(documents[JBOF_MANAGERS]):
        card = f"/redfish/v1/Chassis/{manager.rpartition('/')[2]}/NetworkAdapters/1"
        for path, end in (
            (f"{manager}/EthernetInterfaces", ""),
            (f"{card}/NetworkDeviceFunctions", "/EthernetInterfaces/1"),
        ):
            documents[path] = read_document(address, login, path)
            for member in list_members(documents[path]):
                documents[f"{member}{end}"] = read_document(address, login, f"{member}{end}")
    return documents


def read_jbofs(jbofs: list[dict[str, Any]], problems: list[str]) -> dict[str, dict[str, Any]]:
    """Return the documents of each JBOF by the UUID that middleware stored for it.

    The second address is only used when the first one does not give all documents.
    """
    result = {}
    for number, jbof in enumerate(jbofs, 1):
        login = f"{jbof['mgmt_username']}:{jbof['mgmt_password']}"
        for name in ("mgmt_ip1", "mgmt_ip2"):
            if not jbof[name]:
                continue
            try:
                documents = {
                    document: read_document(jbof[name], login, path) for document, path in JBOF_DOCUMENTS.items()
                }
            except (OSError, ValueError, http.client.HTTPException) as error:
                problems.append(f"JBOF {number}: {name}: {error!r}")
                continue
            try:
                documents["network"] = read_network(jbof[name], login)
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as error:
                problems.append(f"JBOF {number}: {name}: network ports: {error!r}")
            result[jbof["uuid"]] = documents
            break
    return result


def take_capture(root: Path) -> Capture:
    problems: list[str] = []
    sysfs = SysfsReader(root / "sys", problems)
    read_sysfs(sysfs)
    devices = read_ses_devices(sysfs)
    pages = {name: read_pages(root / "dev" / sg, name, PAGES, problems) for name, sg in devices.items()}
    shelves = ask_middleware("jbof.query", problems) or []
    jbofs = read_jbofs(shelves, problems)
    answer = ask_middleware("enclosure2.query", problems)
    # A fan or a sensor can change between the first read and the answer of middleware. With the status from before
    # and after the answer, a test can accept both values.
    status_after = {name: read_pages(root / "dev" / sg, name, (STATUS_PAGE,), problems) for name, sg in devices.items()}
    jbofs_after = read_jbofs(shelves, problems)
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
        "jbofs": jbofs,
        "jbofs_after": jbofs_after,
        "enclosure2_query": answer,
    }


def main(arguments: list[str] | None = None, root: Path = Path("/")) -> int:
    parser = argparse.ArgumentParser(
        description="Save what the enclosures of this TrueNAS system report and what enclosure2.query says. "
        "It only reads. The file has serial numbers, SAS addresses and labels, so do not make it public."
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
    print(f"JBOFs: {len(capture['jbofs'])}")
    print(f"enclosure2.query: {len(answer) if isinstance(answer, list) else 'no'} enclosures")
    for problem in capture["problems"]:
        print(f"Problem: {problem}")
    print(f"Wrote {output}")
    return 0 if isinstance(answer, list) else 1


if __name__ == "__main__":
    sys.exit(main())
