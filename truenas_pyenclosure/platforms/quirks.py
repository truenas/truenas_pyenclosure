from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType

from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.platforms.types import Quirk
from truenas_pyenclosure.ses.device import Element
from truenas_pyenclosure.snapshot.types import Snapshot

__all__ = (
    "BAYS_4_AND_8_SWAP_STATUS",
    "BAY_7_HAS_STATUS_OF_SLOT_3",
    "NO_CURRENT_IS_CRITICAL",
    "OLD_R60_SLOT_NUMBERS",
    "add_50_to_r60_slots",
    "is_iom_without_current",
)


def add_50_to_r60_slots(snapshot: Snapshot) -> Snapshot:
    if "51" in snapshot.pci_slots:
        return snapshot
    slots = {}
    for name, address in snapshot.pci_slots.items():
        number, dash, copy = name.partition("-")
        if number.isdecimal() and 1 <= int(number) <= 12:
            name = f"{int(number) + 50}{dash}{copy}"
        slots[name] = address
    return replace(snapshot, pci_slots=MappingProxyType(slots))


OLD_R60_SLOT_NUMBERS = Quirk(
    name="old-r60-slot-numbers",
    reason=(
        "On some R60 systems the PCI slots of the bays have the numbers 1 to 12 and not 51 to 62. An R60 with BIOS "
        "R19_F35 has the numbers 1 to 12. R60 systems with R20_F36 and R21_F37 have 51 to 62."
    ),
    change_snapshot=add_50_to_r60_slots,
)


def is_iom_without_current(element: Element) -> bool:
    """Tell if this is a current sensor of an I/O module that is critical and has its fail bit set at 0 A."""
    return (
        element.kind == ElementType.CURRENT_SENSOR
        and element.descriptor is not None
        and element.descriptor.startswith("CURR IOM")
        and element.status == 0x02400000
    )


NO_CURRENT_IS_CRITICAL = Quirk(
    name="no-current-is-critical",
    reason=(
        "The ES60G2 says that a current sensor of an I/O module is critical when the drives take no current from the "
        "5 V supply. Some drives, such as the Kioxia PM7, take all of their power from 12 V, so nothing is wrong. "
        "NAS-140225 has a system with firmware 4011 that does this."
    ),
    is_false_alarm=is_iom_without_current,
)


BAY_7_HAS_STATUS_OF_SLOT_3 = Quirk(
    name="bay-7-has-status-of-slot-3",
    reason=(
        "enclosure2.query shows the drive of slot 5 in bay 7 of a MINI-3.0-X, and it shows the status and the text of "
        "slot 3 there. API users get this answer today, so it must not change without a test on the hardware."
    ),
    status_slots=MappingProxyType({7: 3}),
)

BAYS_4_AND_8_SWAP_STATUS = Quirk(
    name="bays-4-and-8-swap-status",
    reason=(
        "enclosure2.query shows the drive and the light of slot 7 in bay 4 of a V140 and a V160, and it shows the "
        "status and the text of slot 6 there. Bay 8 has the drive and the light of slot 6 and the status and the text "
        "of slot 7. API users get this answer today, so it must not change without a test on the hardware."
    ),
    status_slots=MappingProxyType({4: 6, 8: 7}),
)
