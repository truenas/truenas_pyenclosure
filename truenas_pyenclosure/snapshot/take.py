from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re

from truenas_pyenclosure.constants import SYSFS_FILE_LENGTH
from truenas_pyenclosure.errors import PageError
from truenas_pyenclosure.ses.read import read_pages
from truenas_pyenclosure.snapshot.parse import parse_capture, parse_rdma_drives
from truenas_pyenclosure.snapshot.types import Capture, Snapshot

__all__ = (
    "DISK_NAME",
    "DMI_FILES",
    "INQUIRY_FILES",
    "NVME_FILES",
    "PCI_FILES",
    "SysfsReader",
    "rdma_drives",
    "read_capture",
    "read_device",
    "read_devices",
    "read_nvme_controllers",
    "read_slots",
    "take_snapshot",
)

DISK_NAME = re.compile(r"sd[a-z]+|nvme\d+n\d+")
DMI_FILES = ("product_name", "product_version", "bios_version")
INQUIRY_FILES = ("vendor", "model", "rev")
NVME_FILES = ("transport", "serial")
PCI_FILES = ("vendor", "device", "firmware_node/path")


class SysfsReader:
    """Copies files and link targets out of sysfs. Each path is relative to the root of sysfs.

    A path that does not exist is not a problem, because a drive can go away at any time. Each other error is saved in
    `problems` and does not stop the reader.
    """

    def __init__(self, root: Path) -> None:
        self.root = os.path.realpath(root)
        self.files: dict[str, str] = {}
        self.links: dict[str, str] = {}
        self.problems: list[str] = []

    def names(self, path: str) -> list[str]:
        try:
            return os.listdir(f"{self.root}/{path}")
        except FileNotFoundError:
            return []
        except OSError as error:
            self.problems.append(f"{path}: {error.strerror}")
            return []

    def read(self, path: str) -> bool:
        """Save the text of a file and tell if the file exists.

        This does not use `Path.read_bytes`, which is much slower. A system can have more than 1,000 of these files.
        """
        try:
            fd = os.open(f"{self.root}/{path}", os.O_RDONLY)
            try:
                data = os.read(fd, SYSFS_FILE_LENGTH)
            finally:
                os.close(fd)
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError as error:
            self.problems.append(f"{path}: {error.strerror}")
            return False
        self.files[path] = data.decode(errors="surrogateescape")
        return True

    def follow(self, path: str, directory: str | None = None) -> bool:
        """Save the target of a link and tell if the link exists.

        The kernel writes the target relative to the directory of the link. Give the real `directory` when `path` goes
        through another link. This is much faster than `os.path.realpath`, which looks at each directory in the target,
        and a system can have more than 1,000 drives.
        """
        try:
            target = os.readlink(f"{self.root}/{path}")
        except FileNotFoundError:
            return False
        except OSError as error:
            self.problems.append(f"{path}: {error.strerror}")
            return False
        self.links[path] = os.path.normpath(f"{directory or os.path.dirname(path)}/{target}")
        return True


def read_slots(sysfs: SysfsReader, enclosure: str) -> None:
    """Save the number and the drive of each slot.

    The `locate` file is left out on purpose. The kernel sends a command to the enclosure each time that somebody reads
    it, and SES page 0x02 already has the state of each light.
    """
    path = f"class/enclosure/{enclosure}"
    if not sysfs.follow(path):
        return
    for component in sysfs.names(path):
        if sysfs.read(f"{path}/{component}/slot"):
            sysfs.follow(f"{path}/{component}/device", f"{sysfs.links[path]}/{component}")


def read_device(path: Path) -> dict[int, bytes]:
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        return read_pages(fd)
    finally:
        os.close(fd)


def read_devices(paths: Mapping[str, Path], problems: list[str]) -> dict[str, dict[int, bytes]]:
    """Return the pages of each device in `paths` by its SCSI address.

    The devices are read at the same time, because almost all of the time goes into waiting for their answers. The
    result has the order of `paths` and not the order of the answers, because the order in which the kernel lists the
    devices decides which one is first on some platforms.
    """
    pages = {}
    with ThreadPoolExecutor() as executor:
        answers = {address: executor.submit(read_device, path) for address, path in paths.items()}
    for address, answer in answers.items():
        try:
            pages[address] = answer.result()
        except (OSError, PageError) as error:
            problems.append(f"{address}: {error}")
    return pages


def read_capture(root: Path = Path("/")) -> Capture:
    """Read this machine. A device that cannot be read is in `problems` and has no pages.

    This function gives no meaning to what it reads. `parse_capture` does that, so a saved capture tests the same code.
    """
    sysfs = SysfsReader(root / "sys")
    devices: dict[str, Path] = {}
    for name in DMI_FILES:
        sysfs.read(f"class/dmi/id/{name}")
    for name in sysfs.names("class/block"):
        if DISK_NAME.fullmatch(name):
            sysfs.follow(f"class/block/{name}")
    for name in sysfs.names("bus/pci/slots"):
        sysfs.read(f"bus/pci/slots/{name}/address")
    for address in sysfs.names("bus/pci/devices"):
        sysfs.follow(f"bus/pci/devices/{address}")
        for name in PCI_FILES:
            sysfs.read(f"bus/pci/devices/{address}/{name}")
    for address in sysfs.names("class/enclosure"):
        device = f"bus/scsi/devices/{address}"
        for name in INQUIRY_FILES:
            sysfs.read(f"{device}/{name}")
        read_slots(sysfs, address)
        generic = sysfs.names(f"{device}/scsi_generic")
        if not (generic and sysfs.follow(device) and sysfs.follow(f"class/scsi_generic/{generic[0]}")):
            sysfs.problems.append(f"{address}: there is no sg device")
            continue
        devices[address] = root / "dev" / generic[0]
    pages = read_devices(devices, sysfs.problems)
    return Capture(files=sysfs.files, links=sysfs.links, pages=pages, problems=tuple(sysfs.problems))


def take_snapshot() -> Snapshot:
    """Read this machine and return what it has. This needs root."""
    return parse_capture(read_capture())


def read_nvme_controllers(root: Path = Path("/")) -> Capture:
    """Read what `parse_rdma_drives` needs. `read_capture` does not read it, because only a JBOF needs it."""
    sysfs = SysfsReader(root / "sys")
    for name in sysfs.names("class/nvme"):
        sysfs.follow(f"class/nvme/{name}")
        for file in NVME_FILES:
            sysfs.read(f"class/nvme/{name}/{file}")
        sysfs.follow(f"class/block/{name}n1")
    return Capture(files=sysfs.files, links=sysfs.links, pages={}, problems=tuple(sysfs.problems))


def rdma_drives(root: Path = Path("/")) -> dict[str, str | None]:
    """Return the NVMe drives that this system reaches through RDMA by their serial number.

    Raise `OSError` when a file cannot be read, because a bay that is wrongly shown as empty is worse than an error.
    """
    capture = read_nvme_controllers(root)
    if capture.problems:
        raise OSError(", ".join(capture.problems))
    return parse_rdma_drives(capture)
