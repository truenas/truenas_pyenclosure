from __future__ import annotations

from truenas_pyenclosure.platforms.h_series import H_SERIES
from truenas_pyenclosure.platforms.m_series import M30, M40, M50_M60
from truenas_pyenclosure.platforms.mini import MINI_3_0_X_PLUS
from truenas_pyenclosure.platforms.r_series import R20, R40
from truenas_pyenclosure.platforms.shelves import ES102
from truenas_pyenclosure.platforms.v_series import V1XX

__all__ = ("CONTROLLERS", "PRODUCT_NAME_PREFIXES", "PRODUCT_NAME_SUFFIXES", "SHELVES")

CONTROLLERS = (H_SERIES, M30, M40, M50_M60, MINI_3_0_X_PLUS, R20, R40, V1XX)
SHELVES = (ES102,)

# The product name in DMI is the model with these texts around it, such as TRUENAS-M60-HA. The R60 has -PC, -SC and -C.
PRODUCT_NAME_PREFIXES = ("TRUENAS-", "FREENAS-")
PRODUCT_NAME_SUFFIXES = ("-HA", "-S", "-PC", "-SC", "-C")
