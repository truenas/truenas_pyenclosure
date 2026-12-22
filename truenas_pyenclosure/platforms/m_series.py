from __future__ import annotations

from types import MappingProxyType

from truenas_pyenclosure.platforms.types import Controller, PciSlotBays, SesBays, Side, in_order

__all__ = ("FRONT", "M30", "M40", "M50_M60", "REAR_BRIDGE", "REAR_SLOTS")

FRONT = SesBays(
    names=("ECStream 4024Sp", "ECStream 4024Ss", "iX 4024Sp", "iX 4024Ss"),
    side=Side.FRONT,
    slots=in_order(range(1, 25), first_slot=0),
)

# The four rear bays are behind a PCIe switch. The boot drive of an M40 can be in a slot with the name 0-2, so the slot
# name is not enough to find the drive of a rear bay.
REAR_BRIDGE = r"\_SB_.PC03.BR3A"
REAR_SLOTS = MappingProxyType({25: "0-1", 26: "0-2", 27: "0-3", 28: "0-4"})

# The M30 does not have the PCIe switch, but enclosure2.query shows its rear bays, without a side. The first two
# generations of the M40 do not have it either. The third generation of the M40 has it when the system has 192 GB of
# memory. Nothing says which generation a system is, so the rear bays of each M40 are shown and are not counted.
M30 = Controller(
    models=("M30",),
    bays=(FRONT, PciSlotBays(below=REAR_BRIDGE, side=None, slots=REAR_SLOTS)),
)
M40 = Controller(
    models=("M40",),
    bays=(FRONT, PciSlotBays(below=REAR_BRIDGE, side=Side.REAR, slots=REAR_SLOTS, counted=False)),
)
M50_M60 = Controller(
    models=("M50", "M60"),
    bays=(FRONT, PciSlotBays(below=REAR_BRIDGE, side=Side.REAR, slots=REAR_SLOTS)),
)
