from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from truenas_pydisk.errors import CommandError

from truenas_pyenclosure.ses import parse_device, read, read_pages

FD = 42


class FakeEnclosure:
    """An enclosure that answers with the pages of a capture and refuses each other page."""

    def __init__(self, pages: dict[int, bytes]) -> None:
        self.pages = pages
        self.commands: list[bytes] = []

    def send_command(self, fd: int, cdb: bytes, *, data_in_length: int, timeout_ms: int) -> bytes:
        assert (fd, data_in_length, timeout_ms) == (FD, 0xFFFC, 60000)
        self.commands.append(cdb)
        if cdb[2] not in self.pages:
            raise CommandError("refused", status=2, reservation_conflict=False)
        return self.pages[cdb[2]]


@pytest.fixture
def enclosure(monkeypatch: pytest.MonkeyPatch) -> FakeEnclosure:
    capture: dict[str, Any] = json.loads((Path(__file__).parent / "captures" / "h30.json").read_text())
    pages = next(iter(capture["pages"].values()))
    fake = FakeEnclosure({int(page, 16): bytes.fromhex(data) for page, data in pages.items()})
    monkeypatch.setattr(read, "send_command", fake.send_command)
    return fake


def list_as_supported(enclosure: FakeEnclosure, *pages: int) -> None:
    enclosure.pages[0x00] = bytes((0, 0, 0, len(pages), *pages))


def test_the_commands_and_the_pages(enclosure: FakeEnclosure) -> None:
    pages = read_pages(FD)
    assert [command.hex(" ") for command in enclosure.commands] == [
        "1c 01 00 ff fc 00",
        "1c 01 01 ff fc 00",
        "1c 01 02 ff fc 00",
        "1c 01 07 ff fc 00",
        "1c 01 0a ff fc 00",
    ]
    assert pages == {page: data for page, data in enclosure.pages.items() if page}
    assert parse_device(pages).elements


def test_a_page_that_is_not_supported_is_left_out(enclosure: FakeEnclosure) -> None:
    list_as_supported(enclosure, 0x00, 0x01, 0x02, 0x07)
    assert list(read_pages(FD)) == [0x01, 0x02, 0x07]


def test_the_necessary_pages_are_read_when_they_are_not_listed(enclosure: FakeEnclosure) -> None:
    list_as_supported(enclosure, 0x00)
    assert list(read_pages(FD)) == [0x01, 0x02]


@pytest.mark.parametrize("page", [0x00, 0x01, 0x02, 0x07, 0x0A])
def test_a_listed_page_that_cannot_be_read_is_an_error(enclosure: FakeEnclosure, page: int) -> None:
    del enclosure.pages[page]
    with pytest.raises(CommandError):
        read_pages(FD)
