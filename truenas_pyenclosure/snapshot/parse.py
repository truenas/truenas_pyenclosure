from __future__ import annotations

from collections.abc import Mapping

from truenas_pyenclosure.errors import PageError
from truenas_pyenclosure.ses.device import parse_device
from truenas_pyenclosure.snapshot.types import Capture, EnclosureDevice, PciDevice, Snapshot

__all__ = (
    "drives_by_device",
    "file_text",
    "links_in",
    "parse_capture",
    "parse_enclosures",
    "parse_pci_devices",
    "parse_rdma_drives",
    "parse_slots",
    "slot_directories",
)


def file_text(capture: Capture, path: str) -> str:
    """Return the text of a file, or an empty text when the machine does not have the file."""
    return capture.files.get(path, "").strip()


def links_in(capture: Capture, directory: str) -> dict[str, str]:
    """Return the target of each link in `directory` by its name."""
    prefix = f"{directory}/"
    return {path.removeprefix(prefix): target for path, target in capture.links.items() if path.startswith(prefix)}


def drives_by_device(disks: Mapping[str, str]) -> dict[str, str]:
    """Return the drive of each SCSI device and each NVMe controller by its directory in `/sys`.

    An NVMe controller can have more than one disk. The first one then stands for the drive.
    """
    drives: dict[str, str] = {}
    for name in sorted(disks, key=lambda name: (len(name), name)):
        drives.setdefault(disks[name].rpartition("/")[0].removesuffix("/block"), name)
    return drives


def parse_slots(capture: Capture, drives: Mapping[str, str], problems: list[str]) -> dict[str, dict[int, str | None]]:
    """Return the slot numbers of each enclosure with their drives.

    An H-series HBA has two slots for each of the numbers 4 to 7. It marks one of the two as invalid, so the kernel
    never gives a drive to it. If two slots with one number have a drive, no drive is safer than the wrong drive.
    """
    found: dict[str, dict[int, set[str]]] = {}
    for path, number in capture.files.items():
        if path.endswith("/slot"):
            names = found.setdefault(path.split("/")[2], {}).setdefault(int(number), set())
            if name := drives.get(capture.links.get(f"{path.removesuffix('/slot')}/device", "")):
                names.add(name)
    slots: dict[str, dict[int, str | None]] = {}
    for address, numbers in found.items():
        slots[address] = {number: min(names) if len(names) == 1 else None for number, names in numbers.items()}
        problems.extend(
            f"{address}: slot {number} has more than one drive: {', '.join(sorted(names))}"
            for number, names in numbers.items()
            if len(names) > 1
        )
    return slots


def slot_directories(capture: Capture) -> dict[str, dict[int, str]]:
    """Return the name of the directory of each slot by the address of its enclosure.

    The kernel gives the number of its position to a slot that the enclosure marks as invalid, and a valid slot can have
    the same number. An invalid slot has no text on an H-series HBA and on a V260, so its position is also the name of
    its directory. When two directories have one number, the one with a different name is the valid slot.
    """
    found: dict[str, dict[int, list[str]]] = {}
    for path, number in capture.files.items():
        if path.endswith("/slot"):
            _, _, address, name, _ = path.split("/")
            found.setdefault(address, {}).setdefault(int(number), []).append(name)
    directories: dict[str, dict[int, str]] = {}
    for address, numbers in found.items():
        directories[address] = {}
        for slot, names in numbers.items():
            valid = names if len(names) == 1 else [name for name in names if name != str(slot)]
            if len(valid) == 1:
                directories[address][slot] = valid[0]
    return directories


def parse_enclosures(capture: Capture, drives: Mapping[str, str], problems: list[str]) -> tuple[EnclosureDevice, ...]:
    slots = parse_slots(capture, drives, problems)
    directories = slot_directories(capture)
    generic = {
        path.rpartition("/scsi_generic/")[0]: name for name, path in links_in(capture, "class/scsi_generic").items()
    }
    devices = []
    for address, pages in capture.pages.items():
        try:
            ses = parse_device(pages)
        except PageError as error:
            problems.append(f"{address}: {error}")
            continue
        directory = f"bus/scsi/devices/{address}"
        path = capture.links[directory]
        vendor, product, revision = (
            file_text(capture, f"{directory}/{name}").replace(" ", "") for name in ("vendor", "model", "rev")
        )
        devices.append(
            EnclosureDevice(
                address=address,
                sg=generic[path],
                path=path,
                vendor=vendor,
                product=product,
                revision=revision,
                ses=ses,
                drives=slots.get(address, {}),
                directories=directories.get(address, {}),
            )
        )
    return tuple(devices)


def parse_pci_devices(capture: Capture) -> dict[str, PciDevice]:
    devices = {}
    for address, path in links_in(capture, "bus/pci/devices").items():
        directory = f"bus/pci/devices/{address}"
        vendor, device = file_text(capture, f"{directory}/vendor"), file_text(capture, f"{directory}/device")
        # A PCI device without these files went away during the read.
        if vendor and device:
            devices[address] = PciDevice(
                path=path,
                vendor=int(vendor, 16),
                device=int(device, 16),
                acpi_path=file_text(capture, f"{directory}/firmware_node/path") or None,
            )
    return devices


def parse_rdma_drives(capture: Capture) -> dict[str, str | None]:
    """Return the drive of each NVMe controller that is connected through RDMA by its serial number.

    The drive is namespace 1. It is `None` when the controller does not have it.
    """
    drives: dict[str, str | None] = {}
    for name, path in links_in(capture, "class/nvme").items():
        directory, drive = f"class/nvme/{name}", f"{name}n1"
        serial = file_text(capture, f"{directory}/serial")
        if serial and file_text(capture, f"{directory}/transport") == "rdma":
            drives[serial] = drive if capture.links.get(f"class/block/{drive}") == f"{path}/{drive}" else None
    return drives


def parse_capture(capture: Capture) -> Snapshot:
    """Give a meaning to what `read_capture` read or `capture_from_json` loaded. This function does no I/O."""
    problems = list(capture.problems)
    disks = links_in(capture, "class/block")
    slots = "bus/pci/slots/"
    return Snapshot(
        product_name=file_text(capture, "class/dmi/id/product_name"),
        product_version=file_text(capture, "class/dmi/id/product_version"),
        bios_version=file_text(capture, "class/dmi/id/bios_version"),
        devices=parse_enclosures(capture, drives_by_device(disks), problems),
        disks=disks,
        pci_slots={path.split("/")[3]: text.strip() for path, text in capture.files.items() if path.startswith(slots)},
        pci_devices=parse_pci_devices(capture),
        problems=tuple(problems),
    )
