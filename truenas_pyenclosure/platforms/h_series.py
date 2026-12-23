from __future__ import annotations

from truenas_pyenclosure.platforms.types import Controller, SesBays, Side, in_order

__all__ = ("H_SERIES",)

# The HBA has 16 slots, and 12 of them are bays. It marks the other four as invalid. The kernel gives them the numbers 4
# to 7, which four of the bays also have.
H_SERIES = Controller(
    models=("H10", "H20", "H30"),
    bays=(SesBays(names=("BROADCOM VirtualSES",), side=Side.FRONT, slots=in_order(range(1, 13), first_slot=0)),),
    shows_unnamed_slots=True,
    shows_unnamed_sensors=True,
)
