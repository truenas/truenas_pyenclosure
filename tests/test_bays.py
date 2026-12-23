from __future__ import annotations

from dataclasses import replace

import pytest

from tests.support import load_snapshot
from truenas_pyenclosure.resolve import System, resolve

# The kernel lists the second one last.
EXPANDERS = ("0:0:9:0", "0:0:31:0")


def resolve_r40(hbas: tuple[str, str], identifiers: tuple[str, str]) -> System:
    """Return an R40 whose expanders have these HBAs and identifiers."""
    snapshot = load_snapshot("r40")
    values = dict(zip(EXPANDERS, zip(hbas, identifiers, strict=True), strict=True))
    devices = []
    for device in snapshot.devices:
        if device.address in values:
            hba, identifier = values[device.address]
            path = f"devices/pci0000:16/0000:16:02.0/0000:{hba}/host0"
            device = replace(device, path=path, ses=replace(device.ses, identifier=identifier))
        devices.append(device)
    return resolve(replace(snapshot, devices=tuple(devices)))


@pytest.mark.parametrize("identifiers", [("1" * 16, "2" * 16), ("2" * 16, "1" * 16), ("1" * 16, "1" * 16)])
@pytest.mark.parametrize(
    ("hbas", "first"),
    [
        (("19:00.0", "68:00.0"), 0),
        (("68:00.0", "19:00.0"), 1),
        (("1a:00.0", "68:00.0"), 1),
        (("68:00.0", "1a:00.0"), 1),
        (("19:00.0", "69:00.0"), 1),
    ],
)
def test_two_hbas_say_which_expander_of_an_r40_is_first(
    hbas: tuple[str, str], first: int, identifiers: tuple[str, str]
) -> None:
    system = resolve_r40(hbas, identifiers)
    (r40,) = system.enclosures
    addresses = [bay.ses_slot.device.address for bay in r40.bays if bay.ses_slot is not None]
    assert addresses == [EXPANDERS[first]] * 24 + [EXPANDERS[1 - first]] * 24
    assert system.problems == ()


@pytest.mark.parametrize(("identifiers", "first"), [(("1" * 16, "2" * 16), 0), (("2" * 16, "1" * 16), 1)])
def test_the_lower_identifier_of_an_r40_is_first_on_one_hba(identifiers: tuple[str, str], first: int) -> None:
    (r40,) = resolve_r40(("68:00.0", "68:00.0"), identifiers).enclosures
    assert r40.device is not None
    assert r40.device.address == EXPANDERS[first]
