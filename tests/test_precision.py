"""Checks for skymodel.precision: float32 rounding and float32 trig helpers."""

import inspect
import math
import sys
import typing
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import precision  # noqa: E402
from skymodel.precision import (  # noqa: E402
    F32_EPS,
    F32_MAX,
    atan2f,
    cosf,
    f32,
    is_f32,
    sinf,
    sqrtf,
    ulp32,
)


# Sample float32 angles spanning the magnitudes the model produces (radians of
# hour angle, altitude, ecliptic longitude) plus awkward values.
def _sample_floats():
    rng = np.random.default_rng(20261129)
    values = [0.0, -0.0, 1.0, -1.0, math.pi, math.pi / 2, math.pi / 4, 1e-4, -1e-4]
    for scale in (1e-4, 1e-2, 1.0, 100.0, 1e4, 1e6):
        values.extend(rng.uniform(-scale, scale, size=500).astype(np.float32))
    return [float(v) for v in values]


def _ulp_gap(a, b):
    """Distance between two float32 values in ulps of *a*."""
    if a == b:
        return 0.0
    step = ulp32(a)
    return abs(a - b) / step if step else 0.0


def test_f32_matches_numpy_float32_scalars():
    for value in [*_sample_floats(), 0.1, 1.0 / 3.0, 1e-45, 3.4e38]:
        assert f32(value) == float(np.float32(value)), value


def test_f32_rounds_to_float32_resolution():
    # Tolerance: 0 ulps -- f32 must land on the neighbouring float32 values.
    assert f32(1.0) == 1.0
    assert f32(1.0 + 0.4 * F32_EPS) == 1.0
    assert f32(1.0 + 0.6 * F32_EPS) == 1.0 + F32_EPS
    assert f32(1.0 + 1.5 * F32_EPS) == 1.0 + 2.0 * F32_EPS
    # A double-only increment below float32 resolution disappears.
    assert f32(1e6 + 1e-3) == f32(1e6)
    assert is_f32(f32(0.1))
    assert not is_f32(0.1)
    # Rounding is idempotent and monotonic.
    for value in _sample_floats():
        assert f32(f32(value)) == f32(value), value
    assert f32(1e-45) != 0.0, "subnormals must not be flushed to zero"


def test_f32_ties_round_to_even_like_numpy():
    # Tolerance: 0 ulps against np.float32 (IEEE-754 round-to-nearest, ties-even)
    tie = 1.0 + 0.5 * F32_EPS
    assert f32(tie) == float(np.float32(tie))
    assert f32(tie) in (1.0, 1.0 + F32_EPS)


def test_f32_passes_through_special_values_and_rejects_overflow():
    assert f32(math.inf) == math.inf
    assert f32(-math.inf) == -math.inf
    assert math.isnan(f32(math.nan))
    assert f32(-F32_MAX) == -F32_MAX
    with pytest.raises(OverflowError):
        f32(1e39)
    with pytest.raises(OverflowError):
        f32(-1e39)


def test_f32_round_trips_a_sample_julian_date():
    # The JD comes from Skyfield (DE421 kernel committed in data/), not memory:
    # the ticket's reference instant 2026-11-29 03:00:00 UTC.
    from skyfield.api import Loader

    load = Loader(str(ROOT / "data"))
    timescale = load.timescale()
    moment = timescale.utc(2026, 11, 29, 3, 0, 0)
    jd = float(moment.tt)

    rounded = f32(jd)
    # Tolerance: half an ulp of a float32 JD near 2.46e6 (ulp = 0.25 day), i.e.
    # the round-trip may not lose more than ~0.125 day.
    assert abs(rounded - jd) <= 0.5 * ulp32(jd)
    assert abs(rounded - jd) < 0.15, "float32 JD must stay within ~0.15 day"
    assert rounded != jd, "a float32 JD is lossy: JD bookkeeping stays double"
    # In double the same instant is fine to the millisecond; in float32 it is not.
    assert f32(jd + 0.001) == rounded
    assert jd + 0.001 != jd
    # Sub-day offsets are resolved in double, which is why they are computed there.
    assert (jd + 1.0) - jd == 1.0


def test_julian_century_bookkeeping_stays_double():
    # A Julian century near 2026 (JD 2461000.0 = 2026-01-01 TT).
    t_century = (2461000.0 - 2451545.0) / 36525.0
    rounded = f32(t_century)
    assert rounded != t_century
    # Rounding T to float32 costs ~5e-4 day, i.e. tens of seconds of UT, which
    # is why T (like JD) is never routed through precision.py.
    # Tolerance: the day-domain loss must be at least 1e-4 day (8.6 s).
    assert abs((rounded - t_century) * 36525.0) >= 1e-4
    assert abs(rounded - t_century) <= 0.5 * ulp32(t_century)


def test_sinf_matches_numpy_float32():
    for value in _sample_floats():
        got = sinf(value)
        expected = float(np.sin(np.float32(value)))
        # Tolerance: 0 ulps against numpy float32 scalars.
        assert got == expected, value
        assert is_f32(got)
        # Accuracy budget: within 1 ulp of the correctly-rounded float32 result
        # of the same float32 input (near the zeros of sine both are dominated by
        # the input rounding, so the comparison is done in float32 space).
        assert _ulp_gap(got, f32(math.sin(f32(value)))) <= 1.0, value


def test_cosf_matches_numpy_float32():
    for value in _sample_floats():
        got = cosf(value)
        expected = float(np.cos(np.float32(value)))
        # Tolerance: 0 ulps against numpy float32 scalars.
        assert got == expected, value
        assert is_f32(got)
        # Accuracy budget: within 1 ulp of the correctly-rounded float32 result.
        assert _ulp_gap(got, f32(math.cos(f32(value)))) <= 1.0, value


def test_trig_helpers_round_their_input_to_float32():
    # Tolerance: 0 ulps.  At 1e8 the float32 spacing is 8.0, so a +1 radian
    # nudge must not change the result: the console never sees the nudge.
    assert sinf(1e8 + 1.0) == sinf(1e8)
    assert cosf(1e8 + 1.0) == cosf(1e8)
    assert sinf(1e8 + 9.0) != sinf(1e8)


def test_sqrtf_matches_numpy_float32():
    for value in [v for v in _sample_floats() if v >= 0.0] + [2.0, 3.0, 1e20, 5e-30]:
        got = sqrtf(value)
        expected = float(np.sqrt(np.float32(value)))
        # Tolerance: 0 ulps against numpy float32 scalars (correctly rounded).
        assert got == expected, value
        assert is_f32(got)
    assert sqrtf(4.0) == 2.0
    assert sqrtf(0.0) == 0.0
    assert sqrtf(F32_MAX) == float(np.sqrt(np.float32(F32_MAX)))
    # Tolerance: 1 ulp on the round-trip of a squared float32.
    for value in _sample_floats():
        root = sqrtf(f32(value * value))
        assert _ulp_gap(root, abs(f32(value))) <= 1.0, value
    with pytest.raises(OverflowError):
        sqrtf(4e38)


def test_atan2f_matches_numpy_float32():
    values = _sample_floats()
    for y in values:
        for x in values[::7]:
            got = atan2f(y, x)
            expected = float(np.arctan2(np.float32(y), np.float32(x)))
            # Tolerance: 0 ulps against numpy float32 scalars.
            assert got == expected, (y, x)
            assert is_f32(got)
            assert _ulp_gap(got, f32(math.atan2(f32(y), f32(x)))) <= 1.0, (y, x)


@pytest.mark.parametrize(
    ("y", "x", "expected"),
    [
        (1.0, 1.0, math.pi / 4.0),
        (1.0, -1.0, 3.0 * math.pi / 4.0),
        (-1.0, -1.0, -3.0 * math.pi / 4.0),
        (-1.0, 1.0, -math.pi / 4.0),
        (1.0, 0.0, math.pi / 2.0),
        (-1.0, 0.0, -math.pi / 2.0),
        (0.0, 1.0, 0.0),
        (0.0, -1.0, math.pi),
        (-0.0, -1.0, -math.pi),
        (0.0, 0.0, 0.0),
    ],
)
def test_atan2f_keeps_the_correct_quadrant(y, x, expected):
    got = atan2f(y, x)
    # Tolerance: 1 ulp of the float32 result.
    assert _ulp_gap(got, f32(expected)) <= 1.0, (y, x, got)
    assert -precision.F32_PI <= got <= precision.F32_PI, got
    assert math.copysign(1.0, got) == math.copysign(1.0, expected), (y, x, got)


def test_helpers_reject_input_the_console_cannot_use():
    for bad in (math.nan, math.inf, -math.inf):
        for func in (sinf, cosf):
            with pytest.raises(ValueError):
                func(bad)
        with pytest.raises(ValueError):
            atan2f(bad, 1.0)
        with pytest.raises(ValueError):
            atan2f(1.0, bad)
    with pytest.raises(ValueError):
        sqrtf(-1.0)
    with pytest.raises(ValueError):
        sqrtf(math.nan)
    with pytest.raises(OverflowError):
        sinf(1e39)
    with pytest.raises(OverflowError):
        atan2f(1e39, 1.0)
    assert sqrtf(math.inf) == math.inf


def test_helpers_take_and_return_plain_floats():
    for func in (f32, sinf, cosf, atan2f, sqrtf, ulp32, is_f32):
        signature = inspect.signature(func)
        hints = typing.get_type_hints(func)
        # Model-facing signatures stay numpy-free: plain float in, float/bool out.
        for name, annotation in hints.items():
            assert annotation in (float, bool), f"{func.__name__}({name})"
            assert getattr(annotation, "__module__", "") == "builtins"
        for parameter in signature.parameters.values():
            assert parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
            assert hints[parameter.name] is float
    assert type(f32(0.1)) is float
    assert type(sinf(0.1)) is float
    assert type(cosf(0.1)) is float
    assert type(atan2f(1.0, -1.0)) is float
    assert type(sqrtf(2.0)) is float
    assert type(ulp32(1.0)) is float
    assert type(is_f32(0.1)) is bool
    # A float32 scalar handed in still gives a plain Python float out.
    assert type(sinf(np.float32(0.5))) is float
    assert f32(np.float32(0.5)) == 0.5


def test_precision_module_exposes_only_float_helpers():
    public = set(precision.__all__)
    exported = {name for name in dir(precision) if not name.startswith("_")}
    assert public <= exported
    assert {"f32", "sinf", "cosf", "atan2f", "sqrtf"} <= public
    for name in sorted(public):
        module = getattr(getattr(precision, name), "__module__", "") or ""
        assert not module.startswith("numpy"), f"{name} leaks a numpy type"


def test_module_documents_that_jd_and_centuries_stay_double():
    doc = precision.__doc__ or ""
    assert "Julian" in doc and "double" in doc
    assert "Julian centuries" in doc
    assert "float32 JD" in doc


def test_precision_constants_are_float32_values():
    for name in ("F32_PI", "F32_TWO_PI", "F32_RAD_PER_DEG", "F32_DEG_PER_RAD"):
        value = getattr(precision, name)
        assert type(value) is float
        assert is_f32(value), name
    # Tolerance: 1 ulp of the double constant.
    assert _ulp_gap(precision.F32_PI, math.pi) <= 1.0
    assert _ulp_gap(precision.F32_RAD_PER_DEG, math.pi / 180.0) <= 1.0
    assert ulp32(1.0) == F32_EPS
    assert ulp32(2456412.5) == 0.25
    assert float(np.finfo("float32").max) == F32_MAX
