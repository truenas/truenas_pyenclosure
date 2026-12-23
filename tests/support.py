from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
import json
import os
from pathlib import Path
from typing import Any

from truenas_pyenclosure.platforms import CONTROLLERS, JBODS
from truenas_pyenclosure.ses import Element
from truenas_pyenclosure.snapshot import EnclosureDevice, Snapshot, capture_from_json, parse_capture

CAPTURES = tuple(sorted((Path(__file__).parent / "captures").glob("*.json")))
JBOF_CAPTURES = tuple(sorted((Path(__file__).parent / "captures/jbof").glob("*.json")))
ES24N_CAPTURES = tuple(path for path in JBOF_CAPTURES if path.stem.startswith("es24n"))
MODELS = frozenset(
    (*(model for controller in CONTROLLERS for model in controller.models), *(jbod.model for jbod in JBODS))
)


def load_capture(name: str) -> dict[str, Any]:
    """Return the data of a capture, such as `m60` or `jbof/es24n_ch`."""
    data: dict[str, Any] = json.loads((Path(__file__).parent / "captures" / f"{name}.json").read_text())
    return data


def make_snapshot(capture: dict[str, Any]) -> Snapshot:
    return parse_capture(capture_from_json(json.dumps(capture)))


def load_snapshot(name: str) -> Snapshot:
    return make_snapshot(load_capture(name))


def read_snapshots(capture: dict[str, Any]) -> tuple[Snapshot, Snapshot]:
    """Return the snapshot with the status from before and from after the answer of middleware.

    The status of an element can change between the two.
    """
    pages = {device: pages | capture["status_after"][device] for device, pages in capture["pages"].items()}
    return make_snapshot(capture), make_snapshot(capture | {"pages": pages})


def change(snapshot: Snapshot, address: str, edit: Callable[[EnclosureDevice], EnclosureDevice]) -> Snapshot:
    assert address in {device.address for device in snapshot.devices}
    devices = tuple(edit(device) if device.address == address else device for device in snapshot.devices)
    return replace(snapshot, devices=devices)


def change_elements(device: EnclosureDevice, edit: Callable[[Element], Element]) -> EnclosureDevice:
    return replace(device, ses=replace(device.ses, elements=tuple(edit(element) for element in device.ses.elements)))


def change_slot(device: EnclosureDevice, slot: int, **values: Any) -> EnclosureDevice:
    return change_elements(device, lambda element: replace(element, **values) if element.slot == slot else element)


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
