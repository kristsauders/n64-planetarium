"""Single-precision (float32) helpers for the sky model.

The N64's VR4300 does double-precision math slowly, so every angular and
positional computation in the model is expressed in single precision here.  Each
helper rounds its inputs to the nearest float32, evaluates the function with
numpy's float32 scalar loop (the same correctly-rounded-to-1-ulp behaviour a
`sinf`/`cosf`/`atan2f`/`sqrtf` call on the console shows), and returns a plain
Python ``float`` whose value is exactly float32-representable.

Callers must route angular/positional math through this module rather than
sprinkling ``numpy.float32`` casts across the model: that keeps the float32
behaviour uniform, and the generated values are directly comparable with the C
port's ``sinf``/``cosf``/``atan2f``/``sqrtf`` results (see docs/PLAN.md step 2).

Stay in Python double (do NOT route these through here):
    * Julian dates (JD / TT / UTC scales).  A float32 JD near 2.46e6 has a
      spacing of 0.25 days, i.e. ~0.15 day resolution, which is hours of error.
      JD bookkeeping stays double and is only converted to float32 at the very
      end, when an angle or a position vector is handed to the render math.
    * Julian centuries (T = (JD - 2451545.0) / 36525).  T is ~1e-3 near 2026 and
      the model's polynomial terms depend on T at the 1e-12 level; rounding T to
      float32 destroys them.

Subnormals are kept (no flush-to-zero), which matches the VR4300's behaviour.
"""

from __future__ import annotations

import math

import numpy as np

__all__ = [
    "F32_DEG_PER_RAD",
    "F32_EPS",
    "F32_MAX",
    "F32_MIN_NORMAL",
    "F32_PI",
    "F32_RAD_PER_DEG",
    "F32_TWO_PI",
    "atan2f",
    "cosf",
    "f32",
    "is_f32",
    "sinf",
    "sqrtf",
    "ulp32",
]

_F32 = np.dtype("float32")

F32_MAX = float(np.finfo(_F32).max)
F32_MIN_NORMAL = float(np.finfo(_F32).tiny)
F32_EPS = float(np.finfo(_F32).eps)

F32_PI = float(np.float32(math.pi))
F32_TWO_PI = float(np.float32(2.0 * math.pi))
F32_RAD_PER_DEG = float(np.float32(math.pi / 180.0))
F32_DEG_PER_RAD = float(np.float32(180.0 / math.pi))


def f32(x: float) -> float:
    """Round *x* to the nearest float32, the way the console stores it.

    Ties round to even (IEEE-754 round-to-nearest), matching ``np.float32``.
    ``inf`` and ``nan`` pass through; a finite value outside the float32 range
    raises :class:`OverflowError` instead of silently becoming an infinity that
    then poisons every downstream position.
    """
    value = float(x)
    if math.isnan(value) or math.isinf(value):
        return value
    if value > F32_MAX or value < -F32_MAX:
        raise OverflowError(
            f"{value!r} does not fit in float32 (max {F32_MAX!r})"
        )
    return float(np.float32(value))


def ulp32(x: float) -> float:
    """Spacing between neighbouring float32 values at *x* (subnormal-safe)."""
    magnitude = abs(float(x))
    if math.isnan(magnitude) or magnitude == 0.0:
        return F32_MIN_NORMAL * F32_EPS
    if magnitude > F32_MAX:
        return math.inf
    return float(np.spacing(np.float32(magnitude)))


def is_f32(x: float) -> bool:
    """True when *x* is exactly representable as a float32."""
    value = float(x)
    if math.isnan(value) or math.isinf(value):
        return True
    try:
        return f32(value) == value
    except OverflowError:
        return False


def _f32_in(value: float, name: str) -> np.floating:
    """Return *value* as a float32 scalar, rejecting non-finite input."""
    converted = float(value)
    if math.isnan(converted):
        raise ValueError(f"{name}: input is NaN")
    if math.isinf(converted):
        raise ValueError(f"{name}: input is infinite")
    if abs(converted) > F32_MAX:
        raise OverflowError(
            f"{name}: {converted!r} does not fit in float32 (max {F32_MAX!r})"
        )
    return np.float32(converted)


def sinf(x: float) -> float:
    """float32 sine of *x* radians (input rounded to float32 first)."""
    return float(np.sin(_f32_in(x, "sinf")))


def cosf(x: float) -> float:
    """float32 cosine of *x* radians (input rounded to float32 first)."""
    return float(np.cos(_f32_in(x, "cosf")))


def atan2f(y: float, x: float) -> float:
    """float32 atan2(y, x) in (-pi, pi], keeping the correct quadrant.

    Zero arguments keep their sign, as on the console: ``atan2f(-0.0, -1.0)``
    is ``-pi`` while ``atan2f(0.0, -1.0)`` is ``+pi``.
    """
    return float(np.arctan2(_f32_in(y, "atan2f y"), _f32_in(x, "atan2f x")))


def sqrtf(x: float) -> float:
    """float32 square root; negative input raises ValueError (no silent NaN).

    ``sqrtf(inf)`` is ``inf``, as on the console; a finite value outside the
    float32 range raises :class:`OverflowError` rather than overflowing to
    ``inf`` through the float32 conversion.
    """
    value = float(x)
    if math.isnan(value):
        raise ValueError("sqrtf: input is NaN")
    if value < 0.0:
        raise ValueError(f"sqrtf: input is negative ({value!r})")
    if math.isinf(value):
        return math.inf
    if value > F32_MAX:
        raise OverflowError(
            f"sqrtf: {value!r} does not fit in float32 (max {F32_MAX!r})"
        )
    return float(np.sqrt(np.float32(value)))
