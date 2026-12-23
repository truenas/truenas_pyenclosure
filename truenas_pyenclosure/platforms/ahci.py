from __future__ import annotations

__all__ = ("AHCI", "FIRST_AHCI", "SECOND_AHCI")

# The kernel makes an SES device for each AHCI controller in drivers/ata/ahciem.c. The identifier is 3 and the number of
# the controller, so the systems of one model have the same identifiers.
AHCI = ("AHCI SGPIOEnclosure",)
FIRST_AHCI = "3000000000000001"
SECOND_AHCI = "3000000000000002"
