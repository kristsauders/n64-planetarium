"""Checks for skymodel.observer: the Observer value object and the BEACON site.

Tolerances used below are stated next to each numeric assertion.
"""

import ast
import dataclasses
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import precision  # noqa: E402
from skymodel.observer import (  # noqa: E402
    BEACON,
    OBSERVER_NAME,
    Observer,
)

# Values pinned from the reference computation of sin/cos of 41.4897 deg in
# float32 (skymodel.precision.sinf/cosf).  Tolerance: 1e-9 absolute, i.e. the
# float32 values must not change without a deliberate edit of this test.
PINNED_SIN_LAT = 0.6624854207038879
PINNED_COS_LAT = 0.7490748167037964
PINNED_LST_OFFSET_HOURS = -4.93142


def _import_observer_fresh():
    """Import skymodel.observer in a clean interpreter, returning stdout lines."""
    script = (
        "import sys;"
        "sys.path.insert(0, 'src');"
        "import skymodel;"
        "from skymodel.observer import BEACON, OBSERVER_NAME, Observer;"
        "print('names', OBSERVER_NAME, type(BEACON).__name__, "
        "isinstance(BEACON, Observer));"
        "print('pkg', skymodel.observer.BEACON.longitude_degrees);"
        "print('mods', sorted(m for m in sys.modules "
        "if m.split('.')[0] in {'skyfield', 'jplephem', 'astropy'}));"
        "print('prec', 'skymodel.precision' in sys.modules);"
        "print('sibs', sorted(m for m in sys.modules "
        "if m.startswith('skymodel.') "
        "and m not in {'skymodel.precision', 'skymodel.observer'}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_beacon_site_matches_the_documented_numbers():
    # Tolerance: exact -- these are the AGENTS.md site constants.
    assert BEACON.latitude_degrees == 41.4897
    assert BEACON.longitude_degrees == -73.9713
    assert BEACON.elevation_m == 60.0
    assert BEACON.in_northern_hemisphere


def test_beacon_elevation_is_the_default_elevation():
    # Tolerance: exact -- the default matches Beacon's 60 m.
    defaults = {
        field.name: field.default
        for field in dataclasses.fields(Observer)
        if field.default is not dataclasses.MISSING
    }
    assert defaults == {"elevation_m": 60.0}
    assert Observer(41.4897, -73.9713).elevation_m == 60.0


def test_conftest_beacon_fixture_serves_the_module_constant(beacon):
    assert beacon is BEACON


def test_observer_name_is_a_non_empty_string():
    assert isinstance(OBSERVER_NAME, str)
    assert OBSERVER_NAME.strip() == OBSERVER_NAME
    assert OBSERVER_NAME
    assert "Beacon" in OBSERVER_NAME


def test_cached_latitude_trig_is_correct_and_single_precision():
    # Tolerance: 1e-9 absolute against the pinned float32 reference values.
    assert abs(BEACON.sin_lat - PINNED_SIN_LAT) < 1e-9
    assert abs(BEACON.cos_lat - PINNED_COS_LAT) < 1e-9
    assert precision.is_f32(BEACON.sin_lat), "sin_lat must be float32-exact"
    assert precision.is_f32(BEACON.cos_lat), "cos_lat must be float32-exact"

    lat_rad = math.radians(BEACON.latitude_degrees)
    assert BEACON.sin_lat == precision.sinf(lat_rad)
    assert BEACON.cos_lat == precision.cosf(lat_rad)

    # Tolerance: 1e-7 -- the true values are the double-precision sines; the
    # cached pair may differ by one float32 rounding, whose ulp is ~6e-8 here.
    assert abs(BEACON.sin_lat - math.sin(lat_rad)) < 1e-7
    assert abs(BEACON.cos_lat - math.cos(lat_rad)) < 1e-7

    # Acceptance criterion: cos_lat**2 + sin_lat**2 ~= 1.
    # Tolerance: 4e-7 -- float32 rounding of both terms, squared and summed.
    total = BEACON.cos_lat**2 + BEACON.sin_lat**2
    assert abs(total - 1.0) < 4e-7, total


def test_cached_trig_recomputes_for_every_instance():
    # Tolerance: 1e-7 -- one float32 rounding of the double-precision result.
    for latitude in (-66.5, -0.5, 0.0, 0.5, 41.4897, 78.0, 90.0, -90.0):
        observer = Observer(latitude, 0.0)
        lat_rad = math.radians(latitude)
        assert abs(observer.sin_lat - math.sin(lat_rad)) < 1e-7, latitude
        assert abs(observer.cos_lat - math.cos(lat_rad)) < 1e-7, latitude
        assert abs(observer.cos_lat**2 + observer.sin_lat**2 - 1.0) < 4e-7

    equator = Observer(0.0, 0.0)
    assert equator.sin_lat == 0.0
    assert equator.cos_lat == 1.0

    # Tolerance: 1e-6 -- cosf(pi/2) is float32-rounded, so the poles land on
    # ~4.4e-9 rather than exactly 0.
    for pole in (Observer(90.0, 0.0), Observer(-90.0, 0.0)):
        assert abs(pole.cos_lat) < 1e-6
        assert abs(abs(pole.sin_lat) - 1.0) < 1e-6


def test_southern_latitude_keeps_the_trig_signs():
    north = Observer(41.4897, -73.9713)
    south = Observer(-41.4897, -73.9713)
    assert north.sin_lat > 0.0
    assert south.sin_lat < 0.0
    assert south.sin_lat == -north.sin_lat
    assert south.cos_lat == north.cos_lat
    assert not south.in_northern_hemisphere


def test_lst_offset_sign_is_east_positive_longitude_over_15():
    # Acceptance criterion: the east-negative site sign gives the expected LST
    # contribution sign.  Beacon is west of Greenwich, so its LST is behind GMST.
    # Tolerance: 1e-9 hours (~3.6 us) for the exact -73.9713 / 15 division.
    assert BEACON.longitude_degrees < 0.0
    assert BEACON.lst_offset_hours < 0.0
    assert abs(BEACON.lst_offset_hours - PINNED_LST_OFFSET_HOURS) < 1e-9
    assert abs(BEACON.lst_offset_hours * 15.0 - BEACON.longitude_degrees) < 1e-9

    gmst_hours = 12.0
    lst_hours = gmst_hours + BEACON.lst_offset_hours
    assert lst_hours < gmst_hours, "west site must lag Greenwich"
    # Tolerance: 1e-9 hours -- the lag is 4 h 55 min 53 s, not ~10 h.
    assert abs(gmst_hours - lst_hours - 4.93142) < 1e-9

    east = Observer(41.4897, 73.9713)
    assert east.lst_offset_hours > 0.0
    assert east.lst_offset_hours == -BEACON.lst_offset_hours
    assert gmst_hours + east.lst_offset_hours > gmst_hours


def test_lst_offset_is_symmetric_across_the_greenwich_meridian():
    # Tolerance: exact -- the offset is a linear function of longitude.
    for longitude in (-180.0, -15.0, -1.0, 0.0, 1.0, 15.0, 180.0):
        observer = Observer(41.4897, longitude)
        assert abs(observer.lst_offset_hours - longitude / 15.0) < 1e-12
        mirrored = Observer(41.4897, -longitude)
        assert abs(observer.lst_offset_hours + mirrored.lst_offset_hours) < 1e-12
    assert Observer(41.4897, 0.0).lst_offset_hours == 0.0


def test_latitude_radians_matches_double_conversion():
    # Tolerance: 1e-12 radians -- deliberately double, like every JD in the model.
    assert abs(BEACON.latitude_radians - math.radians(41.4897)) < 1e-12


def test_observer_is_frozen_and_has_value_semantics():
    with pytest.raises(dataclasses.FrozenInstanceError):
        BEACON.latitude_degrees = 0.0
    with pytest.raises(dataclasses.FrozenInstanceError):
        BEACON.sin_lat = 0.0

    same = Observer(41.4897, -73.9713, 60.0)
    assert same == BEACON
    assert hash(same) == hash(BEACON)
    assert len({same, BEACON}) == 1
    counts = {BEACON: 1}
    counts[same] += 1
    assert counts[BEACON] == 2

    other = Observer(41.4897, -73.9713, 61.0)
    assert other != BEACON


def test_replace_recomputes_the_cached_trig():
    moved = dataclasses.replace(BEACON, latitude_degrees=0.0)
    assert moved.latitude_degrees == 0.0
    assert moved.sin_lat == 0.0
    assert moved.cos_lat == 1.0
    assert moved.longitude_degrees == BEACON.longitude_degrees


@pytest.mark.parametrize("bad", (90.0001, -90.0001, 180.0, -180.0, math.inf, math.nan))
def test_out_of_range_or_non_finite_latitude_is_rejected(bad):
    with pytest.raises(ValueError, match="latitude_degrees"):
        Observer(bad, -73.9713)


@pytest.mark.parametrize("bad", (180.0001, -180.0001, 360.0, math.inf, -math.inf, math.nan))
def test_out_of_range_or_non_finite_longitude_is_rejected(bad):
    with pytest.raises(ValueError, match="longitude_degrees"):
        Observer(41.4897, bad)


@pytest.mark.parametrize("bad", (math.inf, -math.inf, math.nan))
def test_non_finite_elevation_is_rejected(bad):
    with pytest.raises(ValueError, match="elevation_m"):
        Observer(41.4897, -73.9713, bad)


def test_boundary_angles_and_zero_elevation_are_accepted():
    for latitude in (-90.0, 90.0):
        Observer(latitude, -180.0, 0.0)
        Observer(latitude, 180.0, -432.0)


def test_numeric_fields_are_coerced_to_float():
    observer = Observer(41, -74, 60)
    for name in ("latitude_degrees", "longitude_degrees", "elevation_m"):
        assert isinstance(getattr(observer, name), float)
    # Tolerance: exact -- coercion keeps the integer values.
    assert observer.latitude_degrees == 41.0
    assert observer.longitude_degrees == -74.0
    assert observer.elevation_m == 60.0


def test_importing_observer_pulls_in_no_ephemeris_or_sibling_modules():
    output = _import_observer_fresh()
    lines = {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in output.splitlines()}
    assert lines["names"] == "Beacon, NY Observer True"
    assert lines["pkg"] == "-73.9713"
    assert lines["mods"] == "[]", "observer must not import Skyfield or jplephem"
    assert lines["prec"] == "True", "the documented precision dependency is missing"
    assert lines["sibs"] == "[]", "observer may only depend on skymodel.precision"


def test_observer_module_imports_are_leaf_level():
    tree = ast.parse((SRC / "skymodel" / "observer.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    allowed = {"math", "dataclasses", "skymodel", "skymodel.precision", "__future__"}
    assert imported <= allowed, f"non-leaf imports: {imported - allowed}"
