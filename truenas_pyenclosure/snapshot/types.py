from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from truenas_pyenclosure.ses.device import SesDevice

__all__ = ("Capture", "EnclosureDevice", "PciDevice", "Snapshot")


@dataclass(frozen=True, slots=True, kw_only=True)
class Capture:
    """The files, the links and the SES pages of one machine, as they were read.

    Each path is relative to `/sys`. `files` has the text of each file, and `links` has the place to which each link
    points. `pages` has the SES pages of each device by its SCSI address.
    """

    files: Mapping[str, str]
    links: Mapping[str, str]
    pages: Mapping[str, Mapping[int, bytes]]
    problems: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class EnclosureDevice:
    """One SES device, with the names and the drives that the kernel gives to it.

    `address` is the SCSI address, such as `0:0:24:0`. `sg` is the name of the device in `/dev`, and `path` is its
    directory in `/sys`. `vendor`, `product` and `revision` have no spaces, as in `enclosure2.query`.

    `drives` has each slot number that the kernel knows. The value is the name of the drive, such as `sda`, or `None`
    when the slot has no drive. `directories` has the name of the directory of the same slots, which is below
    `/sys/class/enclosure` and the address.
    """

    address: str
    sg: str
    path: str
    vendor: str
    product: str
    revision: str
    ses: SesDevice
    drives: Mapping[int, str | None]
    directories: Mapping[int, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class PciDevice:
    """One PCI device. `path` is its directory in `/sys`, and `acpi_path` is the name that the BIOS gives to it."""

    path: str
    vendor: int
    device: int
    acpi_path: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Snapshot:
    """Everything that the library knows about one machine at one moment.

    `disks` has the directory in `/sys` of each disk. `pci_slots` has the PCI address of each slot without the function
    number, such as `0000:80:01`. `pci_devices` has each PCI device by its address.

    `problems` says what could not be read and why. An SES device with a problem is not in `devices`.
    """

    product_name: str
    product_version: str
    bios_version: str
    devices: tuple[EnclosureDevice, ...]
    disks: Mapping[str, str]
    pci_slots: Mapping[str, str]
    pci_devices: Mapping[str, PciDevice]
    problems: tuple[str, ...]
