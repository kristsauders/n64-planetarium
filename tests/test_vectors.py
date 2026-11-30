"""Checks for the committed vector contract in tests/vectors/ (bead N64P-1/6).

Two separate guarantees are checked here.

*The committed files are what they claim to be*: both JSONs parse, carry the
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
"""

from __future__ import annotations

import itertools
import json
import math
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
VECTOR_DIR = ROOT / "tests" / "vectors"
INSTANTS_PATH = VECTOR_DIR / "instants.json"
MODEL_OUTPUTS_PATH = VECTOR_DIR / "model_outputs.json"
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
    observer,
    planets,
    precision,
    timeutils,
    twilight,
)

ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
FIXED_DECIMAL_PATTERN = re.compile(r"^-?\d+\.\d{6}$")
INTEGER_VALUE_KEYS = {
    "decimals",
    "hr",
    "instant_count",
    "instants",
    "planets",
    "schema",
    "star_count",
    "stars",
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
    return {
        INSTANTS_PATH: f"{vectors.render_json(vectors.build_instants_document(selected_stars))}\n",
        MODEL_OUTPUTS_PATH: (
            f"{vectors.render_json(vectors.build_model_outputs(selected_stars))}\n"
        ),
    }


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
        # lst_hours is normalised into [0, 24) by skymodel.timeutils, so Beacon's
        # -4.93142 h offset shows up as +19.06858 h on the committed pair.
        assert (record["lst_hours"] - record["gmst_hours"]) % 24.0 == pytest.approx(
            observer.BEACON.lst_offset_hours % 24.0, abs=2e-5
        ), record["instant"]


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
            assert value in {"true", "false"}, f"{path.relative_to(ROOT)}: {line}"
            raise AssertionError(f"{path.relative_to(ROOT)}: not a fixed 6-decimal value: {line}")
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

#: How many fixed-decimal numbers one record commits, and how many the
#: ``model_outputs.json`` header commits (its 28 tolerance bands plus the 4
#: observer numbers).  Pinned so a field added to or dropped from a record, or a
#: band added to or dropped from the contract, shows up as a count the test
#: refuses.
RECORD_NUMBERS = 308
HEADER_NUMBERS = 32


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
    paths = (INSTANTS_PATH, MODEL_OUTPUTS_PATH)
    committed = {path: path.read_bytes() for path in paths}

    proc = _run_generator("--out-dir", str(tmp_path))
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "instants.json",
        "model_outputs.json",
    ], f"the regeneration wrote {sorted(p.name for p in tmp_path.iterdir())}"

    for path in paths:
        regenerated = (tmp_path / path.name).read_bytes()
        old_text = committed[path].decode("utf-8")
        new_text = regenerated.decode("utf-8")
        line, old, new = vectors.first_difference(old_text, new_text)
        field = _first_differing_field(json.loads(old_text), json.loads(new_text), path.name)
        assert regenerated == committed[path], (
            f"{path.relative_to(ROOT)} is not reproducible: {field}\n"
            f"first differing line {line}:\n  committed:   {old}\n  regenerated: {new}"
        )

    for path in paths:
        assert path.read_bytes() == committed[path], (
            f"{path.relative_to(ROOT)} was overwritten by a regeneration"
        )
    check = _run_generator("--check")
    assert check.returncode == 0, f"stdout:\n{check.stdout}\nstderr:\n{check.stderr}"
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
    assert numbers == 20 * RECORD_NUMBERS + HEADER_NUMBERS, numbers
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
    expected_tokens = {INSTANTS_PATH: 4, MODEL_OUTPUTS_PATH: 20 * RECORD_NUMBERS + HEADER_NUMBERS}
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



