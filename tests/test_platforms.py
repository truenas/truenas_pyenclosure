from __future__ import annotations

import ast
from collections import Counter
from fnmatch import fnmatchcase
from itertools import combinations, permutations
import json
from pathlib import Path
from types import MappingProxyType

import pytest

from tests.support import CAPTURES
import truenas_pyenclosure
from truenas_pyenclosure.platforms import CONTROLLERS, JBODS, NvmeBays, Order, RegisterLights, SesBays, in_order

type Groups = tuple[SesBays | NvmeBays, ...]

PACKAGE = Path(truenas_pyenclosure.__file__).parent
PLATFORMS: dict[str, Groups] = {
    **{"/".join((*entry.models, *filter(None, (entry.version,)))): entry.bays for entry in CONTROLLERS},
    **{jbod.model: (jbod.bays,) for jbod in JBODS},
}
MODELS = (*(model for controller in CONTROLLERS for model in controller.models), *(jbod.model for jbod in JBODS))
# A new model must not come into this list.
WITHOUT_CAPTURE = frozenset(
    ("F130", "MINI-3.0-E", "MINI-3.0-E+", "MINI-3.0-X", "MINI-3.0-XL+", "R20A", "V280", "X10")
    + ("ES12", "ES24", "ES60", "ES60G3")
)


@pytest.fixture(params=tuple(PLATFORMS.values()), ids=tuple(PLATFORMS))
def groups(request: pytest.FixtureRequest) -> Groups:
    bays: Groups = request.param
    return bays


def test_each_bay_has_one_number(groups: Groups) -> None:
    numbers = [number for group in groups for number in group.slots]
    assert sorted(numbers) == list(range(1, len(numbers) + 1))


def test_no_slot_has_two_bays(groups: Groups) -> None:
    slots = Counter(
        (group.names, group.identifier, group.position, slot) if isinstance(group, SesBays) else (type(group), slot)
        for group in groups
        for slot in group.slots.values()
    )
    assert max(slots.values()) == 1


def test_each_of_several_devices_has_a_position(groups: Groups) -> None:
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


def test_nobody_can_change_an_entry(groups: Groups) -> None:
    for group in groups:
        assert isinstance(group.slots, MappingProxyType)


def test_each_model_has_one_entry_for_each_version() -> None:
    versions = [(model, entry.version) for entry in CONTROLLERS for model in entry.models]
    assert len(versions) == len(set(versions))
    assert {(model, None) for model, _ in versions} <= set(versions)
    assert {jbod.model for jbod in JBODS}.isdisjoint(model for model, _ in versions)
    assert len(JBODS) == len({jbod.model for jbod in JBODS})


def test_no_name_is_the_name_of_two_jbods_or_of_a_jbod_and_a_controller() -> None:
    names = [name for jbod in JBODS for name in jbod.bays.names]
    names += {
        name
        for controller in CONTROLLERS
        for group in controller.bays
        if isinstance(group, SesBays)
        for name in group.names
    }
    for name, other in permutations(names, 2):
        assert not fnmatchcase(name, other), f"{name} and {other}"


def test_only_the_end_of_a_name_can_be_any_text(groups: Groups) -> None:
    for group in groups:
        if isinstance(group, SesBays):
            for name in group.names:
                assert not set("*?[]") & set(name.removesuffix("*")), name


def test_only_an_order_by_hba_has_hbas() -> None:
    groups = [group for entry in CONTROLLERS for group in entry.bays if isinstance(group, SesBays)]
    for group in (*groups, *(jbod.bays for jbod in JBODS)):
        assert (group.order is Order.HBA) == (group.hbas is not None)


def test_each_light_is_only_the_light_of_one_bay(groups: Groups) -> None:
    for group in groups:
        if isinstance(group, NvmeBays) and isinstance(group.lights, RegisterLights):
            assert isinstance(group.lights.registers, MappingProxyType)
            assert set(group.slots) <= set(group.lights.registers)
            for (*register, bits), (*other, other_bits) in combinations(group.lights.registers.values(), 2):
                assert register != other or not bits & other_bits


def test_each_model_is_in_a_capture() -> None:
    captured = {entry["model"] for path in CAPTURES for entry in json.loads(path.read_text())["enclosure2_query"]}
    assert set(MODELS) - captured == WITHOUT_CAPTURE


def test_the_slots_can_start_at_a_different_number() -> None:
    assert in_order(range(25, 28), first_slot=1) == {25: 1, 26: 2, 27: 3}


def test_the_entries_have_no_code() -> None:
    allowed = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign)
    for path in (PACKAGE / "platforms").glob("*.py"):
        if path.name not in ("types.py", "quirks.py"):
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
        # The name of a JBOF has the name of a JBOD in it. `test_jbof.py` checks the files of the JBOFs.
        if path.relative_to(PACKAGE).parts[0] not in ("platforms", "jbof"):
            code = code_without_texts(path).lower()
            for model in MODELS:
                assert model.lower() not in code, f"{path}: {model}"


def test_the_first_group_has_bay_1(groups: Groups) -> None:
    assert 1 in groups[0].slots
