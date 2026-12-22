from __future__ import annotations

from types import MappingProxyType

from truenas_pyenclosure.platforms.ahci import AHCI, FIRST_AHCI, SECOND_AHCI
from truenas_pyenclosure.platforms.quirks import BAY_7_HAS_STATUS_OF_SLOT_3
from truenas_pyenclosure.platforms.types import Controller, SesBays, Side, in_order

__all__ = (
    "MINI_3_0_E",
    "MINI_3_0_E_PLUS",
    "MINI_3_0_X",
    "MINI_3_0_XL_PLUS",
    "MINI_3_0_X_PLUS",
    "MINI_3_0_X_V1",
    "MINI_R",
)

# A MINI has two AHCI controllers, and its drives can be on both of them. The one that has bay 1 gives the enclosure its
# identifier, and it is not always the first one.

MINI_3_0_E = Controller(
    models=("MINI-3.0-E",),
    bays=(
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.FRONT,
            slots=in_order(range(1, 7), first_slot=0),
            can_identify=False,
        ),
    ),
    rackmount=False,
)
MINI_3_0_E_PLUS = Controller(
    models=("MINI-3.0-E+",),
    bays=(
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.FRONT,
            slots=in_order(range(1, 5), first_slot=0),
            can_identify=False,
        ),
        SesBays(
            names=AHCI,
            identifier=SECOND_AHCI,
            side=Side.FRONT,
            slots=in_order(range(5, 7), first_slot=0),
            can_identify=False,
        ),
    ),
    rackmount=False,
)

MINI_3_0_X = Controller(
    models=("MINI-3.0-X",),
    bays=(
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.FRONT,
            slots=in_order(range(1, 5), first_slot=0),
            can_identify=False,
        ),
        SesBays(
            names=AHCI,
            identifier=SECOND_AHCI,
            side=Side.FRONT,
            slots=MappingProxyType({5: 0, 6: 1, 7: 5}),
            can_identify=False,
        ),
    ),
    rackmount=False,
    quirks=(BAY_7_HAS_STATUS_OF_SLOT_3,),
)
# The drives of a system with version 1.0 in DMI are on different ports.
MINI_3_0_X_V1 = Controller(
    models=("MINI-3.0-X",),
    version="1.0",
    bays=(
        SesBays(
            names=AHCI,
            identifier=SECOND_AHCI,
            side=Side.FRONT,
            slots=MappingProxyType({1: 0, 2: 1, 3: 3, 4: 4}),
            can_identify=False,
        ),
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.FRONT,
            slots=in_order(range(5, 8), first_slot=0),
            can_identify=False,
        ),
    ),
    rackmount=False,
)

MINI_3_0_X_PLUS = Controller(
    models=("MINI-3.0-X+",),
    bays=(
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.FRONT,
            slots=in_order(range(1, 8), first_slot=0),
            can_identify=False,
        ),
    ),
    rackmount=False,
)
MINI_3_0_XL_PLUS = Controller(
    models=("MINI-3.0-XL+",),
    bays=(
        SesBays(
            names=AHCI,
            identifier=SECOND_AHCI,
            side=Side.FRONT,
            slots=MappingProxyType({1: 5, 10: 4}),
            can_identify=False,
        ),
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.FRONT,
            slots=in_order(range(2, 10), first_slot=0),
            can_identify=False,
        ),
    ),
    rackmount=False,
)

# This is the only MINI that goes in a rack.
MINI_R = Controller(
    models=("MINI-R",),
    bays=(
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.FRONT,
            slots=in_order(range(1, 9), first_slot=0),
            can_identify=False,
        ),
        SesBays(
            names=AHCI,
            identifier=SECOND_AHCI,
            side=Side.FRONT,
            slots=in_order(range(9, 13), first_slot=3),
            can_identify=False,
        ),
    ),
)
