"""Star oracle tests: local sidereal time and star positions against Skyfield.

docs/PLAN.md step 1 gives the Python model a numeric oracle, and this file is that
contract for everything the model has so far: the Earth-rotation series (the sidereal
half, measured through the helpers above the star section) and the catalog star
positions precessed and turned into horizon coordinates (the star half).  What is
compared is the number the app actually produces: the model takes a **UTC** instant,
converts it under the ``DUT1 = 0.0`` policy (:mod:`skymodel.timeutils`), and adds
Beacon's east-positive longitude; Skyfield is asked for the local *apparent* sidereal
time at that same UTC instant, and it knows both the real UT1 - UTC and the equation of
the equinoxes.  The gap therefore has two named parts, and this file measures each:

* the ``DUT1 = 0.0`` policy, worth :func:`skymodel.timeutils.dut1_sidereal_seconds`
  of sidereal time -- Skyfield 1.49 reports DUT1 of +13.25 s at 1950-01-01 (the
  pre-leap-second era) and -2.48 s at 2049-12-31 (its extrapolation past the end of
  the IERS table), so this part alone is 13.1 s at the 1950 endpoint;
* mean versus apparent sidereal time: the equation of the equinoxes, 0.55 s of
  sidereal time at 2026-11-29 03:00 UTC and under 1.0 s across the samples here.

So the raw comparison gets the looser bound :data:`TOL_LST_UTC_SECONDS`, justified
in ``docs/ACCURACY.md`` from the measured DUT1 rather than by loosening what the
polynomial itself is held to: given the *same* UT1 instant the model's GMST matches
Skyfield's to :data:`TOL_LST_SAME_UT1_SECONDS`, and once the DUT1 term is subtracted
what is left -- the mean-vs-apparent allowance the model accepts by design -- is
within :data:`TOL_LST_SECONDS`, the 1 s the ticket asks for.

The star half follows the same shape.  Twenty naked-eye BSC5 entries are precessed to
ten instants across the model's 1950-2049 window, including the ticket's
2026-11-29 03:00 UTC, and compared with Skyfield's of-date position and its unrefracted
altitude/azimuth: the bound :data:`TOL_STARS_DEG` is asserted there, with the catalog
proper motion zeroed so that the comparison measures precession, and with Skyfield asked
at the model's own instant so that it measures the sky maths rather than the
``DUT1 = 0.0`` policy.  The as-fed UTC comparison (:data:`TOL_STARS_AS_FED_DEG`), the
proper motion the model does not carry (:data:`TOL_STARS_PROPER_MOTION_DEG`) and the
aberration and nutation the model deliberately leaves out are each measured and recorded
as their own rows rather than folded into that bound.

Every number here comes from Skyfield over the committed ``data/de421.bsp``;
tolerances are written next to each comparison, and the worst measured values are
recorded in ``docs/ACCURACY.md`` and re-checked by
:func:`test_recorded_worst_errors_within_tolerance`.
"""

from __future__ import annotations

import inspect
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from skymodel import catalog as catalog_module
from skymodel import coordinates
from skymodel.timeutils import (
    SECONDS_PER_HOUR,
    dut1_sidereal_seconds,
    gmst_hours,
    julian_date_from_utc,
    lst_hours,
    normalize_hours,
)

if TYPE_CHECKING:
    from skymodel.catalog import StarRecord
    from skymodel.observer import Observer

ROOT = Path(__file__).resolve().parent.parent
ACCURACY_DOC = ROOT / "docs" / "ACCURACY.md"

#: Sidereal error the model is held to once the DUT1 = 0.0 policy's contribution
#: has been attributed: 1.0 s, the ticket's bound.  It has to cover the difference
#: between the model's *mean* sidereal time and Skyfield's *apparent* one (the
#: equation of the equinoxes, amplitude a little over 0.9 s in this date range).
TOL_LST_SECONDS = 1.0

#: The raw as-fed comparison: a UTC Julian date handed to :func:`gmst_hours`, which
#: is what the app does, against Skyfield at the same UTC instant.  Looser than
#: :data:`TOL_LST_SECONDS` because of the DUT1 = 0.0 policy; see docs/ACCURACY.md,
#: and note that the bound is DUT1's size, not a loosened polynomial.
TOL_LST_UTC_SECONDS = 15.0

#: The polynomial on its own: the same UT1 instant given to both implementations.
#: Measured 2.2e-5 s of sidereal time across the samples below; 1 ms is 45 times
#: that and still 1000 times finer than the app's one-second clock.
TOL_LST_SAME_UT1_SECONDS = 1e-3

#: How closely the worst values written into docs/ACCURACY.md must track what the
#: tests measure today.  The doc quotes them to 3 significant figures.
RECORDED_MATCH_SECONDS = 5e-4

# ---------------------------------------------------------------------------
# The star comparison's tolerances (the sample itself is defined with the star tests)
# ---------------------------------------------------------------------------

ARCSEC_PER_DEGREE = 3600.0

#: The bound the ticket asks for: 0.05 deg = 3.0 arcmin, about a fifth of the Moon's
#: diameter.  It is asserted on comparisons where Skyfield is asked at **the model's own
#: instant** (the Julian date the model computed, read as UT1, matching ``DUT1 = 0.0``),
#: because only that comparison measures the sky maths; the raw UTC-fed chain and the
#: proper-motion gap get their own rows in docs/ACCURACY.md and their own bounds below.
TOL_STARS_DEG = 0.05

#: The same stars with Skyfield answered at the UTC datetime instead: the raw gap carries
#: the ``DUT1 = 0.0`` policy, worth ``13.1 s`` of sidereal time at 1950-01-01, i.e.
#: 0.055 deg of hour angle, and azimuth near the horizon moves several times faster than
#: the hour angle.  The bound is that policy's size, not a loosened position model -- the
#: same reasoning as TOL_LST_UTC_SECONDS above.
TOL_STARS_AS_FED_DEG = 0.15

#: The model carries no proper motion (docs/PLAN.md keeps the catalog positions fixed),
#: so Skyfield's real-pm star and the model's precessed catalog position drift apart on
#: their own.  Measured worst over the sample below; recorded, not asserted against
#: TOL_STARS_DEG.
TOL_STARS_PROPER_MOTION_DEG = 0.10

#: :func:`skymodel.coordinates.precess` against Skyfield's precession matrix alone -- the
#: mean equator and equinox of date, no nutation, no aberration.  This is the check that
#: the model carries **precession only**: float32 round-off in the matrix and in the atan2
#: back into RA/Dec is the only thing allowed here.  Measured worst 0.10 arcsec over the
#: 200 pairs below.
TOL_STARS_PRECESSION_ONLY_DEG = 1.0 / ARCSEC_PER_DEGREE

#: Skyfield applies IAU 2006 annual aberration, constant 20.49552 arcsec; 22 arcsec covers
#: it plus the topocentric and solar-deflection terms the model also lacks.
TOL_STARS_ABERRATION_DEG = 22.0 / ARCSEC_PER_DEGREE

#: Nutation's positional allowance: the equation of the equinoxes (delta-psi cos eps, up to
#: 1.1 s of sidereal time = 16.5 arcsec of right ascension) plus nutation in the obliquity
#: (9.2 arcsec) plus a margin.  docs/PLAN.md's "nutation < 1 s of sidereal time" is the
#: hour-angle half of this; the RA half is the bigger one.
TOL_STARS_NUTATION_DEG = 27.0 / ARCSEC_PER_DEGREE

#: Refraction at the geometric horizon is about 34 arcmin = 0.57 deg.  The comparison is
#: unrefracted on both sides, so a near-horizon residual has to stay well clear of that
#: number: if the oracle ever asked Skyfield for a refracted altitude, or a refraction term
#: crept into the model, this fails instead of quietly passing.
TOL_STARS_UNREFRACTED_GUARD_DEG = 0.30

#: Altitude above which the ticket's 0.05 deg bound is asserted, and the width of the
#: near-horizon band whose residuals are recorded separately.
TESTED_ALTITUDE_DEG = 10.0
NEAR_HORIZON_BAND_DEG = 10.0

#: How closely the degree-valued rows of docs/ACCURACY.md must track today's run.
RECORDED_MATCH_DEG = 1e-4

#: 2026 seasons are the equinox/solstice instants used below, taken from Skyfield's
#: almanac rather than quoted from memory.
SEASON_WINDOW = (2026, 2027)

#: The fixed instants: the ticket's reference plus a Beacon night hour on the same
#: date, the model window's endpoints (1950-01-01 and 2049-12-31, where Skyfield's
#: DUT1 is largest), the J2000 epoch, and 1972-01-01, the first day of the
#: leap-second era.  With Skyfield's four 2026 season instants that is ten in all.
FIXED_INSTANTS: tuple[tuple[int, int, int, int, int, int], ...] = (
    (2026, 11, 29, 3, 0, 0),
    (2026, 11, 29, 21, 30, 0),
    (1950, 1, 1, 0, 0, 0),
    (2049, 12, 31, 23, 59, 59),
    (2000, 1, 1, 12, 0, 0),
    (1972, 1, 1, 0, 0, 0),
)

ROW_RE = re.compile(
    r"^\|\s*`(?P<key>[a-z0-9-]+)`\s*\|\s*(?P<measured>[-+0-9.eE]+)\s*"
    r"\|\s*(?P<tolerance>[-+0-9.eE]+)\s*\|"
)


@dataclass(frozen=True)
class SiderealGap:
    """One instant, both answers, and the two named parts of their difference."""

    when: datetime
    model_lst_hours: float
    skyfield_lst_hours: float
    gap_seconds: float
    dut1_seconds: float
    policy_seconds: float
    attributed_seconds: float
    equation_of_equinoxes_seconds: float
    same_ut1_seconds: float


@dataclass(frozen=True)
class AccuracyRecord:
    """A row of docs/ACCURACY.md that records a worst error this file measures."""

    key: str
    tolerance: float
    pick: str
    family: str = "sidereal"
    unit: str = "s"
    match: float = RECORDED_MATCH_SECONDS


#: Each measurement this file makes, the bound it is held to, and the docs/ACCURACY.md
#: row that records its worst value.  Every row is re-checked by
#: :func:`test_recorded_worst_errors_within_tolerance`, so a doc that goes stale fails.
ACCURACY_RECORDS = (
    AccuracyRecord(key="lst-same-ut1-instant", tolerance=TOL_LST_SAME_UT1_SECONDS, pick="same_ut1"),
    AccuracyRecord(
        key="lst-after-dut1-attribution", tolerance=TOL_LST_SECONDS, pick="attributed"
    ),
    AccuracyRecord(key="lst-utc-fed-as-ut1", tolerance=TOL_LST_UTC_SECONDS, pick="gap"),
    AccuracyRecord(
        key="stars-precessed-radec",
        tolerance=TOL_STARS_DEG,
        pick="radec",
        family="stars",
        unit="deg",
        match=RECORDED_MATCH_DEG,
    ),
    AccuracyRecord(
        key="stars-altitude-above-10-deg",
        tolerance=TOL_STARS_DEG,
        pick="altitude",
        family="stars",
        unit="deg",
        match=RECORDED_MATCH_DEG,
    ),
    AccuracyRecord(
        key="stars-azimuth-above-10-deg",
        tolerance=TOL_STARS_DEG,
        pick="azimuth",
        family="stars",
        unit="deg",
        match=RECORDED_MATCH_DEG,
    ),
    AccuracyRecord(
        key="stars-near-horizon-band",
        tolerance=TOL_STARS_DEG,
        pick="near-horizon",
        family="stars",
        unit="deg",
        match=RECORDED_MATCH_DEG,
    ),
    AccuracyRecord(
        key="stars-as-fed-above-10-deg",
        tolerance=TOL_STARS_AS_FED_DEG,
        pick="as-fed",
        family="stars",
        unit="deg",
        match=RECORDED_MATCH_DEG,
    ),
    AccuracyRecord(
        key="stars-as-fed-near-horizon-band",
        tolerance=TOL_STARS_AS_FED_DEG,
        pick="as-fed-near-horizon",
        family="stars",
        unit="deg",
        match=RECORDED_MATCH_DEG,
    ),
    AccuracyRecord(
        key="stars-real-proper-motion-residual",
        tolerance=TOL_STARS_PROPER_MOTION_DEG,
        pick="proper-motion",
        family="stars",
        unit="deg",
        match=RECORDED_MATCH_DEG,
    ),
)


def _wrap_signed_hours(hours: float) -> float:
    """Signed hour difference reduced to ``[-12, 12)``: 23.9 h apart is -0.1 h."""
    return (hours + 12.0) % 24.0 - 12.0


def _instants(oracle) -> tuple[datetime, ...]:
    """Fixed instants plus Skyfield's 2026 equinoxes and solstices: ten in all."""
    from skyfield import almanac

    start = oracle.time_at((SEASON_WINDOW[0], 1, 1))
    end = oracle.time_at((SEASON_WINDOW[1], 1, 1))
    seasons, _codes = almanac.find_discrete(start, end, almanac.seasons(oracle.ephemeris()))
    fixed = [datetime(*spec, tzinfo=UTC) for spec in FIXED_INSTANTS]
    return tuple(fixed + [season.utc_datetime() for season in seasons])


def _sidereal_gaps(oracle, beacon: Observer) -> tuple[SiderealGap, ...]:
    """Measure the model's LST against Skyfield's at every sampled instant."""
    gaps: list[SiderealGap] = []
    for when in _instants(oracle):
        time = oracle.time_at(when)
        model = lst_hours(gmst_hours(julian_date_from_utc(when)), beacon.longitude_degrees)
        skyfield_lst = oracle.skyfield_lst_hours(when)
        skyfield_gmst_lst = normalize_hours(float(time.gmst) + beacon.lst_offset_hours)
        model_at_ut1 = lst_hours(gmst_hours(float(time.ut1)), beacon.longitude_degrees)

        gap_seconds = _wrap_signed_hours(model - skyfield_lst) * SECONDS_PER_HOUR
        policy_seconds = dut1_sidereal_seconds(float(time.dut1))
        equinox_seconds = (float(time.gast) - float(time.gmst)) * SECONDS_PER_HOUR
        gaps.append(
            SiderealGap(
                when=when,
                model_lst_hours=model,
                skyfield_lst_hours=skyfield_lst,
                gap_seconds=gap_seconds,
                dut1_seconds=float(time.dut1),
                policy_seconds=policy_seconds,
                attributed_seconds=gap_seconds + policy_seconds,
                equation_of_equinoxes_seconds=equinox_seconds,
                same_ut1_seconds=_wrap_signed_hours(model_at_ut1 - skyfield_gmst_lst)
                * SECONDS_PER_HOUR,
            )
        )
    return tuple(gaps)


def _worst_by_pick(gaps: tuple[SiderealGap, ...], pick: str) -> float:
    if pick == "gap":
        return max(abs(gap.gap_seconds) for gap in gaps)
    if pick == "attributed":
        return max(abs(gap.attributed_seconds) for gap in gaps)
    if pick == "same_ut1":
        return max(abs(gap.same_ut1_seconds) for gap in gaps)
    raise KeyError(f"unknown sidereal measurement {pick!r}")


def _recorded_rows() -> dict[str, tuple[float, float]]:
    """``{key: (measured_seconds, tolerance_seconds)}`` from docs/ACCURACY.md."""
    rows: dict[str, tuple[float, float]] = {}
    for line in ACCURACY_DOC.read_text(encoding="utf-8").splitlines():
        match = ROW_RE.match(line.strip())
        if match is not None:
            rows[match.group("key")] = (
                float(match.group("measured")),
                float(match.group("tolerance")),
            )
    return rows


# ---------------------------------------------------------------------------
# The sidereal comparison
# ---------------------------------------------------------------------------


def test_lst_vs_skyfield(oracle, beacon: Observer) -> None:
    """The model's LST tracks Skyfield's to within the documented bound.

    Tolerance: TOL_LST_UTC_SECONDS (15.0 s) on the raw gap, which is Skyfield's own
    DUT1 (13.25 s at 1950-01-01, -2.48 s at 2049-12-31) rather than a sky-model
    error; the DUT1-attributed residual is checked by the next test.
    """
    gaps = _sidereal_gaps(oracle, beacon)
    assert len(gaps) >= 10, [gap.when for gap in gaps]
    worst = _worst_by_pick(gaps, "gap")
    worst_dut1 = max(gaps, key=lambda gap: abs(gap.dut1_seconds))
    for gap in gaps:
        assert 0.0 <= gap.model_lst_hours < 24.0, gap.when
        assert 0.0 <= gap.skyfield_lst_hours < 24.0, gap.when
        assert abs(gap.gap_seconds) <= TOL_LST_UTC_SECONDS, (
            gap.when,
            gap.gap_seconds,
            gap.dut1_seconds,
        )
    assert worst <= TOL_LST_UTC_SECONDS, (
        f"worst sidereal gap {worst:.4f} s, Skyfield DUT1 up to "
        f"{worst_dut1.dut1_seconds:+.4f} s at {worst_dut1.when}; measured worst "
        "is recorded in docs/ACCURACY.md as lst-utc-fed-as-ut1"
    )


def test_lst_gap_after_dut1_attribution_is_within_one_second(oracle, beacon: Observer) -> None:
    """Subtracting the DUT1 = 0.0 policy leaves a gap under TOL_LST_SECONDS.

    Tolerance: TOL_LST_SECONDS (1.0 s).  What remains is the model's *mean* sidereal
    time against Skyfield's *apparent* one (the equation of the equinoxes), which is
    the design decision docs/ACCURACY.md records, not a polynomial error.
    """
    gaps = _sidereal_gaps(oracle, beacon)
    worst = _worst_by_pick(gaps, "attributed")
    for gap in gaps:
        assert abs(gap.attributed_seconds) <= TOL_LST_SECONDS, (
            gap.when,
            gap.gap_seconds,
            gap.dut1_seconds,
            gap.attributed_seconds,
        )
    assert worst <= TOL_LST_SECONDS, (
        f"worst gap after attributing DUT1 is {worst:.4f} s against a "
        f"{TOL_LST_SECONDS} s bound; recorded as lst-after-dut1-attribution"
    )


def test_lst_gap_is_not_the_polynomial(oracle, beacon: Observer) -> None:
    """Same UT1 instant to both implementations: the polynomial agrees to 1 ms.

    Tolerance: TOL_LST_SAME_UT1_SECONDS.  This is the check that keeps a big
    lst-utc-fed-as-ut1 number from being read as an Earth-rotation-series error.
    """
    gaps = _sidereal_gaps(oracle, beacon)
    worst = _worst_by_pick(gaps, "same_ut1")
    for gap in gaps:
        assert abs(gap.same_ut1_seconds) <= TOL_LST_SAME_UT1_SECONDS, (
            gap.when,
            gap.same_ut1_seconds,
        )
    assert worst <= TOL_LST_SAME_UT1_SECONDS, (
        f"worst same-UT1 sidereal error {worst:.3e} s against "
        f"{TOL_LST_SAME_UT1_SECONDS} s; recorded as lst-same-ut1-instant"
    )


def test_lst_gap_is_the_dut1_term_plus_the_equation_of_the_equinoxes(
    oracle, beacon: Observer
) -> None:
    """Skyfield's own two terms account for the gap; only 1 ms is left to the model.

    Both terms on the right come from Skyfield alone (``Time.dut1`` and
    ``gast - gmst``), so this is not the attribution checking its own arithmetic:
    whatever remains is the model's error, and it has to fit the same-UT1 budget.

    Tolerance: TOL_LST_SAME_UT1_SECONDS (1 ms) on the leftover; Skyfield's DUT1 stays
    inside the +/-20 s quoted for the 1950-2049 window and the equation of the
    equinoxes inside +/-1 s (its real bound is 1.1 s at the 1900 end of the table).
    """
    gaps = _sidereal_gaps(oracle, beacon)
    for gap in gaps:
        leftover = gap.attributed_seconds + gap.equation_of_equinoxes_seconds
        assert abs(leftover) <= TOL_LST_SAME_UT1_SECONDS, (
            gap.when,
            gap.gap_seconds,
            gap.policy_seconds,
            gap.equation_of_equinoxes_seconds,
            leftover,
        )
        assert abs(gap.dut1_seconds) < 20.0, gap.when
        assert abs(gap.equation_of_equinoxes_seconds) < 1.0, gap.when
        assert gap.dut1_seconds * gap.policy_seconds > 0.0, (gap.when, gap.dut1_seconds)
    endpoints = [gap for gap in gaps if gap.when.year in {1950, 2049}]
    assert endpoints, [gap.when for gap in gaps]
    # Where DUT1 is large the policy term is the bulk of the gap, not the sky model.
    for gap in endpoints:
        assert abs(gap.policy_seconds) > abs(gap.attributed_seconds), (
            gap.when,
            gap.policy_seconds,
            gap.attributed_seconds,
        )


def test_lst_sample_covers_the_window_endpoints_and_the_2026_seasons(oracle) -> None:
    """Ten samples: the ticket's instant, both window endpoints, the four seasons.

    Asserted on the sample set itself so that a missing season fails here, and not as
    an unexpected LST number in ``test_lst_vs_skyfield``.
    """
    instants = _instants(oracle)
    dates = {(instant.year, instant.month, instant.day) for instant in instants}
    assert len(FIXED_INSTANTS) == 6, FIXED_INSTANTS
    assert len(instants) >= 10, [instant.isoformat() for instant in instants]
    assert (2026, 11, 29) in dates, dates
    assert (1950, 1, 1) in dates, dates
    assert (2049, 12, 31) in dates, dates
    season_months = {instant.month for instant in instants if instant.year == 2026}
    assert {3, 6, 9, 12} <= season_months, season_months


def _measured_worst(
    record: AccuracyRecord, oracle, beacon: Observer, catalog: list[StarRecord]
) -> float:
    """Re-measure today the worst error the doc row named by *record* quotes."""
    if record.family == "sidereal":
        return _worst_by_pick(_sidereal_gaps(oracle, beacon), record.pick)
    if record.family == "stars":
        return _worst_star(_star_measurements(oracle, beacon, catalog), record.pick)[0]
    raise KeyError(f"unknown measurement family {record.family!r}")


@pytest.mark.parametrize(
    "record", ACCURACY_RECORDS, ids=[record.key for record in ACCURACY_RECORDS]
)
def test_recorded_worst_errors_within_tolerance(
    record: AccuracyRecord, oracle, beacon: Observer, catalog: list[StarRecord]
) -> None:
    """docs/ACCURACY.md quotes each measured worst error and stays inside its bound.

    Tolerance: RECORDED_MATCH_SECONDS (0.5 ms of sidereal time) or RECORDED_MATCH_DEG
    (0.36 arcsec) between the number written in the doc and the number measured now, so
    a doc that goes stale fails; and the doc's bound must be the same constant the tests
    assert against.
    """
    measured = _measured_worst(record, oracle, beacon, catalog)
    rows = _recorded_rows()
    assert record.key in rows, f"docs/ACCURACY.md has no row for {record.key}"
    recorded_measured, recorded_tolerance = rows[record.key]

    assert measured <= record.tolerance, (
        record.key,
        f"measured worst {measured:.6f} {record.unit} exceeds the "
        f"{record.tolerance} {record.unit} bound",
    )
    assert recorded_tolerance == pytest.approx(record.tolerance, rel=1e-9), (
        record.key,
        f"doc tolerance {recorded_tolerance} does not match the test's {record.tolerance}",
    )
    assert abs(recorded_measured - measured) <= max(record.match, measured * 5e-4), (
        record.key,
        f"docs/ACCURACY.md records {recorded_measured} {record.unit} but the tests measure "
        f"{measured:.6f} {record.unit}",
    )
    assert recorded_measured <= recorded_tolerance, record.key


# ---------------------------------------------------------------------------
# The star half: precessed positions and horizon coordinates vs Skyfield
# ---------------------------------------------------------------------------

# Its tolerances are defined with the sidereal ones, above ACCURACY_RECORDS.

#: Twenty BSC5 entries, all naked-eye (worst Vmag here 4.43), chosen to cover the sky
#: rather than one corner of it: declinations from -60.8 deg to +56.0 deg, three that
#: never rise over Beacon (472 Achernar, 2326 Canopus, 5459 alpha1 Cen), one whose
#: upper culmination barely clears the horizon (6527 Shaula, lambda Sco, 11.4 deg), a
#: circumpolar pair (1017 Mirfak, 4905 Alkaid) and several whose proper motion is big
#: enough to see across the 1950-2049 window (5459 at 3.7 arcsec/yr, 1325 at 4.1,
#: 5340 Arcturus at 2.3).  HR numbers, not names, are what the catalog is indexed by;
#: the names are pinned by :func:`_catalog_stars` so that an HR lookup quietly
#: returning a different star fails there rather than shifting every residual below.
STAR_SAMPLE: tuple[tuple[int, str], ...] = (
    (472, "Alp Eri"),  # Achernar, dec -57.2: never rises at Beacon
    (1017, "33Alp Per"),  # Mirfak, circumpolar at Beacon
    (1325, "40Omi2Eri"),  # high proper motion: (-2.24, -3.41) arcsec/yr
    (1457, "87Alp Tau"),  # Aldebaran
    (1708, "13Alp Aur"),  # Capella
    (1713, "19Bet Ori"),  # Rigel
    (2061, "58Alp Ori"),  # Betelgeuse
    (2326, "Alp Car"),  # Canopus, dec -52.7: never rises at Beacon
    (2491, "9Alp CMa"),  # Sirius, the brightest star in the catalog
    (2943, "10Alp CMi"),  # Procyon
    (2990, "78Bet Gem"),  # Pollux
    (3982, "32Alp Leo"),  # Regulus, near the ecliptic
    (4905, "77Eps UMa"),  # Alkaid, circumpolar at Beacon
    (5056, "67Alp Vir"),  # Spica, dec -11.2
    (5340, "16Alp Boo"),  # Arcturus, high proper motion
    (5459, "Alp1Cen"),  # Rigil Kent, dec -60.8: high proper motion, 3.7 arcsec/yr
    (6134, "21Alp Sco"),  # Antares, dec -26.4
    (6527, "35Lam Sco"),  # Shaula: transit altitude 11.4 deg at Beacon
    (7001, "3Alp Lyr"),  # Vega, near the north pole
    (7557, "53Alp Aql"),  # Altair, dec 8.9, near the celestial equator
)

STAR_HRS: tuple[int, ...] = tuple(hr for hr, _name in STAR_SAMPLE)

#: Ten instants: the ticket's reference, a Beacon night hour on the same date, both
#: ends of the 1950-2049 model window (where Skyfield's DUT1 is largest), the J2000
#: epoch, and six spread through the window so that precession's T^2 and T^3 terms are
#: sampled and not just its linear part.
STAR_INSTANTS: tuple[tuple[int, int, int, int, int, int], ...] = (
    (2026, 11, 29, 3, 0, 0),
    (2026, 11, 29, 21, 30, 0),
    (1950, 1, 1, 0, 0, 0),
    (1965, 3, 1, 22, 0, 0),
    (1979, 9, 1, 23, 0, 0),
    (1990, 5, 1, 21, 0, 0),
    (2000, 1, 1, 12, 0, 0),
    (2010, 6, 21, 22, 0, 0),
    (2037, 4, 15, 22, 0, 0),
    (2049, 12, 31, 23, 59, 59),
)


@dataclass(frozen=True)
class StarMeasurement:
    """One (star, instant) pair, and every comparison this file makes on it."""

    when: datetime
    hr: int
    name: str
    ra_hours: float
    dec_degrees: float
    model_altitude_degrees: float
    model_azimuth_degrees: float
    altitude_degrees: float
    azimuth_degrees: float
    radec_degrees: float
    altitude_error_degrees: float
    azimuth_error_degrees: float
    precession_only_degrees: float
    aberration_degrees: float
    nutation_degrees: float
    as_fed_altitude_degrees: float
    as_fed_radec_degrees: float
    as_fed_altitude_error_degrees: float
    as_fed_azimuth_error_degrees: float
    policy_altitude_degrees: float
    policy_azimuth_degrees: float
    proper_motion_radec_degrees: float
    proper_motion_altitude_error_degrees: float
    dut1_seconds: float


def _wrapped_angle_degrees(first: float, second: float) -> float:
    """Angle between two azimuths in [0, 360), reduced to [0, 180]."""
    difference = abs(first - second) % 360.0
    return min(difference, 360.0 - difference)


def _band(altitude_degrees: float) -> str:
    """Which altitude band a pair falls in: above the tested cut, near the horizon, deep."""
    if altitude_degrees > TESTED_ALTITUDE_DEG:
        return "above"
    if altitude_degrees >= -NEAR_HORIZON_BAND_DEG:
        return "band"
    return "deep"


def _catalog_stars(catalog: list[StarRecord]) -> tuple[StarRecord, ...]:
    """The STAR_SAMPLE records, resolving every HR and pinning the name BSC5 gives it."""
    records = []
    for hr, name in STAR_SAMPLE:
        record = catalog_module.by_hr(catalog, hr)
        assert record is not None, f"BSC5 HR {hr} is not in the shipped catalog"
        assert record.name == name, f"BSC5 HR {hr} is {record.name!r}, not {name!r}"
        records.append(record)
    return tuple(records)


def _precession_only_degrees(
    oracle, record: StarRecord, jd: float, ra_hours: float, dec_degrees: float
) -> float:
    """Angle between precess() and Skyfield's precession matrix, i.e. mean of date."""
    matrix = oracle.time_at(jd).P
    x, y, z = coordinates.unit_vector(record.ra_hours, record.dec_degrees)
    rotated = [
        sum(float(matrix[row][column]) * component for column, component in enumerate((x, y, z)))
        for row in range(3)
    ]
    mean_ra_hours = math.degrees(math.atan2(rotated[1], rotated[0])) % 360.0 / 15.0
    mean_dec = math.degrees(math.atan2(rotated[2], math.hypot(rotated[0], rotated[1])))
    return coordinates.separation_degrees(ra_hours, dec_degrees, mean_ra_hours, mean_dec)


def _measure_star(oracle, beacon: Observer, record, when: datetime) -> StarMeasurement:
    """Compare the model's star position and horizon coordinates with Skyfield's."""
    jd = julian_date_from_utc(when)
    lst = lst_hours(gmst_hours(jd), beacon.longitude_degrees)
    ra_hours, dec_degrees = coordinates.precess(record.ra_hours, record.dec_degrees, jd)
    model_altitude, model_azimuth = coordinates.altaz_from_equatorial(
        ra_hours, dec_degrees, lst, beacon.latitude_degrees
    )

    star = oracle.skyfield_star(record, proper_motion=False)
    apparent = oracle.skyfield_radec(star, jd)
    altaz = oracle.skyfield_altaz(star, jd)
    mean_of_date = oracle.skyfield_radec(star, jd, aberration=False)
    fed_altaz = oracle.skyfield_altaz(star, when)
    fed_radec = oracle.skyfield_radec(star, when)
    moving = oracle.skyfield_star(record, proper_motion=True)
    moving_radec = oracle.skyfield_radec(moving, jd)
    moving_altaz = oracle.skyfield_altaz(moving, jd)

    # The DUT1 = 0.0 policy on its own, measured with the model's own arithmetic: what
    # the model would say for the horizon coordinates if it were given the true UT1
    # instant (Skyfield's Time.dut1 supplies that offset, nothing else about it).
    dut1_seconds = float(oracle.time_at(when).dut1)
    policy_lst = lst_hours(gmst_hours(jd + dut1_seconds / 86400.0), beacon.longitude_degrees)
    policy_altitude, policy_azimuth = coordinates.altaz_from_equatorial(
        ra_hours, dec_degrees, policy_lst, beacon.latitude_degrees
    )

    return StarMeasurement(
        when=when,
        hr=record.hr,
        name=record.name,
        ra_hours=ra_hours,
        dec_degrees=dec_degrees,
        model_altitude_degrees=model_altitude,
        model_azimuth_degrees=model_azimuth,
        altitude_degrees=altaz.altitude_degrees,
        azimuth_degrees=altaz.azimuth_degrees,
        radec_degrees=coordinates.separation_degrees(
            ra_hours, dec_degrees, apparent.ra_hours, apparent.dec_degrees
        ),
        altitude_error_degrees=abs(model_altitude - altaz.altitude_degrees),
        azimuth_error_degrees=_wrapped_angle_degrees(model_azimuth, altaz.azimuth_degrees),
        precession_only_degrees=_precession_only_degrees(oracle, record, jd, ra_hours, dec_degrees),
        aberration_degrees=oracle.skyfield_aberration_degrees(star, jd),
        nutation_degrees=coordinates.separation_degrees(
            ra_hours, dec_degrees, mean_of_date.ra_hours, mean_of_date.dec_degrees
        ),
        as_fed_altitude_degrees=fed_altaz.altitude_degrees,
        as_fed_radec_degrees=coordinates.separation_degrees(
            ra_hours, dec_degrees, fed_radec.ra_hours, fed_radec.dec_degrees
        ),
        as_fed_altitude_error_degrees=abs(model_altitude - fed_altaz.altitude_degrees),
        as_fed_azimuth_error_degrees=_wrapped_angle_degrees(
            model_azimuth, fed_altaz.azimuth_degrees
        ),
        policy_altitude_degrees=abs(policy_altitude - model_altitude),
        policy_azimuth_degrees=_wrapped_angle_degrees(policy_azimuth, model_azimuth),
        proper_motion_radec_degrees=coordinates.separation_degrees(
            ra_hours, dec_degrees, moving_radec.ra_hours, moving_radec.dec_degrees
        ),
        proper_motion_altitude_error_degrees=abs(model_altitude - moving_altaz.altitude_degrees),
        dut1_seconds=float(oracle.time_at(when).dut1),
    )


_MEASUREMENT_CACHE: dict[tuple[float, float], tuple[StarMeasurement, ...]] = {}


def _star_measurements(oracle, beacon: Observer, catalog) -> tuple[StarMeasurement, ...]:
    """Every (star, instant) pair measured once per session; 200 pairs in all.

    Both fixtures are session-scoped, so a test that reads these numbers and a test
    that writes them into docs/ACCURACY.md see the same run.  A pass costs a couple of
    seconds of Skyfield work, which is why it is memoised rather than repeated.
    """
    key = (beacon.latitude_degrees, beacon.longitude_degrees)
    if key not in _MEASUREMENT_CACHE:
        _MEASUREMENT_CACHE[key] = tuple(
            _measure_star(oracle, beacon, record, datetime(*spec, tzinfo=UTC))
            for record in _catalog_stars(catalog)
            for spec in STAR_INSTANTS
        )
    return _MEASUREMENT_CACHE[key]


def _pick_value(measurement: StarMeasurement, pick: str) -> float | None:
    """The number *pick* measures on one pair, or None when the pair is out of its band."""
    if pick == "radec":
        return measurement.radec_degrees
    if pick == "altitude":
        if _band(measurement.altitude_degrees) != "above":
            return None
        return measurement.altitude_error_degrees
    if pick == "azimuth":
        if _band(measurement.altitude_degrees) != "above":
            return None
        return measurement.azimuth_error_degrees
    if pick == "near-horizon":
        if _band(measurement.altitude_degrees) != "band":
            return None
        return max(measurement.altitude_error_degrees, measurement.azimuth_error_degrees)
    if pick == "as-fed":
        if _band(measurement.as_fed_altitude_degrees) != "above":
            return None
        return max(
            measurement.as_fed_altitude_error_degrees, measurement.as_fed_azimuth_error_degrees
        )
    if pick == "as-fed-near-horizon":
        if _band(measurement.as_fed_altitude_degrees) != "band":
            return None
        return max(
            measurement.as_fed_altitude_error_degrees, measurement.as_fed_azimuth_error_degrees
        )
    if pick == "proper-motion":
        return max(
            measurement.proper_motion_radec_degrees,
            measurement.proper_motion_altitude_error_degrees,
        )
    raise KeyError(f"unknown star measurement {pick!r}")


def _worst_star(
    measurements: tuple[StarMeasurement, ...], pick: str
) -> tuple[float, StarMeasurement]:
    """The largest value of *pick* and the (star, instant) pair it came from."""
    best: tuple[float, StarMeasurement] | None = None
    for measurement in measurements:
        value = _pick_value(measurement, pick)
        if value is not None and (best is None or value > best[0]):
            best = (value, measurement)
    if best is None:
        raise AssertionError(f"no (star, instant) pair falls in the {pick!r} band")
    return best


# ---------------------------------------------------------------------------
# The star comparison
# ---------------------------------------------------------------------------


def test_star_sample_covers_the_window_and_the_sky(
    oracle, beacon: Observer, catalog: list[StarRecord]
) -> None:
    """Twenty bright HRs spread over the sky, ten instants spread over 1950-2049.

    Asserted on the sample itself, so that a star or an instant quietly dropped fails
    here rather than showing up as a suspiciously small residual in the tests below.
    """
    records = _catalog_stars(catalog)
    measurements = _star_measurements(oracle, beacon, catalog)
    assert len(records) == len(STAR_SAMPLE) == 20, [record.hr for record in records]
    assert len(set(STAR_HRS)) == 20, STAR_HRS
    assert len(STAR_INSTANTS) == 10, STAR_INSTANTS
    assert (2026, 11, 29, 3, 0, 0) in STAR_INSTANTS, STAR_INSTANTS
    assert (1950, 1, 1, 0, 0, 0) in STAR_INSTANTS and (2049, 12, 31, 23, 59, 59) in STAR_INSTANTS
    assert len(measurements) == 20 * 10, len(measurements)

    assert max(record.vmag for record in records) < 5.0, [(r.hr, r.vmag) for r in records]
    declinations = [record.dec_degrees for record in records]
    assert min(declinations) < -60.0 and max(declinations) > 55.0, declinations
    right_ascensions = [record.ra_hours for record in records]
    assert max(right_ascensions) - min(right_ascensions) > 18.0, right_ascensions

    circumpolar_cut = 90.0 - beacon.latitude_degrees
    never_sets = [record.hr for record in records if record.dec_degrees > circumpolar_cut]
    never_rises = [record.hr for record in records if record.dec_degrees < -circumpolar_cut]
    assert len(never_sets) >= 2 and len(never_rises) >= 2, (never_sets, never_rises)

    above = {
        measurement.hr
        for measurement in measurements
        if _band(measurement.altitude_degrees) == "above"
    }
    deep_only = {
        measurement.hr
        for measurement in measurements
        if _band(measurement.altitude_degrees) == "deep"
    } - above
    assert len(above) >= 15, sorted(set(STAR_HRS) - above)
    assert deep_only == {472, 2326, 5459}, deep_only
    assert any(_band(measurement.altitude_degrees) == "band" for measurement in measurements)

    high_motion = [record.hr for record in records if abs(record.pm_ra) + abs(record.pm_dec) > 2.0]
    assert len(high_motion) >= 3, high_motion


def test_star_radec_vs_skyfield(oracle, beacon: Observer, catalog: list[StarRecord]) -> None:
    """precess() lands inside TOL_STARS_DEG of Skyfield's of-date position.

    Tolerance: TOL_STARS_DEG (0.05 deg = 3.0 arcmin) on the angle between
    :func:`skymodel.coordinates.precess` and Skyfield's ``radec(epoch='date')`` for the
    same star at the model's own instant, with the catalog proper motion zeroed so that
    what is measured is precession.  The part of the gap that is Skyfield's own
    aberration and nutation is attributed in
    :func:`test_refraction_and_nutation_are_excluded_from_the_model`.
    """
    measurements = _star_measurements(oracle, beacon, catalog)
    worst, worst_measurement = _worst_star(measurements, "radec")
    for measurement in measurements:
        assert 0.0 <= measurement.ra_hours < 24.0, (measurement.hr, measurement.when)
        assert -90.0 <= measurement.dec_degrees <= 90.0, (measurement.hr, measurement.when)
        assert measurement.radec_degrees <= TOL_STARS_DEG, (
            measurement.hr,
            measurement.name,
            measurement.when,
            measurement.radec_degrees,
        )
    assert worst <= TOL_STARS_DEG, (
        f"worst precessed-position error {worst:.6f} deg on HR {worst_measurement.hr} "
        f"({worst_measurement.name}) at {worst_measurement.when.isoformat()}; recorded "
        "in docs/ACCURACY.md as stars-precessed-radec"
    )


def test_star_altaz_vs_skyfield(oracle, beacon: Observer, catalog: list[StarRecord]) -> None:
    """Altitude and azimuth land inside TOL_STARS_DEG of Skyfield's unrefracted altaz.

    Tolerance: TOL_STARS_DEG on every pair, reported by band -- the pairs above
    TESTED_ALTITUDE_DEG (10 deg), where the ticket's bound is recorded as
    stars-altitude-above-10-deg and stars-azimuth-above-10-deg, and the -10..+10 deg
    near-horizon band, recorded as stars-near-horizon-band because azimuth is steepest
    there.  Pairs deeper than -10 deg are held to the same bound but get no row of their
    own: the app never draws a star below the horizon.
    """
    measurements = _star_measurements(oracle, beacon, catalog)
    altitude_worst, altitude_pair = _worst_star(measurements, "altitude")
    azimuth_worst, azimuth_pair = _worst_star(measurements, "azimuth")
    horizon_worst, horizon_pair = _worst_star(measurements, "near-horizon")
    for measurement in measurements:
        assert -90.0 <= measurement.model_altitude_degrees <= 90.0, (
            measurement.hr,
            measurement.when,
        )
        assert 0.0 <= measurement.model_azimuth_degrees < 360.0, (measurement.hr, measurement.when)
        assert measurement.altitude_error_degrees <= TOL_STARS_DEG, (
            measurement.hr,
            measurement.name,
            measurement.when,
            measurement.model_altitude_degrees,
            measurement.altitude_degrees,
        )
        assert measurement.azimuth_error_degrees <= TOL_STARS_DEG, (
            measurement.hr,
            measurement.name,
            measurement.when,
            measurement.model_azimuth_degrees,
            measurement.azimuth_degrees,
        )
    worst = max(altitude_worst, azimuth_worst, horizon_worst)
    assert worst <= TOL_STARS_DEG, (
        f"worst horizon error {worst:.6f} deg: altitude {altitude_worst:.6f} deg on HR "
        f"{altitude_pair.hr} at {altitude_pair.when.isoformat()}, azimuth "
        f"{azimuth_worst:.6f} deg on HR {azimuth_pair.hr} at "
        f"{azimuth_pair.when.isoformat()}, near-horizon {horizon_worst:.6f} deg on HR "
        f"{horizon_pair.hr} at {horizon_pair.when.isoformat()}"
    )


def test_star_altaz_as_fed_at_the_utc_instant(
    oracle, beacon: Observer, catalog: list[StarRecord]
) -> None:
    """Asked at the UTC instant instead, the gap is the DUT1 = 0.0 policy.

    Tolerance: TOL_STARS_AS_FED_DEG (0.15 deg).  The app hands the model a UTC instant
    and the model reads it as UT1, so Skyfield -- which knows the real UT1 - UTC --
    answers for a slightly different Earth rotation.  The position itself is unaffected
    (as_fed_radec_degrees is held to TOL_STARS_DEG); what moves is the hour angle, worth
    13.1 s of sidereal time at the 1950 endpoint and up to 0.12 deg of azimuth where the
    hour angle turns into azimuth steeply -- a circumpolar star close to its culmination,
    as HR 1017 (Mirfak) is at 1965-03-01 22:00 UTC.  Each pair's as-fed error is therefore
    checked against the policy's own size, computed with the model's arithmetic at the
    true UT1 instant, plus TOL_STARS_DEG: the bound is the policy's, not a loosened
    position model, exactly as for TOL_LST_UTC_SECONDS.
    """
    measurements = _star_measurements(oracle, beacon, catalog)
    as_fed_worst, as_fed_pair = _worst_star(measurements, "as-fed")
    band_worst, band_pair = _worst_star(measurements, "as-fed-near-horizon")
    isolated_worst, _isolated = _worst_star(measurements, "radec")

    for measurement in measurements:
        assert measurement.as_fed_radec_degrees <= TOL_STARS_DEG, (
            measurement.hr,
            measurement.when,
            measurement.as_fed_radec_degrees,
        )
        assert measurement.as_fed_altitude_error_degrees <= (
            measurement.policy_altitude_degrees + TOL_STARS_DEG
        ), (
            measurement.hr,
            measurement.when,
            measurement.dut1_seconds,
            measurement.as_fed_altitude_error_degrees,
            measurement.policy_altitude_degrees,
        )
        assert measurement.as_fed_azimuth_error_degrees <= (
            measurement.policy_azimuth_degrees + TOL_STARS_DEG
        ), (
            measurement.hr,
            measurement.when,
            measurement.dut1_seconds,
            measurement.as_fed_azimuth_error_degrees,
            measurement.policy_azimuth_degrees,
        )

    assert as_fed_worst <= TOL_STARS_AS_FED_DEG, (
        f"worst as-fed horizon error {as_fed_worst:.6f} deg on HR {as_fed_pair.hr} at "
        f"{as_fed_pair.when.isoformat()} (Skyfield DUT1 {as_fed_pair.dut1_seconds:+.2f} s, "
        f"policy azimuth shift {as_fed_pair.policy_azimuth_degrees:.6f} deg)"
    )
    assert band_worst <= TOL_STARS_AS_FED_DEG, (
        f"worst as-fed near-horizon error {band_worst:.6f} deg on HR {band_pair.hr} at "
        f"{band_pair.when.isoformat()} (Skyfield DUT1 {band_pair.dut1_seconds:+.2f} s)"
    )
    assert as_fed_worst > isolated_worst, (as_fed_worst, isolated_worst)
    # The policy term alone is bigger than the ticket's bound at that instant, which is
    # what makes the as-fed number a time-scale statement rather than a position error.
    assert as_fed_pair.policy_azimuth_degrees > TOL_STARS_DEG, (
        as_fed_pair.when,
        as_fed_pair.dut1_seconds,
        as_fed_pair.policy_azimuth_degrees,
    )


def test_proper_motion_gap_is_measured_separately(
    oracle, beacon: Observer, catalog: list[StarRecord]
) -> None:
    """The model applies no proper motion, so that gap is recorded rather than hidden.

    Tolerance: TOL_STARS_PROPER_MOTION_DEG (0.10 deg) on Skyfield's real-pm star against
    the model's precessed catalog position, and strictly bigger than the precession-only
    residual -- which is the proof that zeroing ``pmRA``/``pmDE`` in the asserted
    comparison was necessary rather than cosmetic.
    """
    records = _catalog_stars(catalog)
    measurements = _star_measurements(oracle, beacon, catalog)
    worst, worst_pair = _worst_star(measurements, "proper-motion")
    isolated_worst, _isolated = _worst_star(measurements, "radec")

    assert worst <= TOL_STARS_PROPER_MOTION_DEG, (
        f"worst proper-motion residual {worst:.6f} deg on HR {worst_pair.hr} "
        f"({worst_pair.name}) at {worst_pair.when.isoformat()}; recorded as "
        "stars-real-proper-motion-residual"
    )
    assert worst > isolated_worst, (worst, isolated_worst)

    high_motion = {record.hr for record in records if abs(record.pm_ra) + abs(record.pm_dec) > 2.0}
    ends = [
        measurement
        for measurement in measurements
        if measurement.hr in high_motion and measurement.when.year in {1950, 2049}
    ]
    assert ends, sorted(high_motion)
    assert max(measurement.proper_motion_radec_degrees for measurement in ends) >= 0.02, [
        (measurement.hr, measurement.proper_motion_radec_degrees) for measurement in ends
    ]


def test_refraction_and_nutation_are_excluded_from_the_model(
    oracle, beacon: Observer, catalog: list[StarRecord]
) -> None:
    """What the model leaves out, measured instead of quoted from prose.

    docs/PLAN.md keeps the model's positions free of atmospheric refraction and of
    nutation; this test is the note that says so numerically:

    * :func:`skymodel.coordinates.precess` against Skyfield's precession matrix alone --
      the mean equator and equinox of date -- agrees to TOL_STARS_PRECESSION_ONLY_DEG
      (1 arcsec, measured 0.10), so the model carries precession **only**;
    * Skyfield's aberration step moves a star by at most TOL_STARS_ABERRATION_DEG
      (22 arcsec, against IAU 2006's 20.496 arcsec constant);
    * the model against Skyfield's of-date position *before* that step agrees to
      TOL_STARS_NUTATION_DEG (27 arcsec): the equation of the equinoxes (16.5 arcsec of
      RA at its extreme) plus nutation in the obliquity (9.2 arcsec);
    * by the triangle inequality the asserted residual is then at most the sum of those
      two, which is what the per-pair closing assertion checks -- nothing is left over
      for refraction, and the near-horizon altitude residual stays under
      TOL_STARS_UNREFRACTED_GUARD_DEG, half the 34 arcmin a refracted comparison would
      add at the geometric horizon.
    """
    measurements = _star_measurements(oracle, beacon, catalog)
    guard, guard_pair = _worst_star(measurements, "near-horizon")
    assert guard <= TOL_STARS_UNREFRACTED_GUARD_DEG, (
        f"near-horizon residual {guard:.6f} deg on HR {guard_pair.hr} at "
        f"{guard_pair.when.isoformat()} is approaching the ~0.57 deg of horizon refraction"
    )
    assert ".altaz()" in inspect.getsource(oracle.skyfield_altaz), "oracle asks for altaz()"
    assert not any("refract" in name.lower() for name in coordinates.__all__), coordinates.__all__

    for measurement in measurements:
        assert measurement.precession_only_degrees <= TOL_STARS_PRECESSION_ONLY_DEG, (
            measurement.hr,
            measurement.when,
            measurement.precession_only_degrees,
        )
        assert measurement.aberration_degrees <= TOL_STARS_ABERRATION_DEG, (
            measurement.hr,
            measurement.when,
            measurement.aberration_degrees,
        )
        assert measurement.nutation_degrees <= TOL_STARS_NUTATION_DEG, (
            measurement.hr,
            measurement.when,
            measurement.nutation_degrees,
        )
        # Triangle inequality on the model -> mean-of-date -> apparent chain, with 1e-5 deg
        # (0.036 arcsec) allowed for the model's float32 separation and atan2 round-off.
        assert measurement.radec_degrees <= (
            measurement.aberration_degrees + measurement.nutation_degrees + 1e-5
        ), (measurement.hr, measurement.when, measurement.radec_degrees)

    # The comparison really is of-date: at both window ends precess() moves a catalog
    # position by well over half a degree, so an ICRS-vs-ICRS comparison could not pass.
    record = _catalog_stars(catalog)[0]
    for spec in ((1950, 1, 1, 0, 0, 0), (2049, 12, 31, 23, 59, 59)):
        jd = julian_date_from_utc(datetime(*spec, tzinfo=UTC))
        ra_hours, dec_degrees = coordinates.precess(record.ra_hours, record.dec_degrees, jd)
        shifted = coordinates.separation_degrees(
            record.ra_hours, record.dec_degrees, ra_hours, dec_degrees
        )
        assert shifted > 0.3, (spec, shifted)
