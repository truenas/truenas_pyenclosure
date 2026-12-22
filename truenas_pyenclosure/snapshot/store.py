from __future__ import annotations

import json

from truenas_pyenclosure.snapshot.types import Capture

__all__ = ("FORMAT", "capture_from_json", "capture_to_json")

FORMAT = 1


def capture_from_json(text: str) -> Capture:
    """Load a capture that `capture_to_json` or `tools/capture.py` made. Other keys in the file are ignored."""
    data = json.loads(text)
    if data["format"] != FORMAT:
        raise ValueError(f"The capture has format {data['format']}, but this version reads only format {FORMAT}")
    return Capture(
        files=data["files"],
        links=data["links"],
        pages={
            address: {int(page, 16): bytes.fromhex(contents) for page, contents in pages.items()}
            for address, pages in data["pages"].items()
        },
        problems=tuple(data["problems"]),
    )


def capture_to_json(capture: Capture) -> str:
    """Return the text of a capture file. It has private values, such as the SAS addresses of the enclosures."""
    return json.dumps(
        {
            "format": FORMAT,
            "problems": capture.problems,
            "files": dict(capture.files),
            "links": dict(capture.links),
            "pages": {
                address: {f"{page:#04x}": contents.hex() for page, contents in pages.items()}
                for address, pages in capture.pages.items()
            },
        },
        indent=1,
    )
