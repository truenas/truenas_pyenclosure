from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType

from truenas_pyenclosure.platforms.types import SesBays, Side

__all__ = ("FIRST_AHCI", "SECOND_AHCI")

# The kernel makes an SES device for each AHCI controller in drivers/ata/ahciem.c. The identifier is 3 and the number of
# the controller, so the systems of one model have the same identifiers.
#
# An entry copies one of these two devices and gives it the slots of its bays.
FIRST_AHCI = SesBays(
    names=("AHCI SGPIOEnclosure",),
    identifier="3000000000000001",
    side=Side.FRONT,
    slots=MappingProxyType({}),
    can_identify=False,
)
SECOND_AHCI = replace(FIRST_AHCI, identifier="3000000000000002")
