from __future__ import annotations

import struct

from truenas_pydisk.scsi import send_command

from truenas_pyenclosure.constants import (
    ADDITIONAL_STATUS_PAGE,
    CONFIGURATION_PAGE,
    DESCRIPTOR_PAGE,
    RECEIVE_DIAGNOSTIC,
    STATUS_PAGE,
    SUPPORTED_PAGES_PAGE,
)
from truenas_pyenclosure.ses.pages import parse_supported_pages

__all__ = ("PAGE_LENGTH", "TIMEOUT_MS", "read_page", "read_pages")

# libsg3, which middleware used before this library, has the same length and the same timeout.
PAGE_LENGTH = 0xFFFC
TIMEOUT_MS = 60000


def read_page(fd: int, page: int) -> bytes:
    """Send RECEIVE DIAGNOSTIC RESULTS for `page` to an open `/dev/sg` device and return the page."""
    cdb = struct.pack(">BBBHx", RECEIVE_DIAGNOSTIC, 1, page, PAGE_LENGTH)
    return send_command(fd, cdb, data_in_length=PAGE_LENGTH, timeout_ms=TIMEOUT_MS)


def read_pages(fd: int) -> dict[int, bytes]:
    """Read the pages that `parse_device` needs from an open `/dev/sg` device.

    Leave out page 0x07 or 0x0A only when the enclosure does not list it as supported. When a listed page cannot be
    read, raise the error, because without page 0x0A a slot can get a different number.
    """
    supported = parse_supported_pages(read_page(fd, SUPPORTED_PAGES_PAGE))
    optional = (page for page in (DESCRIPTOR_PAGE, ADDITIONAL_STATUS_PAGE) if page in supported)
    return {page: read_page(fd, page) for page in (CONFIGURATION_PAGE, STATUS_PAGE, *optional)}
