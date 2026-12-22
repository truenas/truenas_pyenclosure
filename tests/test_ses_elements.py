from __future__ import annotations

import pytest

from truenas_pyenclosure.constants import ElementType
from truenas_pyenclosure.ses import Unit, element_reading, reading_text, status_text, type_name
from truenas_pyenclosure.ses.elements import FLAGS, TYPE_NAMES


@pytest.mark.parametrize(
    ("kind", "status", "text"),
    [
        (ElementType.POWER_SUPPLY, 0x01000000, None),
        (ElementType.POWER_SUPPLY, 0x02000043, "Fail on, AC fail, DC fail"),
        (ElementType.COOLING, 0x01012C00, "3000 RPM"),
        (ElementType.COOLING, 0x01000000, "0 RPM"),
        (ElementType.COOLING, 0x01FFFF00, "20470 RPM"),
        (ElementType.TEMPERATURE_SENSOR, 0x01002D00, "25C"),
        (ElementType.TEMPERATURE_SENSOR, 0x01000100, "-19C"),
        (ElementType.TEMPERATURE_SENSOR, 0x05000000, None),
        (ElementType.VOLTAGE_SENSOR, 0x010001F8, "5.04V"),
        (ElementType.VOLTAGE_SENSOR, 0x020204B0, "12.0V, Crit over"),
        (ElementType.CURRENT_SENSOR, 0x01000CDE, "32.94A"),
        (ElementType.CURRENT_SENSOR, 0x03080000, "0.0A, Warn over"),
        (ElementType.AUDIBLE_ALARM, 0x01000041, "Muted, UNRECOV"),
        (ElementType.COMMUNICATION_PORT, 0x01800001, "Identify on, Disabled"),
        (ElementType.ARRAY_DEVICE_SLOT, 0x01000220, "Identify on, Fault on"),
        (ElementType.SAS_EXPANDER, 0x01400000, "Fail on"),
        (ElementType.ENCLOSURE, 0x01000000, None),
        (ElementType.ENCLOSURE, 0x01800200, "Identify on, Fail on"),
        (ElementType.ENCLOSURE, 0x01001428, "Power cycle 5min, power off for 10min"),
        (ElementType.ENCLOSURE, 0x01001401, "RQST warn, Power cycle 5min, power off until manually restored"),
        (ElementType.ENCLOSURE, 0x01000028, None),
        (ElementType.SAS_CONNECTOR, 0x01050000, "Mini SAS HD 4x receptacle (SFF-8644) [max 4 phys]"),
        (ElementType.SAS_CONNECTOR, 0x01850040, "Mini SAS HD 4x receptacle (SFF-8644) [max 4 phys], Fail on"),
        (ElementType.SAS_CONNECTOR, 0x01080000, "unknown external connector type: 0x8"),
        (ElementType.SAS_CONNECTOR, 0x01190000, "unknown internal wide connector type: 0x19"),
        (ElementType.SAS_CONNECTOR, 0x011A0000, "unexpected connector type: 0x1a"),
        (ElementType.SAS_CONNECTOR, 0x01300000, "reserved for internal connector type: 0x30"),
        (ElementType.SAS_CONNECTOR, 0x01420000, "reserved connector type: 0x42"),
        (ElementType.SAS_CONNECTOR, 0x017F0000, "vendor specific connector type: 0x7f"),
        (ElementType.DOOR_LOCK, 0x01FFFFFF, None),
        (0x80, 0x01FFFFFF, None),
    ],
)
def test_the_text_of_a_reading(kind: int, status: int, text: str | None) -> None:
    assert reading_text(element_reading(kind, status)) == text


def test_a_reading_has_its_number_as_a_number() -> None:
    reading = element_reading(ElementType.VOLTAGE_SENSOR, 0x020204B0)
    assert (reading.number, reading.unit, reading.notes) == (12.0, Unit.VOLT, ("Crit over",))


@pytest.mark.parametrize(
    ("first_byte", "text"),
    [
        (0x00, "Unsupported"),
        (0x01, "OK"),
        (0x05, "Not installed"),
        (0x08, "No access allowed"),
        (0x09, "reserved [9]"),
        (0x0F, "reserved [15]"),
        (0x11, "OK, Swapped"),
        (0x15, "Not Installed, Swapped"),
        (0x12, "UNKNOWN"),
        (0x41, "UNKNOWN"),
    ],
)
def test_the_text_of_a_status(first_byte: int, text: str) -> None:
    assert status_text(first_byte << 24 | 0xFFFFFF) == text


def test_each_type_has_a_name() -> None:
    assert set(TYPE_NAMES) == set(ElementType)
    assert set(FLAGS) <= set(ElementType)
    assert type_name(0x17) == "Array Device Slot"
    assert type_name(0x0F) == "SCSI Port/Transciever"
    assert type_name(0x1A) is None
