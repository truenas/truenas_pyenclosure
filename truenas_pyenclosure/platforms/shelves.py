from __future__ import annotations

from truenas_pyenclosure.platforms.types import SesBays, Shelf, Side, in_order

__all__ = ("ES102",)

ES102 = Shelf(
    model="ES102",
    bays=SesBays(names=("HGST H4102-J",), side=Side.TOP, slots=in_order(range(1, 103), first_slot=0)),
)
