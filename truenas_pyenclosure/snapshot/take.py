from __future__ import annotations

import os
from pathlib import Path
import re

from truenas_pyenclosure.errors import PageError
from truenas_pyenclosure.ses.read import read_pages
from truenas_pyenclosure.snapshot.parse import parse_capture
from truenas_pyenclosure.snapshot.types import Capture, Snapshot

__all__ = (
    "DISK_NAME",
    "DMI_FILES",
    "INQUIRY_FILES",
    "PCI_FILES",
    "SysfsReader",
    "read_capture",
    "read_device",
    "read_slots",
    "take_snapshot",
)

DISK_NAME = re.compile(r"sd[a-z]+|nvme\d+n\d+")
DMI_FILES = ("product_name", "product_version", "bios_version")
INQUIRY_FILES = ("vendor", "model", "rev")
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
        """Save the text of a file and tell if the file exists."""
        try:
            data = Path(self.root, path).read_bytes()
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


def read_capture(root: Path = Path("/")) -> Capture:
    """Read this machine. A device that cannot be read is in `problems` and has no pages.

    This function gives no meaning to what it reads. `parse_capture` does that, so a saved capture tests the same code.
    """
    sysfs = SysfsReader(root / "sys")
    pages: dict[str, dict[int, bytes]] = {}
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
        try:
            pages[address] = read_device(root / "dev" / generic[0])
        except (OSError, PageError) as error:
            sysfs.problems.append(f"{address}: {error}")
    return Capture(files=sysfs.files, links=sysfs.links, pages=pages, problems=tuple(sysfs.problems))


def take_snapshot() -> Snapshot:
    """Read this machine and return what it has. This needs root."""
    return parse_capture(read_capture())
