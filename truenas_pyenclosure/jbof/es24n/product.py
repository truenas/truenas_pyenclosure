from __future__ import annotations

from truenas_pyenclosure.jbof.es24n.resolve import MODEL, resolve_es24n
from truenas_pyenclosure.jbof.es24n.shelf import open_es24n
from truenas_pyenclosure.jbof.types import Product

__all__ = ("ES24N",)

ES24N = Product(model=MODEL, open=open_es24n, resolve=resolve_es24n)
