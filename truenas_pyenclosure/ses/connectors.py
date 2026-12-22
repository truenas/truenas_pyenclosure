from __future__ import annotations

from types import MappingProxyType

__all__ = ("CONNECTOR_NAMES", "connector_name")

# API users see these names through enclosure2.query, so do not correct them.
CONNECTOR_NAMES = MappingProxyType(
    {
        0x00: "No information",
        0x01: "SAS 4x receptacle (SFF-8470) [max 4 phys]",
        0x02: "Mini SAS 4x receptacle (SFF-8088) [max 4 phys]",
        0x03: "QSFP+ receptacle (SFF-8436) [max 4 phys]",
        0x04: "Mini SAS 4x active receptacle (SFF-8088) [max 4 phys]",
        0x05: "Mini SAS HD 4x receptacle (SFF-8644) [max 4 phys]",
        0x06: "Mini SAS HD 8x receptacle (SFF-8644) [max 8 phys]",
        0x07: "Mini SAS HD 16x receptacle (SFF-8644) [max 16 phys]",
        0x0F: "Vendor specific external connector",
        0x10: "SAS 4i plug (SFF-8484) [max 4 phys]",
        0x11: "Mini SAS 4i receptacle (SFF-8087) [max 4 phys]",
        0x12: "Mini SAS HD 4i receptacle (SFF-8643) [max 4 phys]",
        0x13: "Mini SAS HD 8i receptacle (SFF-8643) [max 8 phys]",
        0x14: "Mini SAS HD 16i receptacle (SFF-8643) [max 16 phys]",
        0x15: "SlimSAS 4i (SFF-8654) [max 4 phys]",
        0x16: "SlimSAS 8i (SFF-8654) [max 8 phys]",
        0x17: "SAS MiniLink 4i (SFF-8612) [max 4 phys]",
        0x18: "SAS MiniLink 8i (SFF-8612) [max 8 phys]",
        0x19: "unknown internal wide connector type: 0x19",
        0x20: "SAS Drive backplane receptacle (SFF-8482) [max 2 phys]",
        0x21: "SATA host plug [max 1 phy]",
        0x22: "SAS Drive plug (SFF-8482) [max 2 phys]",
        0x23: "SATA device plug [max 1 phy]",
        0x24: "Micro SAS receptacle [max 2 phys]",
        0x25: "Micro SATA device plug [max 1 phy]",
        0x26: "Micro SAS plug (SFF-8486) [max 2 phys]",
        0x27: "Micro SAS/SATA plug (SFF-8486) [max 2 phys]",
        0x28: "12 Gbit/s SAS Drive backplane receptacle (SFF-8680) [max 2 phys]",
        0x29: "12 Gbit/s SAS Drive Plug (SFF-8680) [max 2 phys]",
        0x2A: "Multifunction 12 Gbit/s 6x Unshielded receptacle connector receptacle (SFF-8639) [max 6 phys]",
        0x2B: "Multifunction 12 Gbit/s 6x Unshielded receptacle connector plug (SFF-8639) [max 6 phys]",
        0x2C: "SAS Multilink Drive backplane receptacle (SFF-8630) [max 4 phys]",
        0x2D: "SAS Multilink Drive backplane plug (SFF-8630) [max 4 phys]",
        0x2E: "unknown internal connector to end device type: 0x2e",
        0x2F: "SAS virtual connector [max 1 phy]",
        0x3F: "Vendor specific internal connector",
        0x40: "SAS High Density Drive backplane receptacle (SFF-8631) [max 8 phys]",
        0x41: "SAS High Density Drive backplane plug (SFF-8631) [max 8 phys]",
    }
)


def connector_name(code: int) -> str:
    """Return the name of a type of SAS connector. `code` has seven bits."""
    if code in CONNECTOR_NAMES:
        return CONNECTOR_NAMES[code]
    if code < 0x10:
        return f"unknown external connector type: {code:#x}"
    if code < 0x30:
        return f"unexpected connector type: {code:#x}"
    if code < 0x40:
        return f"reserved for internal connector type: {code:#x}"
    if code < 0x70:
        return f"reserved connector type: {code:#x}"
    return f"vendor specific connector type: {code:#x}"
