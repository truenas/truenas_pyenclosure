from __future__ import annotations

from types import MappingProxyType

from truenas_pyenclosure.platforms.types import Controller, PciSlotBays, Side

__all__ = ("F_SERIES",)

# All bays have NVMe drives, and the BIOS gives each PCI slot the number of its bay.
F_SERIES = Controller(
    models=("F60", "F100", "F130"),
    bays=(
        PciSlotBays(
            side=Side.FRONT,
            can_identify=True,
            slots=MappingProxyType({bay: str(bay) for bay in range(1, 25)}),
        ),
    ),
)
