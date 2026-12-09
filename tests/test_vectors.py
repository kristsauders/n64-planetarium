"""Checks for the committed vector contract in tests/vectors/ (bead N64P-1/6).

Two separate guarantees are checked here.

*The committed files are what they claim to be*: all three JSONs parse, carry the
schema integer, the tolerance maps and one record per instant; the 50 HRs really
are the four named stars plus the catalog's brightest fill (ordered by
``(vmag, hr)``); the 20 instants really are 20 whole-second UTC instants including
the 2026-11-29 03:00Z reference instant and the sunrise/sunset brackets; the
numbers are written in the canonical 6-decimal form; and nothing in either file
depends on the host.

*The generator reproduces them*: ``tools/generate_vectors.py --check`` exits 0, a
regeneration into a scratch directory writes the same bytes while leaving the
committed files alone, and the same documents rendered in-process from the model
are byte-identical to the committed text.  ``--check`` is also shown to fail on a
text that is not the model's, so the gate is not vacuous, and a field-by-field
diff names the first instant, HR and quantity a drift lands on.

The tolerance bands are checked against the numbers they band: each band on a
float32 quantity has to be far above that quantity's own float32 resolution (see
:func:`skymodel.precision.ulp32`), and every numeric field in a record has to have
a band, so the C port is never left comparing a quantity with no stated margin.

The bands are also checked against the model they band, and the records against
each other -- the checks folded from the deleted tests/test_ticket_integration.py:
recomputing the model from each instant reproduces every committed number inside
the band the contract states for that field, each record's LST is its GMST plus
Beacon's east-negative longitude, and each record's alt/az is its RA/Dec run
through the committed LST.

The site cross-check (``site_crosscheck.json``) is held to the same contract: 20
instants at each of the two polar sites ``tests/test_twilight.py`` uses, every field
already banded by ``model_outputs.json`` with no band added, RA and Dec identical
between the two sites while the horizon frame flips, and one generated
``SKY_SITE_XCHECK_*`` array per committed cross-check field.

The generated header (``sky_vectors.h``) is checked for coverage rather than for
looks: it exists under ``tests/vectors/`` and no ``.gitignore`` pattern ignores it; its
five tolerance tables declare one band entry for every field the JSON header carries
and no entry for a field the JSON does not carry, which also bands every cross-check
field; and the calendar components it declares are exactly the 20 instants it declares
jd values for, in the same order as the records.

The local-time family (``model_outputs.json``'s ``localtime`` block and the
header's ``SkyLocaltime`` table) is held to its own contract: the readings cover
every 2026-2030 DST boundary -- noon the day before each transition Sunday and
01:59, 02:00 and 02:01 on it -- plus the fixed fallback instant as a Beacon
local reading and readings outside the rule window; every record matches the
Python reference's offset, DST flag and Julian date within the band the block
declares; the fold and gap rows follow the policies the rule states; and the
header's struct table, label array and JD tolerance define echo the block.
"""

from __future__ import annotations

import inspect
import itertools
import json
import math
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
VECTOR_DIR = ROOT / "tests" / "vectors"
INSTANTS_PATH = VECTOR_DIR / "instants.json"
MODEL_OUTPUTS_PATH = VECTOR_DIR / "model_outputs.json"
CROSSCHECK_PATH = VECTOR_DIR / "site_crosscheck.json"
C_HEADER_PATH = VECTOR_DIR / "sky_vectors.h"
CATALOG_PATH = ROOT / "data" / "bsc5.dat.gz"
GENERATOR = TOOLS / "generate_vectors.py"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import generate_vectors as vectors  # noqa: E402
from skymodel import (  # noqa: E402
    catalog,
    coordinates,
    localtime,
    observer,
    planets,
    precision,
    timeutils,
    twilight,
)

ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
FIXED_DECIMAL_PATTERN = re.compile(r"^-?\d+\.\d{6}$")
INTEGER_VALUE_KEYS = {
    "day",
    "decimals",
    "hour",
    "hr",
    "instant_count",
    "instants",
    "minute",
    "month",
    "planets",
    "record_count",
    "schema",
    "second",
    "star_count",
    "stars",
    "year",
}

RECORD_BLOCKS = ("gmst_hours", "instant", "jd", "lst_hours", "moon", "planets", "stars", "sun")


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def instants_document():
    return _load(INSTANTS_PATH)


@pytest.fixture(scope="module")
def outputs_document():
    return _load(MODEL_OUTPUTS_PATH)


def _records(document: dict) -> list[dict]:
    return document["records"]


def _field_paths(document: dict) -> set[str]:
    """Return the dotted ``block.field`` paths of every value in every record."""
    paths: set[str] = set()
    for record in _records(document):
        for key, value in record.items():
            if isinstance(value, dict):
                paths.update(f"{key}.{field}" for field in value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        paths.update(f"{key}.{field}" for field in item)
            else:
                paths.add(key)
    return paths


def _band_lookup(document: dict) -> dict[str, float]:
    """Return every committed band, keyed by the field path it bands."""
    bands: dict[str, float] = {}
    for key in ("tolerances_degrees", "tolerances_hours", "tolerances_days"):
        bands.update(document[key])
    bands.update(document["tolerances_relative"])
    bands.update(document["tolerances_unitless"])
    return bands


def _run_generator(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GENERATOR), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def selected_stars():
    return vectors.select_stars(vectors.load_catalog_records())


@pytest.fixture(scope="module")
def fresh_texts(selected_stars):
    """Return the committed paths' texts as the model renders them right now."""
    return {path: f"{text}\n" for path, text in vectors.render_texts(selected_stars).items()}


def test_both_vector_files_exist_and_parse():
    for path in (INSTANTS_PATH, MODEL_OUTPUTS_PATH):
        assert path.is_file(), f"missing committed vector file: {path.relative_to(ROOT)}"
        document = _load(path)
        assert isinstance(document, dict), path
        assert document["schema"] == vectors.SCHEMA_VERSION, path


def test_instants_document_names_the_model_that_wrote_it(instants_document):
    import skymodel

    assert instants_document["model_version"] == skymodel.__version__
    assert instants_document["generated_by"] == "tools/generate_vectors.py"
    assert instants_document["reference_instant"] == vectors.REFERENCE_INSTANT


def test_instants_document_observer_is_beacon(instants_document):
    block = instants_document["observer"]
    assert block["name"] == observer.OBSERVER_NAME
    assert block["latitude_degrees"] == observer.BEACON.latitude_degrees
    assert block["longitude_degrees"] == observer.BEACON.longitude_degrees
    assert block["elevation_m"] == observer.BEACON.elevation_m
    assert block["lst_offset_hours"] == pytest.approx(
        observer.BEACON.longitude_degrees / 15.0, abs=1e-6
    )
    assert block["longitude_degrees"] < 0.0, "Beacon is west of Greenwich: east-positive"


def test_instants_document_has_fifty_distinct_hrs(instants_document):
    hrs = instants_document["star_hrs"]
    assert len(hrs) == vectors.STAR_COUNT == 50
    assert len(set(hrs)) == len(hrs), "an HR appears twice in the committed star set"
    assert all(isinstance(hr, int) and hr > 0 for hr in hrs), hrs


def test_hr_set_is_the_named_stars_plus_the_catalogs_brightest_fill(instants_document):
    """The committed HR set is the four named HRs plus the brightest non-named fill."""
    records = catalog.load_catalog(CATALOG_PATH)
    named_hrs = set(vectors.NAMED_STAR_HRS)
    expected = [
        record
        for record in catalog.brightest(records, vectors.STAR_COUNT + len(named_hrs))
        if record.hr not in named_hrs
    ][: vectors.STAR_COUNT - len(named_hrs)]
    expected.sort(key=lambda record: (record.vmag, record.hr))
    named = [catalog.by_hr(records, hr) for hr in sorted(named_hrs)]
    assert all(record is not None for record in named), vectors.NAMED_STAR_HRS
    expected = sorted(
        expected + [record for record in named if record is not None],
        key=lambda record: (record.vmag, record.hr),
    )
    assert [star.hr for star in expected] == instants_document["star_hrs"]
    vmags = [star.vmag for star in expected]
    assert vmags == sorted(vmags), "Vmag must not increase along the selected set"
    for earlier, later in itertools.pairwise(expected):
        if earlier.vmag == later.vmag:
            assert earlier.hr < later.hr, f"tie {earlier.hr}/{later.hr} not broken by HR"
    assert named_hrs <= set(instants_document["star_hrs"]), (
        "a named star was cut by the brightness fill"
    )


def test_instants_document_has_twenty_sorted_whole_second_instants(instants_document):
    instants = instants_document["instants"]
    assert len(instants) == 20
    assert instants_document["instant_count"] == len(instants)
    for iso in instants:
        assert ISO_PATTERN.match(iso), iso
    assert instants == sorted(instants), "instants must be in chronological order"
    assert len(set(instants)) == len(instants)


def test_instants_stay_inside_the_model_window_and_span_a_century(instants_document):
    instants = instants_document["instants"]
    assert vectors.REFERENCE_INSTANT in instants
    jds = [timeutils.julian_date_from_utc(vectors.parse_instant(iso)) for iso in instants]
    window_low, window_high = planets.ELEMENT_WINDOW_JD
    outside = [
        iso
        for iso, jd in zip(instants, jds, strict=True)
        if jd < window_low or jd > window_high
    ]
    assert not outside, f"instants outside the window {window_low}..{window_high}: {outside}"
    assert jds[-1] - jds[0] > 36000, "the set must span most of the window, not one decade"
    assert any(iso.startswith("1950-01-01") for iso in instants), instants
    assert any(iso.startswith("2049-12-31") for iso in instants), instants


def test_instants_document_lists_the_eight_committed_planets(instants_document):
    names = instants_document["planet_names"]
    assert names == [name for name in planets.BODY_NAMES if name != "earth"]
    assert len(names) == 8


def test_generator_check_exits_zero():
    proc = _run_generator("--check")
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "OK tests/vectors/instants.json" in proc.stdout, proc.stdout
    assert "OK tests/vectors/model_outputs.json" in proc.stdout, proc.stdout
    assert "DRIFT" not in proc.stdout, proc.stdout


def test_make_vectors_check_gates_the_committed_bytes():
    """``make vectors-check`` is the gate: it runs the check and fails on drift."""
    proc = subprocess.run(
        ["make", "vectors-check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "OK tests/vectors/instants.json" in proc.stdout, proc.stdout
    assert "OK tests/vectors/model_outputs.json" in proc.stdout, proc.stdout
    assert "DRIFT" not in proc.stdout, proc.stdout


def test_generator_writes_the_committed_bytes(selected_stars, fresh_texts):
    for path, fresh in fresh_texts.items():
        committed = path.read_text(encoding="utf-8")
        assert committed == fresh, (
            f"{path.relative_to(ROOT)} is not what the model gives: "
            f"{vectors.first_difference(committed, fresh)}"
        )


def test_check_gate_reports_drift_instead_of_passing(fresh_texts):
    tampered = dict(fresh_texts)
    tampered[INSTANTS_PATH] = f'{tampered[INSTANTS_PATH].replace("2026", "2027", 1)}\n'
    assert vectors.check(tampered) == 1, "a tampered instant passed the drift check"
    missing = {INSTANTS_PATH: "x", MODEL_OUTPUTS_PATH: "y"}
    assert vectors.check(missing) == 1, "missing files passed the drift check"


def test_model_outputs_header_carries_the_tolerance_contract(outputs_document):
    assert isinstance(outputs_document["schema"], int)
    for key in (
        "tolerances_degrees",
        "tolerances_hours",
        "tolerances_days",
        "tolerances_relative",
        "tolerances_unitless",
    ):
        bands = outputs_document[key]
        assert isinstance(bands, dict) and bands, key
        assert all(isinstance(value, float) and 0.0 < value <= 1.0 for value in bands.values())
    basis = outputs_document["tolerance_basis"]
    assert isinstance(basis, str) and len(basis) > 200, "the bands carry no stated basis"
    assert outputs_document["model_version"] == vectors.skymodel.__version__
    assert outputs_document["observer"] == vectors.build_observer_block(observer.BEACON)
    assert outputs_document["counts"] == {
        "instants": 20,
        "planets": 8,
        "stars": vectors.STAR_COUNT,
    }


def test_every_record_field_has_a_band_or_is_a_categorical_field(outputs_document):
    bands = _band_lookup(outputs_document)
    categorical = set(outputs_document["categorical_fields"])
    assert categorical == set(vectors.CATEGORICAL_FIELDS)
    missing = sorted(_field_paths(outputs_document) - bands.keys() - categorical)
    assert not missing, f"record fields with no stated tolerance: {missing}"


def test_every_band_bands_a_field_that_is_actually_committed(outputs_document):
    committed = _field_paths(outputs_document)
    orphans = sorted(_band_lookup(outputs_document).keys() - committed)
    assert not orphans, f"tolerance bands naming no committed field: {orphans}"


def test_bands_are_far_above_the_float32_resolution_of_the_committed_values(outputs_document):
    bands = _band_lookup(outputs_document)
    maxima: dict[str, float] = {}
    for record in _records(outputs_document):
        for block, fields in vectors.FLOAT32_FIELDS.items():
            value = record[block]
            samples = value if isinstance(value, list) else [value]
            for field in fields:
                for sample in samples:
                    path = f"{block}.{field}"
                    maxima[path] = max(maxima.get(path, 0.0), abs(sample[field]))
    for path, magnitude in sorted(maxima.items()):
        band = bands[path]
        resolution = precision.ulp32(magnitude) if magnitude else precision.F32_MIN_NORMAL
        # Relative bands are fractions of the value, so they are widened back into
        # the unit the committed number is actually written in before comparing.
        width = band * magnitude if path in outputs_document["tolerances_relative"] else band
        assert width >= 8.0 * resolution, (
            f"{path}: band {band} is only {width / resolution} float32 ulps "
            f"({resolution}) wide at its largest committed value {magnitude}"
        )
        assert band >= 1e-6, f"{path}: band {band} is under the file's own 1e-6 quantisation"
    assert maxima, "no float32 field was measured"


def test_angular_bands_stay_inside_the_models_own_oracle_accuracy(outputs_document):
    # docs/ACCURACY.md measures the model against Skyfield at 0.009-0.19 deg; a
    # C-vs-vectors band at most 0.1 deg is therefore strict enough to keep the C
    # port's own error visible on top of the model's, not hidden inside it.
    for path, band in sorted(outputs_document["tolerances_degrees"].items()):
        assert band <= 0.1, f"{path}: {band} deg is looser than the model's oracle accuracy"
        assert path.endswith("_degrees"), path
    for path, band in sorted(outputs_document["tolerances_hours"].items()):
        assert path.endswith("_hours"), path
        assert band <= 1e-2, f"{path}: {band} h is looser than a sidereal second"


def test_records_match_the_committed_instants_in_order(outputs_document, instants_document):
    records = _records(outputs_document)
    assert len(records) == 20
    assert [record["instant"] for record in records] == instants_document["instants"]


def test_every_record_has_every_block_with_the_committed_shapes(
    outputs_document, instants_document
):
    for record in _records(outputs_document):
        missing = sorted(set(RECORD_BLOCKS) - set(record))
        assert not missing, f"{record['instant']}: record blocks missing {missing}"
        assert len(record["stars"]) == vectors.STAR_COUNT
        assert [star["hr"] for star in record["stars"]] == instants_document["star_hrs"]
        assert len(record["planets"]) == len(vectors.PLANET_NAMES) == 8
        assert [body["name"] for body in record["planets"]] == list(vectors.PLANET_NAMES)
        for block in ("twilight", "sun", "moon"):
            assert isinstance(record[block], dict), f"{record['instant']}: {block}"


def test_record_time_fields_come_from_the_model_s_own_sidereal_chain(outputs_document):
    day_band = outputs_document["tolerances_days"]["jd"]
    hour_bands = outputs_document["tolerances_hours"]
    for record in _records(outputs_document):
        jd = timeutils.julian_date_from_utc(vectors.parse_instant(record["instant"]))
        assert record["jd"] == pytest.approx(jd, abs=day_band), record["instant"]
        gmst, lst = vectors.sidereal_times(jd, observer.BEACON)
        assert record["gmst_hours"] == pytest.approx(gmst, abs=hour_bands["gmst_hours"])
        assert record["lst_hours"] == pytest.approx(lst, abs=hour_bands["lst_hours"])
        # The committed LST is the committed GMST plus Beacon's east-negative
        # longitude (folded from the deleted tests/test_ticket_integration.py);
        # skymodel.timeutils normalises it into [0, 24), so Beacon's -4.93142 h
        # offset shows up as +19.06858 h on the committed pair.
        assert (record["lst_hours"] - record["gmst_hours"]) % 24.0 == pytest.approx(
            observer.BEACON.longitude_degrees / 15.0 % 24.0, abs=1e-5
        ), record["instant"]


def test_committed_values_reproduce_the_model_inside_their_bands(outputs_document, selected_stars):
    """Every committed number sits inside its own band when the model is recomputed.

    The band-satisfiability check folded from the deleted
    tests/test_ticket_integration.py: each record is rebuilt from its instant
    with the live model, and every committed field -- the sidereal chain, the
    twilight block, Sun and Moon, each planet, each star -- is compared with
    the band the contract states for that field, in the unit the band is
    stated in.  The per-quantity bands the C port compares against are
    demonstrably satisfiable rather than asserted; the byte-identity checks
    above say the committed text is what the model writes, this says the
    bands it commits are wide enough for what the model computes.
    """
    degrees = outputs_document["tolerances_degrees"]
    hours = outputs_document["tolerances_hours"]
    days = outputs_document["tolerances_days"]
    relative = outputs_document["tolerances_relative"]
    unitless = outputs_document["tolerances_unitless"]

    checked = 0
    for record in _records(outputs_document):
        moment = vectors.parse_instant(record["instant"])
        fresh = vectors.build_instant_outputs(moment, selected_stars)

        assert fresh["instant"] == record["instant"]
        assert abs(fresh["jd"] - record["jd"]) <= days["jd"]
        assert abs(fresh["gmst_hours"] - record["gmst_hours"]) <= hours["gmst_hours"]
        assert abs(fresh["lst_hours"] - record["lst_hours"]) <= hours["lst_hours"]

        twilight_band = degrees["twilight.sun_altitude_degrees"]
        assert abs(
            fresh["twilight"]["sun_altitude_degrees"]
            - record["twilight"]["sun_altitude_degrees"]
        ) <= twilight_band
        assert fresh["twilight"]["class"] == record["twilight"]["class"]

        for block in ("sun", "moon"):
            for field, band in degrees.items():
                if field.startswith(f"{block}."):
                    key = field.split(".", 1)[1]
                    assert abs(fresh[block][key] - record[block][key]) <= band, (block, key)
            for field, band in hours.items():
                if field.startswith(f"{block}."):
                    key = field.split(".", 1)[1]
                    assert abs(fresh[block][key] - record[block][key]) <= band, (block, key)
            for field, band in relative.items():
                if field.startswith(f"{block}."):
                    key = field.split(".", 1)[1]
                    assert abs(
                        fresh[block][key] - record[block][key]
                    ) <= band * record[block][key], (block, key)
            for field, band in unitless.items():
                if field.startswith(f"{block}."):
                    key = field.split(".", 1)[1]
                    assert abs(fresh[block][key] - record[block][key]) <= band, (block, key)
            checked += 1

        assert abs(fresh["moon"]["age_days"] - record["moon"]["age_days"]) <= days["moon.age_days"]

        for fresh_body, body in zip(fresh["planets"], record["planets"], strict=True):
            assert fresh_body["name"] == body["name"]
            for key in ("dec_degrees", "altitude_degrees", "azimuth_degrees"):
                assert abs(fresh_body[key] - body[key]) <= degrees[f"planets.{key}"]
            assert abs(
                fresh_body["ra_hours"] - body["ra_hours"]
            ) <= hours["planets.ra_hours"], body["name"]
            distance_band = relative["planets.distance_au"] * body["distance_au"]
            assert abs(fresh_body["distance_au"] - body["distance_au"]) <= distance_band
            checked += 1

        for fresh_star, star in zip(fresh["stars"], record["stars"], strict=True):
            assert fresh_star["hr"] == star["hr"]
            assert fresh_star["name"] == star["name"]
            assert abs(fresh_star["vmag"] - star["vmag"]) <= unitless["stars.vmag"]
            for key in ("dec_degrees", "altitude_degrees", "azimuth_degrees"):
                assert abs(fresh_star[key] - star[key]) <= degrees[f"stars.{key}"]
            assert abs(
                fresh_star["ra_hours"] - star["ra_hours"]
            ) <= hours["stars.ra_hours"], star["hr"]
            checked += 1
    assert checked == 20 * (2 + len(vectors.PLANET_NAMES) + vectors.STAR_COUNT)


def test_committed_altaz_follow_from_the_committed_radec_and_lst(outputs_document):
    bands = _band_lookup(outputs_document)
    checked = 0
    for record in _records(outputs_document):
        samples = [
            (block, record[block])
            for block in ("sun", "moon")
        ] + [("stars", star) for star in record["stars"]] + [
            ("planets", body) for body in record["planets"]
        ]
        for block, sample in samples:
            altitude, azimuth = coordinates.altaz_from_equatorial(
                sample["ra_hours"],
                sample["dec_degrees"],
                record["lst_hours"],
                observer.BEACON.latitude_degrees,
            )
            assert abs(altitude - sample["altitude_degrees"]) <= bands[f"{block}.altitude_degrees"]
            assert abs(azimuth - sample["azimuth_degrees"]) <= bands[f"{block}.azimuth_degrees"]
            checked += 1
    assert checked == 20 * (2 + vectors.STAR_COUNT + len(vectors.PLANET_NAMES))


def test_bracket_instants_surround_the_model_s_day_line_crossings(outputs_document):
    """Each crossing has three committed instants: one on the limit, one day, one not."""
    records = {record["instant"]: record for record in _records(outputs_document)}
    offset = vectors.BRACKET_OFFSET_SECONDS
    groups = 0
    for jd in vectors.day_line_crossings(observer.BEACON):
        middle = vectors.format_instant(vectors.whole_second_utc(jd))
        before = vectors.format_instant(
            vectors.whole_second_utc(jd) - timedelta(seconds=offset)
        )
        after = vectors.format_instant(vectors.whole_second_utc(jd) + timedelta(seconds=offset))
        for iso in (before, middle, after):
            assert iso in records, f"no record for the bracket instant {iso}"
        groups += 1
        sun_altitude = records[middle]["twilight"]["sun_altitude_degrees"]
        assert abs(sun_altitude - twilight.HORIZON_DEG) <= 0.01, (
            f"{middle}: the committed Sun altitude {sun_altitude} is not on the "
            f"{twilight.HORIZON_DEG} day line the bracket was built around"
        )
        classes = [records[iso]["twilight"]["class"] for iso in (before, after)]
        assert classes.count(twilight.DAY) == 1, (
            f"{before} ({classes[0]}) and {after} ({classes[1]}) do not straddle the day line"
        )
    assert groups == 2, "expected a sunrise group and a sunset group"


def test_reference_instant_is_deep_night_over_beacon(outputs_document):
    record = next(
        record
        for record in _records(outputs_document)
        if record["instant"] == vectors.REFERENCE_INSTANT
    )
    assert record["twilight"]["class"] == twilight.NIGHT, record["twilight"]
    assert record["twilight"]["sun_altitude_degrees"] < twilight.ASTRONOMICAL_LIMIT
    assert record["sun"]["altitude_degrees"] < 0.0
    assert abs(record["sun"]["altitude_degrees"] - record["twilight"]["sun_altitude_degrees"]) <= (
        outputs_document["tolerances_degrees"]["sun.altitude_degrees"]
    )


def test_committed_numbers_are_canonical_fixed_decimals():
    for path in (INSTANTS_PATH, MODEL_OUTPUTS_PATH):
        seen = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r'^\s*"([^"]+)": (.+?),?$', line)
            if match is None:
                continue
            key, value = match.group(1), match.group(2)
            if value.startswith('"') or value in {"[", "{", "[]", "{}"}:
                continue
            if re.match(r"^-?\d+$", value):
                assert key in INTEGER_VALUE_KEYS, f"{path.relative_to(ROOT)}: {line}"
                continue
            if FIXED_DECIMAL_PATTERN.match(value):
                seen += 1
                continue
            if value not in {"true", "false"}:
                raise AssertionError(
                    f"{path.relative_to(ROOT)}: not a fixed 6-decimal value: {line}"
                )
        expected = 4 if path == INSTANTS_PATH else 1000
        assert seen >= expected, f"{path.relative_to(ROOT)}: only {seen} committed numbers"
        text = path.read_text(encoding="utf-8")
        assert text.endswith("\n") and not text.endswith("\n\n"), path
        assert "e-0" not in text and "E-0" not in text, "exponent form in a committed number"
        assert not any(char in text for char in ("\t", "\r")), path


class _Object(list):
    """A JSON object captured as its ``(key, value)`` pairs, in file order."""


def test_committed_keys_are_sorted():
    def walk(pairs: _Object, where: str) -> int:
        keys = [key for key, _ in pairs]
        assert keys == sorted(keys), f"{where}: keys are not sorted: {keys}"
        objects = 1
        for key, value in pairs:
            if isinstance(value, _Object):
                objects += walk(value, f"{where}.{key}")
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, _Object):
                        objects += walk(item, f"{where}.{key}")
        return objects

    for path in (INSTANTS_PATH, MODEL_OUTPUTS_PATH):
        with path.open(encoding="utf-8") as handle:
            raw = json.load(handle, object_pairs_hook=_Object)
        objects = walk(raw, path.name)
        expected = 2 if path == INSTANTS_PATH else 1000
        assert objects >= expected, f"{path.relative_to(ROOT)}: only {objects} JSON objects"


def test_committed_files_carry_no_host_paths_or_timestamps(instants_document):
    for path in (INSTANTS_PATH, MODEL_OUTPUTS_PATH):
        text = path.read_text(encoding="utf-8")
        assert str(ROOT) not in text, f"{path.relative_to(ROOT)}: absolute host path committed"
        assert "/home/" not in text and "/opt/" not in text, path
        assert not re.search(r"[+-]\d{2}:\d{2}", text), f"{path}: an offset was committed"
        assert not re.search(r"\d{2}:\d{2}:\d{2}\.\d", text), f"{path}: a sub-second instant"
    assert instants_document["generated_by"] == "tools/generate_vectors.py"


def _record_with_positions(value: float) -> dict:
    """Return a record whose every committed positional field is *value*."""
    blocks: dict = {}
    for block, fields in vectors.FLOAT32_FIELDS.items():
        samples = [dict.fromkeys(fields, value) for _ in range(2)]
        blocks[block] = samples if block in ("planets", "stars") else samples[0]
    return {"instant": vectors.REFERENCE_INSTANT, **blocks}


def test_float32_guard_rejects_a_double_position():
    with pytest.raises(AssertionError, match="float32"):
        vectors.assert_float32_outputs([_record_with_positions(math.pi)])
    vectors.assert_float32_outputs([_record_with_positions(precision.f32(0.5))])


def test_two_regenerated_runs_agree_byte_for_byte():
    first = _run_generator("--check")
    second = _run_generator("--check")
    assert first.returncode == second.returncode == 0, first.stdout + second.stdout
    assert first.stdout == second.stdout


# ---------------------------------------------------------------------------
# US-11: regeneration is byte-identical, the schema is validated, the mandatory
# instant and the four named stars are in the contract, and every committed
# number carries exactly the documented 6 decimals.
# ---------------------------------------------------------------------------

#: The instant PRD US-11 names as mandatory, stated here as a literal so the
#: vector set cannot drift to a different reference night.
MANDATORY_INSTANT = "2026-11-29T03:00:00Z"

#: The four named bright HRs PRD US-11 requires in the vectors, stated here as
#: literals rather than read back from the generator: a change to the generator's
#: named set has to fail here, not be agreed on by both sides.
MANDATORY_HRS = {
    2491: "Sirius",
    424: "Polaris",
    7001: "Vega",
    2061: "Betelgeuse",
}

#: How many fixed-decimal numbers one record commits, how many the
#: ``model_outputs.json`` header commits (its 28 tolerance bands plus the 4
#: observer numbers), and how many the ``localtime`` block commits (the base
#: offset, the family's JD tolerance band, and the offset plus Julian date of
#: each of its 45 readings).  Pinned so a field added to or dropped from a
#: record, or a band added to or dropped from the contract, shows up as a count
#: the test refuses.
RECORD_NUMBERS = 308
HEADER_NUMBERS = 32
LOCALTIME_NUMBERS = 92


def _entry_label(value: object, index: int) -> str:
    """Name a list entry by what it is, so a diff says which body went wrong."""
    if isinstance(value, dict):
        if "hr" in value:
            return f"HR {value['hr']}"
        for key in ("instant", "name"):
            if key in value:
                return f"{value[key]}"
    return f"#{index}"


def _first_differing_field(committed: object, regenerated: object, path: str) -> str | None:
    """Return a message naming the first field the two documents disagree on."""
    if isinstance(committed, dict) and isinstance(regenerated, dict):
        for key in sorted(set(committed) | set(regenerated)):
            if key not in committed or key not in regenerated:
                side = "committed" if key in committed else "regenerated"
                return f"{path}.{key}: present only in the {side} document"
            message = _first_differing_field(committed[key], regenerated[key], f"{path}.{key}")
            if message is not None:
                return message
        return None
    if isinstance(committed, list) and isinstance(regenerated, list):
        if len(committed) != len(regenerated):
            return (
                f"{path}: {len(committed)} committed entries vs "
                f"{len(regenerated)} regenerated"
            )
        for index, (old, new) in enumerate(zip(committed, regenerated, strict=True)):
            where = f"{path}[{_entry_label(old, index)}]"
            message = _first_differing_field(old, new, where)
            if message is not None:
                return message
        return None
    if type(committed) is not type(regenerated):
        return (
            f"{path}: committed {type(committed).__name__} vs "
            f"regenerated {type(regenerated).__name__}"
        )
    if committed != regenerated:
        return f"{path}: committed {committed!r} vs regenerated {regenerated!r}"
    return None


def _json_numbers(document: object) -> int:
    """Count the float values a document commits, i.e. the fixed-decimal tokens."""
    if isinstance(document, dict):
        return sum(_json_numbers(value) for value in document.values())
    if isinstance(document, list):
        return sum(_json_numbers(value) for value in document)
    return 1 if isinstance(document, float) and not isinstance(document, bool) else 0


def _fixed_decimal_tokens(text: str) -> list[str]:
    """Return every numeric token of a committed file that carries 6 decimals."""
    tokens: list[str] = []
    for line in text.splitlines():
        match = re.match(r'^\s*("[^"]+": )?([^",\[\]{}]+),?$', line)
        if match is None:
            continue
        value = match.group(2)
        if FIXED_DECIMAL_PATTERN.match(value):
            tokens.append(value)
    return tokens


def test_committed_vectors_are_reproducible(tmp_path):
    """A regeneration into a scratch directory is byte-identical to the committed files."""
    json_paths = (INSTANTS_PATH, MODEL_OUTPUTS_PATH, CROSSCHECK_PATH)
    paths = (*json_paths, C_HEADER_PATH)
    committed = {path: path.read_bytes() for path in paths}

    proc = _run_generator("--out-dir", str(tmp_path))
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "instants.json",
        "model_outputs.json",
        "site_crosscheck.json",
        "sky_vectors.h",
    ], f"the regeneration wrote {sorted(p.name for p in tmp_path.iterdir())}"

    for path in json_paths:
        regenerated = (tmp_path / path.name).read_bytes()
        old_text = committed[path].decode("utf-8")
        new_text = regenerated.decode("utf-8")
        line, old, new = vectors.first_difference(old_text, new_text)
        field = _first_differing_field(json.loads(old_text), json.loads(new_text), path.name)
        assert regenerated == committed[path], (
            f"{path.relative_to(ROOT)} is not reproducible: {field}\n"
            f"first differing line {line}:\n  committed:   {old}\n  regenerated: {new}"
        )

    header_line, header_old, header_new = vectors.first_difference(
        committed[C_HEADER_PATH].decode("utf-8"),
        (tmp_path / C_HEADER_PATH.name).read_text(encoding="utf-8"),
    )
    assert (tmp_path / C_HEADER_PATH.name).read_bytes() == committed[C_HEADER_PATH], (
        f"{C_HEADER_PATH.relative_to(ROOT)} is not reproducible: first differing line "
        f"{header_line}:\n  committed:   {header_old}\n  regenerated: {header_new}"
    )

    for path in paths:
        assert path.read_bytes() == committed[path], (
            f"{path.relative_to(ROOT)} was overwritten by a regeneration"
        )
    check = _run_generator("--check")
    assert check.returncode == 0, f"stdout:\n{check.stdout}\nstderr:\n{check.stderr}"
    for name in ("instants.json", "model_outputs.json", "site_crosscheck.json", "sky_vectors.h"):
        assert f"OK tests/vectors/{name}" in check.stdout, check.stdout
    for path in paths:
        assert path.read_bytes() == committed[path], (
            f"{path.relative_to(ROOT)} was overwritten by --check"
        )


def test_regeneration_drift_is_named_by_field(tmp_path):
    """A wrong regeneration fails, and the diff says which instant, HR and field."""
    outputs = _load(MODEL_OUTPUTS_PATH)
    tampered = json.loads(json.dumps(outputs))
    record = next(r for r in tampered["records"] if r["instant"] == MANDATORY_INSTANT)
    hr = record["stars"][0]["hr"]
    record["stars"][0]["altitude_degrees"] += 0.01
    message = _first_differing_field(outputs, tampered, MODEL_OUTPUTS_PATH.name)
    assert message is not None, "a tampered star altitude passed the field diff"
    assert MANDATORY_INSTANT in message, message
    assert f"HR {hr}" in message, message
    assert "altitude_degrees" in message, message

    dropped = json.loads(json.dumps(outputs))
    dropped["records"][0]["stars"].pop()
    message = _first_differing_field(outputs, dropped, MODEL_OUTPUTS_PATH.name)
    assert message is not None and "entries" in message, message

    added = json.loads(json.dumps(outputs))
    added["records"][0]["stars"][0]["not_a_committed_field"] = 1.0
    message = _first_differing_field(added, outputs, MODEL_OUTPUTS_PATH.name)
    assert message is not None and "only in the" in message, message

    wrong_type = json.loads(json.dumps(outputs))
    wrong_type["records"][0]["sun"]["distance_au"] = "1.008463"
    message = _first_differing_field(outputs, wrong_type, MODEL_OUTPUTS_PATH.name)
    assert message is not None and "str" in message, message


#: The 14 instants the vector set is required to carry whatever the model does,
#: copied here from the generator's documented list so a silent swap of one of
#: them fails a test rather than regenerating quietly.
MANDATORY_FIXED_INSTANTS = frozenset(
    {
        "1950-01-01T00:00:00Z",
        "1950-06-21T12:00:00Z",
        "1962-03-20T12:00:00Z",
        "1979-01-25T05:35:00Z",
        "1985-07-04T21:00:00Z",
        "1993-12-21T21:00:00Z",
        "2000-01-01T12:00:00Z",
        "2007-12-03T03:00:00Z",
        "2015-01-15T03:00:00Z",
        "2021-06-21T21:00:00Z",
        "2026-03-20T00:00:00Z",
        "2026-06-21T00:00:00Z",
        MANDATORY_INSTANT,
        "2049-12-31T23:59:59Z",
    }
)


def test_instants_are_the_documented_fixed_set_plus_the_brackets(instants_document):
    """The committed instant set is the fixed 14 plus the 6 derived brackets, no more."""
    instants = instants_document["instants"]
    assert frozenset(instants) >= MANDATORY_FIXED_INSTANTS, sorted(
        MANDATORY_FIXED_INSTANTS - set(instants)
    )
    assert set(vectors.FIXED_INSTANTS) == set(MANDATORY_FIXED_INSTANTS), (
        "the generator's fixed instant list no longer matches the documented one"
    )
    brackets = {
        vectors.format_instant(moment)
        for moment in vectors.bracket_instants(observer.BEACON)
    }
    assert len(brackets) == 6, brackets
    assert set(instants) == MANDATORY_FIXED_INSTANTS | brackets, sorted(
        set(instants) ^ (MANDATORY_FIXED_INSTANTS | brackets)
    )


def test_vectors_schema_and_counts(instants_document, outputs_document):
    """The vector schema the C ticket inherits: schema integer, counts and value ranges."""
    assert instants_document["schema"] == outputs_document["schema"] == vectors.SCHEMA_VERSION == 1
    for key in ("model_version", "generated_by"):
        for document in (instants_document, outputs_document):
            assert isinstance(document[key], str) and document[key], (key, document[key])
    assert outputs_document["format"] == {
        "decimals": vectors.FLOAT_DECIMALS,
        "key_order": "sorted",
        "precision": outputs_document["format"]["precision"],
    }
    assert outputs_document["format"]["decimals"] == 6

    assert instants_document["instant_count"] == len(instants_document["instants"]) == 20
    assert len(instants_document["instants"]) == 20
    assert instants_document["star_count"] == len(instants_document["star_hrs"]) == 50
    assert instants_document["planet_names"] == list(vectors.PLANET_NAMES)
    assert len(vectors.PLANET_NAMES) == 8
    assert outputs_document["counts"] == {"instants": 20, "planets": 8, "stars": 50}

    records = _records(outputs_document)
    assert len(records) == 20
    assert [record["instant"] for record in records] == instants_document["instants"]
    window_low, window_high = planets.ELEMENT_WINDOW_JD
    checked = 0
    for record in records:
        assert len(record["stars"]) == 50
        assert len(record["planets"]) == 8
        assert [body["name"] for body in record["planets"]] == list(vectors.PLANET_NAMES)
        assert [star["hr"] for star in record["stars"]] == instants_document["star_hrs"]
        assert window_low <= record["jd"] <= window_high, record["instant"]
        for key in ("gmst_hours", "lst_hours"):
            assert 0.0 <= record[key] < 24.0, (record["instant"], key, record[key])
        samples: list[tuple[str, dict]] = [
            ("sun", record["sun"]),
            ("moon", record["moon"]),
        ] + [("stars", star) for star in record["stars"]] + [
            ("planets", body) for body in record["planets"]
        ]
        for block, sample in samples:
            assert 0.0 <= sample["ra_hours"] < 24.0, (record["instant"], block, sample)
            assert -90.0 <= sample["dec_degrees"] <= 90.0, (record["instant"], block, sample)
            assert -90.0 <= sample["altitude_degrees"] <= 90.0, (record["instant"], block)
            assert 0.0 <= sample["azimuth_degrees"] < 360.0, (record["instant"], block)
            checked += 1
        assert 0.98 <= record["sun"]["distance_au"] <= 1.02, record["instant"]
        assert 350000.0 <= record["moon"]["distance_km"] <= 410000.0, record["instant"]
        assert 0.8 <= record["moon"]["parallax_degrees"] <= 1.1, record["instant"]
        assert 0.0 <= record["moon"]["illuminated_fraction"] <= 1.0, record["instant"]
        assert 0.0 <= record["moon"]["age_days"] < 31.0, record["instant"]
        assert 0.0 <= record["moon"]["phase_angle_degrees"] <= 360.0, record["instant"]
        assert record["twilight"]["class"] in twilight.LADDER, record["twilight"]
        for star in record["stars"]:
            assert -2.0 < star["vmag"] < 2.5, (record["instant"], star["hr"], star["vmag"])
        for body in record["planets"]:
            assert 0.1 < body["distance_au"] < 60.0, (record["instant"], body["name"])
    assert checked == 20 * (2 + 50 + 8)

    numbers = _json_numbers(outputs_document)
    assert numbers == 20 * RECORD_NUMBERS + HEADER_NUMBERS + LOCALTIME_NUMBERS, numbers
    assert _json_numbers(instants_document) == 4, instants_document


def test_required_instant_and_bright_stars_present(instants_document, outputs_document):
    """The mandatory instant and the four named bright HRs are in the committed vectors."""
    assert vectors.REFERENCE_INSTANT == MANDATORY_INSTANT
    assert len(MANDATORY_HRS) == 4 == len(vectors.NAMED_STAR_HRS)
    assert set(vectors.NAMED_STAR_HRS) == set(MANDATORY_HRS), (
        f"the generator names {vectors.NAMED_STAR_HRS}, the vectors require {MANDATORY_HRS}"
    )

    instants = instants_document["instants"]
    assert instants_document["reference_instant"] == MANDATORY_INSTANT
    assert instants.count(MANDATORY_INSTANT) == 1, instants
    records = _records(outputs_document)
    selected = [record for record in records if record["instant"] == MANDATORY_INSTANT]
    assert len(selected) == 1, "the mandatory instant needs exactly one record"
    record = selected[0]

    hrs = instants_document["star_hrs"]
    missing = sorted(set(MANDATORY_HRS) - set(hrs))
    assert not missing, (
        f"named stars missing from the committed vectors: "
        f"{[(hr, MANDATORY_HRS[hr]) for hr in missing]}"
    )
    assert sorted({star["hr"] for star in record["stars"]}) == sorted(hrs)

    catalog_records = catalog.load_catalog(CATALOG_PATH)
    for hr, name in sorted(MANDATORY_HRS.items()):
        source = catalog.by_hr(catalog_records, hr)
        assert source is not None, f"the catalog has no HR {hr} ({name})"
        committed = [star for star in record["stars"] if star["hr"] == hr]
        assert len(committed) == 1, f"HR {hr} ({name}) is committed {len(committed)} times"
        assert committed[0]["name"] == source.name, (name, committed[0]["name"])
        assert committed[0]["vmag"] == source.vmag, (name, committed[0]["vmag"])
        for other in _records(outputs_document):
            assert any(star["hr"] == hr for star in other["stars"]), (
                f"HR {hr} ({name}) is missing at {other['instant']}"
            )

    polaris = next(star for star in record["stars"] if star["hr"] == 424)
    assert polaris["dec_degrees"] > 88.5, (
        f"Polaris is at dec {polaris['dec_degrees']} at the reference instant: "
        "the vectors must carry a usable pole star"
    )
    brightest = min(record["stars"], key=lambda star: (star["vmag"], star["hr"]))
    assert brightest["hr"] == 2491, f"the committed brightest star is HR {brightest['hr']}"


def test_vector_float_precision_is_fixed():
    """Every committed number carries exactly the documented 6 fixed decimals."""
    assert _load(MODEL_OUTPUTS_PATH)["format"]["decimals"] == vectors.FLOAT_DECIMALS == 6
    expected_tokens = {
        INSTANTS_PATH: 4,
        MODEL_OUTPUTS_PATH: 20 * RECORD_NUMBERS + HEADER_NUMBERS + LOCALTIME_NUMBERS,
    }
    for path, expected in expected_tokens.items():
        text = path.read_text(encoding="utf-8")
        tokens = _fixed_decimal_tokens(text)
        assert len(tokens) == expected, (
            f"{path.relative_to(ROOT)}: {len(tokens)} fixed-decimal numbers, "
            f"expected {expected}"
        )
        assert len(tokens) == _json_numbers(json.loads(text)), (
            f"{path.relative_to(ROOT)}: a number was written in a form other than "
            "6 fixed decimals"
        )
        for token in tokens:
            assert FIXED_DECIMAL_PATTERN.match(token), token
            assert "e" not in token and "E" not in token, token
            assert vectors.format_number(float(token)) == token, (
                f"{path.relative_to(ROOT)}: {token} is not the canonical form of itself"
            )
        assert "-0.000000" not in text, f"{path.relative_to(ROOT)}: a signed zero was committed"


# ---------------------------------------------------------------------------
# EPIC-2 / US-3: the generated C header carries the same contract, and the
# gate regenerates it.
#
# The header is parsed rather than eyeballed: every assertion here reads a
# declaration out of the committed text and compares it with the committed JSON,
# so a header that is stale, truncated, or hand-edited fails the same way a
# drifted JSON file does.
# ---------------------------------------------------------------------------

#: A ``static const`` array declaration, i.e. its C type, name and declared length.
C_ARRAY_RE = re.compile(
    r"^static const (?P<kind>[A-Za-z_][A-Za-z0-9_ \*]*?)"
    r" (?P<name>[A-Z0-9_]+)\[(?P<count>\d+)\] = \{$",
    re.MULTILINE,
)

#: A C literal: a string literal or a decimal/exponent number.
C_TOKEN_RE = re.compile(r'"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?')

#: One entry of a generated tolerance table.
C_TOLERANCE_ENTRY_RE = re.compile(r'^\s*\{"(?P<field>[^"]+)", (?P<value>[^,]+)\},$', re.MULTILINE)

#: One entry of the instant table: the calendar components and the committed jd.
C_INSTANT_ENTRY_RE = re.compile(
    r"^\s*/\* (?P<instant>\S+) \*/ "
    r"\{(?P<year>\d+), (?P<month>\d+), (?P<day>\d+), (?P<hour>\d+), (?P<minute>\d+), "
    r"(?P<second>\d+), (?P<jd>[^,]+)\},$",
    re.MULTILINE,
)

C_HEADER_TABLES = (
    "SKY_TOLERANCES_DEGREES",
    "SKY_TOLERANCES_HOURS",
    "SKY_TOLERANCES_DAYS",
    "SKY_TOLERANCES_RELATIVE",
    "SKY_TOLERANCES_UNITLESS",
)

#: The number of instants every per-instant declaration in the header covers: the
#: ``SkyInstant`` table, ``SKY_JD``, ``SKY_INSTANT_STRINGS`` and the 20 jd values the
#: JSON records commit are all this long, or the header no longer mirrors the JSON.
HEADER_INSTANT_COUNT = 20

#: The probe a host C compiler is handed to show the header is valid C, not just
#: plausible text: it touches every block the header declares, through the index
#: macros the C tests are meant to use.
C_COMPILE_PROBE = """
#include "sky_vectors.h"

static const double probe_numbers[] = {
    SKY_JD[0],
    SKY_GMST_HOURS[SKY_VECTORS_INSTANT_COUNT - 1],
    SKY_LST_HOURS[3],
    SKY_TWILIGHT_SUN_ALTITUDE_DEGREES[7],
    SKY_SUN_AZIMUTH_DEGREES[2],
    SKY_SUN_DISTANCE_AU[4],
    SKY_MOON_PHASE_ANGLE_DEGREES[5],
    SKY_MOON_ILLUMINATED_FRACTION[6],
    SKY_MOON_DISTANCE_KM[9],
    SKY_PLANETS_DISTANCE_AU[SKY_PLANET_INDEX(2, 3)],
    SKY_PLANETS_ALTITUDE_DEGREES[SKY_PLANET_INDEX(19, 7)],
    SKY_STARS_RA_HOURS[SKY_STAR_INDEX(1, SKY_VECTORS_STAR_COUNT - 1)],
    SKY_STARS_VMAG[SKY_STAR_INDEX(0, 0)],
    SKY_OBSERVER_LATITUDE_DEGREES,
    SKY_OBSERVER_LST_OFFSET_HOURS,
    SKY_SITE_XCHECK_ARCTIC_JD[1],
    SKY_SITE_XCHECK_ANTARCTIC_SUN_ALTITUDE_DEGREES[7],
    SKY_SITE_XCHECK_ARCTIC_MOON_PARALLAX_DEGREES[3],
    SKY_SITE_XCHECK_ANTARCTIC_STARS_ALTITUDE_DEGREES[SKY_VECTORS_STAR_COUNT - 1],
    SKY_SITE_XCHECK_ARCTIC_PLANETS_DISTANCE_AU[2 * SKY_VECTORS_PLANET_COUNT + 1],
    SKY_LOCALTIMES[0].jd,
    SKY_LOCALTIMES[SKY_LOCALTIME_COUNT - 1].offset_hours,
    SKY_LOCALTIME_BASE_OFFSET_HOURS,
    SKY_LOCALTIME_JD_TOLERANCE_DAYS,
};
static const int probe_counts[] = {
    SKY_VECTORS_SCHEMA,
    SKY_VECTORS_DECIMALS,
    SKY_VECTORS_INSTANT_COUNT,
    SKY_VECTORS_PLANET_COUNT,
    SKY_VECTORS_STAR_COUNT,
    SKY_INSTANTS[0].year,
    SKY_INSTANTS[SKY_VECTORS_INSTANT_COUNT - 1].second,
    SKY_STAR_INPUT_HRS[0],
    sizeof(SKY_TOLERANCES_DEGREES) / sizeof(SkyTolerance),
    SKY_SITE_XCHECK_SITE_COUNT,
    SKY_SITE_XCHECK_INSTANT_COUNT,
    sizeof(SKY_SITE_XCHECK_SITES) / sizeof(SkySite),
    SKY_SITE_XCHECK_SITES[0].latitude_degrees > 0,
    SKY_SITE_XCHECK_SITES[1].latitude_degrees < 0,
    SKY_LOCALTIME_COUNT,
    SKY_LOCALTIMES[0].year,
    SKY_LOCALTIMES[SKY_LOCALTIME_COUNT - 1].dst,
};
static const char *const probe_text[] = {
    SKY_VECTORS_MODEL_VERSION,
    SKY_VECTORS_GENERATED_BY,
    SKY_REFERENCE_INSTANT,
    SKY_OBSERVER_NAME,
    SKY_PLANET_NAMES[0],
    SKY_CATEGORICAL_FIELDS[0],
    SKY_INSTANT_STRINGS[0],
    SKY_TWILIGHT_CLASS[1],
    SKY_MOON_PHASE_NAME[2],
    SKY_STAR_INPUT_NAMES[0],
    SKY_TOLERANCES_DEGREES[0].field,
    SKY_SITE_XCHECK_TOLERANCES_FROM,
    SKY_SITE_XCHECK_SITES[0].key,
    SKY_SITE_XCHECK_ARCTIC_TWILIGHT_CLASS[1],
    SKY_LOCALTIME_LABELS[0],
};
const void *const probe_all[] = {
    probe_numbers,
    probe_counts,
    probe_text,
    &SKY_INSTANTS[0],
    &SKY_TOLERANCES_DAYS[0],
    &SKY_LOCALTIMES[0],
};
"""


@pytest.fixture(scope="module")
def header_text() -> str:
    assert C_HEADER_PATH.is_file(), f"missing generated header: {C_HEADER_PATH.relative_to(ROOT)}"
    return C_HEADER_PATH.read_text(encoding="utf-8")


def _header_array(text: str, name: str) -> list[str]:
    """Return the literals of the generated array *name*, as written in the header."""
    match = C_ARRAY_RE.search(text)
    while match is not None and match.group("name") != name:
        match = C_ARRAY_RE.search(text, match.end())
    assert match is not None, f"the generated header declares no array {name}"
    body = text[match.end() : text.index("};", match.end())]
    values = C_TOKEN_RE.findall(body)
    declared = int(match.group("count"))
    assert len(values) == declared, (
        f"{name}: declares [{declared}] but carries {len(values)} literals"
    )
    return values


def _header_table(text: str, name: str) -> dict[str, str]:
    """Return the generated tolerance table *name* as ``{field path: literal}``."""
    match = re.search(rf"^static const SkyTolerance {name}\[(\d+)\] = \{{$", text, re.MULTILINE)
    assert match is not None, f"the generated header declares no tolerance table {name}"
    body = text[match.end() : text.index("};", match.end())]
    entries = {
        found.group("field"): found.group("value")
        for found in C_TOLERANCE_ENTRY_RE.finditer(body)
    }
    assert len(entries) == int(match.group(1)), (
        f"{name}: declares {match.group(1)} bands but carries {len(entries)} entries"
    )
    return entries


def _header_table_fields(header_text: str) -> dict[str, str]:
    """Return every field constant the header's tolerance tables carry.

    Keyed by the field path the band bands; the value is the table that declares it,
    so a field banded twice shows up as a failure rather than a silent pick.
    """
    fields: dict[str, str] = {}
    for name in C_HEADER_TABLES:
        for field in _header_table(header_text, name):
            assert field not in fields, (
                f"{field} is banded in two header tables: {fields[field]} and {name}"
            )
            fields[field] = name
    return fields


def _committed_field_values(document: dict, block: str, field: str | None = None) -> list:
    """Return *field* of *block* over every committed record, in committed order.

    A block that is a bare scalar (``jd``, ``gmst_hours``, ``lst_hours``) is its own
    field and is returned as it is.
    """
    values: list = []
    for record in document["records"]:
        contents = record[block]
        if isinstance(contents, dict):
            values.append(contents[field])
        elif isinstance(contents, list):
            values.extend(sample[field] for sample in contents)
        else:
            values.append(contents)
    return values


def _number_tokens(values) -> list[str]:
    """Return the committed text of *values*, i.e. what the header has to echo."""
    return [vectors.format_number(value) for value in values]


def test_generated_header_exists_is_not_ignored_and_says_it_is_generated(header_text):
    assert header_text.startswith("/* tests/vectors/sky_vectors.h")
    assert "GENERATED FILE, DO NOT EDIT BY HAND" in header_text
    assert "tools/generate_vectors.py" in header_text
    assert header_text.endswith(("#endif /* SKY_VECTORS_H */\n", "#endif /* SKY_VECTORS_H */"))
    assert header_text.count("#ifndef SKY_VECTORS_H") == 1
    ignored = subprocess.run(
        ["git", "check-ignore", str(C_HEADER_PATH.relative_to(ROOT))],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert ignored.returncode != 0, (
        f"the generated header is ignored by .gitignore: {ignored.stdout}"
    )


def test_generated_header_compiles_as_c(tmp_path):
    """A host C compiler accepts the header, including its index macros."""
    if shutil.which("gcc") is None:
        pytest.skip("no host C compiler here, so the header cannot be syntax-checked")
    probe = tmp_path / "sky_vectors_probe.c"
    probe.write_text(C_COMPILE_PROBE, encoding="utf-8")
    proc = subprocess.run(
        [
            "gcc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-fsyntax-only",
            f"-I{VECTOR_DIR}",
            str(probe),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"gcc said:\n{proc.stderr}"


def test_generated_header_echoes_the_model_it_was_generated_from(header_text):
    import skymodel

    assert f'#define SKY_VECTORS_MODEL_VERSION "{skymodel.__version__}"' in header_text
    assert '#define SKY_VECTORS_GENERATED_BY "tools/generate_vectors.py"' in header_text
    assert f"#define SKY_VECTORS_SCHEMA {vectors.SCHEMA_VERSION}" in header_text
    assert f"#define SKY_VECTORS_DECIMALS {vectors.FLOAT_DECIMALS}" in header_text
    assert f'#define SKY_REFERENCE_INSTANT "{vectors.REFERENCE_INSTANT}"' in header_text
    assert "#define SKY_VECTORS_INSTANT_COUNT 20" in header_text
    assert "#define SKY_VECTORS_PLANET_COUNT 8" in header_text
    assert "#define SKY_VECTORS_STAR_COUNT 50" in header_text


def test_generated_header_observer_block_is_beacon(header_text):
    block = vectors.build_observer_block(observer.BEACON)
    for key, value in block.items():
        line = f"#define SKY_OBSERVER_{key.upper()} "
        assert line in header_text, f"the header declares no observer constant {key}"
        written = header_text.split(line, 1)[1].splitlines()[0]
        expected = f'"{value}"' if isinstance(value, str) else vectors.format_number(value)
        assert written == expected, (key, written, expected)


def test_generated_header_declares_the_eight_planets_in_body_name_order(header_text):
    names = [token.strip('"') for token in _header_array(header_text, "SKY_PLANET_NAMES")]
    assert names == [name for name in planets.BODY_NAMES if name != "earth"]
    assert len(names) == 8


def test_generated_header_declares_every_categorical_field(header_text):
    fields = [token.strip('"') for token in _header_array(header_text, "SKY_CATEGORICAL_FIELDS")]
    assert fields == list(vectors.CATEGORICAL_FIELDS)
    assert fields == _load(MODEL_OUTPUTS_PATH)["categorical_fields"]


def test_generated_header_has_band_for_every_json_band(header_text, outputs_document):
    pairs = (
        ("tolerances_degrees", "SKY_TOLERANCES_DEGREES"),
        ("tolerances_hours", "SKY_TOLERANCES_HOURS"),
        ("tolerances_days", "SKY_TOLERANCES_DAYS"),
        ("tolerances_relative", "SKY_TOLERANCES_RELATIVE"),
        ("tolerances_unitless", "SKY_TOLERANCES_UNITLESS"),
    )
    for json_key, header_name in pairs:
        table = _header_table(header_text, header_name)
        committed = outputs_document[json_key]
        assert sorted(table) == sorted(committed), json_key
        for field, literal in table.items():
            assert float(literal) == committed[field], (
                f"{field}: header band {literal} vs the JSON band {committed[field]}"
            )


def test_generated_header_bands_match_the_generators_own_maps(header_text):
    bands = vectors.tolerance_bands()
    header_bands: dict[str, float] = {}
    for name in C_HEADER_TABLES:
        for field, literal in _header_table(header_text, name).items():
            assert field not in header_bands, f"{field} is banded twice in the header"
            header_bands[field] = float(literal)
    assert header_bands == bands, sorted(set(header_bands) ^ set(bands))
    assert len(header_bands) == len(bands)


def test_generated_header_calendar_components_cover_exactly_20_instants(
    header_text, instants_document, outputs_document
):
    entries = list(C_INSTANT_ENTRY_RE.finditer(header_text))
    assert len(entries) == 20, f"the header declares {len(entries)} instants"
    assert "static const SkyInstant SKY_INSTANTS[20]" in header_text
    committed = [vectors.parse_instant(iso) for iso in instants_document["instants"]]
    day_band = outputs_document["tolerances_days"]["jd"]
    for found, moment, record in zip(entries, committed, outputs_document["records"], strict=True):
        iso = found.group("instant")
        assert iso == record["instant"] == vectors.format_instant(moment)
        components = (
            int(found.group("year")),
            int(found.group("month")),
            int(found.group("day")),
            int(found.group("hour")),
            int(found.group("minute")),
            int(found.group("second")),
        )
        assert components == (
            moment.year,
            moment.month,
            moment.day,
            moment.hour,
            moment.minute,
            moment.second,
        ), iso
        literal = found.group("jd")
        assert literal == vectors.format_number(record["jd"]), iso
        assert abs(float(literal) - timeutils.julian_date_from_utc(moment)) <= day_band, iso


def test_generated_header_calendar_count_equals_its_jd_count_and_20(
    header_text, instants_document, outputs_document
):
    """Calendar components are declared for exactly the instants jd values are.

    Four counts have to agree: the declared length of the ``SkyInstant`` table, the
    number of calendar entries it carries, the declared length of ``SKY_JD``, and the
    ``SKY_VECTORS_INSTANT_COUNT`` the C tests index by.  All four are the 20 jd values
    the JSON records commit, in the same order.
    """
    table = re.search(
        r"^static const SkyInstant SKY_INSTANTS\[(?P<count>\d+)\] = \{$",
        header_text,
        re.MULTILINE,
    )
    assert table is not None, "the header commits no SkyInstant table"
    declared = re.search(r"#define SKY_VECTORS_INSTANT_COUNT (\d+)", header_text)
    assert declared is not None, "the header declares no instant count"
    calendar = list(C_INSTANT_ENTRY_RE.finditer(header_text))
    jd_literals = _header_array(header_text, "SKY_JD")
    records = outputs_document["records"]
    counts = {
        "SKY_INSTANTS declared": int(table.group("count")),
        "SKY_VECTORS_INSTANT_COUNT": int(declared.group(1)),
        "calendar entries": len(calendar),
        "SKY_JD literals": len(jd_literals),
        "committed jd values": len(records),
        "committed instants": len(instants_document["instants"]),
    }
    assert all(count == HEADER_INSTANT_COUNT for count in counts.values()), counts
    assert instants_document["instant_count"] == HEADER_INSTANT_COUNT

    moments = [vectors.parse_instant(iso) for iso in instants_document["instants"]]
    for found, jd_literal, record, moment in zip(
        calendar, jd_literals, records, moments, strict=True
    ):
        iso = found.group("instant")
        assert iso == record["instant"]
        year, month, day = (int(found.group(name)) for name in ("year", "month", "day"))
        hour, minute, second = (int(found.group(name)) for name in ("hour", "minute", "second"))
        assert (year, month, day, hour, minute, second) == (
            moment.year,
            moment.month,
            moment.day,
            moment.hour,
            moment.minute,
            moment.second,
        ), iso
        assert 1900 <= year <= 2050 and 1 <= month <= 12 and 1 <= day <= 31, iso
        assert hour <= 23 and minute <= 59 and second <= 59, iso
        assert found.group("jd") == jd_literal == vectors.format_number(record["jd"]), iso


def test_generated_header_instant_strings_match_the_committed_instants(
    header_text, instants_document
):
    strings = [token.strip('"') for token in _header_array(header_text, "SKY_INSTANT_STRINGS")]
    assert strings == instants_document["instants"]
    assert len(strings) == 20


def test_generated_header_star_inputs_match_the_committed_stars(header_text, selected_stars):
    hrs = [int(token) for token in _header_array(header_text, "SKY_STAR_INPUT_HRS")]
    assert hrs == [star.hr for star in selected_stars]
    assert hrs == _load(INSTANTS_PATH)["star_hrs"]
    assert len(hrs) == 50
    for field, name in (("name", "SKY_STAR_INPUT_NAMES"),):
        tokens = [token.strip('"') for token in _header_array(header_text, name)]
        assert tokens == [getattr(star, field) for star in selected_stars], field
    for field in ("ra_hours", "dec_degrees", "vmag"):
        tokens = _header_array(header_text, vectors.STAR_INPUT_ARRAYS[field])
        assert tokens == _number_tokens([getattr(star, field) for star in selected_stars]), field


def test_generated_header_declares_every_committed_output_field(header_text, outputs_document):
    """Every banded field path is a header array with one literal per instant and body."""
    counts = {"planets": len(vectors.PLANET_NAMES), "stars": vectors.STAR_COUNT}
    bands = vectors.tolerance_bands()
    checked = 0
    for path in sorted(bands):
        block, _, rest = path.partition(".")
        field = rest or None
        expected = 20 * counts.get(block, 1)
        literals = _header_array(header_text, vectors.c_identifier(path))
        values = _committed_field_values(outputs_document, block, field)
        assert len(literals) == len(values) == expected, (
            f"{path}: {len(literals)} header literals vs {len(values)} committed values "
            f"({expected} expected)"
        )
        assert literals == _number_tokens(values), path
        checked += 1
    assert checked == len(bands), "a committed band got no header array"


def test_generated_header_strings_cover_the_variadic_categorical_fields(
    header_text, outputs_document
):
    for block, field in (("twilight", "class"), ("moon", "phase_name")):
        path = f"{block}.{field}"
        literals = [
            token.strip('"') for token in _header_array(header_text, vectors.c_identifier(path))
        ]
        assert literals == _committed_field_values(outputs_document, block, field), path
        assert len(literals) == 20, path
    for path, name in sorted(vectors.CATEGORICAL_ARRAYS.items()):
        if path in ("twilight.class", "moon.phase_name"):
            continue
        assert name in header_text, f"{path} has no declaring array {name}"


def test_generated_header_band_constants_cover_the_crosscheck_fields(
    header_text, crosscheck_document, outputs_document
):
    """Coverage in both directions: the header bands exactly the JSON's fields, and
    every cross-check field is banded by one of those header constants."""
    table_of = _header_table_fields(header_text)
    json_bands = _band_lookup(outputs_document)
    assert sorted(table_of) == sorted(json_bands), sorted(set(table_of) ^ set(json_bands))
    assert len(table_of) == len(json_bands) == len(vectors.tolerance_bands())

    committed = _field_paths(outputs_document)
    crosscheck_fields: set[str] = set()
    for site in crosscheck_document["sites"]:
        crosscheck_fields.update(_field_paths({"records": site["records"]}))
    for site in crosscheck_document["sites"]:
        fields = _field_paths({"records": site["records"]})
        unbanded = sorted(fields - set(vectors.CATEGORICAL_FIELDS) - set(table_of))
        assert not unbanded, f"{site['key']}: cross-check fields no band covers: {unbanded}"
    orphans = sorted(set(table_of) - committed - crosscheck_fields)
    assert not orphans, f"header band constants naming no committed field: {orphans}"


def test_generated_header_is_regenerated_byte_for_byte(selected_stars, outputs_document):
    """The committed header is what the generator writes, in process and byte for byte."""
    committed = C_HEADER_PATH.read_bytes()
    fresh = f"{vectors.render_c_header(selected_stars, vectors.INSTANTS, outputs_document)}\n"
    assert fresh.encode("utf-8") == committed, vectors.first_difference(
        committed.decode("utf-8"), fresh
    )
    rendered = vectors.render_texts(selected_stars)
    assert C_HEADER_PATH in rendered, "the shared render path does not produce the header"
    assert f"{rendered[C_HEADER_PATH]}\n".encode() == committed


def test_generated_header_is_the_header_the_check_path_compares(fresh_texts):
    """``--check`` compares the header too, and a one-token change is drift."""
    assert C_HEADER_PATH in fresh_texts
    tampered = dict(fresh_texts)
    tampered[C_HEADER_PATH] = fresh_texts[C_HEADER_PATH].replace(
        "SKY_LST_HOURS", "SKY_LST_HOURZ", 1
    )
    assert vectors.check(tampered) == 1, "a renamed header array passed the drift check"

    original = C_HEADER_PATH.read_bytes()
    try:
        C_HEADER_PATH.write_bytes(original.replace(b"SKY_LST_HOURS", b"SKY_LST_HOURZ", 1))
        proc = _run_generator("--check")
        assert proc.returncode != 0, f"--check passed a tampered header:\n{proc.stdout}"
        assert "DRIFT tests/vectors/sky_vectors.h" in proc.stdout, proc.stdout
    finally:
        C_HEADER_PATH.write_bytes(original)
    assert C_HEADER_PATH.read_bytes() == original
    after = _run_generator("--check")
    assert after.returncode == 0, f"stdout:\n{after.stdout}\nstderr:\n{after.stderr}"


def test_generator_refuses_a_committed_field_with_no_band(
    monkeypatch, selected_stars, outputs_document
):
    """An unbanded field is a generator error, not a silent hole in the header."""
    records = outputs_document["records"]
    dropped = "sun.azimuth_degrees"
    assert dropped in vectors.TOLERANCES_DEGREES
    monkeypatch.delitem(vectors.TOLERANCES_DEGREES, dropped, raising=False)
    bands = vectors.tolerance_bands()
    assert dropped not in bands
    with pytest.raises(RuntimeError, match="no tolerance band") as caught:
        vectors.assert_tolerance_contract(records, where="the test records")
    assert dropped in str(caught.value), str(caught.value)
    with pytest.raises(RuntimeError, match="no tolerance band"):
        vectors.render_c_header(selected_stars, vectors.INSTANTS, outputs_document)


def test_generator_refuses_a_band_that_bands_nothing(monkeypatch, selected_stars, outputs_document):
    """A band naming a field the records do not commit is also a generator error."""
    records = outputs_document["records"]
    bogus = "stars.not_a_committed_field"
    monkeypatch.setitem(vectors.TOLERANCES_DEGREES, bogus, 5e-3)
    with pytest.raises(RuntimeError, match="naming no committed field") as caught:
        vectors.assert_tolerance_contract(records, where="the test records")
    assert bogus in str(caught.value), str(caught.value)
    with pytest.raises(RuntimeError, match="naming no committed field"):
        vectors.render_c_header(selected_stars, vectors.INSTANTS, outputs_document)


def test_generator_refuses_a_double_banded_field(monkeypatch, selected_stars, outputs_document):
    """A field in two maps at once is a generator error: the C side would pick either."""
    doubled = "sun.dec_degrees"
    monkeypatch.setitem(vectors.TOLERANCES_HOURS, doubled, 4e-4)
    with pytest.raises(RuntimeError, match="two tolerance maps") as caught:
        vectors.assert_tolerance_contract(outputs_document["records"], where="the test records")
    assert doubled in str(caught.value), str(caught.value)
    with pytest.raises(RuntimeError, match="two tolerance maps"):
        vectors.render_c_header(selected_stars, vectors.INSTANTS, outputs_document)


def test_both_generators_run_the_tolerance_guard():
    """The record builder and the header emitter both refuse an incomplete contract."""
    for function in (vectors.build_model_outputs, vectors.render_c_header):
        source = inspect.getsource(function)
        assert "assert_tolerance_contract(" in source, function.__name__


# ---------------------------------------------------------------------------
# The site cross-check: the same contract at 78 N and 78 S (bead generate-crosscheck)
# ---------------------------------------------------------------------------

#: One ``SkySite`` entry of the generated cross-check site table.
C_SITE_ENTRY_RE = re.compile(r"^\s*/\* (?P<key>\S+) \*/ \{(?P<entries>[^}]*)\},$", re.MULTILINE)

CROSSCHECK_SITE_KEYS = tuple(key for key, _, _ in vectors.CROSSCHECK_SITES)

#: The committed reference instant and the June-solstice instant of the fixed set.
POLAR_NIGHT_INSTANT = "2026-11-29T03:00:00Z"
MIDNIGHT_SUN_INSTANT = "1950-06-21T12:00:00Z"


@pytest.fixture(scope="module")
def crosscheck_document():
    assert CROSSCHECK_PATH.is_file(), (
        f"missing cross-check vectors: {CROSSCHECK_PATH.relative_to(ROOT)}"
    )
    return _load(CROSSCHECK_PATH)


def _site(document: dict, key: str) -> dict:
    sites = {site["key"]: site for site in document["sites"]}
    assert key in sites, f"the cross-check commits no site {key}"
    return sites[key]


def _crosscheck_field_values(site: dict, block: str, field: str | None = None) -> list:
    return _committed_field_values(site, block, field)


def test_site_crosscheck_covers_both_polar_sites_and_every_instant(
    crosscheck_document, instants_document
):
    """20 instants x 2 sites, on the sites tests/test_twilight.py uses for its poles."""
    document = crosscheck_document
    assert document["schema"] == vectors.SCHEMA_VERSION
    assert document["model_version"] == vectors.skymodel.__version__
    assert document["generated_by"] == "tools/generate_vectors.py"
    assert document["instant_count"] == 20
    assert document["counts"] == {"instants": 20, "planets": 8, "sites": 2, "stars": 50}
    assert [site["key"] for site in document["sites"]] == list(CROSSCHECK_SITE_KEYS)
    assert sorted(document) == list(document), "the cross-check document's keys are not sorted"

    for key, _, site_observer in vectors.CROSSCHECK_SITES:
        observer_block = _site(document, key)["observer"]
        assert observer_block["name"], key
        assert observer_block["name"] != observer.OBSERVER_NAME, key
        assert observer_block["latitude_degrees"] == site_observer.latitude_degrees, key
        assert observer_block["longitude_degrees"] == site_observer.longitude_degrees, key
        assert observer_block["elevation_m"] == site_observer.elevation_m, key
        assert abs(observer_block["latitude_degrees"]) == 78.0, key
        assert observer_block["longitude_degrees"] == 15.0, key

    for site in document["sites"]:
        records = site["records"]
        key = site["key"]
        assert len(records) == 20, key
        assert [record["instant"] for record in records] == instants_document["instants"], key
        assert [sorted(record) for record in records] == [sorted(record) for record in records]
        for record in records:
            assert len(record["planets"]) == 8, key
            assert [planet["name"] for planet in record["planets"]] == list(vectors.PLANET_NAMES)
            assert len(record["stars"]) == 50, key
            assert [star["hr"] for star in record["stars"]] == instants_document["star_hrs"], key


def test_site_crosscheck_borrows_the_beacon_bands_and_adds_none(crosscheck_document):
    """Every cross-check field is already banded by model_outputs.json; no new band."""
    document = crosscheck_document
    assert document["tolerances_from"] == "tests/vectors/model_outputs.json"
    assert document["tolerance_basis"] == _load(MODEL_OUTPUTS_PATH)["tolerance_basis"]
    bands = vectors.tolerance_bands()
    for site in document["sites"]:
        key = site["key"]
        fields = _field_paths({"records": site["records"]})
        categorical = set(vectors.CATEGORICAL_FIELDS)
        assert fields - categorical <= set(bands), f"{key}: an unbanded cross-check field"
        vectors.assert_crosscheck_contract(site["records"], where=f"the committed {key}")
    assert not any(
        name.startswith("tolerances_") and name != "tolerances_from" for name in document
    ), "the cross-check document carries its own tolerance map"


def test_site_crosscheck_moves_the_horizon_and_not_the_sky(crosscheck_document):
    """Flipping the hemisphere flips the horizon frame; it must not move the sky."""
    arctic = _site(crosscheck_document, "arctic")
    antarctic = _site(crosscheck_document, "antarctic")
    for first, second in zip(arctic["records"], antarctic["records"], strict=True):
        instant = first["instant"]
        for block in ("sun", "moon"):
            for field in ("ra_hours", "dec_degrees"):
                assert first[block][field] == second[block][field], (instant, block, field)
        for block in ("planets", "stars"):
            for left, right in zip(first[block], second[block], strict=True):
                for field in ("ra_hours", "dec_degrees"):
                    assert left[field] == right[field], (instant, block, left.get("name"), field)

        flipped = [
            (left["altitude_degrees"], right["altitude_degrees"])
            for left, right in zip(first["planets"], second["planets"], strict=True)
        ]
        assert any(round(left, 3) != round(right, 3) for left, right in flipped), instant

    arctic_moment = next(r for r in arctic["records"] if r["instant"] == POLAR_NIGHT_INSTANT)
    antarctic_moment = next(
        r for r in antarctic["records"] if r["instant"] == POLAR_NIGHT_INSTANT
    )
    assert arctic_moment["twilight"]["class"] == "night", POLAR_NIGHT_INSTANT
    assert arctic_moment["sun"]["altitude_degrees"] < 0.0, POLAR_NIGHT_INSTANT
    assert antarctic_moment["sun"]["altitude_degrees"] > 0.0, POLAR_NIGHT_INSTANT

    arctic_summer = next(r for r in arctic["records"] if r["instant"] == MIDNIGHT_SUN_INSTANT)
    antarctic_summer = next(
        r for r in antarctic["records"] if r["instant"] == MIDNIGHT_SUN_INSTANT
    )
    assert arctic_summer["sun"]["altitude_degrees"] > 0.0, MIDNIGHT_SUN_INSTANT
    assert antarctic_summer["sun"]["altitude_degrees"] < 0.0, MIDNIGHT_SUN_INSTANT


def test_site_crosscheck_header_declares_both_sites(header_text, crosscheck_document):
    """The header names the sites, their counts and the band map it borrows."""
    prefix = vectors.CROSSCHECK_ARRAY_PREFIX
    assert f"#define {prefix}_SITE_COUNT 2" in header_text
    assert f"#define {prefix}_INSTANT_COUNT 20" in header_text
    assert f'#define {prefix}_TOLERANCES_FROM "tests/vectors/model_outputs.json"' in header_text
    assert "} SkySite;" in header_text, "the header commits no SkySite type"

    match = re.search(
        rf"^static const SkySite {vectors.CROSSCHECK_SITE_ARRAY}\[(?P<count>\d+)\] = \{{$",
        header_text,
        re.MULTILINE,
    )
    assert match is not None, "the header commits no cross-check site table"
    assert int(match.group("count")) == 2, match.group("count")
    body = header_text[match.end() : header_text.index("};", match.end())]
    entries = list(C_SITE_ENTRY_RE.finditer(body))
    assert len(entries) == 2, f"the site table carries {len(entries)} entries"
    for entry, site in zip(entries, crosscheck_document["sites"], strict=True):
        tokens = C_TOKEN_RE.findall(entry.group("entries"))
        assert entry.group("key") == site["key"], entry.group("key")
        assert tokens[0] == f'"{site["key"]}"', tokens
        block = site["observer"]
        numbers = (
            block["latitude_degrees"],
            block["longitude_degrees"],
            block["elevation_m"],
            block["lst_offset_hours"],
        )
        assert tokens[1:] == _number_tokens(numbers), site["key"]


def test_site_crosscheck_header_arrays_match_the_committed_crosscheck(
    header_text, crosscheck_document
):
    """Every cross-check array in the header is the committed JSON's own numbers."""
    counts = {"planets": len(vectors.PLANET_NAMES), "stars": vectors.STAR_COUNT}
    bands = set(vectors.tolerance_bands())
    checked = 0
    for site in crosscheck_document["sites"]:
        key = site["key"]
        fields = _field_paths({"records": site["records"]})
        categorical = {path for path in fields if path in vectors.CATEGORICAL_FIELDS}
        assert not (fields - categorical - bands), (key, "an unbanded cross-check field")
        numeric = sorted(fields - categorical)
        strings = sorted(categorical - vectors.CROSSCHECK_HEADER_SKIP)
        skipped = sorted(categorical & vectors.CROSSCHECK_HEADER_SKIP)
        assert numeric and strings and skipped, key
        for path in numeric:
            block, _, rest = path.partition(".")
            literals = _header_array(header_text, vectors.crosscheck_identifier(key, path))
            values = _crosscheck_field_values(site, block, rest or None)
            expected = 20 * counts.get(block, 1)
            assert len(literals) == len(values) == expected, (
                f"{key} {path}: {len(literals)} header literals vs {len(values)} committed "
                f"values ({expected} expected)"
            )
            assert literals == _number_tokens(values), (key, path)
            checked += 1
        for path in strings:
            block, _, rest = path.partition(".")
            literals = [
                token.strip('"')
                for token in _header_array(header_text, vectors.crosscheck_identifier(key, path))
            ]
            assert literals == _crosscheck_field_values(site, block, rest or None), (key, path)
            checked += 1
        for path in skipped:
            name = vectors.crosscheck_identifier(key, path)
            assert re.search(rf"{name}\[\d+\] = \{{", header_text) is None, (key, path)
    assert checked == sum(
        1
        for site in crosscheck_document["sites"]
        for path in _field_paths({"records": site["records"]})
        if path not in vectors.CROSSCHECK_HEADER_SKIP
    ), "a committed cross-check field got no header array"


# ---------------------------------------------------------------------------
# The local-time family: the US Eastern DST rule's reference readings (bead
# utc-vectors).  The block in model_outputs.json and the SkyLocaltime table in
# the generated header are checked against the Python reference and against
# each other, so a wrong offset, a flipped DST flag or a stale JD cannot pass.
# ---------------------------------------------------------------------------

#: The outside-window readings the family is required to carry, stated here as
#: literals so the generator's input list cannot silently change under them:
#: the two years just outside the 2026-2030 rule window, in both seasons.
MANDATORY_LOCALTIME_OUTSIDE = (
    "2025-01-15T12:00:00",
    "2025-07-15T12:00:00",
    "2031-01-15T12:00:00",
    "2031-07-15T12:00:00",
)

#: One entry of the generated ``SKY_LOCALTIMES`` table: the label comment, the
#: wall-clock fields, the applied offset, the DST flag and the committed jd.
C_LOCALTIME_ENTRY_RE = re.compile(
    r"^\s*/\* (?P<local>\S+) \*/ "
    r"\{(?P<year>\d+), (?P<month>\d+), (?P<day>\d+), (?P<hour>\d+), (?P<minute>\d+), "
    r"(?P<second>\d+), (?P<offset>[^,]+), (?P<dst>[01]), (?P<jd>[^,]+)\},$",
    re.MULTILINE,
)


def _local_label(fields: tuple[int, int, int, int, int, int]) -> str:
    """Return *fields* as the family's ``YYYY-MM-DDTHH:MM:SS`` local label."""
    year, month, day, hour, minute, second = fields
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"


def _expected_localtime_labels() -> list[str]:
    """Return the local readings the family must carry, derived from the rule.

    Four readings on each 2026-2030 transition Sunday -- noon the day before
    and 01:59, 02:00 and 02:01 on the Sunday itself -- plus the fixed fallback
    instant as a Beacon local reading (the reference instant moved by the
    standard offset, which the rule places that instant under) plus the
    documented outside-window readings.  Derived, not copied from the
    committed file, so a missing boundary row fails here rather than passing
    as "whatever was generated".
    """
    labels: list[str] = []
    for year in range(localtime.DST_FIRST_YEAR, localtime.DST_LAST_YEAR + 1):
        for sunday in (
            localtime.second_sunday_of_march(year),
            localtime.first_sunday_of_november(year),
        ):
            day_before = sunday - timedelta(days=1)
            labels.append(
                _local_label((day_before.year, day_before.month, day_before.day, 12, 0, 0))
            )
            transition = datetime(
                sunday.year, sunday.month, sunday.day, localtime.TRANSITION_LOCAL_HOUR
            )
            for minutes in (-1, 0, 1):
                moment = transition + timedelta(minutes=minutes)
                labels.append(
                    _local_label(
                        (
                            moment.year,
                            moment.month,
                            moment.day,
                            moment.hour,
                            moment.minute,
                            moment.second,
                        )
                    )
                )
    reference = vectors.parse_instant(vectors.REFERENCE_INSTANT)
    fallback = reference + timedelta(hours=localtime.US_EASTERN_STANDARD_OFFSET_HOURS)
    assert not localtime.is_dst(fallback.year, fallback.month, fallback.day, fallback.hour), (
        "the reference instant is not standard-time local, so the family's "
        "fallback reading has no unambiguous local label"
    )
    labels.append(
        _local_label(
            (fallback.year, fallback.month, fallback.day, fallback.hour,
             fallback.minute, fallback.second)
        )
    )
    for iso in MANDATORY_LOCALTIME_OUTSIDE:
        moment = datetime.fromisoformat(iso)
        labels.append(
            _local_label(
                (moment.year, moment.month, moment.day, moment.hour,
                 moment.minute, moment.second)
            )
        )
    return labels


def _localtime_records(document: dict) -> list[dict]:
    return document["localtime"]["records"]


def test_localtime_block_declares_the_base_offset_and_band(outputs_document):
    """The family's inputs: the base offset, the JD band it declares, the count."""
    block = outputs_document["localtime"]
    assert sorted(block) == ["base_offset_hours", "jd_tolerance_days", "record_count", "records"]
    assert block["base_offset_hours"] == localtime.US_EASTERN_STANDARD_OFFSET_HOURS == -5.0
    band = block["jd_tolerance_days"]
    assert band == vectors.LOCALTIME_JD_TOLERANCE_DAYS == 1e-6
    assert 0.0 < band < 1.0, "the family band is not a fraction the C side can round-trip"
    assert block["record_count"] == len(block["records"]) == vectors.LOCALTIME_RECORD_COUNT == 45
    assert set(vectors.LOCALTIME_OUTSIDE_INSTANTS) == set(MANDATORY_LOCALTIME_OUTSIDE), (
        "the generator's outside-window readings no longer match the documented ones"
    )


def test_localtime_records_are_the_documented_readings_in_order(outputs_document):
    """The 45 readings: every boundary, the fallback and the outside window, sorted."""
    records = _localtime_records(outputs_document)
    labels = [record["local"] for record in records]
    assert labels == sorted(labels), "the family is not in local chronological order"
    assert len(set(labels)) == len(labels), "a local reading is committed twice"
    expected = _expected_localtime_labels()
    assert len(labels) == len(expected) == 45, (len(labels), len(expected))
    assert sorted(labels) == sorted(expected), sorted(set(labels) ^ set(expected))
    for record in records:
        assert sorted(record) == sorted(vectors.LOCALTIME_RECORD_FIELDS), record["local"]
        fields = (
            record["year"],
            record["month"],
            record["day"],
            record["hour"],
            record["minute"],
            record["second"],
        )
        assert record["local"] == _local_label(fields), record["local"]


def test_localtime_records_match_the_python_reference(outputs_document):
    """Every record is what skymodel.localtime answers for its reading."""
    block = outputs_document["localtime"]
    base = block["base_offset_hours"]
    band = block["jd_tolerance_days"]
    for record in _localtime_records(outputs_document):
        fields = (
            record["year"],
            record["month"],
            record["day"],
            record["hour"],
            record["minute"],
            record["second"],
        )
        dst = localtime.is_dst(*fields[:4])
        assert record["dst"] is dst, record["local"]
        offset = localtime.DST_OFFSET_HOURS if dst else base
        assert record["offset_hours"] == offset, record["local"]
        assert record["offset_hours"] == localtime.us_eastern_offset_hours(*fields[:4]), (
            record["local"]
        )
        jd = localtime.jd_from_local(fields, base)
        assert record["jd"] == pytest.approx(jd, abs=band), record["local"]
        utc = datetime(*fields) - timedelta(hours=offset)
        converted = timeutils.julian_date_from_utc(utc)
        assert record["jd"] == pytest.approx(converted, abs=band), record["local"]

    reference = next(
        record
        for record in outputs_document["records"]
        if record["instant"] == vectors.REFERENCE_INSTANT
    )
    reference_moment = vectors.parse_instant(vectors.REFERENCE_INSTANT)
    fallback_moment = reference_moment + timedelta(
        hours=localtime.US_EASTERN_STANDARD_OFFSET_HOURS
    )
    fallback = next(
        record
        for record in _localtime_records(outputs_document)
        if record["local"]
        == _local_label(
            (
                fallback_moment.year,
                fallback_moment.month,
                fallback_moment.day,
                fallback_moment.hour,
                fallback_moment.minute,
                fallback_moment.second,
            )
        )
    )
    assert fallback["jd"] == pytest.approx(reference["jd"], abs=band), (
        "the fallback local reading does not convert back to the reference instant"
    )


def test_localtime_boundary_rows_follow_the_fold_and_gap_policies(outputs_document):
    """The skipped spring hour reads as DST; the repeated fall hour reads DST-side."""
    rows = {record["local"]: record for record in _localtime_records(outputs_document)}

    def label(day: date, hour: int, minute: int) -> str:
        return f"{day.isoformat()}T{hour:02d}:{minute:02d}:00"

    for year in range(localtime.DST_FIRST_YEAR, localtime.DST_LAST_YEAR + 1):
        start = localtime.second_sunday_of_march(year)
        end = localtime.first_sunday_of_november(year)
        # spring forward: 01:59 is standard; the skipped 02:00 hour reads as DST
        assert rows[label(start, 1, 59)]["dst"] is False, year
        assert rows[label(start, 1, 59)]["offset_hours"] == -5.0, year
        assert rows[label(start, 2, 0)]["dst"] is True, year
        assert rows[label(start, 2, 0)]["offset_hours"] == -4.0, year
        assert rows[label(start, 2, 1)]["dst"] is True, year
        assert rows[label(start, 2, 1)]["offset_hours"] == -4.0, year
        # fall back: the fold hour 01:59 reads on the DST side, the earliest instant
        assert rows[label(end, 1, 59)]["dst"] is True, year
        assert rows[label(end, 1, 59)]["offset_hours"] == -4.0, year
        assert rows[label(end, 2, 0)]["dst"] is False, year
        assert rows[label(end, 2, 0)]["offset_hours"] == -5.0, year
        # the day before each boundary sits where the rule leaves it
        assert rows[label(start - timedelta(days=1), 12, 0)]["dst"] is False, year
        assert rows[label(end - timedelta(days=1), 12, 0)]["dst"] is True, year


def test_localtime_header_family_matches_the_committed_block(header_text, outputs_document):
    """The header's defines, label array and SkyLocaltime table echo the JSON block."""
    block = outputs_document["localtime"]
    records = _localtime_records(outputs_document)
    assert f"#define SKY_LOCALTIME_COUNT {len(records)}" in header_text
    assert (
        f"#define SKY_LOCALTIME_BASE_OFFSET_HOURS "
        f"{vectors.format_number(block['base_offset_hours'])}" in header_text
    )
    assert (
        f"#define SKY_LOCALTIME_JD_TOLERANCE_DAYS "
        f"{vectors.format_number(block['jd_tolerance_days'])}" in header_text
    )
    labels = [token.strip('"') for token in _header_array(header_text, "SKY_LOCALTIME_LABELS")]
    assert labels == [record["local"] for record in records]
    assert "} SkyLocaltime;" in header_text, "the header commits no SkyLocaltime type"
    table = re.search(
        r"^static const SkyLocaltime SKY_LOCALTIMES\[(?P<count>\d+)\] = \{$",
        header_text,
        re.MULTILINE,
    )
    assert table is not None, "the header commits no SKY_LOCALTIMES table"
    assert int(table.group("count")) == len(records), table.group("count")
    body = header_text[table.end() : header_text.index("};", table.end())]
    entries = list(C_LOCALTIME_ENTRY_RE.finditer(body))
    assert len(entries) == len(records), (
        f"{len(entries)} table entries for {len(records)} committed records"
    )
    for found, record in zip(entries, records, strict=True):
        assert found.group("local") == record["local"]
        assert (
            int(found.group("year")),
            int(found.group("month")),
            int(found.group("day")),
            int(found.group("hour")),
            int(found.group("minute")),
            int(found.group("second")),
        ) == (
            record["year"],
            record["month"],
            record["day"],
            record["hour"],
            record["minute"],
            record["second"],
        ), record["local"]
        assert found.group("offset") == vectors.format_number(record["offset_hours"]), (
            record["local"]
        )
        assert found.group("dst") == ("1" if record["dst"] else "0"), record["local"]
        assert found.group("jd") == vectors.format_number(record["jd"]), record["local"]



