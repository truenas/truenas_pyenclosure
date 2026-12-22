from __future__ import annotations

from dataclasses import dataclass
import struct

from truenas_pyenclosure.constants import (
    ADDITIONAL_STATUS_PAGE,
    CONFIGURATION_PAGE,
    DESCRIPTOR_PAGE,
    SCSI_PROTOCOL_ATA,
    SCSI_PROTOCOL_FCP,
    SCSI_PROTOCOL_PCIE,
    SCSI_PROTOCOL_SAS,
    STATUS_PAGE,
    SUPPORTED_PAGES_PAGE,
)
from truenas_pyenclosure.errors import PageError

__all__ = (
    "CONDITIONS",
    "AdditionalStatus",
    "Configuration",
    "ElementGroup",
    "Status",
    "page_contents",
    "parse_additional_status",
    "parse_configuration",
    "parse_descriptors",
    "parse_status",
    "parse_supported_pages",
    "reported_slot",
    "take",
)

# The bits in byte 1 of the status page with the names that enclosure2.query shows.
CONDITIONS = ((0x10, "INVOP"), (0x08, "INFO"), (0x04, "NON-CRIT"), (0x02, "CRIT"), (0x01, "UNRECOV"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ElementGroup:
    """Elements of one type that come one after the other in each page.

    `count` does not include the overall element, which comes before the elements of its group.
    """

    kind: int
    count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Configuration:
    """Page 0x01, which gives the order of the elements in the other pages."""

    identifier: str
    groups: tuple[ElementGroup, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Status:
    """Page 0x02. `values` has the four status bytes of each element as one number, with the overall elements."""

    conditions: tuple[str, ...]
    values: tuple[int, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class AdditionalStatus:
    """One descriptor of page 0x0A.

    `index` is the position of the element. The overall elements are part of the count only when `counts_overall` is
    true. `slot` is `None` when the enclosure marks the descriptor as invalid or the protocol has no slot number.
    """

    index: int
    counts_overall: bool
    slot: int | None


def page_contents(page: bytes, code: int) -> bytes:
    """Return the page `code` without the bytes that some enclosures send after its contents."""
    if len(page) < 4:
        raise PageError(f"SES page {code:#04x} has only {len(page)} bytes")
    if page[0] != code:
        raise PageError(f"The enclosure sent SES page {page[0]:#04x} in place of page {code:#04x}")
    end = 4 + int.from_bytes(page[2:4])
    if len(page) < end:
        raise PageError(f"SES page {code:#04x} has {len(page)} bytes but its header says {end}")
    return page[:end]


def take(contents: bytes, offset: int, length: int) -> bytes:
    """Return `length` bytes of the contents of a page, or raise `PageError` when the contents end before that."""
    if offset + length > len(contents):
        raise PageError(f"SES page {contents[0]:#04x} ends at byte {len(contents)} but needs {offset + length} bytes")
    return contents[offset : offset + length]


def parse_supported_pages(page: bytes) -> frozenset[int]:
    """Return the codes of the pages that the enclosure supports from page 0x00."""
    return frozenset(page_contents(page, SUPPORTED_PAGES_PAGE)[4:])


def parse_configuration(page: bytes) -> Configuration:
    """Return the identifier of the enclosure and the groups of its elements from page 0x01."""
    contents = page_contents(page, CONFIGURATION_PAGE)
    enclosures = []
    offset, group_count = 8, 0
    for _ in range(contents[1] + 1):
        length = take(contents, offset, 4)[3] + 4
        enclosures.append(take(contents, offset, length))
        group_count += enclosures[-1][2]
        offset += length
    if len(enclosures[0]) < 12:
        raise PageError("SES page 0x01 has no identifier for the enclosure")
    headers = struct.iter_unpack("BBxx", take(contents, offset, 4 * group_count))
    return Configuration(
        identifier=enclosures[0][4:12].hex(),
        groups=tuple(ElementGroup(kind=kind, count=count) for kind, count in headers),
    )


def parse_status(page: bytes, count: int) -> Status:
    """Return the condition of the enclosure and the status of its `count` elements from page 0x02."""
    contents = page_contents(page, STATUS_PAGE)
    return Status(
        conditions=tuple(name for bit, name in CONDITIONS if contents[1] & bit) or ("OK",),
        values=struct.unpack(f">{count}I", take(contents, 8, 4 * count)),
    )


def parse_descriptors(page: bytes, count: int) -> tuple[str | None, ...]:
    """Return the text of each of the `count` elements from page 0x07, or `None` for an element without a text."""
    contents = page_contents(page, DESCRIPTOR_PAGE)
    texts: list[str | None] = []
    offset = 8
    for _ in range(count):
        length = int.from_bytes(take(contents, offset, 4)[2:])
        text = take(contents, offset + 4, length)
        texts.append(text.partition(b"\0")[0].decode(errors="replace").strip() if text else None)
        offset += 4 + length
    return tuple(texts)


def reported_slot(descriptor: bytes) -> int | None:
    """Return the slot number in a descriptor of page 0x0A, or `None` when it has no valid slot number."""
    if descriptor[0] & 0x80:
        return None
    if len(descriptor) < 8:
        raise PageError(f"SES page 0x0a has a descriptor of only {len(descriptor)} bytes")
    protocol = descriptor[0] & 0x0F
    if protocol == SCSI_PROTOCOL_ATA:
        return int.from_bytes(descriptor[4:8])
    if protocol in (SCSI_PROTOCOL_FCP, SCSI_PROTOCOL_SAS, SCSI_PROTOCOL_PCIE):
        return descriptor[7]
    return None


def parse_additional_status(page: bytes) -> tuple[AdditionalStatus, ...]:
    """Return the descriptors of page 0x0A that say which element they are for."""
    contents = page_contents(page, ADDITIONAL_STATUS_PAGE)
    if len(contents) < 8:
        raise PageError(f"SES page 0x0a has only {len(contents)} bytes")
    found = []
    offset = 8
    while offset < len(contents):
        length = take(contents, offset, 2)[1] + 2
        descriptor = take(contents, offset, length)
        offset += length
        if not descriptor[0] & 0x10:
            continue
        if length < 4:
            raise PageError(f"SES page 0x0a has a descriptor of only {length} bytes")
        found.append(
            AdditionalStatus(
                index=descriptor[3],
                counts_overall=descriptor[2] & 0x03 == 1,
                slot=reported_slot(descriptor),
            )
        )
    return tuple(found)
