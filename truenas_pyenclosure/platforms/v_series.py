from __future__ import annotations

from types import MappingProxyType

from truenas_pyenclosure.platforms.quirks import BAYS_4_AND_8_SWAP_STATUS
from truenas_pyenclosure.platforms.types import Controller, Order, SesBays, Side, in_order

__all__ = ("REAR", "V1XX", "V2XX")

# One chip has the four rear bays. It is split into two SES devices, and only one of the two reports slots.
REAR = SesBays(
    names=("ECStream 4IXGA-NTBp", "ECStream 4IXGA-NTBs", "ECStream 4IXGA-NTGp", "ECStream 4IXGA-NTGs"),
    devices=2,
    side=Side.REAR,
    slots=in_order(range(25, 29), first_slot=1),
)

# The front bays are on two HBAs. The one with the lower identifier has bays 1 to 10, 13 and 14.
V1XX = Controller(
    models=("V140", "V160"),
    bays=(
        SesBays(
            names=("BROADCOM VirtualSES",),
            devices=2,
            order=Order.IDENTIFIER,
            position=0,
            side=Side.FRONT,
            slots=MappingProxyType({1: 0, 2: 3, 3: 4, 4: 7, 5: 1, 6: 2, 7: 5, 8: 6, 9: 8, 10: 11, 13: 9, 14: 10}),
        ),
        SesBays(
            names=("BROADCOM VirtualSES",),
            devices=2,
            order=Order.IDENTIFIER,
            position=1,
            side=Side.FRONT,
            slots=MappingProxyType(
                {11: 0, 12: 3, 15: 1, 16: 2, 17: 4, 18: 7, 19: 8, 20: 11, 21: 5, 22: 6, 23: 9, 24: 10}
            ),
        ),
        REAR,
    ),
    shows_unnamed_slots=True,
    quirks=(BAYS_4_AND_8_SWAP_STATUS,),
)

# One chip has all front bays. It is split into two SES devices, and both have the same identifier and the elements of
# all 24 slots. Each one reports only its own 12 slots.
V2XX = Controller(
    models=("V260", "V280"),
    bays=(
        SesBays(
            names=("ECStream 4IXGA-SWp", "ECStream 4IXGA-SWs"),
            devices=2,
            side=Side.FRONT,
            slots=MappingProxyType(
                {
                    1: 1,
                    2: 4,
                    3: 5,
                    4: 8,
                    5: 2,
                    6: 3,
                    7: 6,
                    8: 7,
                    9: 9,
                    10: 12,
                    11: 13,
                    12: 16,
                    13: 10,
                    14: 11,
                    15: 14,
                    16: 15,
                    17: 17,
                    18: 20,
                    19: 21,
                    20: 24,
                    21: 18,
                    22: 19,
                    23: 22,
                    24: 23,
                }
            ),
        ),
        REAR,
    ),
    shows_unnamed_slots=True,
)
