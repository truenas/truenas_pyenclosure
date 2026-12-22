from __future__ import annotations

import ast
from collections import Counter
import json
from pathlib import Path
from types import MappingProxyType

import pytest

from tests.support import CAPTURES
import truenas_pyenclosure
from truenas_pyenclosure.platforms import CONTROLLERS, SHELVES, PciSlotBays, SesBays, in_order

PACKAGE = Path(truenas_pyenclosure.__file__).parent
PLATFORMS: dict[str, tuple[SesBays | PciSlotBays, ...]] = {
    **{"/".join(controller.models): controller.bays for controller in CONTROLLERS},
    **{shelf.model: (shelf.bays,) for shelf in SHELVES},
}
MODELS = (*(model for controller in CONTROLLERS for model in controller.models), *(shelf.model for shelf in SHELVES))


@pytest.fixture(params=tuple(PLATFORMS.values()), ids=tuple(PLATFORMS))
def groups(request: pytest.FixtureRequest) -> tuple[SesBays | PciSlotBays, ...]:
    bays: tuple[SesBays | PciSlotBays, ...] = request.param
    return bays


def test_each_bay_has_one_number(groups: tuple[SesBays | PciSlotBays, ...]) -> None:
    numbers = [number for group in groups for number in group.slots]
    assert sorted(numbers) == list(range(1, len(numbers) + 1))


def test_no_slot_has_two_bays(groups: tuple[SesBays | PciSlotBays, ...]) -> None:
    slots = Counter(
        (group.names, group.identifier, group.position, slot) if isinstance(group, SesBays) else (group.below, slot)
        for group in groups
        for slot in group.slots.values()
    )
    assert max(slots.values()) == 1


def test_each_of_several_devices_has_a_position(groups: tuple[SesBays | PciSlotBays, ...]) -> None:
    by_names: dict[tuple[tuple[str, ...], str | None], list[SesBays]] = {}
    for group in groups:
        if isinstance(group, SesBays):
            by_names.setdefault((group.names, group.identifier), []).append(group)
    for same in by_names.values():
        if same[0].order is None:
            assert [group.position for group in same] == [0]
        else:
            assert {(group.devices, group.order) for group in same} == {(len(same), same[0].order)}
            assert [group.position for group in same] == list(range(len(same)))


def test_nobody_can_change_an_entry(groups: tuple[SesBays | PciSlotBays, ...]) -> None:
    for group in groups:
        assert isinstance(group.slots, MappingProxyType)


def test_each_model_and_each_shelf_has_one_entry() -> None:
    assert len(MODELS) == len(set(MODELS))
    names = [name for shelf in SHELVES for name in shelf.bays.names]
    assert len(names) == len(set(names))
    controller_names = {
        name
        for controller in CONTROLLERS
        for group in controller.bays
        if isinstance(group, SesBays)
        for name in group.names
    }
    assert controller_names.isdisjoint(names)


def test_each_model_is_in_a_capture() -> None:
    captured = {entry["model"] for path in CAPTURES for entry in json.loads(path.read_text())["enclosure2_query"]}
    assert set(MODELS) <= captured


def test_the_slots_can_start_at_a_different_number() -> None:
    assert in_order(range(25, 28), first_slot=1) == {25: 1, 26: 2, 27: 3}


def test_the_entries_have_no_code() -> None:
    allowed = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign)
    for path in (PACKAGE / "platforms").glob("*.py"):
        if path.name != "types.py":
            for node in ast.parse(path.read_text()).body:
                assert isinstance(node, allowed), f"{path.name}:{node.lineno}"


def code_without_texts(path: Path) -> str:
    """Return the code of a module without its comments and its docstrings."""
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef):
            kept = [
                item for item in node.body if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))
            ]
            node.body = kept or [ast.Pass()]
    return ast.unparse(tree)


def test_only_the_entries_have_the_name_of_a_model() -> None:
    for path in PACKAGE.rglob("*.py"):
        if path.relative_to(PACKAGE).parts[0] not in ("platforms", "identify"):
            code = code_without_texts(path).lower()
            for model in MODELS:
                assert model.lower() not in code, f"{path}: {model}"


def test_the_first_group_has_bay_1_and_an_ses_device(groups: tuple[SesBays | PciSlotBays, ...]) -> None:
    assert isinstance(groups[0], SesBays)
    assert 1 in groups[0].slots
