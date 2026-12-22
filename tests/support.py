from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from truenas_pyenclosure.snapshot import Snapshot, capture_from_json, parse_capture

CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))


def load_snapshot(name: str) -> Snapshot:
    return parse_capture(capture_from_json((Path(__file__).parent / "captures" / f"{name}.json").read_text()))


def read_snapshots(capture: dict[str, Any]) -> tuple[Snapshot, Snapshot]:
    """Return the snapshot with the status from before and from after the answer of middleware.

    The status of an element can change between the two.
    """
    pages = {device: pages | capture["status_after"][device] for device, pages in capture["pages"].items()}
    before, after = (
        parse_capture(capture_from_json(json.dumps(data))) for data in (capture, capture | {"pages": pages})
    )
    return before, after
