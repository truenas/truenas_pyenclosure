from __future__ import annotations

from types import MappingProxyType
from typing import Any

from truenas_pyenclosure.errors import BadAnswerError, NotFoundError, UnknownJbofError
from truenas_pyenclosure.jbof.es24n.resolve import (
    MODEL,
    PRODUCT,
    find_addresses,
    find_drive_names,
    is_es24n,
    last_part,
    make_port,
)
from truenas_pyenclosure.jbof.types import Port
from truenas_pyenclosure.redfish import RedfishClient

__all__ = (
    "CHASSIS",
    "DOCUMENTS",
    "MANAGERS",
    "ROOT",
    "bay_path",
    "card_path",
    "port_path",
    "read_drive_names",
    "read_management_addresses",
    "read_members",
    "read_port_names",
    "read_ports",
    "read_root",
)

ROOT = "/redfish/v1"
CHASSIS = f"{ROOT}/Chassis/2U24"
# The IOMs
MANAGERS = f"{ROOT}/Managers"
# The parts of the shelf that change. `$expand` puts all members of a list into one answer.
DOCUMENTS = MappingProxyType(
    {
        "drives": f"{CHASSIS}/Drives?$expand=*",
        "power": f"{CHASSIS}/PowerSubsystem?$expand=*($levels=2)",
        "sensors": f"{CHASSIS}/Sensors?$expand=*",
        "thermal": f"{CHASSIS}/ThermalSubsystem?$expand=*($levels=2)",
    }
)


def bay_path(bay: int) -> str:
    return f"{CHASSIS}/Drives/{bay}"


def card_path(iom: str) -> str:
    """Return the path of the network card in an IOM that connects the drives to the network."""
    return f"{ROOT}/Chassis/{iom}/NetworkAdapters/1"


def port_path(name: str) -> str:
    """Return the path of a port. Its name has the IOM and the port of the card, such as `IOM1/Ethernet2`."""
    iom, _, port = name.partition("/")
    return f"{card_path(iom)}/NetworkDeviceFunctions/{port}/EthernetInterfaces/1"


def read_root(client: RedfishClient) -> dict[str, Any]:
    """Return the first document of an ES24N. It has the UUID and needs no login.

    The model is only read when the product has a name that is not known. Each request takes long, because the shelf
    needs most of the time to make the connection.
    """
    try:
        root = client.get(ROOT)
        chassis = None if root.get("Product") == PRODUCT else client.get(CHASSIS)
    except NotFoundError as error:
        raise UnknownJbofError(f"{client.address}: this is not an {MODEL}") from error
    if chassis is not None and not is_es24n(chassis):
        raise UnknownJbofError(f"{client.address}: this is not an {MODEL} but a {chassis.get('Model')!r}")
    if not root.get("UUID"):
        raise BadAnswerError(f"{client.address}: the shelf has no UUID")
    return root


def read_members(client: RedfishClient, path: str) -> list[dict[str, str]]:
    """Return the links of a list.

    `$expand` is not used here, because it adds a second management interface of the IOM that is not in the list. Its
    address is 169.254.1.1, and no other system can reach it.
    """
    members: list[dict[str, str]] = client.get(path)["Members"]
    return members


def read_management_addresses(client: RedfishClient) -> tuple[str, ...]:
    addresses: list[str] = []
    for manager in read_members(client, MANAGERS):
        for interface in read_members(client, f"{manager['@odata.id']}/EthernetInterfaces"):
            addresses += find_addresses(client.get(interface["@odata.id"]))
    return tuple(addresses)


def read_port_names(client: RedfishClient) -> list[str]:
    """Return the names in order. The shelf gives no fixed order, because each IOM puts itself first."""
    names = []
    for manager in read_members(client, MANAGERS):
        iom = last_part(manager)
        ports = read_members(client, f"{card_path(iom)}/NetworkDeviceFunctions")
        names += [f"{iom}/{last_part(port)}" for port in ports]
    return sorted(names)


def read_ports(client: RedfishClient) -> tuple[Port, ...]:
    return tuple(make_port(name, client.get(port_path(name))) for name in read_port_names(client))


def read_drive_names(client: RedfishClient) -> dict[int, str]:
    return find_drive_names(client.get(DOCUMENTS["drives"])["Members"])
