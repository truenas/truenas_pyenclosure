from __future__ import annotations

from collections.abc import Mapping
import re

from truenas_pyenclosure.platforms.types import AcpiBays, NvmeBays, PciSlotBays, SwitchPortBays
from truenas_pyenclosure.snapshot.parse import drives_by_device
from truenas_pyenclosure.snapshot.types import Snapshot

__all__ = (
    "NVME_CONTROLLER",
    "acpi_drives",
    "directories_at",
    "drives_in_bays",
    "first_drive_below",
    "nvme_drives",
    "pci_slot_drives",
    "switch_port_drives",
)

# The directory of an NVMe controller in /sys is below its PCI address. The group leaves out the function number, as in
# the address of a PCI slot.
NVME_CONTROLLER = re.compile(r"/([^/.]+)\.\d/nvme/nvme\d+$")


def nvme_drives(snapshot: Snapshot, below: tuple[str, ...] = ("",)) -> dict[str, str]:
    """Return the drive of each NVMe controller by its directory in `/sys`, in the order of the directories."""
    drives = drives_by_device(snapshot.disks)
    return {path: drives[path] for path in sorted(drives) if path.startswith(below) and NVME_CONTROLLER.search(path)}


def directories_at(snapshot: Snapshot, acpi_path: str) -> tuple[str, ...]:
    """Return the start of the path of everything below the PCI device with this ACPI path."""
    return tuple(f"{device.path}/" for device in snapshot.pci_devices.values() if device.acpi_path == acpi_path)


def first_drive_below(directories: tuple[str, ...], drives: Mapping[str, str]) -> str | None:
    return next((drive for path, drive in drives.items() if path.startswith(directories)), None)


def pci_slot_drives(group: PciSlotBays, snapshot: Snapshot, model: str, problems: list[str]) -> dict[int, str | None]:
    """Return the drive in the PCI slot of each bay.

    A PCI slot that does not exist is an empty bay. An M30 and an M50 without rear drives do not have the slots.

    When the BIOS gives one number to several slots, the kernel adds -1, -2 and so on to the names of the later ones, in
    `drivers/pci/slot.c`. On an R60 with BIOS R19_F35, slot 9 is a network card and slot 9-1 is a bay.

    When more than one of them has a drive, `enclosure2.query` shows the drive of the slot that the kernel lists last.
    """
    below = ("",) if group.below is None else directories_at(snapshot, group.below)
    drives = {
        match[1]: drive
        for path, drive in nvme_drives(snapshot, below).items()
        if (match := NVME_CONTROLLER.search(path))
    }
    found: dict[int, str | None] = {}
    for number, slot in group.slots.items():
        in_slot = [
            drives[address]
            for name, address in snapshot.pci_slots.items()
            if slot in (name, name.partition("-")[0]) and address in drives
        ]
        if len(in_slot) > 1:
            problems.append(f"{model}: the drives {' and '.join(sorted(in_slot))} can both be in bay {number}")
        found[number] = in_slot[-1] if in_slot else None
    return found


def acpi_drives(group: AcpiBays, snapshot: Snapshot) -> dict[int, str | None]:
    """Return the first drive below the PCI device of each bay.

    `enclosure2.query` looks at the ACPI paths in their order and stops at the first one that has no PCI device. It
    shows each bay after that one as empty.
    """
    drives = nvme_drives(snapshot)
    found: dict[int, str | None] = dict.fromkeys(group.slots)
    for path, number in sorted((path, number) for number, path in group.slots.items()):
        if not (directories := directories_at(snapshot, path)):
            break
        found[number] = first_drive_below(directories, drives)
    return found


def switch_port_drives(group: SwitchPortBays, snapshot: Snapshot) -> dict[int, str | None]:
    """Return the drive below the switch port of each bay. A port that does not exist is an empty bay."""
    drives = nvme_drives(snapshot)
    roots = directories_at(snapshot, group.below)
    switches = {
        device.path
        for device in snapshot.pci_devices.values()
        if (device.vendor, device.device) == group.switch and device.path.rpartition("/")[0] + "/" in roots
    }
    ports = sorted(
        device.path for device in snapshot.pci_devices.values() if device.path.rpartition("/")[0] in switches
    )
    return {
        number: first_drive_below((f"{ports[port]}/",), drives) if -port <= len(ports) else None
        for number, port in group.slots.items()
    }


def drives_in_bays(group: NvmeBays, snapshot: Snapshot, model: str, problems: list[str]) -> dict[int, str | None]:
    """Return the drive of each bay of `group`."""
    match group:
        case PciSlotBays():
            return pci_slot_drives(group, snapshot, model, problems)
        case AcpiBays():
            return acpi_drives(group, snapshot)
        case SwitchPortBays():
            return switch_port_drives(group, snapshot)
    raise TypeError(f"There is no code to find the drives of {type(group).__name__}")
