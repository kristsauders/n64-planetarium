"""Source-level gates on rom/main.c: the view the ROM opens with, and the
DragonFS mount it must not ignore.

No emulator is installed yet, so what this gate can hold the ROM to is what its
source states against the two contracts it is written from:

* docs/specs/N64P-3-prd.yaml names the opening view of the stick-panned field
  (start azimuth 180, altitude 30) and the on-screen reporting of a DFS failure;
* /opt/libdragon-src/include/dragonfs.h declares dfs_init as returning an int
  status with DFS_ESUCCESS == 0 and negative errors.

Both are the kind of change no other gate here would notice: a start altitude
typed differently still compiles, and a discarded dfs_init status still compiles.
The view test also reads the field of view out of src/render/starfield.c, so the
opening altitude is checked against the geometry it is supposed to show rather
than against a second copy of the number.

Run with `python3 -m pytest -q tests/test_rom_source.py` or as part of `make test`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAIN = ROOT / "rom" / "main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
PRD = ROOT / "docs" / "specs" / "N64P-3-prd.yaml"

_INST = Path(os.environ.get("N64_INST", "/opt/libdragon"))
#: The libdragon header the dfs_init contract is read from: the source tree the
#: toolchain was built from (AGENTS.md), or the installed copy under N64_INST.
DRAGONFS_HEADER_CANDIDATES = (
    Path("/opt/libdragon-src/include/dragonfs.h"),
    _INST / "mips64-elf" / "include" / "dragonfs.h",
    _INST / "include" / "dragonfs.h",
)
DRAGONFS_HEADER = next((path for path in DRAGONFS_HEADER_CANDIDATES if path.is_file()),
                       DRAGONFS_HEADER_CANDIDATES[0])

_MAIN_C = ROM_MAIN.read_text(encoding="utf-8")


def _prd_opening_view() -> tuple[float, float]:
    """The ``(azimuth, altitude)`` the PRD names for the start of the panned view."""
    text = PRD.read_text(encoding="utf-8")
    match = re.search(
        r"start azimuth ([0-9.]+), altitude ([0-9.]+)",
        text,
    )
    assert match is not None, "the PRD does not state a start azimuth and altitude"
    return float(match.group(1)), float(match.group(2))


def _rom_opening_view() -> tuple[float, float]:
    """The float32 initialiser of the ROM's ``g_view``, as written in rom/main.c."""
    match = re.search(
        r"struct star_view g_view = \{\s*"
        r"\.azimuth_degrees = ([0-9.]+)f,\s*"
        r"\.altitude_degrees = ([0-9.]+)f,?\s*\};",
        _MAIN_C,
    )
    assert match is not None, (
        "rom/main.c does not initialise g_view with float32 azimuth_degrees and "
        "altitude_degrees literals"
    )
    return float(match.group(1)), float(match.group(2))


def _fov_half_height() -> float:
    """Half of the vertical field of view, read from src/render/starfield.c."""
    match = re.search(r"#define STARFIELD_FOV_Y_DEGREES ([0-9.]+)f", STARFIELD_C.read_text())
    assert match is not None, "src/render/starfield.c does not define STARFIELD_FOV_Y_DEGREES"
    return float(match.group(1)) / 2.0


def test_the_rom_opens_on_the_view_the_prd_names() -> None:
    """The start view is the PRD's azimuth 180, altitude 30, not a rounded guess."""
    want_azimuth, want_altitude = _prd_opening_view()
    got_azimuth, got_altitude = _rom_opening_view()
    assert got_azimuth == want_azimuth, (
        f"rom/main.c starts at azimuth {got_azimuth}; the PRD says {want_azimuth}"
    )
    assert got_altitude == want_altitude, (
        f"rom/main.c starts at altitude {got_altitude}; the PRD says {want_altitude}"
    )


def test_the_opening_view_comment_states_the_same_numbers() -> None:
    """The comment above g_view is the reader's only statement of the opening view,
    so it carries the two numbers rather than prose that can drift off them."""
    declaration = _MAIN_C.index("struct star_view g_view")
    block = _MAIN_C[_MAIN_C.rindex("/*", 0, declaration) : declaration]
    got_azimuth, got_altitude = _rom_opening_view()
    stated = f"azimuth {got_azimuth:g}, altitude {got_altitude:g}"
    assert stated in block, f"the comment above g_view does not state {stated}"


def test_the_opening_view_is_inside_the_view_ranges_and_shows_the_horizon() -> None:
    """Altitude 30 is what makes the bottom half of the field a sky above the
    horizon: the field reaches 33.75 degrees below the look direction, so at 30
    the bottom edge is 3.75 degrees under the horizon and horizon stars land in
    the lower half, while at 45 the whole field would sit above the horizon."""
    azimuth, altitude = _rom_opening_view()
    half_height = _fov_half_height()
    assert 0.0 <= azimuth < 360.0, azimuth
    assert 0.0 <= altitude <= 90.0, altitude
    assert altitude <= half_height, (
        f"the opening altitude {altitude} is above half the {2 * half_height} degree field, "
        "which puts the whole view above the horizon"
    )
    assert half_height - altitude > 0.0, (
        "the opening view does not reach below the horizon, so no horizon star is drawn"
    )


def test_every_dfs_init_call_checks_its_status_against_dfs_esuccess() -> None:
    """dfs_init is not a void mount: each call's status is compared and a failure
    is reported on screen through fail() rather than falling through."""
    calls = [match.start() for match in re.finditer(r"\bdfs_init\s*\(", _MAIN_C)]
    assert calls, "rom/main.c never calls dfs_init"
    for start in calls:
        line = _MAIN_C[start : _MAIN_C.index("\n", start)]
        assert re.match(r"dfs_init\s*\([^)]*\)\s*!=\s*DFS_ESUCCESS", line), (
            "rom/main.c calls dfs_init without comparing the status to "
            f"DFS_ESUCCESS: {line.strip()}"
        )
        following = _MAIN_C[start : start + 400]
        assert re.search(r"fail\s*\(", following), (
            "a dfs_init failure does not reach the on-screen fail() reporter"
        )


@pytest.mark.skipif(not DRAGONFS_HEADER.is_file(), reason=f"{DRAGONFS_HEADER} is not installed")
def test_the_dfs_status_check_matches_the_header_that_declares_it() -> None:
    """The status names come from dragonfs.h: dfs_init returns int, DFS_ESUCCESS is
    0, and the errors are negative, so `!= DFS_ESUCCESS` is the failure test."""
    header = DRAGONFS_HEADER.read_text(encoding="utf-8")
    assert re.search(r"int\s+dfs_init\s*\(", header), "dragonfs.h does not declare dfs_init as int"
    success = re.search(r"#define\s+DFS_ESUCCESS\s+([0-9-]+)", header)
    assert success is not None, "dragonfs.h does not define DFS_ESUCCESS"
    assert int(success.group(1)) == 0, f"DFS_ESUCCESS is {success.group(1)} in {DRAGONFS_HEADER}"
    errors = re.findall(r"#define\s+DFS_E[A-Z]+\s+(-[0-9]+)", header)
    assert errors, "dragonfs.h states no negative DFS_E status, so != DFS_ESUCCESS is unverified"
    assert "DFS_DEFAULT_LOCATION" in _MAIN_C, "rom/main.c does not mount DFS_DEFAULT_LOCATION"
    bare_zero = re.search(r"dfs_init\s*\([^)]*\)\s*!=\s*0", _MAIN_C)
    assert bare_zero is None, (
        "rom/main.c compares dfs_init against a bare 0 instead of the header's DFS_ESUCCESS"
    )
