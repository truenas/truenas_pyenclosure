from __future__ import annotations

from truenas_pyenclosure.platforms.types import Controller, SesBays, Side, in_order

__all__ = ("X_SERIES",)

X_SERIES = Controller(
    models=("X10", "X20"),
    bays=(
        SesBays(
            names=("CELESTIC P3215-O", "CELESTIC P3217-B"),
            side=Side.FRONT,
            slots=in_order(range(1, 13), first_slot=0),
        ),
    ),
)
