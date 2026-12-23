from __future__ import annotations

from types import MappingProxyType

from truenas_pyenclosure.platforms.ahci import AHCI, FIRST_AHCI
from truenas_pyenclosure.platforms.quirks import OLD_R60_SLOT_NUMBERS
from truenas_pyenclosure.platforms.types import (
    AcpiBays,
    Controller,
    Order,
    PciSlotBays,
    SesBays,
    Side,
    SwitchPortBays,
    in_order,
)

__all__ = (
    "DRAWER_1_TO_24",
    "DRAWER_25_TO_48",
    "EXPANDERS",
    "R10",
    "R20",
    "R20A",
    "R20_REAR",
    "R30",
    "R40",
    "R40_HBAS",
    "R50",
    "R50B",
    "R50BM",
    "R60",
)

# middleware accepts each of these names on each R-series system. The captures have "iX FS1L" on the R10,
# "iX TrueNASR20p" on the R20 and the R20B, and "iX FS2" on the R40.
EXPANDERS = (
    "ECStream FS1",
    "ECStream FS2",
    "ECStream DSS212Sp",
    "ECStream DSS212Ss",
    "SMC SC826-P",
    "iX FS1L",
    "iX FS2",
    "iX DSS212Sp",
    "iX DSS212Ss",
    "iX 2012Sp",
    "iX TrueNASR20p",
    "iX TrueNASSMCSC826-P",
)

R10 = Controller(
    models=("R10",),
    bays=(
        SesBays(
            names=EXPANDERS,
            side=Side.FRONT,
            slots=MappingProxyType(
                {
                    1: 0,
                    2: 4,
                    3: 8,
                    4: 12,
                    5: 1,
                    6: 5,
                    7: 9,
                    8: 13,
                    9: 2,
                    10: 6,
                    11: 10,
                    12: 14,
                    13: 3,
                    14: 7,
                    15: 11,
                    16: 15,
                }
            ),
        ),
    ),
)

R20_REAR = SesBays(
    names=AHCI,
    identifier=FIRST_AHCI,
    side=Side.REAR,
    slots=in_order(range(13, 15), first_slot=0),
    can_identify=False,
)
R20 = Controller(
    models=("R20", "R20B"),
    bays=(SesBays(names=EXPANDERS, side=Side.FRONT, slots=in_order(range(1, 13), first_slot=0)), R20_REAR),
)
R20A = Controller(
    models=("R20A",),
    bays=(
        SesBays(
            names=EXPANDERS,
            side=Side.FRONT,
            slots=MappingProxyType({1: 2, 2: 5, 3: 8, 4: 11, 5: 1, 6: 4, 7: 7, 8: 10, 9: 0, 10: 3, 11: 6, 12: 9}),
        ),
        R20_REAR,
    ),
)

# All bays have NVMe drives.
R30 = Controller(
    models=("R30",),
    bays=(
        PciSlotBays(
            side=Side.FRONT,
            can_identify=True,
            slots=MappingProxyType(
                {
                    1: "27",
                    2: "25",
                    3: "37",
                    4: "35",
                    5: "45",
                    6: "40",
                    7: "26",
                    8: "24",
                    9: "36",
                    10: "34",
                    11: "47",
                    12: "41",
                }
            ),
        ),
        PciSlotBays(
            side=Side.INTERNAL,
            can_identify=True,
            slots=MappingProxyType({13: "43", 14: "38", 15: "44", 16: "39"}),
        ),
    ),
)

# Both expanders have the same firmware, so nothing in them says which one has bays 1 to 24. The first systems have both
# expanders on one HBA, and there we can only guess that the one with the lower identifier has bays 1 to 24. Later
# systems have an HBA for each expander. The platform team confirmed which bays the two HBAs in R40_HBAS have. With any
# other two HBAs this is a guess too, and docs/platforms.md explains it.
#
# enclosure2.query shows the only expander as bays 1 to 24 when the other one is missing, and API users depend on it.
R40_HBAS = ("0000:19:00.0", "0000:68:00.0")
R40 = Controller(
    models=("R40",),
    bays=(
        SesBays(
            names=EXPANDERS,
            devices=2,
            order=Order.HBA,
            hbas=R40_HBAS,
            allow_missing=True,
            position=0,
            side=Side.FRONT,
            slots=in_order(range(1, 25), first_slot=0),
        ),
        SesBays(
            names=EXPANDERS,
            devices=2,
            order=Order.HBA,
            hbas=R40_HBAS,
            allow_missing=True,
            position=1,
            side=Side.FRONT,
            slots=in_order(range(25, 49), first_slot=0),
        ),
    ),
)

# Each half of the drawer has an expander with its own name.
DRAWER_1_TO_24 = SesBays(names=("iX eDrawer4048S1",), side=Side.TOP, slots=in_order(range(1, 25), first_slot=0))
DRAWER_25_TO_48 = SesBays(names=("iX eDrawer4048S2",), side=Side.TOP, slots=in_order(range(25, 49), first_slot=0))
R50 = Controller(
    models=("R50",),
    bays=(
        DRAWER_1_TO_24,
        DRAWER_25_TO_48,
        AcpiBays(
            side=Side.REAR,
            slots=MappingProxyType(
                {49: r"\_SB_.PC01.BR1A.OCL0", 50: r"\_SB_.PC01.BR1B.OCL1", 51: r"\_SB_.PC00.RP01.PXSX"}
            ),
        ),
    ),
)
R50B = Controller(
    models=("R50B",),
    bays=(
        DRAWER_1_TO_24,
        DRAWER_25_TO_48,
        AcpiBays(side=Side.REAR, slots=MappingProxyType({49: r"\_SB_.PC00.RP01.PXSX", 50: r"\_SB_.PC03.BR3A"})),
    ),
)
# The rear bays are on a PLX PEX 9733 switch. The name of a PCI slot is different when the system has one more HBA, but
# the ports of the switch are always the same. The bays are on its last four ports, and other parts can be on the ports
# before them. The backplane swaps bays 50 and 51.
R50BM = Controller(
    models=("R50BM",),
    bays=(
        DRAWER_1_TO_24,
        DRAWER_25_TO_48,
        SwitchPortBays(
            side=Side.REAR,
            below=r"\_SB_.PC03.BR3A",
            switch=(0x10B5, 0x9733),
            slots=MappingProxyType({49: -4, 50: -2, 51: -3, 52: -1}),
        ),
    ),
)

# All bays have NVMe drives.
R60 = Controller(
    models=("R60",),
    bays=(
        PciSlotBays(
            side=Side.FRONT,
            can_identify=True,
            slots=MappingProxyType(
                {
                    1: "51",
                    2: "53",
                    3: "55",
                    4: "57",
                    5: "59",
                    6: "61",
                    7: "52",
                    8: "54",
                    9: "56",
                    10: "58",
                    11: "60",
                    12: "62",
                }
            ),
        ),
    ),
    quirks=(OLD_R60_SLOT_NUMBERS,),
)
