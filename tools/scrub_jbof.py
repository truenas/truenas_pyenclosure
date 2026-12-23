from __future__ import annotations

import argparse
from ipaddress import ip_address
import json
from pathlib import Path
import re
from typing import Any

from tools.scrub import format_json
from truenas_pyenclosure.jbof import PRODUCTS

__all__ = (
    "KEPT_KEYS",
    "MODELS",
    "NQN",
    "find_values",
    "main",
    "make_network_replacements",
    "replace_values",
    "scrub_jbofs",
    "select_documents",
    "select_keys",
    "select_rdma",
)

MODELS = frozenset(product.model for product in PRODUCTS)
# The name of a drive on the network. It has the serial number of the shelf in it.
NQN = re.compile(r'nqn\.[^"/]+')
# Only these keys stay, because a document of a JBOF has private values in many places.
KEPT_KEYS = frozenset(
    (
        *("Fans", "Members", "PowerSupplies", "SpeedPercent", "Status"),
        *(
            "FirmwareVersion",
            "Id",
            "Manufacturer",
            "Model",
            "Name",
            "Product",
            "RedfishVersion",
            "SerialNumber",
            "UUID",
        ),
        *("Health", "LineInputStatus", "LocationIndicatorActive", "PowerCapacityWatts", "SpeedRPM", "State"),
        *("Reading", "ReadingType", "ReadingUnits"),
        *("@odata.id", "Address", "Endpoints", "IPv4Addresses", "LinkStatus", "Links", "MACAddress"),
    )
)


def select_keys(value: Any) -> Any:
    """Return JSON data with only the keys that the library needs."""
    if isinstance(value, dict):
        return {key: select_keys(item) for key, item in value.items() if key in KEPT_KEYS}
    return [select_keys(item) for item in value] if isinstance(value, list) else value


def select_documents(documents: dict[str, Any]) -> dict[str, Any]:
    """Return the documents of one JBOF with only the keys that the library needs."""
    result = {name: select_keys(document) for name, document in documents.items()}
    network = documents.get("network", {})
    return result | {"network": {path: select_keys(document) for path, document in network.items()}}


def select_rdma(capture: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Return the files and the links of the NVMe controllers that are connected through RDMA."""
    files, links = capture["files"], capture["links"]
    names = [
        path.split("/")[2]
        for path, text in files.items()
        if path.startswith("class/nvme/") and path.endswith("/transport") and text.strip() == "rdma"
    ]
    kept_files = [f"class/nvme/{name}/{file}" for name in names for file in ("transport", "serial")]
    kept_links = [path for name in names for path in (f"class/nvme/{name}", f"class/block/{name}n1")]
    return ({path: files[path] for path in kept_files}, {path: links[path] for path in kept_links if path in links})


def find_values(value: Any, name: str) -> set[str]:
    """Return each value that JSON data has for the key `name`."""
    if isinstance(value, dict):
        found = {value[name]} if value.get(name) else set()
        return found.union(*(find_values(item, name) for item in value.values()))
    return set().union(*(find_values(item, name) for item in value)) if isinstance(value, list) else set()


def make_network_replacements(selected: list[Any]) -> dict[str, str]:
    """Return a replacement for each address and name on the network.

    The replacements are from the ranges for documentation. The addresses that start with 169.254 stay, because
    middleware gives the same ones to each JBOF.
    """
    names = sorted(set(NQN.findall(json.dumps(selected))))
    macs = sorted(find_values(selected, "MACAddress"))
    addresses = [ip_address(text) for text in find_values(selected, "Address")]
    private = [str(address) for address in sorted(addresses, key=int) if not address.is_link_local and int(address)]
    replacements = {name: f"nqn.2014-08.com.example:drive.{number:02d}" for number, name in enumerate(names, 1)}
    replacements |= {mac: f"00:00:5E:00:53:{number:02X}" for number, mac in enumerate(macs, 1)}
    # The longest address is first, because a short one can be the start of it.
    numbers = sorted(enumerate(private, 1), key=lambda item: len(item[1]), reverse=True)
    return replacements | {address: f"192.0.2.{number}" for number, address in numbers}


def replace_values(value: Any, replacements: dict[str, str]) -> Any:
    """Replace each private value in the keys and the texts of JSON data."""
    if isinstance(value, dict):
        return {replace_values(key, replacements): replace_values(item, replacements) for key, item in value.items()}
    if isinstance(value, list):
        return [replace_values(item, replacements) for item in value]
    if isinstance(value, str):
        for private, public in replacements.items():
            value = value.replace(private, public)
    return value


def scrub_jbofs(capture: dict[str, Any]) -> dict[str, Any]:
    """Return the JBOFs of a capture without their private values and without the system to which they are connected.

    The same value always gets the same replacement, so the serial number of a drive is the same in the JBOF and in
    sysfs.
    """
    files, links = select_rdma(capture)
    before, after = (
        {uuid: select_documents(documents) for uuid, documents in capture[key].items()}
        for key in ("jbofs", "jbofs_after")
    )
    selected = {
        "format": capture["format"],
        "truenas_version": capture["truenas_version"].split("-")[0],
        "problems": [],
        "files": files,
        "links": links,
        "pages": {},
        "jbofs": before,
        "jbofs_after": after,
        # middleware uses the name as the label when the user did not write a label.
        "enclosure2_query": [
            entry | {"label": entry["name"]} for entry in capture["enclosure2_query"] if entry["model"] in MODELS
        ],
    }
    # The private values come from all that was read, so a value is also replaced when its own document is not kept.
    documents = [capture["jbofs"], capture["jbofs_after"]]
    serials = find_values(documents, "SerialNumber")
    serials |= {text.strip() for path, text in files.items() if path.endswith("/serial") and text.strip()}
    uuids = find_values(documents, "UUID") | set(capture["jbofs"])
    in_order = sorted(serials, key=lambda serial: (len(serial), serial))
    replacements = make_network_replacements([before, after])
    replacements |= {serial: f"X{number:0{len(serial) - 1}d}" for number, serial in enumerate(in_order, 1)}
    replacements |= {uuid: f"00000000-0000-0000-0000-{number:012d}" for number, uuid in enumerate(sorted(uuids), 1)}
    result: dict[str, Any] = replace_values(selected, replacements)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a public capture of the JBOFs from the output of capture.py.")
    parser.add_argument("capture", type=Path)
    parser.add_argument("output", type=Path, help="for example tests/captures/jbof/es24n.json")
    arguments = parser.parse_args()
    capture = json.loads(arguments.capture.read_text())
    if not capture["jbofs"] or not capture["enclosure2_query"]:
        parser.error(f"{arguments.capture} has no JBOF, or no answer of enclosure2.query")
    arguments.output.write_text(format_json(scrub_jbofs(capture)))


if __name__ == "__main__":
    main()
