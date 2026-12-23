from __future__ import annotations

from truenas_pyenclosure.platforms.quirks import NO_CURRENT_IS_CRITICAL
from truenas_pyenclosure.platforms.types import Jbod, SesBays, Side, in_order

__all__ = ("ES102", "ES102G2", "ES12", "ES24", "ES24F", "ES60", "ES60G2", "ES60G3")

ES12 = Jbod(
    model="ES12",
    bays=SesBays(
        names=("CELESTIC X2012", "CELESTIC X2012-MT"),
        side=Side.FRONT,
        slots=in_order(range(1, 13), first_slot=0),
    ),
)
# middleware accepts each name that starts with one of these.
ES24 = Jbod(
    model="ES24",
    bays=SesBays(
        names=("ECStream 4024J*", "iX 4024J*"),
        side=Side.FRONT,
        slots=in_order(range(1, 25), first_slot=0),
    ),
)
ES24F = Jbod(
    model="ES24F",
    bays=SesBays(
        names=("ECStream 2024Jp", "ECStream 2024Js", "iX 2024Jp", "iX 2024Js"),
        side=Side.FRONT,
        slots=in_order(range(1, 25), first_slot=0),
    ),
)
ES60 = Jbod(
    model="ES60",
    bays=SesBays(
        names=("CELESTIC R0904-F0001-01", "CELESTIC R0904-F1001-01"),
        side=Side.TOP,
        slots=in_order(range(1, 61), first_slot=0),
    ),
)
ES60G2 = Jbod(
    model="ES60G2",
    bays=SesBays(names=("HGST H4060-J",), side=Side.TOP, slots=in_order(range(1, 61), first_slot=0)),
    quirks=(NO_CURRENT_IS_CRITICAL,),
)
ES60G3 = Jbod(
    model="ES60G3",
    bays=SesBays(names=("WDC UData60",), side=Side.TOP, slots=in_order(range(1, 61), first_slot=0)),
)
ES102 = Jbod(
    model="ES102",
    bays=SesBays(names=("HGST H4102-J",), side=Side.TOP, slots=in_order(range(1, 103), first_slot=0)),
)
# This is the only JBOD that has slot 1 in bay 1.
ES102G2 = Jbod(
    model="ES102G2",
    bays=SesBays(
        names=("VikingES NDS-41022-BB", "VikingES VDS-41022-BB"),
        side=Side.TOP,
        slots=in_order(range(1, 103), first_slot=1),
    ),
)
