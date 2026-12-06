"""The gate for the C library's single public header.

`src/sky/sky.h` is the whole public surface of `src/sky/`, so three things have
to hold before any .c file is written against it:

* it compiles as the only include of a trivial C99 translation unit, with the
  same flags the library and its tests build under (`-std=c99 -Wall -Wextra
  -Werror -O2`), and with nothing platform-specific in it;
* it declares every struct and every `sky_` entry point of the API contract, so
  a later .c file implements rather than extends the header;
* it states each caller-valid range with the bound and the declaration it binds,
  because the library does not validate its own inputs.

Run with `python3 -m pytest -q tests/test_sky_header.py` or as part of
`make test`.  The compile check uses only the host compiler: `make test` stays
host-only, and `make cross` is where the MIPS toolchain is proven.
"""

import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKY_HEADER = ROOT / "src" / "sky" / "sky.h"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

STRUCT_NAMES = (
    "sky_observer",
    "sky_time",
    "sky_radec",
    "sky_altaz",
    "sky_vector",
    "sky_state",
    "sky_geocentric",
    "sky_moon",
    "sky_horizon_basis",
)

OBSERVER_FIELDS = ("latitude_degrees", "longitude_degrees", "elevation_m")
TIME_FIELDS = ("jd", "t_centuries", "gmst_hours", "lst_hours")
STATE_FIELDS = (
    "x_au",
    "y_au",
    "z_au",
    "vx_au_per_day",
    "vy_au_per_day",
    "vz_au_per_day",
    "distance_au",
)
GEOCENTRIC_FIELDS = ("x_au", "y_au", "z_au", "distance_au")
MOON_FIELDS = (
    "ra_hours",
    "dec_degrees",
    "distance_km",
    "altitude_degrees",
    "azimuth_degrees",
    "parallax_degrees",
    "phase_angle_degrees",
    "illuminated_fraction",
    "age_days",
    "phase_name",
)

# The API contract entry points, by area.  A name missing here is a hole in the
# public surface; a .c file must not need to add one.
ENTRY_POINTS = (
    "skytime_jd_from_utc",
    "skytime_julian_centuries",
    "skytime_gmst_hours",
    "skytime_lst_hours",
    "skytime_normalize_deg",
    "skytime_normalize_hours",
    "sky_time_build",
    "sky_unit_vector",
    "sky_precess",
    "sky_precession_matrix",
    "sky_altaz_from_equatorial",
    "sky_mean_obliquity_degrees",
    "sky_radec_from_vector",
    "sky_observer_beacon",
    "sky_observer_horizon_basis",
    "sky_sun_apparent_position",
    "sky_sun_distance_au",
    "sky_sun_altitude",
    "sky_moon_geocentric_position",
    "sky_moon_distance_km",
    "sky_moon_parallax_degrees",
    "sky_moon_altaz",
    "sky_moon_phase_angle_degrees",
    "sky_moon_illuminated_fraction",
    "sky_moon_age_days",
    "sky_moon_phase_name",
    "sky_heliocentric_state_vector",
    "sky_geocentric_state_vector",
    "sky_planet_geocentric_radec",
    "sky_planet_altaz",
    "sky_twilight_class",
    "sky_twilight_class_at",
    "sky_sinf",
    "sky_cosf",
    "sky_atan2f",
    "sky_asinf",
    "sky_sqrtf",
    "sky_deg_to_rad",
    "sky_rad_to_deg",
)

PLANET_NAMES = (
    "mercury",
    "venus",
    "mars",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
    "pluto",
)

# The entry points that take a planet name, so the planet-name range has to name
# one of them.
PLANET_ENTRY_POINTS = (
    "sky_heliocentric_state_vector",
    "sky_geocentric_state_vector",
    "sky_planet_geocentric_radec",
    "sky_planet_altaz",
)

# (label, tokens that must appear together in one range comment).  The bound and
# the declaration each range binds are named in the same comment, which is what
# makes a range statement checkable rather than prose.
RANGE_STATEMENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("latitude bound 90", ("latitude", "latitude_degrees", "+/-90", "90")),
    ("longitude bound 180", ("longitude", "longitude_degrees", "+/-180", "180")),
    (
        "finite angles",
        ("finite", "angle", "NaN", "infinity"),
    ),
    ("eight supported planet names", ("planet name", *PLANET_NAMES)),
    ("calendar range covering 1900 through 2050", ("calendar", "1900", "2050")),
)

# Nothing platform-specific may reach the public header, and it needs no
# standard header beyond stddef.h.
FORBIDDEN_INCLUDES = (
    "dragon.h",
    "libdragon",
    "debug.h",
    "math.h",
    "os.h",
    "stdio.h",
    "stdlib.h",
    "string.h",
    "time.h",
)
ALLOWED_INCLUDES = ("sky.h", "stddef.h")


def _header_text() -> str:
    assert SKY_HEADER.is_file(), f"{SKY_HEADER.relative_to(ROOT)} does not exist"
    return SKY_HEADER.read_text(encoding="utf-8")


def _comment_blocks(text: str) -> list[str]:
    """Every /* ... */ block in the header, in order, newlines kept."""
    blocks: list[str] = []
    rest = text
    while "/*" in rest:
        start = rest.index("/*")
        end = rest.find("*/", start + 2)
        assert end > start, "unterminated comment in src/sky/sky.h"
        blocks.append(rest[start : end + 2])
        rest = rest[end + 2 :]
    return blocks


def _include_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip().startswith("#include")]


def _code_text(text: str) -> str:
    """The header with every comment collapsed to one space."""
    out = text
    while "/*" in out:
        start = out.index("/*")
        end = out.find("*/", start + 2)
        assert end > start, "unterminated comment in src/sky/sky.h"
        out = out[:start] + " " + out[end + 2 :]
    return out


def _compile(tmp_path: Path, source: Path) -> tuple[int, str, str]:
    """Compile a C file with the library's own flags; return exit code and streams."""
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the C gate with "
        "make test-c CC=/path/to/cc"
    )
    output = tmp_path / "out.o"
    command = [compiler, *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(output)]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    return completed.returncode, completed.stdout, completed.stderr


def test_sky_header_compiles_as_the_only_include(tmp_path: Path) -> None:
    """A trivial .c that only includes sky.h builds warning-free at -O2 -Werror."""
    source = tmp_path / "hdr_check.c"
    source.write_text('#include "src/sky/sky.h"\n', encoding="utf-8")
    code, out, err = _compile(tmp_path, source)
    assert code == 0, f"src/sky/sky.h does not compile:\n{out}{err}"
    assert not err.strip(), f"src/sky/sky.h compiles with diagnostics:\n{err}"


def test_sky_header_is_a_valid_translation_unit_on_its_own(tmp_path: Path) -> None:
    """The header needs no other header first: it compiles standalone."""
    source = tmp_path / "sky_h_as_c.c"
    source.write_text(f'#include "{SKY_HEADER.as_posix()}"\n', encoding="utf-8")
    code, out, err = _compile(tmp_path, source)
    assert code == 0, f"src/sky/sky.h is not self-contained:\n{out}{err}"


def test_sky_header_declares_every_struct() -> None:
    text = _header_text()
    for name in STRUCT_NAMES:
        assert f"struct {name} {{" in text, f"src/sky/sky.h declares no struct {name}"
    for struct, fields in (
        ("sky_observer", OBSERVER_FIELDS),
        ("sky_time", TIME_FIELDS),
        ("sky_state", STATE_FIELDS),
        ("sky_geocentric", GEOCENTRIC_FIELDS),
        ("sky_moon", MOON_FIELDS),
    ):
        body = text[text.index(f"struct {struct} {{") :]
        body = body[: body.index("};") + 2]
        for field in fields:
            assert field in body, f"struct {struct} has no {field}"
    assert "double jd" in text and "double t_centuries" in text, "sky_time must keep double jd/T"


def test_sky_header_declares_every_entry_point() -> None:
    text = _header_text()
    for name in ENTRY_POINTS:
        assert name in text, f"src/sky/sky.h declares no {name}"
    assert "#define SKY_OBSERVER_BEACON" in text, "SKY_OBSERVER_BEACON is not declared"
    assert "extern const struct sky_observer sky_observer_beacon;" in text, (
        "SKY_OBSERVER_BEACON must refer to the sky_observer_beacon object "
        "defined in src/sky/observer.c"
    )


def test_sky_header_states_every_caller_range_with_its_bound() -> None:
    blocks = _comment_blocks(_header_text())
    for label, tokens in RANGE_STATEMENTS:
        matching = [block for block in blocks if all(token in block for token in tokens)]
        assert matching, f"no single range comment states {label} ({tokens})"


def test_sky_header_ranges_bind_to_the_declarations_they_name() -> None:
    """Each range comment names the declaration it applies to, not just a bound."""
    blocks = _comment_blocks(_header_text())
    observer_block = [block for block in blocks if "latitude_degrees" in block and "90" in block]
    assert observer_block, "no range comment binds latitude_degrees to the 90-degree bound"
    longitude_block = [block for block in blocks if "longitude_degrees" in block and "180" in block]
    assert longitude_block, "no range comment binds longitude_degrees to the 180-degree bound"
    planet_blocks = [block for block in blocks if "planet name" in block and "pluto" in block]
    assert planet_blocks, "no range comment binds the planet-name list to the planet entry points"
    for block in planet_blocks:
        named = [name for name in PLANET_ENTRY_POINTS if name in block]
        assert named, f"the planet-name range names no planet entry point: {named}"
    calendar_blocks = [block for block in blocks if "calendar" in block and "2050" in block]
    assert calendar_blocks, "no range comment binds the calendar range to the time entry points"
    for block in calendar_blocks:
        assert (
            "skytime_jd_from_utc" in block
            or "sky_time_build" in block
            or "skytime_advance_jd" in block
        ), (
            "the calendar range must name skytime_jd_from_utc, sky_time_build "
            "or skytime_advance_jd"
        )


def test_sky_header_reaches_no_platform_or_library_header() -> None:
    lines = _include_lines(_header_text())
    for line in lines:
        for forbidden in FORBIDDEN_INCLUDES:
            assert forbidden not in line, f"src/sky/sky.h includes {line}"
        bracketed = line.partition("<")[2].partition(">")[0]
        target = bracketed or line.partition('"')[2].partition('"')[0]
        assert target in ALLOWED_INCLUDES, f"src/sky/sky.h includes {line}, which it does not need"


def test_sky_header_holds_declarations_only() -> None:
    """No logic in the header: the only braces are struct bodies, no statements."""
    code = _code_text(_header_text())
    for brace in re.finditer(r"\{", code):
        window = code[max(0, brace.start() - 40) : brace.start()]
        assert "struct" in window, f"src/sky/sky.h opens a brace outside a struct: {window!r}"
    for token in ("return ", "malloc", "calloc", "free(", "if (", "for (", "while ("):
        assert token not in code, f"src/sky/sky.h contains implementation: {token!r}"
    assert "SKY_OBSERVER_BEACON" in code, "the Beacon constant is the macro the header may define"
