import math

import pytest

from app.services.risk_engine.scs_cn import initial_abstraction_mm, retention_mm, runoff_mm
from app.services.risk_engine.types import AreaParameterError

IA_RATIO = 0.2


def test_worked_example_from_claude_md() -> None:
    # Mandatory unit test (CLAUDE.md section 6): P=250, CN=85 -> S ~ 44.8, Q ~ 203.3.
    s = retention_mm(85)
    assert s == pytest.approx(44.8, abs=0.5)
    assert runoff_mm(250, 85, IA_RATIO) == pytest.approx(203.3, abs=0.5)


def test_worked_example_exact_values() -> None:
    s = 25400 / 85 - 254
    ia = 0.2 * s
    assert retention_mm(85) == pytest.approx(s)
    assert initial_abstraction_mm(s, IA_RATIO) == pytest.approx(ia)
    assert runoff_mm(250, 85, IA_RATIO) == pytest.approx((250 - ia) ** 2 / (250 + 0.8 * s))
    assert runoff_mm(250, 85, IA_RATIO) == pytest.approx(203.2402, abs=1e-4)


def test_no_runoff_until_rain_exceeds_initial_abstraction() -> None:
    ia = initial_abstraction_mm(retention_mm(70), IA_RATIO)  # ~21.8 mm
    assert runoff_mm(0, 70, IA_RATIO) == 0.0
    assert runoff_mm(ia - 0.1, 70, IA_RATIO) == 0.0
    assert runoff_mm(ia, 70, IA_RATIO) == 0.0
    assert runoff_mm(ia + 1.0, 70, IA_RATIO) > 0.0


def test_fully_impervious_surface_turns_all_rain_into_runoff() -> None:
    assert retention_mm(100) == 0.0
    assert runoff_mm(80, 100, IA_RATIO) == pytest.approx(80.0)
    assert runoff_mm(0, 100, IA_RATIO) == 0.0


def test_runoff_never_exceeds_rain_and_grows_with_rain() -> None:
    previous = 0.0
    for p in range(0, 501, 10):
        q = runoff_mm(p, 83, IA_RATIO)
        assert 0.0 <= q <= p
        assert q >= previous
        previous = q


def test_the_abstraction_ratio_is_a_parameter() -> None:
    s = retention_mm(85)
    assert initial_abstraction_mm(s, 0.05) == pytest.approx(0.05 * s)
    assert runoff_mm(250, 85, 0.05) > runoff_mm(250, 85, 0.2)


def test_huge_rain_does_not_overflow() -> None:
    q = runoff_mm(1e200, 85, IA_RATIO)
    assert math.isfinite(q)
    assert q == pytest.approx(1e200, rel=1e-9)


@pytest.mark.parametrize("cn", [0, -5, 100.5, math.nan, math.inf, 1e-306])
def test_curve_number_outside_0_to_100_is_refused(cn: float) -> None:
    with pytest.raises(AreaParameterError, match="cn"):
        retention_mm(cn)


@pytest.mark.parametrize("p", [-1.0, math.nan, math.inf])
def test_rain_must_be_a_non_negative_number(p: float) -> None:
    with pytest.raises(ValueError, match="rain"):
        runoff_mm(p, 85, IA_RATIO)
