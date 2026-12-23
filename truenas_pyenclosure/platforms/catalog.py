from __future__ import annotations

from truenas_pyenclosure.platforms.f_series import F_SERIES
from truenas_pyenclosure.platforms.h_series import H_SERIES
from truenas_pyenclosure.platforms.jbods import ES12, ES24, ES24F, ES60, ES60G2, ES60G3, ES102, ES102G2
from truenas_pyenclosure.platforms.m_series import M30, M40, M50_M60
from truenas_pyenclosure.platforms.mini import (
    MINI_3_0_E,
    MINI_3_0_E_PLUS,
    MINI_3_0_X,
    MINI_3_0_X_PLUS,
    MINI_3_0_X_V1,
    MINI_3_0_XL_PLUS,
    MINI_R,
)
from truenas_pyenclosure.platforms.r_series import R10, R20, R20A, R30, R40, R50, R50B, R50BM, R60
from truenas_pyenclosure.platforms.v_series import V1XX, V2XX
from truenas_pyenclosure.platforms.x_series import X_SERIES

__all__ = ("CONTROLLERS", "JBODS", "PRODUCT_NAME_PREFIXES", "PRODUCT_NAME_SUFFIXES")

CONTROLLERS = (
    F_SERIES,
    H_SERIES,
    *(M30, M40, M50_M60),
    *(MINI_3_0_E, MINI_3_0_E_PLUS, MINI_3_0_X, MINI_3_0_X_V1, MINI_3_0_X_PLUS, MINI_3_0_XL_PLUS, MINI_R),
    *(R10, R20, R20A, R30, R40, R50, R50B, R50BM, R60),
    *(V1XX, V2XX),
    X_SERIES,
)
JBODS = (ES12, ES24, ES24F, ES60, ES60G2, ES60G3, ES102, ES102G2)

# The product name in DMI is the model with these texts around it, such as TRUENAS-M60-HA. The R60 has -PC, -SC and -C.
PRODUCT_NAME_PREFIXES = ("TRUENAS-", "FREENAS-")
PRODUCT_NAME_SUFFIXES = ("-HA", "-S", "-PC", "-SC", "-C")
