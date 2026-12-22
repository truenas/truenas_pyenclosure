from __future__ import annotations

from truenas_pyenclosure.platforms.ahci import AHCI, FIRST_AHCI
from truenas_pyenclosure.platforms.types import Controller, Order, SesBays, Side, in_order

__all__ = ("EXPANDERS", "R20", "R40")

# middleware accepts each of these names on each R-series system. The captures have "iX TrueNASR20p" on the R20 and the
# R20B, and "iX FS2" on the R40.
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

R20 = Controller(
    models=("R20", "R20B"),
    bays=(
        SesBays(names=EXPANDERS, side=Side.FRONT, slots=in_order(range(1, 13), first_slot=0)),
        SesBays(
            names=AHCI,
            identifier=FIRST_AHCI,
            side=Side.REAR,
            slots=in_order(range(13, 15), first_slot=0),
            can_identify=False,
        ),
    ),
)

# Both expanders have the same firmware, so nothing in them says which one has bays 1 to 24. The first systems have both
# expanders on one HBA, and there the expander with the lower identifier has bays 1 to 24. Later systems have an HBA for
# each expander. The HBA at 0000:19:00.0 has bays 1 to 24, and the HBA at 0000:68:00.0 has bays 25 to 48.
#
# enclosure2.query shows the only expander as bays 1 to 24 when the other one is missing, and API users depend on it.
R40 = Controller(
    models=("R40",),
    bays=(
        SesBays(
            names=EXPANDERS,
            devices=2,
            order=Order.HBA,
            allow_missing=True,
            position=0,
            side=Side.FRONT,
            slots=in_order(range(1, 25), first_slot=0),
        ),
        SesBays(
            names=EXPANDERS,
            devices=2,
            order=Order.HBA,
            allow_missing=True,
            position=1,
            side=Side.FRONT,
            slots=in_order(range(25, 49), first_slot=0),
        ),
    ),
)
