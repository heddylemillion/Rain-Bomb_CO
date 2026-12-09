"""SCS Curve Number runoff (USDA), all depths in millimetres.

    S  = 25400 / CN - 254
    Ia = ratio * S                       (ratio 0.2 in the standard method)
    Q  = (P - Ia)^2 / (P - Ia + S)       when P > Ia, else 0

With ratio 0.2 the denominator P - Ia + S is the familiar P + 0.8 S.
"""

import math

from app.services.risk_engine.types import AreaParameterError


def retention_mm(cn: float) -> float:
    """Potential maximum retention S for a curve number in (0, 100]."""
    if not (math.isfinite(cn) and 0 < cn <= 100):
        raise AreaParameterError(f"cn must be above 0 and at most 100, got {cn}")
    retention = 25400 / cn - 254
    if not math.isfinite(retention):
        raise AreaParameterError(f"cn {cn} is too small: retention S is not a finite number")
    return retention


def initial_abstraction_mm(retention: float, ratio: float) -> float:
    """Initial abstraction Ia: rain that soaks in or ponds before any runoff starts."""
    return ratio * retention


def runoff_mm(rain_mm: float, cn: float, ia_ratio: float) -> float:
    """Direct runoff depth Q for rain depth P on soil with curve number `cn`."""
    if not (math.isfinite(rain_mm) and rain_mm >= 0):
        raise ValueError(f"rain depth must be a non-negative number, got {rain_mm}")
    s = retention_mm(cn)
    ia = initial_abstraction_mm(s, ia_ratio)
    if rain_mm <= ia:
        return 0.0
    excess = rain_mm - ia
    # excess * (excess / (excess + s)) == excess**2 / (excess + s), without squaring a
    # huge number into an overflow.
    return excess * (excess / (excess + s))
