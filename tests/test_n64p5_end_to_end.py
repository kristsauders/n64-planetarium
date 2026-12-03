"""N64P-5 end-to-end gate: the stick figures followed from the staged GeoJSON to the ROM image.

Every other gate in this ticket checks one link of the chain.  This one walks the whole
chain the ticket promises and asks whether the links line up with each other:

    data/constellations/constellations.lines.json (staged, BSD-3-Clause)
      -> tools/pack_constellations.py (16-byte header, 16-byte float32 RA/Dec records)
      -> rom/Makefile's DragonFS image (the exact packed bytes, inside rom/build/rom.dfs)
      -> rom/main.c's loader contract (same magic/version/record size/count cap)
      -> src/render/starfield.c's whole-segment clip (drawn/skipped at the opening view)
      -> the thin dim 1 px quad the frame loop queues, gated on the C-down flag
      -> the frame-time rows README reports against the 60 fps budget
      -> the N64P-9 gate and the hardware report the ticket had to restore or record

What is new here, rather than a re-run of the per-link gates:

* the packer's own constants are compared with the constants ``rom/main.c`` names for the
  same file, and the segment count it derives from the committed GeoJSON is compared with
  the ROM's compile-time cap -- the two halves of one format contract, read from both sides;
* ``make rom``'s DragonFS image is searched for the packed blob itself: the bytes inside
  ``rom/build/rom.dfs`` have to be byte-for-byte what the packer wrote, which is what
  ``dfs_open("constellations.bin")`` will hand the loader;
* the host clip harness is run against those same bytes and its drawn record indices are
  checked against the records ``unpack_constellations`` reads back, so a drawn segment is
  always a segment the packer actually recorded, inside the guard band the render layer names;
* a tampered header, a truncated body and a record count that lies are refused by the
  packer, by the unpacker and by the harness alike -- the ticket's "never drawn as garbage"
  rule holds at every link that reads the asset;
* the line colour, the 1 px half width and the guard band are read once from the sources and
  held between the render layer's bounds, ``STARS_GREY_MIN`` and the screenshot checker's
  ``BLACK_LUMINANCE_MAX``, and the C-down flag is shown to gate both the draw stage and the
  segment re-projection, with the ``LINES`` knob driving the same flag's initializer;
* README's N64P-5 stage tables are recomputed from their own tick columns (46,875 ticks/ms),
  the lines-on totals are shown to cost more than the lines-off ones, and every "under"/"over"
  verdict is re-derived from the 781,250 and 1,562,500 tick budgets.

Deterministic: the fixed night and the opening view the harness projects, no network, no
emulator.  Only the ROM-image test touches the MIPS toolchain, and it skips when
``N64_INST`` is unset.  Run with ``python3 -m pytest -q tests/test_n64p5_end_to_end.py``.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

GEOJSON = ROOT / "data" / "constellations" / "constellations.lines.json"
LICENSE = ROOT / "data" / "constellations" / "LICENSE"
DATA_README = ROOT / "data" / "README.md"
PACKER = ROOT / "tools" / "pack_constellations.py"
ROM_MAIN = ROOT / "rom" / "main.c"
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
CLIP_MAIN = ROOT / "tests" / "c" / "constellation_clip_main.c"
READMD = ROOT / "README.md"
SPECS_README = ROOT / "docs" / "specs" / "README.md"

#: The operator-staged asset and the restored N64P-9 gate live outside this repository.
ASSET_DIR = Path("/home/krists-auders/factory/repos/_assets/d3-celestial")
N64P9_GATE_DIR = Path("/home/krists-auders/factory/repos/_n64p9-final-test")

SKY_LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
)
HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

SRC = ROOT / "src"
TOOLS = ROOT / "tools"
for extra in (str(SRC), str(TOOLS)):
    if extra not in sys.path:
        sys.path.insert(0, extra)

import pack_constellations as pack  # noqa: E402

NEEDS_TOOLCHAIN = not os.environ.get("N64_INST")

#: The line colour rom/main.c names, and the bounds the PRD holds it between.
LINE_RGB = (56, 68, 96)
#: The harness's per-segment line: record index plus the four printed endpoint coordinates.
SEGMENT_RE = re.compile(
    r"^clip segment (?P<index>\d+),(?P<start_x>-?\d+\.\d{6}),(?P<start_y>-?\d+\.\d{6}),"
    r"(?P<end_x>-?\d+\.\d{6}),(?P<end_y>-?\d+\.\d{6})$",
    re.MULTILINE,
)
COUNT_RE = re.compile(r"^clip (?P<key>total|drawn|skipped|skipped_below_horizon|"
                      r"skipped_culled|skipped_band|segment_lines) (?P<value>\d+)$", re.MULTILINE)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _int_define(text: str, name: str) -> int:
    match = re.search(rf"#define\s+{re.escape(name)}\s+(\d+)u?\b", text)
    assert match is not None, f"no integer #define {name}"
    return int(match.group(1))


def _float_define(text: str, name: str) -> float:
    match = re.search(rf"#define\s+{re.escape(name)}\s+\(?\s*(-?[0-9][0-9.eE+-]*)f\s*\)?", text)
    assert match is not None, f"no float32 #define {name}"
    return float(match.group(1))


def _stage(directory: Path) -> bytes:
    """Stage constellations.bin from the committed GeoJSON into *directory*."""
    assert pack.main(["--out-dir", str(directory)]) == 0, "the packer refused the committed GeoJSON"
    return (directory / "constellations.bin").read_bytes()


@pytest.fixture(scope="module")
def packed(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    return _stage(tmp_path_factory.mktemp("n64p5-asset"))


@pytest.fixture(scope="module")
def clip_harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The host clip harness, built once with the repository's own host C flags."""
    compiler = shutil.which("gcc") or shutil.which("cc")
    if compiler is None:
        pytest.skip("no host C compiler on PATH")
    build = tmp_path_factory.mktemp("n64p5-clip")
    objects = []
    for source in (*SKY_LINK_SRCS, STARFIELD_C, CLIP_MAIN):
        object_path = build / f"{source.stem}.o"
        compiled = subprocess.run(
            [compiler, *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(object_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert compiled.returncode == 0, f"{source.name} does not compile:\n{compiled.stderr}"
        assert not compiled.stderr.strip(), f"{source.name} warns:\n{compiled.stderr}"
        objects.append(object_path)
    executable = build / "clip_chain_harness"
    linked = subprocess.run(
        [compiler, *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, f"linking the harness failed:\n{linked.stderr}"
    return executable


def _run(executable: Path, asset: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(executable), str(asset)], capture_output=True, text=True, check=False, cwd=ROOT
    )


def _counts(stdout: str) -> dict[str, int]:
    counts = {match["key"]: int(match["value"]) for match in COUNT_RE.finditer(stdout)}
    assert set(counts) == {
        "total",
        "drawn",
        "skipped",
        "skipped_below_horizon",
        "skipped_culled",
        "skipped_band",
        "segment_lines",
    }, f"the harness reported {sorted(counts)} instead of every count this gate reads"
    return counts


def _make(*args: str) -> None:
    result = subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, timeout=1200
    )
    command = " ".join(args)
    assert result.returncode == 0, f"make {command} failed:\n{result.stdout}\n{result.stderr}"


# ---------------------------------------------------------------------------
# US-1 / US-2: the staged figures, packed, and the format the ROM reads
# ---------------------------------------------------------------------------


def test_the_committed_figures_pack_into_the_format_the_rom_names(packed: bytes) -> None:
    """One format contract, read from both sides: what the packer writes has to be what
    ``rom/main.c`` declares when it opens the file, and the segment count the packer derives
    from the committed GeoJSON has to fit the ROM's compile-time cap."""
    main = _read(ROM_MAIN)
    magic = re.search(r'#define\s+CONSTELLATIONS_MAGIC\s+"([^"]+)"', main)
    assert magic is not None, "rom/main.c names no constellation magic"
    assert magic.group(1).encode() == pack.MAGIC, (
        f"rom/main.c opens a {magic.group(1)!r} file while the packer writes {pack.MAGIC!r}"
    )
    assert _int_define(main, "CONSTELLATIONS_FORMAT_VERSION") == pack.FORMAT_VERSION
    assert _int_define(main, "CONSTELLATIONS_RECORD_BYTES") == pack.RECORD_SIZE
    assert _int_define(main, "CONSTELLATIONS_HEADER_BYTES") == pack.HEADER_SIZE
    assert _int_define(main, "CONSTELLATIONS_RESERVED_FLAGS") == pack.RESERVED_FLAGS

    version, record_size, record_count, reserved = struct.unpack(
        "<4sHHII", packed[: pack.HEADER_SIZE]
    )[1:]
    del version
    assert record_size == pack.RECORD_SIZE and reserved == pack.RESERVED_FLAGS
    assert len(packed) - pack.HEADER_SIZE == record_count * pack.RECORD_SIZE, (
        "the header does not describe its own body"
    )

    features = pack.read_constellation_features(GEOJSON)
    segments = pack.select_segments(features)
    assert record_count == len(segments) == len(pack.unpack_constellations(packed)), (
        "the header's count, the packer's selection and the unpacked records disagree"
    )
    cap = _int_define(main, "CONSTELLATIONS_MAX_RECORDS")
    assert 0 < record_count <= cap, (
        f"the packed {record_count} segments do not fit rom/main.c's {cap}-record table"
    )


def test_packing_the_same_figures_twice_gives_the_same_bytes_and_the_drift_gate_holds(
    tmp_path: Path,
) -> None:
    """The asset is a build artifact a stale copy of which the ROM build must reject."""
    first = _stage(tmp_path / "a")
    second = _stage(tmp_path / "b")
    assert first == second, "packing the same GeoJSON twice gave different bytes"
    assert pack.check(first, tmp_path / "a" / "constellations.bin") == 0, (
        "--check refused the bytes the packer just wrote"
    )
    tampered = bytearray(first)
    tampered[-1] ^= 0xFF
    (tmp_path / "a" / "constellations.bin").write_bytes(bytes(tampered))
    assert pack.check(first, tmp_path / "a" / "constellations.bin") == 1, (
        "--check accepted a staged blob that is no longer the GeoJSON's bytes"
    )


# ---------------------------------------------------------------------------
# US-2 / US-3: a blob that lies is refused by every link that reads it
# ---------------------------------------------------------------------------


def test_every_lie_in_the_header_is_refused_by_the_unpacker(packed: bytes) -> None:
    blobs: list[tuple[str, bytes]] = []

    wrong_magic = bytearray(packed)
    wrong_magic[0:4] = b"XXXX"
    blobs.append(("magic", bytes(wrong_magic)))

    wrong_version = bytearray(packed)
    struct.pack_into("<H", wrong_version, 4, pack.FORMAT_VERSION + 1)
    blobs.append(("version", bytes(wrong_version)))

    wrong_record_size = bytearray(packed)
    struct.pack_into("<H", wrong_record_size, 6, pack.RECORD_SIZE + 4)
    blobs.append(("record size", bytes(wrong_record_size)))

    lying_count = bytearray(packed)
    struct.pack_into("<I", lying_count, 8, 999_999)
    blobs.append(("record count", bytes(lying_count)))

    reserved_flags = bytearray(packed)
    struct.pack_into("<I", reserved_flags, 12, 1)
    blobs.append(("reserved flags", bytes(reserved_flags)))

    blobs.append(("truncated body", packed[:-8]))
    blobs.append(("padded body", packed + b"\x00\x00\x00\x00"))
    blobs.append(("header only", packed[: pack.HEADER_SIZE - 1]))

    for name, blob in blobs:
        with pytest.raises(pack.ConstellationFormatError):
            unpacked = pack.unpack_constellations(blob)
            raise AssertionError(
                f"unpack_constellations accepted a blob with a bad {name}: {len(unpacked)} records"
            )


def test_the_clip_harness_refuses_the_same_lies_instead_of_projecting_them(
    clip_harness: Path, packed: bytes, tmp_path: Path
) -> None:
    """The ROM-side mirror of the same rule: the harness that feeds packed bytes into the
    real clip exits nonzero and says FAIL rather than handing asymptote coordinates to a
    rasteriser."""
    lies = [("magic", lambda blob: blob[:4].replace(b"N64C", b"XXXX") + blob[4:])]

    def wrong_count(blob: bytes) -> bytes:
        tampered = bytearray(blob)
        struct.pack_into("<I", tampered, 8, 42)
        return bytes(tampered)

    def wrong_version(blob: bytes) -> bytes:
        tampered = bytearray(blob)
        struct.pack_into("<H", tampered, 4, 2)
        return bytes(tampered)

    lies.append(("record count", wrong_count))
    lies.append(("version", wrong_version))

    for name, tamper in lies:
        asset = tmp_path / f"{name.replace(' ', '_')}.bin"
        asset.write_bytes(tamper(packed))
        result = _run(clip_harness, asset)
        assert result.returncode != 0, f"the harness projected a blob with a bad {name}"
        assert "result FAIL" in result.stdout, (
            f"the harness did not report a failure for a bad {name}:\n{result.stdout}"
        )
        assert "clip check FAIL" in result.stdout, (
            f"the harness gave no named check for a bad {name}:\n{result.stdout}"
        )


# ---------------------------------------------------------------------------
# US-3: the packed records through the real clip
# ---------------------------------------------------------------------------


def test_the_clip_draws_only_records_the_packer_recorded_and_never_garbage(
    clip_harness: Path, packed: bytes, tmp_path: Path
) -> None:
    """The ticket's core drawing rule, on the committed figures at the opening view: every
    drawn segment is a packed record, inside the guard band the render layer names, and the
    records that are skipped are skipped for a named reason -- with drawn plus skipped
    covering the packed set exactly."""
    asset = tmp_path / "constellations.bin"
    asset.write_bytes(packed)
    result = _run(clip_harness, asset)
    assert result.returncode == 0, f"the clip harness failed:\n{result.stdout}\n{result.stderr}"
    assert not result.stderr.strip(), f"the clip harness wrote to stderr:\n{result.stderr}"
    assert "result PASS" in result.stdout, f"the harness did not report PASS:\n{result.stdout}"

    counts = _counts(result.stdout)
    segments = pack.unpack_constellations(packed)
    assert counts["total"] == len(segments)
    assert counts["drawn"] + counts["skipped"] == counts["total"], (
        f"drawn {counts['drawn']} + skipped {counts['skipped']} is not the packed "
        f"{counts['total']}, so a packed segment was neither drawn nor skipped"
    )
    assert (
        counts["skipped_below_horizon"] + counts["skipped_culled"] + counts["skipped_band"]
        == counts["skipped"]
    ), "a skipped segment has no skip reason"
    assert counts["segment_lines"] == counts["drawn"], (
        "the harness printed a per-segment line for something it did not draw"
    )
    assert counts["drawn"] > 0 and counts["skipped"] > 0, (
        "the committed figures are either all drawn or all skipped at the opening view"
    )

    printed = list(SEGMENT_RE.finditer(result.stdout))
    assert len(printed) == counts["drawn"]
    drawn_indices = [int(match["index"]) for match in printed]
    assert len(set(drawn_indices)) == len(drawn_indices), "a record was drawn twice"
    assert all(0 <= index < counts["total"] for index in drawn_indices), (
        "the harness drew a record index the packer never wrote"
    )

    header = _read(STARFIELD_H)
    band = (
        _float_define(header, "STARFIELD_GUARD_BAND_MIN_X"),
        _float_define(header, "STARFIELD_GUARD_BAND_MAX_X"),
        _float_define(header, "STARFIELD_GUARD_BAND_MIN_Y"),
        _float_define(header, "STARFIELD_GUARD_BAND_MAX_Y"),
    )
    for match in printed:
        for axis, key in enumerate(("start_x", "start_y", "end_x", "end_y")):
            value = float(match[key])
            low, high = (band[0], band[1]) if axis % 2 == 0 else (band[2], band[3])
            assert low <= value <= high, (
                f"drawn record {match['index']} has {key}={value} outside the guard band "
                f"[{low}, {high}], so it would reach the rasteriser as garbage"
            )
        index = int(match["index"])
        record = segments[index]
        assert (record.ra1_degrees, record.dec1_degrees) != (
            record.ra2_degrees,
            record.dec2_degrees,
        ), f"drawn record {index} is a zero-length segment the packer should have skipped"


def test_one_packed_endpoint_projects_to_one_screen_position_whenever_a_segment_uses_it(
    clip_harness: Path, packed: bytes, tmp_path: Path
) -> None:
    """A shared vertex stays shared through the cached projection.

    Consecutive records of the same polyline repeat one coordinate pair (record i's second
    endpoint is record i + 1's first), so the harness has to print the same screen position
    for it in both segment lines.  A cached basis that drifted per segment would break this
    while still drawing every line somewhere."""
    asset = tmp_path / "constellations.bin"
    asset.write_bytes(packed)
    result = _run(clip_harness, asset)
    assert result.returncode == 0, f"the clip harness failed:\n{result.stdout}\n{result.stderr}"

    segments = pack.unpack_constellations(packed)
    printed = {int(m["index"]): m for m in SEGMENT_RE.finditer(result.stdout)}
    shared = 0
    for index in range(len(segments) - 1):
        left, right = segments[index], segments[index + 1]
        if (left.ra2_degrees, left.dec2_degrees) != (right.ra1_degrees, right.dec1_degrees):
            continue
        if index not in printed or index + 1 not in printed:
            continue
        shared += 1
        assert abs(float(printed[index]["end_x"]) - float(printed[index + 1]["start_x"])) < 1e-4
        assert abs(float(printed[index]["end_y"]) - float(printed[index + 1]["start_y"])) < 1e-4
    assert shared >= 20, (
        f"only {shared} consecutive packed record pairs were both drawn, so this gate "
        "would not have noticed a per-segment projection"
    )


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_ships_the_packed_bytes_inside_the_filesystem_image(packed: bytes) -> None:
    """The ROM half of the promise: the file ``dfs_open("constellations.bin")`` will read is
    the blob the packer wrote, byte for byte, inside the DragonFS image the ROM carries."""
    _make("rom")
    staged = (ROOT / "rom" / "filesystem" / "constellations.bin").read_bytes()
    assert staged == packed, "make rom staged bytes other than the committed GeoJSON gives"
    image = (ROOT / "rom" / "build" / "rom.dfs").read_bytes()
    assert b"constellations.bin" in image, "the DragonFS image carries no constellations.bin entry"
    assert image.count(staged) == 1, (
        "the packed stick figures are not in the DragonFS image exactly once"
    )
    assert image.count(pack.MAGIC) == 1, "the image holds more than one constellation asset"
    assert (ROOT / "rom" / "rom.z64").is_file(), "make rom produced no ROM"


# ---------------------------------------------------------------------------
# US-3 / US-4: one thin dim line, one toggle, one knob
# ---------------------------------------------------------------------------


def _function_body(text: str, signature: str) -> str:
    """The body of the C function whose definition starts with *signature*, up to the next
    top-level definition."""
    start = text.index(signature)
    end = text.find("\nstatic ", start + len(signature))
    return text[start:] if end == -1 else text[start:end]


def test_the_line_style_is_one_contract_across_the_render_layer_and_the_rom() -> None:
    """The colour, the 1 px width and the guard band are checked against each other rather
    than each on its own: the line has to sit between the checker's black threshold and the
    faintest star, its half width has to make a 1 px line, and the band the render layer
    allows has to be the wider box the ROM's draw stage re-applies."""
    import check_screenshot

    main = _read(ROM_MAIN)
    header = _read(STARFIELD_H)

    colour = (
        _int_define(main, "STARS_LINE_R"),
        _int_define(main, "STARS_LINE_G"),
        _int_define(main, "STARS_LINE_B"),
    )
    assert colour == LINE_RGB, f"the line colour is {colour}, not the documented {LINE_RGB}"
    assert colour[2] > colour[1] > colour[0], "the line is not the blue-grey the PRD chose"
    luma = 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]
    grey_min = _int_define(main, "STARS_GREY_MIN")
    assert luma < grey_min, (
        f"the line (luma {luma:.2f}) is not dimmer than the faintest star ({grey_min})"
    )
    assert luma > check_screenshot.BLACK_LUMINANCE_MAX, (
        f"the line (luma {luma:.2f}) is below the smoke checker's black threshold "
        f"({check_screenshot.BLACK_LUMINANCE_MAX}), so a lines-on frame would read as black"
    )

    half_width = _float_define(main, "STARS_LINE_HALF_WIDTH")
    assert half_width == 0.5, "the line is not 1 px wide (two half widths of 0.5 px)"
    draw_stage = _function_body(main, "static void draw_constellations(void)")
    assert draw_stage.count("rdpq_triangle(&TRIFMT_FILL,") == 2, (
        "a segment is not a quad of exactly two solid-filled triangles"
    )
    assert re.search(
        r"offset_x = \(dy / length\) \* STARS_LINE_HALF_WIDTH;", draw_stage
    ) and re.search(r"offset_y = \(-dx / length\) \* STARS_LINE_HALF_WIDTH;", draw_stage), (
        "the quad's edges are not the segment moved by the half width along its own normal"
    )
    assert draw_stage.count(" + offset_") == 4 and draw_stage.count(" - offset_") == 4, (
        "the two triangles do not tile the quad from its four corners"
    )
    assert "if (length <= 0.0f)" in draw_stage, (
        "a segment whose ends project onto one point is divided by instead of skipped"
    )
    triangles = draw_stage.count("rdpq_triangle(&TRIFMT_FILL,")
    assert triangles == 2 and "rdpq_set_mode" not in draw_stage, (
        "the draw stage must queue exactly two filled triangles and leave the RDP mode to "
        "the frame loop"
    )
    assert "segment.drawable" in draw_stage and "starfield_segment_in_guard_band" in draw_stage, (
        "the draw stage does not re-apply the render layer's drawable/guard-band decision"
    )

    band_x = (
        _float_define(header, "STARFIELD_GUARD_BAND_MIN_X"),
        _float_define(header, "STARFIELD_GUARD_BAND_MAX_X"),
    )
    band_y = (
        _float_define(header, "STARFIELD_GUARD_BAND_MIN_Y"),
        _float_define(header, "STARFIELD_GUARD_BAND_MAX_Y"),
    )
    for (low, high), size in ((band_x, 320), (band_y, 240)):
        assert low < 0 and high > size, (
            f"the guard band [{low}, {high}] is not wider than the {size} px screen, so a "
            "line reaching an edge would be dropped instead of scissor-clipped"
        )
    assert "starfield_segment_in_guard_band" in _read(STARFIELD_C), (
        "the guard-band test is not implemented in the render layer the ROM links"
    )


def test_cdown_and_the_build_knob_drive_the_one_line_flag() -> None:
    """Both ways the lines change -- the C-down press and the ``LINES`` build knob -- act on
    the same flag, and that flag gates both the draw stage and the segment re-projection."""
    main = _read(ROM_MAIN)
    assert re.search(r"static int g_lines_on = LINES_DEFAULT;", main), (
        "the lines are not initialized from the LINES_DEFAULT the build knob sets"
    )
    poll = main.index("joypad_poll();")
    pressed_at = main.index("joypad_get_buttons_pressed(JOYPAD_PORT_1)")
    assert pressed_at > poll, "the edge-triggered read is not taken after joypad_poll"
    toggle = main[pressed_at : pressed_at + 200]
    assert "pressed.c_down" in toggle and "g_lines_on = !g_lines_on;" in toggle, (
        "C-down does not flip g_lines_on on the press edge"
    )
    assert main.count("joypad_get_buttons_pressed(JOYPAD_PORT_1)") == 1, (
        "the frame loop reads more than one pressed-edge snapshot"
    )

    refresh = _function_body(main, "static void view_cache_refresh(void)")
    reproject = r"if \(g_lines_on\) \{\s*\n\s*for \(int i = 0; i < g_segment_count"
    assert re.search(reproject, refresh), (
        "the segment re-projection is not behind g_lines_on, so a lines-off frame pays for "
        "line maths it does not draw"
    )
    frame_loop = main[main.index("while (1) {") :]
    order = [
        frame_loop.index(name)
        for name in (
            "rdpq_set_mode_standard();",
            "if (g_lines_on) {",
            "draw_constellations();",
            "rdpq_set_mode_fill(RGBA32(0, 0, 0, 255));",
            "draw_stars();",
            "rdpq_text_printf",
            "rdpq_detach_show();",
        )
    ]
    assert order == sorted(order), "the frame's token order is not the documented one"

    makefile = _read(ROM_MAKEFILE)
    assert re.search(r"^LINES \?= 1$", makefile, re.MULTILINE), "LINES does not default to 1"
    assert "-DLINES_DEFAULT=$(LINES)" in makefile, "LINES is not passed to the ROM as LINES_DEFAULT"


# ---------------------------------------------------------------------------
# US-5: the reported frame time is arithmetically what the budgets say
# ---------------------------------------------------------------------------


def _section(title: str) -> str:
    text = _read(READMD)
    start = text.index("\n" + title) + 1
    end = text.find("\n### ", start + len(title))
    return text[start:] if end == -1 else text[start:end]


def _table_rows(block: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if all(cell and set(cell) <= set("-: ") for cell in cells):
            continue
        rows.append(cells)
    return rows


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _median(cell: str) -> int:
    match = re.search(r"median (\d[\d,]*)", cell)
    assert match is not None, f"no median in {cell!r}"
    return _number(match.group(1))


def _stage_key(label: str) -> str:
    """The stage label of a README table row, without its em-dash indent, its bold markers
    and with the report's U+2212 minus folded to an ASCII one."""
    return label.strip().strip("*").replace("\u2014", "").replace("\u2212", "-").strip()


def _stage_tables(section: str) -> list[dict[str, tuple[int, int, int, int]]]:
    """One dict per stage table: stage label -> (lines-on ticks, lines-on ms,
    lines-off ticks, lines-off ms)."""
    tables: list[dict[str, tuple[int, int, int, int]]] = []
    lines = section.splitlines()
    index = 0
    while index < len(lines):
        if not lines[index].strip().startswith("| stage |"):
            index += 1
            continue
        block: list[str] = []
        while index < len(lines) and lines[index].strip().startswith("|"):
            block.append(lines[index])
            index += 1
        table: dict[str, tuple[int, int, int, int]] = {}
        for cells in _table_rows("\n".join(block))[1:]:
            assert len(cells) == 5, f"the stage table row {cells} is not on/off ticks/ms"
            table[_stage_key(cells[0])] = (
                _number(cells[1]),
                _number(cells[2]),
                _number(cells[3]),
                _number(cells[4]),
            )
        assert set(table) == {
            "projection+draw-queue (cpu)",
            "projection (proj)",
            "draw-queue (cpu - proj)",
            "star-draw (rdp drain)",
            "text",
            "total",
        }, f"the stage table names {sorted(table)}"
        tables.append(table)
    return tables


def test_readme_reports_the_lines_on_and_off_frame_time_against_both_budgets() -> None:
    """Every number in the N64P-5 measurement tables re-derived from the tables themselves:
    the ms columns from the tick columns through TICKS_TO_MS, the draw-queue row from the
    cpu and proj rows, the two budgets from the same tick rate, each under/over verdict from
    those budgets, and the three prose claims about the overrun from the medians."""
    section = _section("### Frame time with the lines on and off (N64P-5)")
    ticks_per_ms = _number(re.search(r"\((\d[\d,]*) ticks/ms\)", section).group(1))
    budget_60 = ticks_per_ms * 1000 // 60
    budget_30 = ticks_per_ms * 1000 // 30
    assert f"{budget_60:,}" in section, f"the {budget_60}-tick 60 fps budget is not named in README"
    assert f"{budget_30:,}" in section, f"the {budget_30}-tick 30 fps budget is not named in README"

    tables = _stage_tables(section)
    assert len(tables) == 3, f"README reports {len(tables)} stage tables, not the three promised"
    opening, moving, panned_rest = tables
    for name, table in (("opening", opening), ("moving", moving), ("panned rest", panned_rest)):
        for stage, (on_ticks, on_ms, off_ticks, off_ms) in table.items():
            assert on_ticks // ticks_per_ms == on_ms, (
                f"{name}: {stage} lines-on {on_ticks} ticks is not {on_ms} ms through "
                f"TICKS_TO_MS at {ticks_per_ms} ticks/ms"
            )
            assert off_ticks // ticks_per_ms == off_ms, (
                f"{name}: {stage} lines-off {off_ticks} ticks is not {off_ms} ms through "
                f"TICKS_TO_MS at {ticks_per_ms} ticks/ms"
            )
            cpu = table["projection+draw-queue (cpu)"]
            proj = table["projection (proj)"]
            queue = table["draw-queue (cpu - proj)"]
            for column, label in ((0, "lines-on"), (2, "lines-off")):
                assert queue[column] < cpu[column], f"{name}: the draw queue is not part of cpu"
                # The three rows are medians of their own windows, so they add up to within a
                # fraction of a millisecond rather than exactly.
                gap = abs((cpu[column] - queue[column]) - proj[column])
                assert gap < ticks_per_ms // 10, (
                    f"{name}: the {label} cpu minus draw-queue row is not the {label} "
                    f"projection row ({cpu[column]} minus {queue[column]} against "
                    f"{proj[column]} ticks)"
                )
            total = table["total"]
            assert total[0] > total[2], (
                f"{name}: the lines-on total {total[0]} does not cost more than {total[2]}"
            )
            assert cpu[0] > cpu[2], (
                f"{name}: drawing lines did not make the cpu stage more expensive"
            )

        # Only a frame that rebuilds the view cache re-projects the segments at all, so only
        # the moving-view table can show the segment re-projection in the proj window.
        assert moving["projection (proj)"][0] > moving["projection (proj)"][2], (
            "the segment re-projection is not visible in the moving-view proj window"
        )

    cheaper = re.search(r"`proj` is (\d[\d,]*) ticks \(([\d.]+) ms\) cheaper", section)
    assert cheaper is not None, "README does not name how much cheaper proj is with the lines off"
    proj_on, proj_off = moving["projection (proj)"][0], moving["projection (proj)"][2]
    assert proj_on - proj_off == _number(cheaper.group(1)), (
        "README's cheaper-proj claim does not follow from its own moving-view table"
    )
    assert abs(_number(cheaper.group(1)) / ticks_per_ms - float(cheaper.group(2))) < 0.1

    budget_rows = _table_rows(section[section.index("| frame kind | lines-on total") :])
    stage_tables = {
        "opening view at rest": opening,
        "at rest after the simulated pan": panned_rest,
        "view moving (projection rebuilt)": moving,
    }
    medians: dict[str, int] = {}
    for cells in budget_rows[1:]:
        assert len(cells) == 5, f"the budget row {cells} is not frame kind / totals / verdicts"
        kind, on_cell, off_cell = cells[0], cells[1], cells[2]
        on_median, off_median = _median(on_cell), _median(off_cell)
        table = stage_tables[kind]
        stage_total = table["total"]
        assert on_median == stage_total[0], (
            f"{kind}: the budget table's lines-on median {on_median} is not that stage "
            f"table's total {stage_total[0]}"
        )
        assert off_median == stage_total[2], (
            f"{kind}: the budget table's lines-off median {off_median} is not that stage "
            f"table's total {stage_total[2]}"
        )
        assert on_median > off_median, f"{kind}: the lines-off frame is not the cheaper one"
        medians[kind] = on_median
        for cell in (on_cell, off_cell):
            shown = re.search(r"median (\d[\d,]*), ([\d.]+) ms", cell)
            assert shown is not None, f"{kind}: {cell!r} pairs no median with its ms"
            assert abs(_number(shown.group(1)) / ticks_per_ms - float(shown.group(2))) <= 0.1, (
                f"{kind}: {cell!r} is not the same measurement through {ticks_per_ms} ticks/ms "
                "at the one-decimal resolution these tables quote"
            )
        for column, budget, label in ((3, budget_60, "16.7 ms"), (4, budget_30, "30 fps")):
            reported = "over" if "over" in cells[column] else "under"
            expected = "over" if on_median > budget else "under"
            assert reported == expected, (
                f"{kind} says {reported!r} against {label} ({budget} ticks) for a median of "
                f"{on_median} ticks"
            )

    under = re.search(r"(\d[\d,]*) ticks under the budget", section)
    assert under is not None, "README never says how far under budget the opening view is"
    assert _number(under.group(1)) == budget_60 - medians["opening view at rest"]
    overrun = re.search(r"an overrun of (\d[\d,]*)\s+ticks \(([\d.]+) ms\) over \d[\d,]*", section)
    assert overrun is not None, "README does not state the moving-view overrun"
    assert _number(overrun.group(1)) == medians["view moving (projection rebuilt)"] - budget_60
    assert abs(_number(overrun.group(1)) / ticks_per_ms - float(overrun.group(2))) < 0.1
    fallback = re.search(r"over the \d[\d,]*-tick 30 fps fallback by (\d[\d,]*) ticks", section)
    assert fallback is not None, "README does not state the 30 fps overrun"
    assert _number(fallback.group(1)) == medians["view moving (projection rebuilt)"] - budget_30


# ---------------------------------------------------------------------------
# US-4 / US-5: the data and the gate the ticket had to restore or record
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not ASSET_DIR.is_dir(), reason="the staged d3-celestial asset is off-host")
def test_the_shipped_figures_are_the_staged_source_byte_for_byte() -> None:
    """The licence and provenance the ticket promises are checked against the files they
    name, byte for byte: what ``data/constellations/`` holds is what was staged, and
    ``data/README.md`` names the commit and the licence that let it be shipped."""
    assert (ASSET_DIR / "constellations.lines.json").read_bytes() == GEOJSON.read_bytes(), (
        "data/constellations/constellations.lines.json is not the staged d3-celestial file"
    )
    assert (ASSET_DIR / "LICENSE").read_bytes() == LICENSE.read_bytes(), (
        "data/constellations/LICENSE is not the staged licence copy"
    )
    readme = _read(DATA_README)
    commit = "7e720a3de062059d4c5400a379146a601d9010e0"
    assert commit in readme, "data/README.md names no source commit"
    assert "BSD-3-Clause" in readme, "data/README.md does not name the licence the copy carries"
    for name in ("constellations.lines.json", "LICENSE"):
        assert name in readme, f"data/README.md has no provenance row for {name}"


@pytest.mark.skipif(
    not N64P9_GATE_DIR.is_dir(), reason="the restored N64P-9 gate source is not on this host"
)
def test_the_gate_the_lines_build_on_is_restored_byte_identically() -> None:
    """The lines hang off N64P-9's cached view projection, and the ticket had to restore that
    ticket's cost gate rather than paraphrase it."""
    for relative in (Path("tests/c/n64p9_cost_main.c"), Path("tests/test_n64p9_frame_cost.py")):
        restored = ROOT / relative
        assert restored.is_file(), f"{relative} is missing"
        assert restored.read_bytes() == (N64P9_GATE_DIR / relative).read_bytes(), (
            f"{relative} is not the gate it was copied from"
        )
    assert "n64p9_cost_main.c" in _read(READMD), "README does not name the restored N64P-9 gate"
    assert "tests/test_n64p9_frame_cost.py" in _read(READMD), (
        "README does not name the restored N64P-9 frame-cost gate"
    )


def test_the_ticket_is_recorded_in_the_spec_index_and_named_in_the_readme() -> None:
    """The ticket is findable: the spec index carries its row, and the README names the two
    new artifacts a reader needs to re-run the line gate."""
    specs = _read(SPECS_README)
    row = next((line for line in specs.splitlines() if line.startswith("| N64P-5 ")), None)
    assert row is not None, "docs/specs/README.md has no N64P-5 row"
    assert "constellation" in row.lower() and "lines" in row.lower(), (
        f"the N64P-5 row says {row!r}, which does not name the stick figures"
    )
    readme = _read(READMD)
    for name in ("tests/c/constellation_clip_main.c", "tools/pack_constellations.py", "LINES"):
        assert name in readme, f"README does not name {name}"
