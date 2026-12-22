from __future__ import annotations

from collections.abc import Callable
from functools import partial
import json
from pathlib import Path

import pytest

from truenas_pyenclosure.errors import PageError
from truenas_pyenclosure.ses.pages import (
    page_contents,
    parse_additional_status,
    parse_configuration,
    parse_descriptors,
    parse_status,
    parse_supported_pages,
)

CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))


def build_page(code: int, contents: bytes, *, byte1: int = 0) -> bytes:
    """Return a page with a correct length. `contents` starts at byte 4."""
    return bytes((code, byte1)) + len(contents).to_bytes(2) + contents


def shorten(page: bytes, length: int) -> bytes:
    """Return the first `length` bytes of the page with a header that gives this length."""
    return page[:2] + (length - 4).to_bytes(2) + page[4:length]


def cut_everywhere[T](parse: Callable[[bytes], T], page: bytes) -> list[T | None]:
    """Return one result for each length from 4 to the length of the page. It is `None` for a `PageError`."""
    results: list[T | None] = []
    for length in range(4, len(page) + 1):
        try:
            results.append(parse(shorten(page, length)))
        except PageError:
            results.append(None)
    return results


def expect_result_from[T](needed: int, result: T, page: bytes) -> list[T | None]:
    """Return what `cut_everywhere` gives when the parser needs the first `needed` bytes of the page."""
    return [None if length < needed else result for length in range(4, len(page) + 1)]


@pytest.mark.parametrize("path", CAPTURES, ids=lambda path: path.stem)
def test_a_page_that_is_cut_is_an_error_until_it_has_all_elements(path: Path) -> None:
    for pages in json.loads(path.read_text())["pages"].values():
        configuration, status, descriptors, additional = (
            page_contents(bytes.fromhex(pages[name]), int(name, 16)) for name in ("0x01", "0x02", "0x07", "0x0a")
        )
        result = parse_configuration(configuration)
        needed = 8 + configuration[11] + 4 + 4 * len(result.groups)
        assert cut_everywhere(parse_configuration, configuration) == expect_result_from(needed, result, configuration)

        count = sum(group.count + 1 for group in result.groups)
        read_status, read_texts = partial(parse_status, count=count), partial(parse_descriptors, count=count)
        assert cut_everywhere(read_status, status) == expect_result_from(8 + 4 * count, read_status(status), status)
        needed = 8
        for _ in range(count):
            needed += 4 + int.from_bytes(descriptors[needed + 2 : needed + 4])
        expected = expect_result_from(needed, read_texts(descriptors), descriptors)
        assert cut_everywhere(read_texts, descriptors) == expected

        # Page 0x0A does not say how many descriptors it has, so a cut between two of them gives the ones before it.
        slots = parse_additional_status(additional)
        ends = [8]
        while ends[-1] < len(additional):
            ends.append(ends[-1] + 2 + additional[ends[-1] + 1])
        for length, found in enumerate(cut_everywhere(parse_additional_status, additional), start=4):
            assert (found is not None) == (length in ends)
            assert found is None or found == slots[: len(found)]


@pytest.mark.parametrize("length", range(12))
def test_a_page_that_is_shorter_than_its_header_says_is_an_error(length: int) -> None:
    page = build_page(0x02, bytes(8))
    with pytest.raises(PageError):
        page_contents(page[:length], 0x02)


def test_the_bytes_after_the_contents_are_not_part_of_the_page() -> None:
    page = build_page(0x02, bytes(8))
    assert page_contents(page + b"\xff" * 100, 0x02) == page


def test_a_different_page_is_an_error() -> None:
    with pytest.raises(PageError, match="0x09 in place of page 0x02"):
        page_contents(build_page(0x09, bytes(8)), 0x02)


def test_supported_pages() -> None:
    assert parse_supported_pages(build_page(0x00, bytes((0x00, 0x01, 0x0A))) + b"\x07") == {0x00, 0x01, 0x0A}


def test_the_configuration_of_an_enclosure_with_a_subenclosure() -> None:
    first = bytes((0x11, 0, 2, 36)) + bytes.fromhex("5000000000000001") + bytes(28)
    second = bytes((0x11, 1, 1, 40)) + bytes.fromhex("5000000000000002") + bytes(32)
    headers = bytes((0x17, 12, 0, 3, 0x04, 2, 0, 0, 0x03, 1, 1, 0))
    configuration = parse_configuration(build_page(0x01, bytes(4) + first + second + headers + b"abc", byte1=1))
    assert configuration.identifier == "5000000000000001"
    assert [(group.kind, group.count) for group in configuration.groups] == [(0x17, 12), (0x04, 2), (0x03, 1)]


def test_a_configuration_without_an_identifier_is_an_error() -> None:
    with pytest.raises(PageError, match="no identifier"):
        parse_configuration(build_page(0x01, bytes(4) + bytes((0, 0, 0, 4)) + bytes(20)))


@pytest.mark.parametrize(
    ("byte1", "conditions"),
    [
        (0x00, ("OK",)),
        (0x10, ("INVOP",)),
        (0x08, ("INFO",)),
        (0x04, ("NON-CRIT",)),
        (0x02, ("CRIT",)),
        (0x01, ("UNRECOV",)),
        (0x0A, ("INFO", "CRIT")),
        (0xE0, ("OK",)),
    ],
)
def test_the_conditions_of_an_enclosure(byte1: int, conditions: tuple[str, ...]) -> None:
    assert parse_status(build_page(0x02, bytes(4), byte1=byte1), 0).conditions == conditions


def test_the_text_of_an_element() -> None:
    texts = (b"", b"  Fan 1 \0junk", b"\0\0", b"caf\xe9")
    contents = bytes(4) + b"".join(b"\xff\xff" + len(text).to_bytes(2) + text for text in texts)
    assert parse_descriptors(build_page(0x07, contents), 4) == (None, "Fan 1", "", "caf\ufffd")


@pytest.mark.parametrize(
    ("descriptor", "slot"),
    [
        ("1606000300000007", 7),
        ("1006000300000007", 7),
        ("1b06000300000007", 7),
        ("1806000300000107", 0x107),
        ("1506000300000007", None),
        ("9606000300000007", None),
        ("96020003", None),
    ],
)
def test_the_slot_number_of_an_element(descriptor: str, slot: int | None) -> None:
    (found,) = parse_additional_status(build_page(0x0A, bytes(4) + bytes.fromhex(descriptor)))
    assert (found.index, found.counts_overall, found.slot) == (3, False, slot)


def test_an_index_that_counts_the_overall_elements() -> None:
    (found,) = parse_additional_status(build_page(0x0A, bytes(4) + bytes.fromhex("1606010300000007")))
    assert found.counts_overall


def test_a_descriptor_that_does_not_name_an_element_is_left_out() -> None:
    assert parse_additional_status(build_page(0x0A, bytes(4) + bytes.fromhex("00000606000300000007"))) == ()


@pytest.mark.parametrize("descriptor", ["1000", "160100", "16020003", "16050003000000"])
def test_a_descriptor_that_is_too_short_is_an_error(descriptor: str) -> None:
    with pytest.raises(PageError):
        parse_additional_status(build_page(0x0A, bytes(4) + bytes.fromhex(descriptor)))
