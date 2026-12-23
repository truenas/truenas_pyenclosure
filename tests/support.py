from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from truenas_pyenclosure.snapshot import Snapshot, capture_from_json, parse_capture

CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))
JBOF_CAPTURES = tuple(sorted((Path(__file__).parent / "captures/jbof").glob("*.json")))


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


def build_machine(root: Path, capture: dict[str, Any]) -> None:
    """Make the files and the links of a capture again below `root`. Each file in `dev` has the pages of its device."""
    sysfs = root.resolve() / "sys"
    for target in capture["links"].values():
        (sysfs / target).mkdir(parents=True, exist_ok=True)
    # A link comes before the links that are below it.
    for path, target in sorted(capture["links"].items()):
        link = sysfs / path
        link.parent.mkdir(parents=True, exist_ok=True)
        # The kernel makes each target relative to the real directory of the link.
        link.symlink_to(os.path.relpath(sysfs / target, link.parent.resolve()))
    for path, text in capture["files"].items():
        file = sysfs / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    (root / "dev").mkdir()
    for path, target in capture["links"].items():
        if path.startswith("class/scsi_generic/"):
            address = target.split("/")[-3]
            (root / "dev" / path.rsplit("/", 1)[1]).write_text(json.dumps(capture["pages"][address]))
