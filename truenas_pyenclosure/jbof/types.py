from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from truenas_pyenclosure.resolve import Enclosure

__all__ = ("Product", "Shelf", "ShelfCapture")


@dataclass(frozen=True, slots=True, kw_only=True)
class ShelfCapture:
    """What a JBOF said about itself, as it was read.

    Only the code of the product knows what is in `documents`, and `model` says which product it is.
    """

    model: str
    documents: Mapping[str, Any]


class Shelf(Protocol):
    """What the library can do with a JBOF. Each product has its own class for it.

    A method that cannot do its work raises one of the errors below `JbofError`.
    """

    @property
    def model(self) -> str:
        """The name under which we sell the JBOF."""

    @property
    def identifier(self) -> str:
        """The UUID that the JBOF reports. It changes when the configuration of the JBOF is reset."""

    def read(self) -> ShelfCapture:
        """Read everything that `resolve_jbof` needs."""

    def set_identify(self, bay: int, *, on: bool) -> None:
        """Turn the identify light of a bay on or off."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Product:
    """One kind of JBOF.

    `open` gets the addresses, the user name and the password of a JBOF. It raises an error when the JBOF is not this
    product.

    `resolve` gets the documents of a `ShelfCapture`, the drives by their serial number and the identifier of the
    enclosure. It does no I/O.
    """

    model: str
    open: Callable[[Sequence[str], str, str], Shelf]
    resolve: Callable[[Mapping[str, Any], Mapping[str, str | None], str], Enclosure]
