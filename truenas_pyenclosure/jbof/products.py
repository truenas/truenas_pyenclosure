from __future__ import annotations

from collections.abc import Mapping, Sequence

from truenas_pyenclosure.errors import BadAnswerError, JbofError, join_errors
from truenas_pyenclosure.jbof.es24n.product import ES24N
from truenas_pyenclosure.jbof.types import Shelf, ShelfCapture
from truenas_pyenclosure.resolve import Enclosure

__all__ = ("PRODUCTS", "open_jbof", "resolve_jbof")

PRODUCTS = (ES24N,)


def open_jbof(addresses: Sequence[str], user: str, password: str) -> Shelf:
    """Find out which JBOF is at `addresses`.

    A JBOF has an address for each of its controllers, and one that answers is enough. Open the JBOF again for each
    operation. There is nothing to close. A wrong password can also be found only by the first request after this one.
    """
    errors = []
    for product in PRODUCTS:
        try:
            return product.open(addresses, user, password)
        except JbofError as error:
            errors.append(error)
    raise join_errors(errors)


def resolve_jbof(capture: ShelfCapture, drives: Mapping[str, str | None], *, identifier: str) -> Enclosure:
    """Return the enclosure of a JBOF. This function does no I/O.

    `drives` comes from `rdma_drives`. `identifier` becomes the identifier of the enclosure. The caller gives it,
    because the UUID that the JBOF reports can change while the enclosure stays the same for the user.
    """
    (product,) = (product for product in PRODUCTS if product.model == capture.model)
    try:
        return product.resolve(capture.documents, drives, identifier)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise BadAnswerError(f"{capture.model} {identifier}: cannot understand a document: {error!r}") from error
