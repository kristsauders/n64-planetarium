"""Host gate for the packed stick figures run through the real clip.

`tests/c/constellation_clip_main.c` walks the bytes tools/pack_constellations.py
stages in the order a ROM frame does: read and validate a little-endian
constellations.bin, precess every packed endpoint (RA degrees, Dec degrees,
J2000) to the fixed night 2026-11-29T03:00:00Z over SKY_OBSERVER_BEACON with the
src/sky/ core, drop every segment with an endpoint at or below the horizon, build
one basis for the opening view (azimuth 180, altitude 30), and project the
remaining segments with the cached segment path of src/render/starfield.c under
PRD N64P-5's whole-segment rule.

No other gate here does that combination.  tests/test_constellation_pack.py checks
the bytes, tests/test_render_starfield_c.py checks the projection against synthetic
alt/az pairs, tests/test_catalog_render_pipeline.py runs the packed stars through the
same sky core but for points rather than segments.  This gate is the one that feeds
packed segments into the segment clip and asks whether the clip drew the right ones.
It answers by comparing the harness with a Python reference computed from the same
committed data -- the skymodel precession and horizon conversion, the double-precision
gnomonic oracle of tests/test_render_starfield_c.py, and the guard band and culling
constants read out of src/render/ -- rather than with numbers written by hand:

* the harness compiles warning-free under the repository's own host C flags, links
  against the same src/sky/ units the pipeline gate links, exits 0 with an empty
  stderr and a `result PASS`, and states no failed `clip check`;
* the header it read is the header the packer wrote, and the record count it followed
  from the file size is the number of segments unpack_constellations reads back;
* drawn plus skipped is that record count, skipped is the sum of the three skip
  reasons, and every bucket -- drawn, below the horizon, culled on the 90 degree
  asymptote, outside the guard band -- is the same count the Python reference gets;
* every drawn segment the harness printed matches the reference segment of the same
  record index within 0.05 px on all four endpoint coordinates, and the two agree on
  which indices were drawn;
* no drawn segment has a below-horizon, culled or out-of-band endpoint, and every
  skipped segment was printed as four zero coordinates, so no caller of the clip can
  hand an asymptote-sized coordinate to the rasteriser;
* the packed endpoints sit far enough from the horizon, the asymptote and the band
  edges that the bucket counts are a property of the committed data rather than of
  float32 rounding, and the harness rejects a file whose header lies about itself.

Run with `python3 -m pytest -q tests/test_constellation_clip.py`.  Only the host C
compiler, the committed GeoJSON and the src/ units are used: no emulator, no
libdragon and no network.
"""

from __future__ import annotations

import math
import re
import shutil
import struct
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

MAIN_C = ROOT / "tests" / "c" / "constellation_clip_main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
# The src/sky/ units the clip link reaches: precession and the horizon conversion
# (coords.c), the one sky_time_build (time.c), the Beacon observer (observer.c)
# and the three body units starfield_tonight_build reaches (sun.c, moon.c,
# planets.c) because starfield.c now gathers the bodies into the tonight list.
SKY_LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
)

SRC = ROOT / "src"
TOOLS = ROOT / "tools"
for extra in (str(SRC), str(TOOLS)):
    if extra not in sys.path:
        sys.path.insert(0, extra)
import pack_constellations as pack  # noqa: E402
from skymodel import coordinates, timeutils  # noqa: E402
from skymodel.observer import BEACON  # noqa: E402

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The fixed night and the opening view the harness runs, restated from the harness and
# rom/main.c so the reference here precesses and projects the same night.
FIXED_UTC = datetime(2026, 11, 29, 3, 0, 0, tzinfo=UTC)
VIEW_AZIMUTH = 180.0
VIEW_ALTITUDE = 30.0

# docs/specs/N64P-5-prd.yaml allows a projection path newly added to this pipeline
# 0.05 px per coordinate against the one it was measured against.
TOL_ENDPOINT_PX = 0.05
# The harness prints its floats with `%.6f`, so half a printed ulp is 5e-7; 1e-4
# absorbs the print rounding while staying far below the 0.05 px the gate holds.
TOL_PRINT = 1e-4
# How far an endpoint has to sit from the horizon, the 90 degree asymptote and the
# guard-band edges for a bucket count to be a property of the data rather than of
# float32 rounding.  The harness measures the first two; the band margin this gate
# measures from the reference coordinates.
TOL_BOUNDARY_DEGREES = 1e-3
TOL_BOUNDARY_PX = 1.0
# The harness's own count of a bucket and the reference's must be the same integer,
# and every drawn endpoint is held to TOL_ENDPOINT_PX, so an endpoint that a different
# rounding would put in another bucket would show up as a count difference here.
MIN_DRAWN_SEGMENTS = 50
MIN_SKIPPED_SEGMENTS = 50

CLIP_RE = re.compile(r"^clip (?P<key>[a-z_0-9]+) (?P<value>\S+)$", re.MULTILINE)
CHECK_RE = re.compile(r"^clip check (?P<state>PASS|FAIL) (?P<detail>.*)$", re.MULTILINE)
RESULT_RE = re.compile(r"^result (?P<result>PASS|FAIL)$", re.MULTILINE)
FAILURES_RE = re.compile(r"^clip failures (?P<failures>\d+)$", re.MULTILINE)
# Counts every line the harness started as a per-segment line, well-formed or not, so
# SEGMENT_RE cannot quietly drop a malformed one and still report the right count.
SEGMENT_LINE_RE = re.compile(r"^clip segment \d", re.MULTILINE)
# The per-segment line `clip segment <index>,<start_x>,<start_y>,<end_x>,<end_y>`, all
# four coordinates printed `%.6f`, so the line still matches CLIP_RE's single-token
# value while carrying the record index the reference is indexed by.
SEGMENT_RE = re.compile(
    r"^clip segment (?P<index>\d+),(?P<start_x>-?\d+\.\d{6}),(?P<start_y>-?\d+\.\d{6}),"
    r"(?P<end_x>-?\d+\.\d{6}),(?P<end_y>-?\d+\.\d{6})$",
    re.MULTILINE,
)
# Keys the harness prints as counts rather than measured floats; parsing them as ints
# keeps a fractional part from hiding in a count.
INT_KEYS = {
    "total",
    "endpoints",
    "version",
    "record_size",
    "reserved",
    "above_horizon",
    "drawn",
    "skipped",
    "skipped_below_horizon",
    "skipped_culled",
    "skipped_band",
    "segment_lines",
    "cached_mismatches",
    "band_disagreements",
    "drawn_endpoint_violations",
    "skipped_not_zeroed",
}
# Lines CLIP_RE would otherwise read as a key: the per-segment lines, the invariant
# lines and the failure tally.
NON_VALUE_KEYS = {"segment", "check", "failures"}

# The console-only tokens the harness must not reach: it is a host mirror, and the
# libdragon headers would make it stop being one.
CONSOLE_TOKENS = ("libdragon", "n64.mk", "mksprite", "n64tool", "display_init", "vi")


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the clip gate with CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path) -> Path:
    object_path = build / f"{source.stem}.o"
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(object_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, f"{source.name} does not compile:\n{completed.stderr}"
    assert not completed.stderr.strip(), f"{source.name} warns:\n{completed.stderr}"
    return object_path


def _build(build: Path) -> Path:
    build.mkdir(parents=True, exist_ok=True)
    objects = [_compile(build, source) for source in (*SKY_LINK_SRCS, STARFIELD_C, MAIN_C)]
    executable = build / "constellation_clip_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the clip harness failed:\n{link.stderr}"
    assert not link.stderr.strip(), f"linking the clip harness warns:\n{link.stderr}"
    return executable


def _stage(directory: Path) -> bytes:
    """Stage constellations.bin from the committed GeoJSON, so this gate reads the bytes
    the packer commits rather than a file a ROM build left in build/rom/."""
    out = directory / "constellations.bin"
    assert pack.main(["--out-dir", str(directory)]) == 0, "pack_constellations failed to stage"
    return out.read_bytes()


def _run(executable: Path, constellation_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(executable), str(constellation_path)],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )


def _values(stdout: str) -> dict[str, object]:
    values: dict[str, object] = {}
    for match in CLIP_RE.finditer(stdout):
        key = match["key"]
        if key in NON_VALUE_KEYS:
            continue
        raw = match["value"]
        if key in INT_KEYS:
            values[key] = int(raw)
        elif key == "magic":
            values[key] = raw
        else:
            values[key] = float(raw)
    return values


def _segments(stdout: str) -> list[dict[str, object]]:
    """The per-segment lines as record index plus the four printed endpoint coordinates."""
    return [
        {
            "index": int(match["index"]),
            "start_x": float(match["start_x"]),
            "start_y": float(match["start_y"]),
            "end_x": float(match["end_x"]),
            "end_y": float(match["end_y"]),
        }
        for match in SEGMENT_RE.finditer(stdout)
    ]


def _checks(stdout: str) -> list[dict[str, str]]:
    return [{"state": m["state"], "detail": m["detail"]} for m in CHECK_RE.finditer(stdout)]


def _float_define(text: str, name: str) -> float:
    """One float32 literal the render code names, read from the source rather than from
    a second copy here, so the reference and the harness hold the same band and epsilon."""
    match = re.search(
        rf"^#define\s+{re.escape(name)}\s+\(?\s*(-?[0-9][0-9.eE+-]*f)\s*\)?\s*$",
        text,
        re.MULTILINE,
    )
    assert match is not None, f"src/render/ names no float32 {name}"
    return float(match.group(1)[:-1])


STARFIELD_HEADER = STARFIELD_H.read_text(encoding="utf-8")
STARFIELD_SOURCE = STARFIELD_C.read_text(encoding="utf-8")

GUARD_BAND_MIN_X = _float_define(STARFIELD_HEADER, "STARFIELD_GUARD_BAND_MIN_X")
GUARD_BAND_MAX_X = _float_define(STARFIELD_HEADER, "STARFIELD_GUARD_BAND_MAX_X")
GUARD_BAND_MIN_Y = _float_define(STARFIELD_HEADER, "STARFIELD_GUARD_BAND_MIN_Y")
GUARD_BAND_MAX_Y = _float_define(STARFIELD_HEADER, "STARFIELD_GUARD_BAND_MAX_Y")
# The forward-component epsilon lives in the implementation, not the header, so it is
# read from the source the clip links against.
CULL_FORWARD_EPSILON = _float_define(STARFIELD_SOURCE, "STARFIELD_CULL_FORWARD_EPSILON")
FOV_X_DEGREES = _float_define(STARFIELD_SOURCE, "STARFIELD_FOV_X_DEGREES")
FOV_Y_DEGREES = _float_define(STARFIELD_SOURCE, "STARFIELD_FOV_Y_DEGREES")
SCREEN_WIDTH = _float_define(STARFIELD_SOURCE, "STARFIELD_SCREEN_WIDTH")
SCREEN_HEIGHT = _float_define(STARFIELD_SOURCE, "STARFIELD_SCREEN_HEIGHT")
SCREEN_HALF_WIDTH = SCREEN_WIDTH / 2.0
SCREEN_HALF_HEIGHT = SCREEN_HEIGHT / 2.0


def _inside_band(x: float, y: float) -> bool:
    return GUARD_BAND_MIN_X <= x <= GUARD_BAND_MAX_X and GUARD_BAND_MIN_Y <= y <= GUARD_BAND_MAX_Y


def _band_margin(x: float, y: float) -> float:
    """How far a position sits from the nearest guard-band edge, in pixels: positive
    inside the band, negative outside, so one number states both.

    The nearest edge of the worse axis is the number that matters: an endpoint inside the
    band by 0.1 px on one axis is 0.1 px from falling out of it, whichever way the other
    axis points."""
    return min(
        min(x - GUARD_BAND_MIN_X, GUARD_BAND_MAX_X - x),
        min(y - GUARD_BAND_MIN_Y, GUARD_BAND_MAX_Y - y),
    )


def _endpoint(
    ra_degrees: float, dec_degrees: float, julian_date: float, lst: float
) -> dict[str, float]:
    """One packed endpoint in the view frame: its place on Beacon's sky at the fixed
    night through the skymodel core, and its screen position and angle from the look
    direction through the double gnomonic oracle.

    The horizon and precession numbers deliberately come from the same model the C
    core mirrors (skymodel emulates the float32 rounding of src/sky/), while the
    projection is written from the standard horizontal-coordinate relations rather
    than as dot products of basis vectors, so a wrong basis in src/render/ cannot be
    agreed with by both sides.
    """
    ra_hours, dec_of_date = coordinates.precess(ra_degrees % 360.0 / 15.0, dec_degrees, julian_date)
    altitude, azimuth = coordinates.altaz_from_equatorial(
        ra_hours, dec_of_date, lst, BEACON.latitude_degrees
    )
    view_alt = math.radians(VIEW_ALTITUDE)
    star_alt = math.radians(altitude)
    delta = math.radians(azimuth - VIEW_AZIMUTH)

    forward = (
        math.sin(view_alt) * math.sin(star_alt)
        + math.cos(view_alt) * math.cos(star_alt) * math.cos(delta)
    )
    right = math.cos(star_alt) * math.sin(delta)
    up = (
        math.sin(star_alt) * math.cos(view_alt)
        - math.cos(star_alt) * math.sin(view_alt) * math.cos(delta)
    )
    separation = math.degrees(math.atan2(math.hypot(right, up), forward))

    if forward <= CULL_FORWARD_EPSILON:
        # The reference keeps the asymptote at zero coordinates, the way the C entry
        # points report it, so a culled endpoint can never be mistaken for a drawn one.
        return {
            "altitude": altitude,
            "azimuth": azimuth,
            "forward": forward,
            "separation": separation,
            "x": 0.0,
            "y": 0.0,
        }

    x = SCREEN_HALF_WIDTH + (
        (right / forward) * SCREEN_HALF_WIDTH / math.tan(math.radians(FOV_X_DEGREES / 2.0))
    )
    y = SCREEN_HALF_HEIGHT - (
        (up / forward) * SCREEN_HALF_HEIGHT / math.tan(math.radians(FOV_Y_DEGREES / 2.0))
    )
    return {
        "altitude": altitude,
        "azimuth": azimuth,
        "forward": forward,
        "separation": separation,
        "x": x,
        "y": y,
    }


def _reference(packed: bytes) -> dict[str, object]:
    """The clip the Python side expects, bucket by bucket, over the packed records in
    the order the packer wrote them: below the horizon first, then the 90 degree
    asymptote, then the guard band, then drawn."""
    segments = pack.unpack_constellations(packed)
    julian_date = timeutils.julian_date_from_utc(FIXED_UTC)
    lst = timeutils.lst_hours(timeutils.gmst_hours(julian_date), BEACON.longitude_degrees)

    drawn: dict[int, dict[str, float]] = {}
    below_horizon = 0
    culled = 0
    outside_band = 0
    altitude_margin = math.inf
    asymptote_margin = math.inf
    band_margin = math.inf

    for index, segment in enumerate(segments):
        ends = (
            _endpoint(segment.ra1_degrees, segment.dec1_degrees, julian_date, lst),
            _endpoint(segment.ra2_degrees, segment.dec2_degrees, julian_date, lst),
        )
        for end in ends:
            altitude_margin = min(altitude_margin, abs(end["altitude"]))
            asymptote_margin = min(asymptote_margin, abs(end["separation"] - 90.0))

        if any(end["altitude"] <= 0.0 for end in ends):
            below_horizon += 1
            continue
        if any(end["forward"] <= CULL_FORWARD_EPSILON for end in ends):
            culled += 1
            continue
        if not all(_inside_band(end["x"], end["y"]) for end in ends):
            outside_band += 1
            continue

        drawn[index] = {
            "start_x": ends[0]["x"],
            "start_y": ends[0]["y"],
            "end_x": ends[1]["x"],
            "end_y": ends[1]["y"],
            "start_altitude": ends[0]["altitude"],
            "end_altitude": ends[1]["altitude"],
            "start_forward": ends[0]["forward"],
            "end_forward": ends[1]["forward"],
        }
        for end in ends:
            band_margin = min(band_margin, _band_margin(end["x"], end["y"]))

    total = len(segments)
    return {
        "segments": segments,
        "total": total,
        "below_horizon": below_horizon,
        "culled": culled,
        "outside_band": outside_band,
        "drawn": drawn,
        "above_horizon": total - below_horizon,
        "skipped": below_horizon + culled + outside_band,
        "altitude_margin": altitude_margin,
        "asymptote_margin": asymptote_margin,
        "band_margin": band_margin,
    }


@pytest.fixture(scope="session")
def clip(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    """Stage constellations.bin from the packer, build tests/c/constellation_clip_main.c
    once per session into a directory of its own, and run it against the staged bytes.

    Staging through pack_constellations keeps this gate independent of `make rom`: it
    reads the same bytes the packer commits, not a constellations.bin a ROM build left
    behind.  The harness is compiled into a session-private directory rather than
    build/c/, because that directory belongs to `make test-c` and its targets, and a
    test that writes objects into it can change what another target links.
    """
    stage = tmp_path_factory.mktemp("clip_stage")
    build = tmp_path_factory.mktemp("clip_build")
    packed = _stage(stage)
    executable = _build(build)
    run = _run(executable, stage / "constellations.bin")
    assert run.returncode == 0, f"the clip harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the clip harness writes stderr:\n{run.stderr}"
    return {
        "stdout": run.stdout,
        "values": _values(run.stdout),
        "segments": _segments(run.stdout),
        "segment_lines": len(SEGMENT_LINE_RE.findall(run.stdout)),
        "packed": packed,
        "reference": _reference(packed),
    }


def test_harness_compiles_and_runs(tmp_path: Path) -> None:
    """The acceptance gate: every unit compiles warning-free, the link is clean, the
    binary runs against a staged constellations.bin and exits 0 with an empty stderr,
    a PASS and no failed invariant."""
    executable = _build(tmp_path)
    assert executable.is_file(), executable
    _stage(tmp_path)
    run = _run(executable, tmp_path / "constellations.bin")
    assert run.returncode == 0, f"the clip harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the clip harness writes stderr:\n{run.stderr}"
    result = RESULT_RE.search(run.stdout)
    assert result is not None, run.stdout
    assert result["result"] == "PASS", f"the clip harness did not report a PASS: {run.stdout}"
    assert not FAILURES_RE.search(run.stdout), run.stdout
    assert not [c for c in _checks(run.stdout) if c["state"] == "FAIL"], run.stdout
    values = _values(run.stdout)
    assert values["drawn"] > 0 and values["skipped"] > 0, run.stdout
    assert len(_segments(run.stdout)) == int(values["drawn"]) == int(values["segment_lines"])


def test_harness_rejects_a_file_whose_header_lies(tmp_path: Path) -> None:
    """The clip is only as safe as the loader in front of it: a wrong magic, a version
    this reader does not implement, a lying record_count or a truncated body must stop
    the harness with a nonzero exit rather than be precessed as data.  The refusals are
    checked on the shipped blob the packer commits as well as on a synthetic minimum,
    because the loader the ROM runs sees the shipped bytes and nothing else."""
    executable = _build(tmp_path)
    header = struct.pack("<HHII", 1, 16, 1, 0)
    record = struct.pack("<ffff", 12.0, 30.0, 13.0, 31.0)
    packed = _stage(tmp_path)
    cases = {
        "wrong magic": b"XXXX" + header + record,
        "record_count lies about the file": b"N64C" + struct.pack("<HHII", 1, 16, 4, 0),
        "header only": b"N64C" + header,
        "shipped blob with a flipped magic": b"XXXX" + packed[4:],
        "shipped blob with a wrong version": packed[:4] + struct.pack("<H", 2) + packed[6:],
        "shipped blob with a lying record_count": (
            packed[:8] + struct.pack("<I", 42) + packed[12:]
        ),
    }
    for name, body in cases.items():
        broken = tmp_path / "broken.bin"
        broken.write_bytes(body)
        run = _run(executable, broken)
        assert run.returncode != 0, f"{name}: the harness accepted the file:\n{run.stdout}"
        assert RESULT_RE.search(run.stdout) is not None, f"{name}:\n{run.stdout}"
        assert [c for c in _checks(run.stdout) if c["state"] == "FAIL"], f"{name}:\n{run.stdout}"


def test_harness_is_a_host_mirror_and_not_the_console() -> None:
    """The harness must reach the src/sky/ core and the cached segment path of
    src/render/, and must not reach the console at all: a libdragon include would turn
    this host mirror into code that cannot run without a ROM build."""
    text = MAIN_C.read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    code = re.sub(r"//[^\n]*", "", code)

    for token in CONSOLE_TOKENS:
        assert not re.search(rf"\b{re.escape(token)}\b", code), f"the harness reaches {token}"
    assert "#include <libdragon" not in code, code

    for reached in (
        "src/sky/sky.h",
        "src/render/starfield.h",
        "sky_time_build",
        "sky_precess",
        "sky_altaz_from_equatorial",
        "SKY_OBSERVER_BEACON",
        "starfield_build_basis",
        "starfield_unit_vector",
        "starfield_project_vector",
        "starfield_project",
        "starfield_project_segment_vector",
        "starfield_segment_in_guard_band",
    ):
        assert reached in code, f"the harness never reaches {reached}"


def test_header_and_record_count_follow_the_packer(clip: dict) -> None:
    """The header the harness validated is the header tools/pack_constellations.py
    wrote, and the record count it derived from the file size is the number of segments
    unpack_constellations reads back."""
    values = clip["values"]
    packed = clip["packed"]
    reference = clip["reference"]

    assert values["magic"] == "N64C", values
    assert values["version"] == 1, values
    assert values["record_size"] == 16, values
    assert values["reserved"] == 0, values
    assert len(packed) % 16 == 0, len(packed)
    assert values["total"] == (len(packed) - 16) // 16 == reference["total"], values
    assert values["total"] == len(reference["segments"]) > 0, values
    assert values["endpoints"] == 2 * int(values["total"]), values


def test_drawn_plus_skipped_is_the_record_count(clip: dict) -> None:
    """Acceptance criterion: every packed segment is drawn or skipped, and skipped is
    the sum of the three whole-segment reasons rather than a leftover count."""
    values = clip["values"]

    assert int(values["drawn"]) + int(values["skipped"]) == int(values["total"]), values
    assert (
        int(values["skipped"])
        == int(values["skipped_below_horizon"])
        + int(values["skipped_culled"])
        + int(values["skipped_band"])
    ), values
    assert int(values["drawn"]) >= MIN_DRAWN_SEGMENTS, values
    assert int(values["skipped"]) >= MIN_SKIPPED_SEGMENTS, values
    assert int(values["skipped_below_horizon"]) > 0, values
    assert int(values["skipped_culled"]) > 0, values
    assert int(values["above_horizon"]) == int(values["total"]) - int(
        values["skipped_below_horizon"]
    ), values
    assert int(values["drawn"]) <= int(values["above_horizon"]) <= int(values["total"]), values


def test_every_bucket_matches_the_python_reference(clip: dict) -> None:
    """The drawn, below-horizon, culled and out-of-band counts are the counts the
    skymodel precession and the double gnomonic oracle get for the same records -- not
    counts someone wrote down once."""
    values = clip["values"]
    reference = clip["reference"]

    for key, want in (
        ("drawn", len(reference["drawn"])),
        ("skipped_below_horizon", reference["below_horizon"]),
        ("skipped_culled", reference["culled"]),
        ("skipped_band", reference["outside_band"]),
        ("skipped", reference["skipped"]),
        ("above_horizon", reference["above_horizon"]),
    ):
        assert values[key] == want, f"{key}: harness {values[key]}, reference {want}"


def test_drawn_segments_and_their_endpoints_match_the_reference(clip: dict) -> None:
    """Acceptance criterion: the cached projection and the reference projection agree
    within 0.05 px on every drawn endpoint, and the two sides drew the same records."""
    harness_segments = {int(s["index"]): s for s in clip["segments"]}
    drawn = clip["reference"]["drawn"]

    assert set(harness_segments) == set(drawn), (
        f"the harness drew {len(harness_segments)} records, the reference "
        f"{len(drawn)}: {sorted(set(harness_segments) ^ set(drawn))[:10]}"
    )
    for index, want in sorted(drawn.items()):
        got = harness_segments[index]
        for key in ("start_x", "start_y", "end_x", "end_y"):
            assert abs(got[key] - want[key]) <= TOL_ENDPOINT_PX, (
                f"segment {index} {key}: harness {got[key]}, reference {want[key]}"
            )


def test_no_drawn_segment_has_a_culled_or_below_horizon_endpoint(clip: dict) -> None:
    """Acceptance criterion, checked from both sides: the harness reports no drawn
    endpoint that is below the horizon, on the asymptote or outside the band, and the
    reference endpoints it drew are above the horizon, in front of the look direction
    and inside the band."""
    values = clip["values"]
    drawn = clip["reference"]["drawn"]

    assert values["drawn_endpoint_violations"] == 0, values
    for index, want in sorted(drawn.items()):
        assert want["start_altitude"] > 0.0 and want["end_altitude"] > 0.0, (
            f"segment {index} was drawn with an endpoint at or below the horizon"
        )
        assert (
            want["start_forward"] > CULL_FORWARD_EPSILON
            and want["end_forward"] > CULL_FORWARD_EPSILON
        ), f"segment {index} was drawn with a culled endpoint"
        assert _inside_band(want["start_x"], want["start_y"]), f"segment {index} start out of band"
        assert _inside_band(want["end_x"], want["end_y"]), f"segment {index} end out of band"

    coordinates = [
        value
        for want in drawn.values()
        for value in (want["start_x"], want["end_x"])
    ]
    assert abs(values["x_min"] - min(coordinates)) <= TOL_ENDPOINT_PX, values
    assert abs(values["x_max"] - max(coordinates)) <= TOL_ENDPOINT_PX, values
    y_values = [v for want in drawn.values() for v in (want["start_y"], want["end_y"])]
    assert abs(values["y_min"] - min(y_values)) <= TOL_ENDPOINT_PX, values
    assert abs(values["y_max"] - max(y_values)) <= TOL_ENDPOINT_PX, values


def test_skipped_segments_carry_four_zero_coordinates(clip: dict) -> None:
    """The whole-segment rule only protects the framebuffer if the skip is visible: the
    harness must find no skipped segment with coordinates other than four zeros, and it
    must agree with starfield_project endpoint by endpoint."""
    values = clip["values"]

    assert values["skipped_not_zeroed"] == 0, values
    assert values["cached_mismatches"] == 0, values
    assert values["band_disagreements"] == 0, values
    assert values["max_dx"] <= TOL_ENDPOINT_PX, values
    assert values["max_dy"] <= TOL_ENDPOINT_PX, values


def test_no_bucket_is_decided_by_rounding(clip: dict) -> None:
    """The bucket counts are only comparable if no endpoint sits on a boundary: the
    closest packed endpoint must clear the horizon, the 90 degree asymptote and the
    guard-band edges by far more than float32 rounding could move it, and the harness
    and the reference must measure the same margins."""
    values = clip["values"]
    reference = clip["reference"]

    assert values["margin_altitude_deg"] > TOL_BOUNDARY_DEGREES, values
    assert values["margin_asymptote_deg"] > TOL_BOUNDARY_DEGREES, values
    assert abs(values["margin_altitude_deg"] - reference["altitude_margin"]) <= TOL_PRINT, values
    assert abs(values["margin_asymptote_deg"] - reference["asymptote_margin"]) <= TOL_PRINT, values
    assert reference["band_margin"] > TOL_BOUNDARY_PX, reference["band_margin"]
    assert math.isfinite(reference["band_margin"]), reference["band_margin"]
