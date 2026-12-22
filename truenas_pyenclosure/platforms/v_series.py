from __future__ import annotations

from types import MappingProxyType

from truenas_pyenclosure.platforms.types import Controller, Order, SesBays, Side, in_order

__all__ = ("REAR", "V1XX")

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
)
