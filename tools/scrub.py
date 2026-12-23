from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator, Set
import json
from pathlib import Path
import re
from typing import Any

from truenas_pyenclosure.jbof import PRODUCTS

__all__ = (
    "ADDRESS",
    "JBOF_MODELS",
    "KEPT_PARTS",
    "KEPT_PCI_CLASSES",
    "LINE_LENGTH",
    "LOCAL_ADDRESS",
    "MAC",
    "PADDING",
    "PCI_DEVICES",
    "SERIAL",
    "Scrubber",
    "WORDS",
    "format_json",
    "is_needed",
    "json_lines",
    "main",
    "scrub",
    "select",
)

ADDRESS = re.compile(r"(?<![0-9A-Za-z])(0x)?(5[0-9A-Fa-f]{15})(?![0-9A-Za-z])")
LOCAL_ADDRESS = re.compile(r"3[0-9A-Fa-f]{15}")
MAC = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}(?![0-9A-Za-z:])")
SERIAL = re.compile(r"(?<![0-9A-Za-z])[0-9A-Z]{8,}(?![0-9A-Za-z])")
# Text that looks like a serial number and is not one.
WORDS = frozenset(("ENCLOSURE",))
# Each other part is left out, because this tool does not replace the private values in it. tools/scrub_jbof.py makes a
# capture of the JBOFs.
KEPT_PARTS = (
    "format",
    "truenas_version",
    "kernel",
    "problems",
    "files",
    "links",
    "pages",
    "status_after",
    "enclosure2_query",
)
JBOF_MODELS = frozenset(product.model for product in PRODUCTS)
PCI_DEVICES = "bus/pci/devices/"
# Bridges and the controllers of SATA, SAS and NVMe disks.
KEPT_PCI_CLASSES = ("0x0604", "0x0106", "0x0107", "0x0108")
# A page can be longer than its contents. These bytes are enough for a test to see that.
PADDING = 4
# A value that is not longer than this stays on one line.
LINE_LENGTH = 400


def is_needed(path: str, dropped: Set[str]) -> bool:
    """Tell if the library needs this path of sysfs. `dropped` has the addresses of the other PCI devices."""
    # The ACPI path of a PCI device is also in its firmware_node directory.
    return not path.startswith("bus/acpi/") and not (path.startswith(PCI_DEVICES) and path.split("/")[3] in dropped)


def select(capture: dict[str, Any]) -> dict[str, Any]:
    """Return the parts of a capture that the library needs."""
    files, links = capture["files"], capture["links"]
    dropped = {
        name.split("/")[3]
        for name, value in files.items()
        if name.startswith(PCI_DEVICES) and name.endswith("/class") and not value.startswith(KEPT_PCI_CLASSES)
    }
    answer = [
        # middleware uses the name as the label when the user did not write a label.
        enclosure | {"label": enclosure["name"]}
        for enclosure in capture["enclosure2_query"]
        if enclosure["model"] not in JBOF_MODELS
    ]
    version = re.match(r"[\d.]*\d", capture["truenas_version"])
    return {name: capture[name] for name in KEPT_PARTS} | {
        "truenas_version": version[0] if version else "",
        "files": {name: value for name, value in files.items() if is_needed(name, dropped)},
        "links": {name: value for name, value in links.items() if is_needed(name, dropped)},
        "enclosure2_query": answer,
    }


class Scrubber:
    """Replaces the private values of one capture.

    The same value always gets the same replacement of the same length, so a slot has the same name in sysfs, in the
    page and in the answer of middleware. Addresses keep their order and their vendor. An address that starts with 3 is
    a locally assigned number that many systems have, so it stays.
    """

    def __init__(self, words: frozenset[str] = WORDS) -> None:
        self.words = words
        self.found: dict[str, set[str]] = {"address": set(), "mac": set(), "serial": set()}
        self.replacements: dict[str, str] = {}
        self.collecting = True

    def finish_collecting(self) -> None:
        self.collecting = False
        for number, value in enumerate(sorted(self.found["address"]), 1):
            self.replacements[value] = f"{value[:7]}{number:09x}"
        for number, value in enumerate(sorted(self.found["mac"]), 1):
            self.replacements[value] = f"02:00:00:00:{number >> 8:02x}:{number & 0xFF:02x}"
        for number, value in enumerate(sorted(self.found["serial"], key=lambda value: (len(value), value)), 1):
            self.replacements[value] = f"X{number:0{len(value) - 1}d}"

    def replace(self, kind: str, value: str) -> str:
        if self.collecting:
            self.found[kind].add(value)
            return value
        return self.replacements[value]

    def address(self, match: re.Match[str]) -> str:
        value = self.replace("address", match[2].lower())
        return (match[1] or "") + (value.upper() if match[2].isupper() else value)

    def serial(self, match: re.Match[str]) -> str:
        value = match[0]
        if value in self.words or ADDRESS.fullmatch(value) or LOCAL_ADDRESS.fullmatch(value) or set(value) == {"0"}:
            return value
        return self.replace("serial", value)

    def text(self, value: str) -> str:
        value = ADDRESS.sub(self.address, value)
        value = MAC.sub(lambda match: self.replace("mac", match[0].lower()), value)
        return SERIAL.sub(self.serial, value)

    def raw_text(self, value: bytearray) -> bytes:
        return self.text(value.decode("latin-1")).encode("latin-1")

    def configuration(self, page: bytearray) -> None:
        """Page 0x01 has the identifier of each enclosure and the text of each element type."""
        offset, type_count = 8, 0
        for _ in range(page[1] + 1):
            end = offset + page[offset + 3] + 4
            type_count += page[offset + 2]
            identifier = page[offset + 4 : offset + 12].hex()
            page[offset + 4 : offset + 12] = bytes.fromhex(self.text(identifier))
            page[offset + 40 : end] = bytes(end - offset - 40)
            offset = end
        text = offset + 4 * type_count
        for header in range(offset, text, 4):
            length = page[header + 3]
            page[text : text + length] = self.raw_text(page[text : text + length])
            text += length

    def descriptors(self, page: bytearray) -> None:
        """Page 0x07 has the text of each element."""
        offset, end = 8, 4 + int.from_bytes(page[2:4])
        while offset + 4 <= end:
            start, offset = offset + 4, offset + 4 + int.from_bytes(page[offset + 2 : offset + 4])
            page[start:offset] = self.raw_text(page[start:offset])

    def additional_status(self, page: bytearray) -> None:
        """Page 0x0A has the slot number in the first 8 bytes of each descriptor, where drivers/scsi/ses.c reads it.

        After them are the addresses, the model and the serial number of the drive.
        """
        offset, end = 8, 4 + int.from_bytes(page[2:4])
        while offset + 2 <= end:
            start, offset = offset + 8, offset + 2 + page[offset + 1]
            if start < offset:
                page[start:offset] = bytes(offset - start)

    def page(self, code: str, value: str) -> str:
        page = bytearray.fromhex(value)
        del page[4 + int.from_bytes(page[2:4]) + PADDING :]
        parsers: dict[str, Callable[[bytearray], None]] = {
            "0x01": self.configuration,
            "0x07": self.descriptors,
            "0x0a": self.additional_status,
        }
        if code in parsers:
            parsers[code](page)
        return page.hex()

    def tree(self, value: Any) -> Any:
        """Replace the text in the keys and the values of JSON data."""
        if isinstance(value, dict):
            return {self.text(key): self.tree(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.tree(item) for item in value]
        return self.text(value) if isinstance(value, str) else value

    def capture(self, capture: dict[str, Any]) -> dict[str, Any]:
        result = dict(capture)
        for key in ("pages", "status_after"):
            result[key] = {
                device: {code: self.page(code, page) for code, page in pages.items()}
                for device, pages in capture[key].items()
            }
        for key in ("problems", "links", "enclosure2_query"):
            result[key] = self.tree(capture[key])
        # The capture tool saves only the DMI files that do not identify one system, and a board version can look like
        # a serial number.
        result["files"] = {
            self.text(name): value if name.startswith("class/dmi/") else self.text(value)
            for name, value in capture["files"].items()
        }
        return result


def scrub(capture: dict[str, Any]) -> dict[str, Any]:
    selected = select(capture)
    # The library recognizes an enclosure by its vendor and product, and a vendor such as CELESTIC looks like a serial
    # number.
    products = {
        word
        for name, value in selected["files"].items()
        if name.startswith("bus/scsi/devices/")
        for word in SERIAL.findall(value)
    }
    scrubber = Scrubber(WORDS | products)
    scrubber.capture(selected)
    scrubber.finish_collecting()
    return scrubber.capture(selected)


def json_lines(value: Any) -> Iterator[str]:
    short = json.dumps(value)
    if len(short) <= LINE_LENGTH or not isinstance(value, (dict, list)):
        yield short
        return
    if isinstance(value, dict):
        opening, closing = "{", "}"
        entries = [(f"{json.dumps(key)}: ", item) for key, item in value.items()]
    else:
        opening, closing = "[", "]"
        entries = [("", item) for item in value]
    yield opening
    for number, (prefix, item) in enumerate(entries, 1):
        lines = list(json_lines(item))
        lines[0] = prefix + lines[0]
        if number < len(entries):
            lines[-1] += ","
        yield from lines
    yield closing


def format_json(value: Any) -> str:
    """Return JSON with one item on each line, so that a changed value is one changed line."""
    return "\n".join(json_lines(value)) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a capture that can be public from the output of capture.py.")
    parser.add_argument("capture", type=Path)
    parser.add_argument("output", type=Path, help="for example tests/captures/m60.json")
    arguments = parser.parse_args()
    capture = json.loads(arguments.capture.read_text())
    if not capture["enclosure2_query"]:
        parser.error(f"{arguments.capture} has no answer of enclosure2.query, so a test cannot use it")
    arguments.output.write_text(format_json(scrub(capture)))


if __name__ == "__main__":
    main()
