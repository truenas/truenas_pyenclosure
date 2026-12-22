from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.ses.connectors import connector_name

__all__ = (
    "FLAGS",
    "STATUS_NAMES",
    "TYPE_NAMES",
    "Reading",
    "Unit",
    "element_reading",
    "power_cycle_note",
    "reading_text",
    "status_text",
    "type_name",
)

# API users see the names in this file through enclosure2.query, so do not correct them. This includes
# "SCSI Port/Transciever".
TYPE_NAMES = MappingProxyType(
    {
        ElementType.UNSPECIFIED: "Unspecified",
        ElementType.DEVICE_SLOT: "Device Slot",
        ElementType.POWER_SUPPLY: "Power Supply",
        ElementType.COOLING: "Cooling",
        ElementType.TEMPERATURE_SENSOR: "Temperature Sensors",
        ElementType.DOOR_LOCK: "Door Lock",
        ElementType.AUDIBLE_ALARM: "Audible Alarm",
        ElementType.ENCLOSURE_SERVICES_CONTROLLER_ELECTRONICS: "Enclosure Services Controller Electronics",
        ElementType.SCC_CONTROLLER_ELECTRONICS: "SCC Controller Electronics",
        ElementType.NONVOLATILE_CACHE: "Nonvolatile Cache",
        ElementType.INVALID_OPERATION_REASON: "Invalid Operation Reason",
        ElementType.UNINTERRUPTIBLE_POWER_SUPPLY: "Uninterruptible Power Supply",
        ElementType.DISPLAY: "Display",
        ElementType.KEY_PAD_ENTRY: "Key Pad Entry",
        ElementType.ENCLOSURE: "Enclosure",
        ElementType.SCSI_PORT_TRANSCEIVER: "SCSI Port/Transciever",
        ElementType.LANGUAGE: "Language",
        ElementType.COMMUNICATION_PORT: "Communication Port",
        ElementType.VOLTAGE_SENSOR: "Voltage Sensor",
        ElementType.CURRENT_SENSOR: "Current Sensor",
        ElementType.SCSI_TARGET_PORT: "SCSI Target Port",
        ElementType.SCSI_INITIATOR_PORT: "SCSI Initiator Port",
        ElementType.SIMPLE_SUBENCLOSURE: "Simple Subenclosure",
        ElementType.ARRAY_DEVICE_SLOT: "Array Device Slot",
        ElementType.SAS_EXPANDER: "SAS Expander",
        ElementType.SAS_CONNECTOR: "SAS Connector",
    }
)

# The names of the first status byte. The low four bits are the status, and 0x10 says that the part was swapped.
STATUS_NAMES = MappingProxyType(
    {
        0x00: "Unsupported",
        0x01: "OK",
        0x02: "Critical",
        0x03: "Noncritical",
        0x04: "Unrecoverable",
        0x05: "Not installed",
        0x06: "Unknown",
        0x07: "Not available",
        0x08: "No access allowed",
        **{code: f"reserved [{code}]" for code in range(0x09, 0x10)},
        0x11: "OK, Swapped",
        0x15: "Not Installed, Swapped",
    }
)

# The bits of the four status bytes of each type that enclosure2.query shows, in the order in which it shows them.
FLAGS: MappingProxyType[int, tuple[tuple[int, str], ...]] = MappingProxyType(
    {
        ElementType.POWER_SUPPLY: (
            (0x800000, "Identify on"),
            (0x400000, "Do not remove"),
            (0x000800, "DC overvoltage"),
            (0x000400, "DC undervoltage"),
            (0x000200, "DC overcurrent"),
            (0x000080, "Hot swap"),
            (0x000040, "Fail on"),
            (0x000020, "RQST on"),
            (0x000010, "Off"),
            (0x000008, "Overtemp fail"),
            (0x000004, "Overtemp warn"),
            (0x000002, "AC fail"),
            (0x000001, "DC fail"),
        ),
        ElementType.AUDIBLE_ALARM: (
            (0x800000, "Identify on"),
            (0x400000, "Fail on"),
            (0x000080, "RQST mute"),
            (0x000040, "Muted"),
            (0x000010, "Remind"),
            (0x000008, "INFO"),
            (0x000004, "NON-CRIT"),
            (0x000002, "CRIT"),
            (0x000001, "UNRECOV"),
        ),
        ElementType.ENCLOSURE: (
            (0x800000, "Identify on"),
            (0x000200, "Fail on"),
            (0x000100, "Warn on"),
            (0x000002, "RQST fail"),
            (0x000001, "RQST warn"),
        ),
        ElementType.COMMUNICATION_PORT: (
            (0x800000, "Identify on"),
            (0x400000, "Fail on"),
            (0x000001, "Disabled"),
        ),
        ElementType.VOLTAGE_SENSOR: (
            (0x800000, "Identify on"),
            (0x400000, "Fail on"),
            (0x080000, "Warn over"),
            (0x040000, "Warn under"),
            (0x020000, "Crit over"),
            (0x010000, "Crit under"),
        ),
        ElementType.CURRENT_SENSOR: (
            (0x800000, "Identify on"),
            (0x400000, "Fail on"),
            (0x080000, "Warn over"),
            (0x020000, "Crit over"),
        ),
        ElementType.ARRAY_DEVICE_SLOT: (
            (0x000200, "Identify on"),
            (0x000020, "Fault on"),
        ),
        ElementType.SAS_EXPANDER: (
            (0x800000, "Identify on"),
            (0x400000, "Fail on"),
        ),
        ElementType.SAS_CONNECTOR: ((0x000040, "Fail on"),),
    }
)


class Unit(StrEnum):
    """The unit of the number that a sensor or a fan reports."""

    CELSIUS = "C"
    RPM = "RPM"
    VOLT = "V"
    AMPERE = "A"


@dataclass(frozen=True, slots=True, kw_only=True)
class Reading:
    """What the status bytes of one element say. `number` and `unit` are `None` when the element measures nothing."""

    number: float | None
    unit: Unit | None
    notes: tuple[str, ...]


def type_name(kind: int) -> str | None:
    """Return the name of an element type, or `None` when the type is unknown."""
    try:
        return TYPE_NAMES[ElementType(kind)]
    except ValueError:
        return None


def status_text(status: int) -> str:
    """Return the text of the first status byte.

    The text is "UNKNOWN" for each other combination of bits, for example when the element predicts a failure.
    """
    return STATUS_NAMES.get(status >> 24, "UNKNOWN")


def power_cycle_note(status: int) -> tuple[str, ...]:
    """Return when an enclosure element will turn the power off and for how long, or nothing when it will not."""
    minutes_until, minutes_off = status >> 10 & 0x3F, status >> 2 & 0x3F
    if not minutes_until:
        return ()
    duration = f"for {minutes_off}min" if minutes_off else "until manually restored"
    return (f"Power cycle {minutes_until}min, power off {duration}",)


def element_reading(kind: int, status: int) -> Reading:
    """Return the number and the notes in the four status bytes of an element of the type `kind`."""
    number: float | None = None
    unit = None
    notes = tuple(name for bit, name in FLAGS.get(kind, ()) if status & bit)
    if kind == ElementType.COOLING:
        number, unit = (status >> 8 & 0x7FF) * 10, Unit.RPM
    elif kind == ElementType.TEMPERATURE_SENSOR and status & 0xFF00:
        # The value has an offset of 20 degrees, and 0 means that there is no temperature.
        number, unit = (status >> 8 & 0xFF) - 20, Unit.CELSIUS
    elif kind == ElementType.VOLTAGE_SENSOR:
        number, unit = (status & 0xFFFF) / 100, Unit.VOLT
    elif kind == ElementType.CURRENT_SENSOR:
        number, unit = (status & 0xFFFF) / 100, Unit.AMPERE
    elif kind == ElementType.ENCLOSURE:
        notes += power_cycle_note(status)
    elif kind == ElementType.SAS_CONNECTOR:
        notes = (connector_name(status >> 16 & 0x7F), *notes)
    return Reading(number=number, unit=unit, notes=notes)


def reading_text(reading: Reading) -> str | None:
    """Return the reading as `enclosure2.query` shows it, or `None` when there is nothing to show."""
    notes = reading.notes
    if reading.number is not None:
        space = " " if reading.unit == Unit.RPM else ""
        notes = (f"{reading.number}{space}{reading.unit}", *notes)
    return ", ".join(notes) or None
