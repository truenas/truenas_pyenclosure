from __future__ import annotations

from truenas_pyenclosure.platforms.ahci import AHCI, FIRST_AHCI
from truenas_pyenclosure.platforms.types import Controller, SesBays, Side, in_order

__all__ = ("MINI_3_0_X_PLUS",)

# All bays are on the first AHCI controller. The second one has no bays.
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
