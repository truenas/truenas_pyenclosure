from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from truenas_pyenclosure.bays import Bay, Sensor
from truenas_pyenclosure.constants import SLOT_NOT_INSTALLED, SLOT_OK
from truenas_pyenclosure.errors import BadAnswerError
from truenas_pyenclosure.jbof.types import Port
from truenas_pyenclosure.platforms.types import Side
from truenas_pyenclosure.resolve import Enclosure

__all__ = (
    "BAYS",
    "HEALTH_TEXTS",
    "MODEL",
    "PRODUCT",
    "VENDOR_MODEL",
    "fan_text",
    "find_addresses",
    "find_drive_names",
    "is_es24n",
    "last_part",
    "line_text",
    "make_bays",
    "make_port",
    "make_sensors",
    "part_name",
    "power_supply_name",
    "resolve_es24n",
    "sensor_text",
    "status_text",
)

MODEL = "ES24N"
BAYS = 24
# The name of the product in the first document of the shelf, and a part of the model in the document of its chassis
PRODUCT = "ves-vds2249r-RFlex"
VENDOR_MODEL = "vds2249r2"
# The words that `enclosure2.query` uses for the health of a part. They are the words of SES.
HEALTH_TEXTS = MappingProxyType({"OK": "OK", "Warning": "Noncritical", "Critical": "Critical"})


def is_es24n(chassis: Mapping[str, Any]) -> bool:
    """Tell if the shelf is an ES24N by the name that its vendor gave to it.

    The name is not the same on all shelves. The last digit is the generation, and some shelves do not have it.
    """
    model = str(chassis.get("Model")).lower()
    return VENDOR_MODEL in model or model.startswith(VENDOR_MODEL[:-1])


def status_text(part: Mapping[str, Any]) -> str:
    status = part["Status"]
    if status.get("State") == "Absent":
        return "Not installed"
    return HEALTH_TEXTS.get(status.get("Health"), "Unknown")


def part_name(part: Mapping[str, Any]) -> str | None:
    return part.get("Name")


def power_supply_name(part: Mapping[str, Any]) -> str:
    texts = [part.get(key, "") for key in ("Name", "Model", "SerialNumber", "FirmwareVersion", "Manufacturer")]
    if watts := part.get("PowerCapacityWatts"):
        texts.append(f"{watts}W")
    return ",".join(texts)


def line_text(part: Mapping[str, Any]) -> str | None:
    """Return the state of the power that goes into a power supply."""
    return part.get("LineInputStatus") or None


def fan_text(part: Mapping[str, Any]) -> str | None:
    speed = (part.get("SpeedPercent") or {}).get("SpeedRPM")
    texts = [f"SpeedRPM={speed}"] if speed else []
    if part.get("LocationIndicatorActive"):
        texts.append("LocationIndicatorActive")
    return ", ".join(texts) or None


def sensor_text(part: Mapping[str, Any]) -> str | None:
    """Return the reading with its unit. `enclosure2.query` shows nothing for a reading of 0."""
    reading, unit = part.get("Reading"), part.get("ReadingUnits")
    if not reading:
        return None
    return f"{reading} {unit}" if unit else f"{reading}"


def make_sensors(
    kind: str,
    parts: Iterable[Mapping[str, Any]],
    reading_text: Callable[[Mapping[str, Any]], str | None],
    name: Callable[[Mapping[str, Any]], str | None] = part_name,
) -> tuple[Sensor, ...]:
    sensors = {
        part["Id"]: Sensor(
            kind=kind,
            key=part["Id"],
            name=name(part),
            status=None,
            status_text=status_text(part),
            reading_text=reading_text(part),
            is_false_alarm=False,
        )
        for part in parts
        if part.get("Id")
    }
    return tuple(sensors.values())


def make_bays(parts: Sequence[Mapping[str, Any]], drives: Mapping[str, str | None]) -> tuple[Bay, ...]:
    """Return the bays. The number of a bay is the name of its document.

    The drive of a bay is the NVMe drive on this system that has the same serial number. A bay is shown as empty when
    this system does not use the drive in it.
    """
    if len(parts) > BAYS:
        raise BadAnswerError(f"an {MODEL} has {BAYS} bays, but the shelf reports {len(parts)}")
    found = {int(part["Id"]): part for part in parts if part.get("Id", "").isdigit()}
    bays = []
    for number in range(1, len(parts) + 1):
        part = found.get(number, {})
        has_drive = part.get("Status", {}).get("State") not in (None, "", "Absent")
        drive = drives.get(part.get("SerialNumber") or "") if has_drive else None
        light = part.get("LocationIndicatorActive")
        bays.append(
            Bay(
                number=number,
                side=Side.FRONT,
                drive=drive,
                status=SLOT_NOT_INSTALLED if drive is None else SLOT_OK,
                can_identify=True,
                light_is_on=light if isinstance(light, bool) else None,
                ses_slot=None,
                bmc_lights=None,
            )
        )
    return tuple(bays)


def last_part(link: Mapping[str, Any]) -> str:
    """Return the name of the document to which a link goes."""
    return str(link["@odata.id"]).rpartition("/")[2]


def find_addresses(interface: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the IPv4 addresses of a port. The shelf reports 0.0.0.0 for a port that has no address."""
    rows = interface.get("IPv4Addresses") or ()
    return tuple(row["Address"] for row in rows if row.get("Address") not in (None, "", "0.0.0.0"))


def make_port(name: str, interface: Mapping[str, Any]) -> Port:
    return Port(
        name=name,
        mac_address=interface["MACAddress"],
        addresses=find_addresses(interface),
        link_is_up=interface.get("LinkStatus") == "LinkUp",
    )


def find_drive_names(parts: Iterable[Mapping[str, Any]]) -> dict[int, str]:
    """Return the NQN of each drive by its bay. An empty bay also has an NQN, so only the state says if it counts."""
    names = {}
    for part in parts:
        endpoints = (part.get("Links") or {}).get("Endpoints")
        is_on = (part.get("Status") or {}).get("State") == "Enabled"
        if is_on and endpoints and part.get("Id", "").isdigit() and (name := last_part(endpoints[0])):
            names[int(part["Id"])] = name
    return names


def resolve_es24n(documents: Mapping[str, Any], drives: Mapping[str, str | None], identifier: str) -> Enclosure:
    bays = make_bays(documents["drives"]["Members"], drives)
    power_supplies = documents["power"]["PowerSupplies"]["Members"]
    fans = documents["thermal"]["Fans"]["Members"]
    temperatures, voltages = (
        [part for part in documents["sensors"]["Members"] if part.get("ReadingType") == kind]
        for kind in ("Temperature", "Voltage")
    )
    return Enclosure(
        model=MODEL,
        identifier=identifier,
        name=f"{MODEL} JBoF Enclosure",
        conditions=("OK",),
        is_controller=False,
        rackmount=True,
        device=None,
        bays=bays,
        bay_counts=MappingProxyType(dict.fromkeys(Side, 0) | {Side.FRONT: len(bays)}),
        sensors=(
            *make_sensors("Power Supply", power_supplies, line_text, power_supply_name),
            *make_sensors("Cooling", fans, fan_text),
            *make_sensors("Temperature Sensors", temperatures, sensor_text),
            *make_sensors("Voltage Sensor", voltages, sensor_text),
        ),
    )
