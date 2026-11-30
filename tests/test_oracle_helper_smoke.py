"""Smoke tests for ``tests/oracle.py``: the shared Skyfield oracle helper.

The oracle is what every later astronomy comparison leans on, so these tests
check the conventions the model is written against rather than the astronomy
itself: the kernel is read out of ``data/``, the frame is the equinox of date,
the horizon altitude is unrefracted, the BSC5 proper motion is mapped to
Skyfield's mas/yr without a stray ``cos(dec)``, and the almanac helpers come back
in the shapes the twilight and daylight code will want.

Tolerances: helper-vs-Skyfield identity checks use 1e-9 (same call path);
physical sanity checks are stated next to each assertion.
"""

import math
from datetime import UTC, datetime, timedelta

import pytest
from skyfield import almanac
from skyfield.api import Star
from skyfield.jpllib import SpiceKernel

from skymodel import timeutils
from skymodel.catalog import by_hr

SIRIUS_HR = 2491

#: 2026-01-15 04:00 UTC: Sirius (~06h45m RA, of date 6.772h) is on the meridian
#: over Beacon, so its unrefracted altitude is near 90 - 41.4897 - 16.716 deg.
SIRIUS_CULMINATION_UTC = datetime(2026, 1, 15, 4, 0, 0, tzinfo=UTC)

#: A January night at Beacon: sunrise 12:19 UTC, sunset 21:51 UTC.
WINTER_DAY_START = datetime(2026, 1, 15, tzinfo=UTC)
WINTER_DAY_END = datetime(2026, 1, 17, tzinfo=UTC)

#: 2026-01-15 14:30 UTC (09:30 local): the Sun is 25-30 degrees up over Beacon,
#: high enough that atmospheric refraction is a couple of arcminutes.
SUN_DAYTIME_UTC = datetime(2026, 1, 15, 14, 30, 0, tzinfo=UTC)

#: Sun/Moon apparent-radius and horizon dip used by Skyfield's sunrise search.
SUNRISE_HORIZON_DEGREES = -34.0 / 60.0

HELPER_EQUALS_SKYFIELD = 1e-9


def _apparent(oracle, body, when):
    """Skyfield's own apparent topocentric position, bypassing the oracle."""
    return oracle.observer().at(when).observe(oracle.skyfield_body(body)).apparent()


def _astrometric(oracle, body, when):
    """Skyfield's astrometric (light-time-corrected, no aberration) position."""
    return oracle.observer().at(when).observe(oracle.skyfield_body(body))


# ---------------------------------------------------------------------------
# The expensive inputs
# ---------------------------------------------------------------------------


def test_ephemeris_is_the_committed_kernel_with_named_bodies(oracle):
    """``ephemeris()`` is the DE421 kernel: a solar-system-bodies object."""
    eph = oracle.ephemeris()
    assert isinstance(eph, SpiceKernel)
    assert str(oracle.DATA_DIRECTORY / oracle.EPHEMERIS_NAME).endswith("de421.bsp")
    for name in ("earth", "sun", "moon", "jupiter barycenter"):
        assert eph[name] is not None


def test_ephemeris_and_topos_are_cached_per_session(oracle, catalog):
    """The session fixtures hand out the same objects, so the kernel loads once."""
    assert oracle.ephemeris() is oracle.ephemeris()
    assert oracle.topos() is oracle.topos()
    assert oracle.timescale() is oracle.timescale()
    assert oracle.observer() is oracle.observer()


def test_oracle_fixture_is_the_helper_module(oracle, catalog):
    """``conftest.oracle`` is lazy and returns ``tests/oracle.py`` itself."""
    from pathlib import Path

    assert Path(oracle.__file__).resolve().name == "oracle.py"
    assert callable(oracle.skyfield_star)


def test_topos_is_beacon(oracle):
    """The topos carries Beacon's latitude, west-negative longitude and elevation."""
    topos = oracle.topos()
    text = str(topos)
    assert f"{oracle.BEACON_LATITUDE_DEGREES:.4f}" in text
    assert f"{abs(oracle.BEACON_LONGITUDE_DEGREES):.4f}" in text
    assert "60.0 m" in text


# ---------------------------------------------------------------------------
# skyfield_star() and the unrefracted altaz it feeds
# ---------------------------------------------------------------------------


def test_skyfield_star_builds_sirius_and_altaz_is_finite(oracle, catalog):
    """The acceptance smoke: a Star for Sirius, then a finite unrefracted altaz."""
    record = by_hr(catalog, SIRIUS_HR)
    assert record is not None

    star = oracle.skyfield_star(record)
    assert isinstance(star, Star)
    assert star.ra_mas_per_year == pytest.approx(record.pm_ra * 1000.0, abs=1e-9)
    assert star.dec_mas_per_year == pytest.approx(record.pm_dec * 1000.0, abs=1e-9)

    reading = oracle.skyfield_altaz(star, SIRIUS_CULMINATION_UTC)
    for value in (reading.altitude_degrees, reading.azimuth_degrees, reading.distance_au):
        assert math.isfinite(value)
    # Sirius culminates 90 - latitude + declination above Beacon; 0.5 deg of slack
    # covers the 40-minute error between the chosen UTC time and exact transit.
    culmination = 90.0 + record.dec_degrees - oracle.BEACON_LATITUDE_DEGREES
    assert reading.altitude_degrees == pytest.approx(culmination, abs=0.5)
    # Azimuth at culmination is due south; 2 deg covers the same time slack.
    assert reading.azimuth_degrees == pytest.approx(180.0, abs=2.0)
    # No parallax column in BSC5, so Skyfield treats the star as infinitely far.
    assert reading.distance_au > 1e6


def test_skyfield_altaz_leaves_the_altitude_unrefracted(oracle):
    """No temperature_C/pressure_mbar: the altitude is geometric, not refracted."""
    when = oracle.time_at(SUN_DAYTIME_UTC)
    reading = oracle.skyfield_altaz("sun", when)
    direct = _apparent(oracle, "sun", when).altaz()
    refracted = _apparent(oracle, "sun", when).altaz(temperature_C=10.0)

    # Same call path, so identical to 1e-9 degrees.
    assert reading.altitude_degrees == pytest.approx(direct[0].degrees, abs=HELPER_EQUALS_SKYFIELD)
    assert reading.azimuth_degrees == pytest.approx(direct[1].degrees, abs=HELPER_EQUALS_SKYFIELD)

    # The oracle's value must differ from the refracted one.  Beacon's Sun is
    # 25-30 degrees up at this instant, where refraction lifts it by about 2
    # arcminutes, so 30 arcsec is the floor this test asks for.
    assert SUN_DAYTIME_UTC.month == 1
    assert abs(reading.altitude_degrees - refracted[0].degrees) > 30.0 / 3600.0


def test_skyfield_altaz_works_from_a_kernel_name_a_star_and_a_time_object(oracle, catalog):
    """Bodies can arrive as a kernel name, a Star built from a record, or a Time."""
    record = by_hr(catalog, SIRIUS_HR)
    star = oracle.skyfield_star(record)
    when = oracle.time_at(SIRIUS_CULMINATION_UTC)

    from_star = oracle.skyfield_altaz(star, when)
    from_jd = oracle.skyfield_altaz(star, when.ut1)
    from_tuple = oracle.skyfield_altaz(star, (2026, 1, 15, 4, 0, 0))
    assert from_star.altitude_degrees == pytest.approx(from_jd.altitude_degrees, abs=1e-9)
    assert from_star.altitude_degrees == pytest.approx(from_tuple.altitude_degrees, abs=1e-9)

    sun = oracle.skyfield_altaz("sun", when)
    assert math.isfinite(sun.altitude_degrees)


# ---------------------------------------------------------------------------
# skyfield_radec(): the frame the model is written against
# ---------------------------------------------------------------------------


def test_skyfield_radec_is_of_date_not_icrs(oracle, catalog):
    """epoch='date' must show up in the numbers; the ICRS default would not."""
    record = by_hr(catalog, SIRIUS_HR)
    star = oracle.skyfield_star(record)
    when = oracle.time_at(SIRIUS_CULMINATION_UTC)

    reading = oracle.skyfield_radec(star, when)
    for value in (reading.ra_hours, reading.dec_degrees, reading.distance_au):
        assert math.isfinite(value)
    assert 0.0 <= reading.ra_hours < 24.0
    assert -90.0 <= reading.dec_degrees <= 90.0

    direct = _apparent(oracle, star, when).radec(epoch="date")
    assert reading.ra_hours == pytest.approx(direct[0].hours, abs=HELPER_EQUALS_SKYFIELD)
    assert reading.dec_degrees == pytest.approx(direct[1].degrees, abs=HELPER_EQUALS_SKYFIELD)

    # The same position in Skyfield's default frame is a different answer: that
    # frame stays tied to ICRS, while epoch='date' follows the moving equinox,
    # which drags right ascension by about 46 arcsec/yr (3 s of time).  Twenty-six
    # years after J2000 the gap must therefore be hundreds of arcseconds, and this
    # is the check that catches a helper regressing to the default frame.
    icrs = _apparent(oracle, star, when).radec()
    difference_arcsec = (reading.ra_hours - icrs[0].hours) * 15.0 * 3600.0
    assert 400.0 < abs(difference_arcsec) < 1500.0

    # The catalog's J2000 column is not the of-date answer either: it is the number
    # the Star was built from, 26 years earlier, so the gap is the same size.
    catalog_arcsec = (reading.ra_hours - record.ra_hours) * 15.0 * 3600.0
    assert 400.0 < abs(catalog_arcsec) < 1500.0


# ---------------------------------------------------------------------------
# skyfield_lst_hours()
# ---------------------------------------------------------------------------


def test_skyfield_lst_hours_is_the_topos_lst_and_a_hour_angle_from_zero(oracle):
    """The helper is Skyfield's LAST for Beacon, and it stays inside [0, 24)."""
    for hour in (0, 5, 12, 19):
        when = oracle.time_at((2026, 1, 15, hour))
        value = oracle.skyfield_lst_hours(when)
        assert 0.0 <= value < 24.0
        assert value == pytest.approx(oracle.topos().lst_hours_at(when), abs=1e-12)


def test_skyfield_lst_hours_matches_the_model_lst(oracle):
    """The oracle and :mod:`skymodel.timeutils` describe the same meridian.

    The helper is Local *Apparent* sidereal time (nutation-included equinox), the
    model is Local *Mean* sidereal time, so the gap is the equation of the
    equinoxes: measured here at 0.17 s of sidereal time, and the ceiling is 1 s,
    which is 0.004 deg of sky.
    """
    worst = 0.0
    for day in (1, 40, 100, 180, 260, 320):
        dt = datetime(2026, 1, 1) + timedelta(days=day - 1, hours=7, minutes=13)
        jd = timeutils.julian_date_from_utc(dt)
        model = timeutils.lst_hours(
            timeutils.gmst_hours(jd), oracle.BEACON_LONGITUDE_DEGREES
        )
        skyfield_lst = oracle.skyfield_lst_hours(jd)
        difference_hours = abs(model - skyfield_lst)
        difference_hours = min(difference_hours, 24.0 - difference_hours)
        worst = max(worst, difference_hours * timeutils.SECONDS_PER_HOUR)
    assert worst < 1.0


# ---------------------------------------------------------------------------
# skyfield_star(proper_motion=)
# ---------------------------------------------------------------------------


def test_proper_motion_flag_zeroes_the_pm_and_pm_moves_the_star(oracle, catalog):
    """With the flag off the rates are zero; with it on Sirius drifts."""
    record = by_hr(catalog, SIRIUS_HR)
    with_pm = oracle.skyfield_star(record)
    without_pm = oracle.skyfield_star(record, proper_motion=False)

    assert with_pm.ra_mas_per_year == pytest.approx(record.pm_ra * 1000.0, abs=1e-9)
    assert without_pm.ra_mas_per_year == 0.0
    assert without_pm.dec_mas_per_year == 0.0

    j2000 = oracle.time_at((2000, 1, 1, 12))
    fifty_years = oracle.time_at((2050, 1, 1, 12))

    # At the Star's own epoch the two builds are the same star: proper motion has
    # had no time to act.  Astrometric positions are used so that annual
    # aberration does not leak into the comparison.
    at_epoch = oracle.angular_separation_degrees(
        _astrometric(oracle, with_pm, j2000), _astrometric(oracle, without_pm, j2000)
    )
    assert at_epoch < 0.1 / 3600.0

    # 50 years on, Sirius (1.32 arcsec/yr total) has walked about 66 arcsec away
    # from the zero-pm build of the same catalog row: 40-110 arcsec is the window.
    at_2050 = oracle.angular_separation_degrees(
        _astrometric(oracle, with_pm, fifty_years), _astrometric(oracle, without_pm, fifty_years)
    )
    assert 40.0 / 3600.0 < at_2050 < 110.0 / 3600.0

    # And the same pair 50 years apart: the moving star covers more sky.
    moving = oracle.angular_separation_degrees(
        _astrometric(oracle, with_pm, j2000), _astrometric(oracle, with_pm, fifty_years)
    )
    still = oracle.angular_separation_degrees(
        _astrometric(oracle, without_pm, j2000), _astrometric(oracle, without_pm, fifty_years)
    )
    assert moving > still


# ---------------------------------------------------------------------------
# skyfield_illuminated_fraction()
# ---------------------------------------------------------------------------


def test_illuminated_fraction_spans_new_moon_to_full_moon(oracle):
    """The almanac helper returns 0-1 and hits both ends across a lunation."""
    start = oracle.time_at((2026, 1, 1))
    end = oracle.time_at((2026, 2, 15))
    phases = almanac.moon_phases(oracle.ephemeris())
    times, codes = almanac.find_discrete(start, end, phases)
    full = [t for t, code in zip(times, codes, strict=True) if int(code) == 2]
    new = [t for t, code in zip(times, codes, strict=True) if int(code) == 0]
    assert full and new

    full_fraction = oracle.skyfield_illuminated_fraction("moon", full[-1])
    new_fraction = oracle.skyfield_illuminated_fraction("moon", new[-1])
    # Geocentric (almanac) phase angle vs the Beacon phase angle differ by the
    # Moon's parallax, up to about 1% of the disc, so 0.02 is the slack here.
    assert full_fraction == pytest.approx(1.0, abs=0.02)
    assert new_fraction == pytest.approx(0.0, abs=0.02)

    quarter = oracle.skyfield_illuminated_fraction(oracle.ephemeris()["moon"], full[0])
    assert 0.0 <= quarter <= 1.0

    for hour in range(0, 24, 3):
        value = oracle.skyfield_illuminated_fraction("moon", (2026, 1, 15, hour))
        assert 0.0 <= value <= 1.0


# ---------------------------------------------------------------------------
# skyfield_twilight_class()
# ---------------------------------------------------------------------------


TWILIGHT_EDGES = (
    (-0.8333, "day"),
    (-6.0, "civil"),
    (-12.0, "nautical"),
    (-18.0, "astronomical"),
)


def _class_from_altitude(altitude_degrees: float) -> str:
    """The class Beacon's own Sun altitude implies, edge by edge."""
    for edge, name in TWILIGHT_EDGES:
        if altitude_degrees >= edge:
            return name
    return "night"


def test_twilight_class_follows_the_sun_altitude_ladder(oracle):
    """Every hour of a Beacon winter day is in the class its Sun altitude says."""
    seen = set()
    for hour in range(24):
        when = oracle.time_at((2026, 1, 16, hour))
        altitude = oracle.skyfield_altaz("sun", when).altitude_degrees
        name = oracle.skyfield_twilight_class(when)
        assert name in oracle.TWILIGHT_CLASSES
        assert name == _class_from_altitude(altitude), (hour, altitude, name)
        seen.add(name)
    # A January day at Beacon crosses the whole ladder except deep astronomical
    # twilight is short: night, civil and day are certainly there.
    assert {"night", "civil", "day"} <= seen
    midnight_local = WINTER_DAY_START + timedelta(hours=5)
    assert oracle.skyfield_twilight_class(midnight_local) == "night"


# ---------------------------------------------------------------------------
# skyfield_sunrise_sunset()
# ---------------------------------------------------------------------------


def test_sunrise_sunset_returns_pairs_in_day_order(oracle):
    """Two days at Beacon give two (rise, set) pairs, each rising then setting."""
    pairs = oracle.skyfield_sunrise_sunset(WINTER_DAY_START, WINTER_DAY_END)
    assert len(pairs) == 2

    for rise, set_time in pairs:
        assert rise.tt < set_time.tt
        # A Beacon January day is about 9.5 hours long; 8-11 h is generous slack.
        length_days = set_time.tt - rise.tt
        assert 8.0 / 24.0 < length_days < 11.0 / 24.0
        # The Sun is up between them and down outside them.
        middle = rise + length_days / 2.0
        assert oracle.skyfield_altaz("sun", middle).altitude_degrees > 0.0
        assert oracle.skyfield_altaz("sun", rise - 1.0 / 24.0).altitude_degrees < 0.0
        assert oracle.skyfield_altaz("sun", rise + 1.0 / 24.0).altitude_degrees > 0.0

    # Skyfield's own search agrees with the helper, since the helper only pairs it.
    events = almanac.sunrise_sunset(oracle.ephemeris(), oracle.topos())
    times, rising = almanac.find_discrete(
        oracle.time_at(WINTER_DAY_START), oracle.time_at(WINTER_DAY_END), events
    )
    assert len(times) == 4
    assert [bool(flag) for flag in rising] == [True, False, True, False]
    assert [pair[0].tt for pair in pairs] == [times[0].tt, times[2].tt]
    assert [pair[1].tt for pair in pairs] == [times[1].tt, times[3].tt]


def test_sunrise_sunset_drops_an_unpaired_setting(oracle):
    """A window that starts after the rise and ends after the set has no pair."""
    pairs = oracle.skyfield_sunrise_sunset(
        WINTER_DAY_START + timedelta(hours=14), WINTER_DAY_START + timedelta(hours=23)
    )
    assert pairs == ()


# ---------------------------------------------------------------------------
# angular_separation_degrees()
# ---------------------------------------------------------------------------


def test_angular_separation_uses_observed_positions(oracle):
    """Positions work, bodies are refused with a message that says what to do."""
    when = oracle.time_at(SUN_DAYTIME_UTC)
    sun = _apparent(oracle, "sun", when)
    moon = _apparent(oracle, "moon", when)

    degrees = oracle.angular_separation_degrees(sun, moon)
    assert degrees == pytest.approx(sun.separation_from(moon).degrees, abs=HELPER_EQUALS_SKYFIELD)
    assert degrees == pytest.approx(oracle.angular_separation_degrees(moon, sun), abs=1e-12)
    assert 0.0 <= degrees <= 180.0

    with pytest.raises(TypeError, match="separation_from"):
        oracle.angular_separation_degrees("sun", moon)


# ---------------------------------------------------------------------------
# time_at()
# ---------------------------------------------------------------------------


def test_time_at_accepts_the_shapes_the_model_hands_over(oracle):
    """A datetime, a Julian date, a calendar tuple and a Time all name one instant."""
    dt = datetime(2026, 3, 20, 17, 31, 17, tzinfo=UTC)
    aware = oracle.time_at(dt)
    naive = oracle.time_at(dt.replace(tzinfo=None))
    jd = timeutils.julian_date_from_utc(dt)
    from_jd = oracle.time_at(jd)
    from_tuple = oracle.time_at((2026, 3, 20, 17, 31, 17))

    assert oracle.time_at(aware) is aware
    assert aware.tt == pytest.approx(naive.tt, abs=1e-12)
    assert aware.tt == pytest.approx(from_tuple.tt, abs=1e-12)

    # The JD path reads the Julian date as UT1, which is the model's DUT1 = 0.0
    # policy.  Skyfield knows the real DUT1, so its UTC calendar for that instant
    # is off by the true difference (well under a second), while its UT1 calendar
    # is the calendar the model meant.
    assert from_jd.ut1_calendar()[:5] == (2026, 3, 20, 17, 31)
    assert from_jd.ut1_calendar()[-1] == pytest.approx(17.0, abs=1e-3)
    assert tuple(aware.utc) == (2026, 3, 20, 17, 31, 17)
    # Skyfield's real DUT1 (0.07 s today) is the only gap between the two paths.
    assert aware.tt - from_jd.tt == pytest.approx(0.0, abs=1.0 / 86400.0)

    other_zone = dt.astimezone(tz=None)
    assert oracle.time_at(other_zone).tt == pytest.approx(aware.tt, abs=1e-12)


def test_time_at_refuses_things_that_are_not_a_time(oracle):
    """Bad calendar dates and wrong types fail loudly instead of silently."""
    with pytest.raises(ValueError, match="calendar date"):
        oracle.time_at((2026, 3))
    with pytest.raises(ValueError, match="calendar date"):
        oracle.time_at((2026, 3, 20, 17, 31, 17, 0))
    with pytest.raises(TypeError, match="cannot build a time"):
        oracle.time_at("2026-03-20")
    with pytest.raises(TypeError, match="cannot build a time"):
        oracle.time_at(None)
    with pytest.raises(TypeError, match="Julian date"):
        oracle.time_at(True)


def test_skyfield_body_refuses_a_name_the_kernel_does_not_have(oracle):
    """A star name is not a kernel body: the error says to build one instead."""
    with pytest.raises(KeyError, match="skyfield_star"):
        oracle.skyfield_body("sirius")

