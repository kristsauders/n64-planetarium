"""The source-rules gate for the portable sky library in ``src/sky/``.

``src/sky/`` is the C99 library the console renderer is built on, and everything
that makes it portable -- and testable at all -- is a rule about its *source*,
not about its numbers: the file set is frozen, the includes are fixed, libc trig
reaches it through one wrapper file, nothing is allocated, no console or OS
header appears, no ``errno``, no logging call and no status code ever leaves an
entry point, and ``assert()`` is the only guard mechanism in it.  Those rules are
cheap to hold while they are written down, and silent to break afterwards, so
they are asserted here line by line rather than left to review habit.

Every check names the offending file and line, because a gate that only says
"forbidden token found in src/sky/" is not actionable.

Run with ``python3 -m pytest -q tests/test_c_source_rules.py`` or as part of
``make test``; ``make cross`` is the toolchain half of the same rules.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKY_DIR = ROOT / "src" / "sky"

# The frozen library: one public header and one unit per area (docs/PLAN.md step
# 2).  A new file here is a new area, and an area that is not here is gone.
SOURCE_FILES = (
    "sky.h",
    "time.c",
    "localtime.c",
    "coords.c",
    "sun.c",
    "moon.c",
    "planets.c",
    "twilight.c",
    "observer.c",
)

# The only headers the library may reach: its own public header, libc math,
# libc assert, and the two headers a future unit may need for size types and
# name comparison.  stdio.h/stdlib.h are absent on purpose: no logging, no
# allocation.
ALLOWED_INCLUDES = ("sky.h", "math.h", "assert.h", "stddef.h", "string.h")

# Console/OS headers that must never appear in src/sky/, and the libdragon
# tokens that come with them.
OS_HEADERS = (
    "stdio.h",
    "stdlib.h",
    "stdlibb.h",
    "unistd.h",
    "time.h",
    "sys/time.h",
    "dragon.h",
    "os.h",
    "debug.h",
    "spr.h",
    "vi.h",
    "rdp.h",
    "display.h",
    "joypad.h",
    "contrl.h",
    "dfs.h",
    "arq.h",
    "mix.h",
    "audio.h",
)
CONSOLE_TOKENS = ("libdragon", "dragon", "N64_INST", "mips64")

# The library's single libc-trig seam: coords.c's wrappers, one bare call per
# return line, and no other translation unit touching libc trig directly.
BARE_TRIG_CALLS = ("sinf", "cosf", "atan2f", "asinf", "sqrtf")
WRAPPER_FILE = "coords.c"

ALLOCATION_TOKENS = ("malloc", "calloc", "realloc", "free")
LOGGING_TOKENS = ("printf", "fprintf", "fputs", "puts", "perror")
ERROR_TOKENS = ("errno",)
GUARD_TOKENS = ("goto", "setjmp", "longjmp", "abort", "exit")

# The return types a public entry point may have.  Nothing here is an int, a
# status code or an error enum: the library reports nothing, it computes.
ALLOWED_PUBLIC_RETURNS = ("void", "float", "double", "const char *")

# The one public integer return the N64P-8 PRD decides on (docs/specs/
# N64P-8-prd.yaml api_contracts): the speed-ladder index step hands back a
# computed rung index clamped to 0..3, never a status, and rom/main.c holds
# only the index.  Named here so the rule stays closed for every other entry
# point.
PUBLIC_INTEGER_RETURNS = ("skytime_speed_index_step",)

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

# (label, the bound tokens one range comment must name together, a declaration
# the range comment has to sit next to).  Range names are the ones sky.h uses.
RANGE_BINDINGS = (
    ("RANGE latitude", ("latitude_degrees", "90"), ("latitude_degrees",)),
    (
        "RANGE longitude",
        ("longitude_degrees", "180"),
        ("longitude_degrees",),
    ),
    (
        "RANGE finite angles",
        ("finite", "angle"),
        ("skytime_normalize_deg", "sky_altaz_from_equatorial", "sky_twilight_class"),
    ),
    ("RANGE planet names", ("planet name", *PLANET_NAMES), ("sky_planet_altaz",)),
    (
        "RANGE calendar",
        ("calendar", "1900", "2050"),
        ("skytime_jd_from_utc", "sky_time_build"),
    ),
)

# A declaration or definition always starts with a type word; a call never does,
# which is what keeps the signature scan from reading a call site as a function.
_TYPE_WORDS = (
    r"void|float|double|long|short|unsigned\s+int|unsigned|signed\s+int|int|char"
    r"|struct\s+[a-z_][a-z0-9_]*|enum\s+[a-z_][a-z0-9_]*"
)
_SIGNATURE_RE = re.compile(
    rf"(?m)^(?P<static>static\s+)?(?P<const>const\s+)?(?P<type>{_TYPE_WORDS})"
    r"(?P<stars>(?:\s*\*)*)\s*(?P<name>[a-z_][a-z0-9_]*)\s*\("
    r"(?P<params>[^{{}};]*?)\)\s*(?P<end>[;{{])",
    re.S,
)
_ENUM_RE = re.compile(r"enum\s+([a-z_][a-z0-9_]*)\s*\{([^}]*)\}")
_ENUM_ERROR_WORD_RE = re.compile(r"ERROR|ERR\b|FAIL|STATUS|INVALID|_OK|NOT_FOUND|EO[A-Z]")
_INT_LITERAL_RETURN_RE = re.compile(r"return\s+(-?\s*\d+)\s*;")
_NEGATIVE_INT_RETURN_RE = re.compile(r"return\s*-\s*\d")
_NULL_RETURN_RE = re.compile(r"return\s+NULL\b")


def _sky_path(name):
    path = SKY_DIR / name
    assert path.is_file(), f"src/sky/{name} does not exist"
    return path


def _sky_paths():
    assert SKY_DIR.is_dir(), "src/sky/ does not exist"
    return [_sky_path(name) for name in SOURCE_FILES]


def _mask(text):
    """Blank every comment and string literal, keeping line and column positions."""
    out = list(text)
    index = 0
    while index < len(text):
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            assert end > index, "unterminated /* comment in src/sky/"
            _blank(out, index, end + 2)
            index = end + 2
        elif text.startswith("//", index):
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
            _blank(out, index, end)
            index = end
        elif text[index] in "\"'":
            quote = text[index]
            end = index + 1
            while end < len(text):
                if text[end] == "\\":
                    end += 2
                    continue
                if text[end] == quote:
                    end += 1
                    break
                end += 1
            assert end <= len(text), "unterminated string literal in src/sky/"
            _blank(out, index, end)
            index = end
        else:
            index += 1
    return "".join(out)


def _blank(chars, start, end):
    """Blank [start, end) but keep newlines so line numbers stay aligned."""
    for position in range(start, end):
        if chars[position] != "\n":
            chars[position] = " "


def _lines(path):
    """``(raw_lines, code_lines)`` of one src/sky/ file, positions aligned."""
    raw = path.read_text(encoding="utf-8")
    raw_lines = raw.splitlines()
    code_lines = _mask(raw).splitlines()
    assert len(raw_lines) == len(code_lines), (
        f"{path.relative_to(ROOT)}: comment masking moved a line"
    )
    return raw_lines, code_lines


def _code_text(path):
    return _mask(path.read_text(encoding="utf-8"))


def _scan(path, pattern, *, on_raw=False, flags=re.M):
    """``[(file, line_number, line, matched_text)]`` for every matching line of a file."""
    raw_lines, code_lines = _lines(path)
    hits = []
    for index, line in enumerate(raw_lines if on_raw else code_lines):
        match = re.search(pattern, line, flags)
        if match:
            hits.append((path, index + 1, raw_lines[index].strip(), match.group(0)))
    return hits


def _where(hits):
    """``file:line: matched text`` for every hit, so a failure names the offending line."""
    return "\n".join(
        f"{path.relative_to(ROOT)}:{number}: {matched} | {text}"
        for path, number, text, matched in hits
    )


def _signatures(path):
    """Every function declaration or definition in a file, as signature records."""
    code = _code_text(path)
    records = []
    for match in _SIGNATURE_RE.finditer(code):
        static = match.group("static") is not None
        const = match.group("const") is not None
        stars = "*" in (match.group("stars") or "")
        base = " ".join(match.group("type").split())
        returned = f"{base}{' *' if stars else ''}"
        returned = f"const {returned}" if const and not returned.startswith("const ") else returned
        line = code[: match.start()].count("\n") + 1
        records.append(
            {
                "name": match.group("name"),
                "return": returned,
                "static": static,
                "line": line,
                "declared": match.group("end") == ";",
                "brace_at": match.end() if match.group("end") == "{" else None,
                "params": " ".join(match.group("params").split()),
            }
        )
    return records


def _public_return_kind(returned):
    """The allowed public return kind of a type, or None when it is not allowed."""
    normalized = " ".join(returned.split())
    if normalized.startswith("struct sky_"):
        return "struct"
    if normalized in ALLOWED_PUBLIC_RETURNS:
        return normalized
    return None


def _integer_return(returned):
    return re.match(
        r"^(unsigned\s+|signed\s+)?(int|long|short|unsigned|char)\b", " ".join(returned.split())
    )


def _include_targets(path):
    """``[(line_number, target)]`` for every ``#include`` of a file.

    Read from the raw text: the target of an include is a quoted string, which the
    comment-and-string masking would otherwise blank.
    """
    targets = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        match = re.match(r"^\s*#\s*include\s*(?:<([^<>]+)>|\"([^\"]+)\")", line)
        if match:
            targets.append((number, match.group(1) or match.group(2)))
    return targets


def _repository_c_and_h_files():
    """Every C source or header in the repository outside ``src/sky/`` and build output."""
    outside = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path.suffix not in (".c", ".h"):
            continue
        relative = path.relative_to(ROOT)
        if relative.parts[0] in ("build", ".venv", ".ticket", "data"):
            continue
        if SKY_DIR in path.parents:
            continue
        outside.append(path)
    return outside


def test_src_sky_holds_exactly_the_frozen_file_set():
    assert SKY_DIR.is_dir(), "src/sky/ does not exist"
    present = sorted(p.name for p in SKY_DIR.iterdir() if p.is_file())
    assert present == sorted(SOURCE_FILES), (
        f"src/sky/ holds {present}, not the frozen set {sorted(SOURCE_FILES)}"
    )


@pytest.mark.parametrize("name", SOURCE_FILES)
def test_each_frozen_file_is_present_and_holds_source(name):
    path = _sky_path(name)
    assert path.stat().st_size > 0, f"src/sky/{name} is empty"
    assert path.read_text(encoding="utf-8").strip(), f"src/sky/{name} holds no source"


def test_sky_h_is_the_only_header_of_the_library():
    headers = sorted(p.name for p in SKY_DIR.iterdir() if p.suffix == ".h")
    assert headers == ["sky.h"], f"src/sky/ has public headers {headers}; only sky.h is allowed"


@pytest.mark.parametrize("name", SOURCE_FILES)
def test_every_include_in_src_sky_names_an_allowed_header(name):
    path = _sky_path(name)
    offenders = []
    for number, target in _include_targets(path):
        if target not in ALLOWED_INCLUDES:
            offenders.append(f"{path.relative_to(ROOT)}:{number}: #include {target}")
    assert not offenders, (
        f"src/sky/{name} includes a header outside {ALLOWED_INCLUDES}:\n" + "\n".join(offenders)
    )


@pytest.mark.parametrize("name", SOURCE_FILES)
def test_no_src_sky_file_reaches_an_os_or_console_header(name):
    path = _sky_path(name)
    for number, target in _include_targets(path):
        for header in OS_HEADERS:
            assert target != header, f"{path.relative_to(ROOT)}:{number}: #include <{target}>"


@pytest.mark.parametrize("name", SOURCE_FILES)
def test_no_src_sky_file_includes_another_src_sky_c_file(name):
    path = _sky_path(name)
    for number, target in _include_targets(path):
        assert not target.endswith(".c"), (
            f"{path.relative_to(ROOT)}:{number}: #include {target} includes a .c file; "
            "src/sky/ units are compiled separately and share only sky.h"
        )


def test_no_file_outside_src_sky_includes_a_src_sky_c_file():
    offenders = []
    reached_sky_h = 0
    for path in _repository_c_and_h_files():
        for number, target in _include_targets(path):
            resolved = [(path.parent / target).resolve(), (ROOT / target).resolve()]
            inside_sky = any(SKY_DIR in candidate.parents for candidate in resolved)
            if inside_sky and target.endswith(".c"):
                offenders.append(f"{path.relative_to(ROOT)}:{number}: #include {target}")
            elif inside_sky:
                reached_sky_h += 1
    assert not offenders, (
        "a src/sky/ .c file is included as a header, which would duplicate its definitions:\n"
        + "\n".join(offenders)
    )
    assert reached_sky_h, "no file outside src/sky/ includes src/sky/sky.h: this check is vacuous"


@pytest.mark.parametrize("call", BARE_TRIG_CALLS)
def test_bare_libc_trig_call_appears_only_on_the_coords_wrapper_return_line(call):
    """Every other unit goes through the sky_* wrappers, so a bare call is a seam break."""
    pattern = rf"(?<![A-Za-z0-9_]){call}\s*\("
    wrapper = re.compile(rf"^float sky_{call}\([^)]*\) \{{ return {call}\([^)]*\); \}}$")
    hits = []
    for path in _sky_paths():
        hits.extend(_scan(path, pattern))
    offenders = [
        f"{path.relative_to(ROOT)}:{number}: {text}"
        for path, number, text, _ in hits
        if path.name != WRAPPER_FILE or wrapper.match(text) is None
    ]
    assert not offenders, (
        f"a bare libc trig call escapes the one {WRAPPER_FILE} wrapper return line allowed:\n"
        + "\n".join(offenders)
    )
    assert len(hits) == 1, f"{call} is called bare {len(hits)} times; the wrapper calls it once"


def test_the_five_math_wrappers_are_all_defined_in_coords_c():
    """The seam exists completely: no wrapper is missing from the one file that owns it."""
    wrapper_names = {f"sky_{call}" for call in BARE_TRIG_CALLS}
    defined = {}
    for path in _sky_paths():
        for record in _signatures(path):
            if record["name"] in wrapper_names:
                defined[record["name"]] = f"{path.relative_to(ROOT)}:{record['line']}"
    missing = sorted(wrapper_names - set(defined))
    assert not missing, f"the wrapper seam is incomplete; {WRAPPER_FILE} lacks {missing}"
    for name, where in defined.items():
        assert where.startswith(f"src/sky/{WRAPPER_FILE}:"), f"{name} is defined in {where}"


def test_src_sky_allocates_nothing():
    """No allocation call and no free, in code or in prose: the library owns no memory."""
    call_form = rf"(?<![A-Za-z0-9_])(?:{'|'.join(ALLOCATION_TOKENS)})\s*\("
    identifier_form = rf"(?<![A-Za-z0-9_])(?:{'|'.join(ALLOCATION_TOKENS)})\b"
    offenders = []
    for path in _sky_paths():
        offenders.extend(_scan(path, call_form, on_raw=True))
        offenders.extend(_scan(path, identifier_form))
    assert not offenders, "src/sky/ allocates or releases memory:\n" + _where(offenders)


def test_src_sky_names_no_console_library_or_toolchain_token():
    """Comments may talk about libdragon; code may not reach it."""
    pattern = r"(?<![A-Za-z0-9_])(?:libdragon|dragon|N64_INST|mips64)(?![A-Za-z0-9_])"
    hits = []
    for path in _sky_paths():
        hits.extend(_scan(path, pattern))
    assert not hits, "src/sky/ code names the console SDK or toolchain:\n" + _where(hits)


def test_no_errno_token_or_errno_header_appears_in_src_sky():
    """Errno is the error channel the library deliberately does not have."""
    offenders = []
    for path in _sky_paths():
        offenders.extend(_scan(path, r"(?<![A-Za-z0-9_])errno", on_raw=True))
        for number, target in _include_targets(path):
            assert target != "errno.h", f"{path.relative_to(ROOT)}:{number}: #include <errno.h>"
    assert not offenders, "src/sky/ mentions errno:\n" + _where(offenders)


def test_src_sky_calls_no_logging_function():
    """printf/fprintf/fputs/puts/perror have no place in a library the console links."""
    names = "|".join(LOGGING_TOKENS)
    offenders = []
    for path in _sky_paths():
        offenders.extend(_scan(path, rf"(?<![A-Za-z0-9_])(?:{names})\s*\(", on_raw=True))
        offenders.extend(_scan(path, rf"(?<![A-Za-z0-9_])(?:{names})(?![A-Za-z0-9_])"))
    assert not offenders, "src/sky/ contains a logging token:\n" + _where(offenders)


_COMMENT_RE = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)

# A double *declaration*: a type word followed by the name it declares.  A
# ``(double)x`` cast is not a declaration and is not what the rule is about.
_DOUBLE_DECLARATION_RE = re.compile(r"(?<![A-Za-z0-9_])double\s+\*?[a-z_][a-z0-9_]*")


def _comments(path):
    """``{line_number: [comment text]}`` for every comment touching that line."""
    text = path.read_text(encoding="utf-8")
    touching = {}
    for match in _COMMENT_RE.finditer(text):
        first = text.count("\n", 0, match.start()) + 1
        last = text.count("\n", 0, match.end()) + 1
        fragment = " ".join(match.group(0).split())
        for line in range(first, last + 1):
            touching.setdefault(line, []).append(fragment)
    return touching


def _body(path, record):
    """The text between the ``{`` of a definition and its matching ``}``."""
    code = _code_text(path)
    open_at = record["brace_at"]
    assert open_at is not None, f"{path.relative_to(ROOT)}:{record['line']}: no body"
    depth = 0
    for index in range(open_at - 1, len(code)):
        if code[index] == "{":
            depth += 1
        elif code[index] == "}":
            depth -= 1
            if depth == 0:
                return code[open_at:index]
    raise AssertionError(f"{path.relative_to(ROOT)}:{record['line']}: unbalanced body")


def _public_signatures():
    """``[(file, record)]`` for every declaration in sky.h and every non-static definition."""
    entries = []
    for path in _sky_paths():
        for record in _signatures(path):
            if record["declared"] or not record["static"]:
                entries.append((path, record))
    return entries


@pytest.mark.parametrize("name", SOURCE_FILES)
def test_every_double_declaration_carries_a_comment_naming_the_value(name):
    """A double is a deliberate exception to the single-precision rule, so it is written down."""
    path = _sky_path(name)
    raw_lines, code_lines = _lines(path)
    comments = _comments(path)
    unlabelled = []
    for index, code in enumerate(code_lines, start=1):
        if not _DOUBLE_DECLARATION_RE.search(code):
            continue
        nearby = comments.get(index, []) + comments.get(index - 1, []) + comments.get(index + 1, [])
        if not nearby:
            unlabelled.append(f"{path.relative_to(ROOT)}:{index}: {raw_lines[index - 1].strip()}")
    assert not unlabelled, (
        "a double in src/sky/ carries no comment on its own line or an adjacent line, "
        "which is where the reason it is not a float belongs:\n" + "\n".join(unlabelled)
    )


@pytest.mark.parametrize(
    ("label", "tokens", "declarations"),
    RANGE_BINDINGS,
    ids=[binding[0] for binding in RANGE_BINDINGS],
)
def test_sky_h_names_each_range_and_binds_it_to_a_declaration(label, tokens, declarations):
    """A range written down only at the top of the header is documentation, not a contract."""
    path = _sky_path("sky.h")
    comments = _comments(path)
    _raw_lines, code_lines = _lines(path)
    named = [
        number for number, fragments in comments.items() if any(label in text for text in fragments)
    ]
    assert named, f"sky.h never names {label} in a comment"
    bound = []
    for declaration in declarations:
        for number, code in enumerate(code_lines, start=1):
            if not re.search(rf"(?<![A-Za-z0-9_]){declaration}(?![A-Za-z0-9_])", code):
                continue
            for offset in (0, -1):
                joined = " ".join(comments.get(number + offset, [])).lower()
                if all(token.lower() in joined for token in tokens):
                    bound.append(f"{path.relative_to(ROOT)}:{number}: {declaration}")
    assert bound, (
        f"{label} is documented at lines {named} of sky.h but not, naming its bound "
        f"{tokens}, next to any declaration of {declarations}"
    )


_IF_RETURN_RE = re.compile(
    r"\bif\s*\((?:[^()]|\([^()]*\))*\)\s*(?:\{\s*)?return\s+(?P<value>[^;{}]+);",
    re.S,
)


def test_every_public_definition_is_declared_in_sky_h():
    """sky.h is the whole public surface: no entry point exists that a caller cannot see."""
    entries = _public_signatures()
    declared = {record["name"] for path, record in entries if path.name == "sky.h"}
    defined = {
        (path.name, record["name"]) for path, record in entries if record["brace_at"] is not None
    }
    undeclared = sorted(
        f"{path.relative_to(ROOT)}:{record['line']}: {record['name']}"
        for path, record in entries
        if record["brace_at"] is not None and record["name"] not in declared
    )
    assert not undeclared, (
        "a public function of src/sky/ is defined without a sky.h declaration:\n"
        + "\n".join(undeclared)
    )
    unimplemented = sorted(declared - {name for _, name in defined})
    assert not unimplemented, f"sky.h declares entries no unit implements: {unimplemented}"


def test_no_public_entry_point_returns_a_status_code_or_integer():
    """A public return is always a computed value: never int, never a status, never an enum.
    The PRD-decided speed-ladder index step is the one named exception."""
    offenders = []
    for path, record in _public_signatures():
        if record["name"] in PUBLIC_INTEGER_RETURNS and _integer_return(record["return"]):
            continue
        if _public_return_kind(record["return"]) is None:
            offenders.append(
                "{}:{}: {} {}(...)".format(
                    path.relative_to(ROOT), record["line"], record["return"], record["name"]
                )
            )
    assert not offenders, (
        f"a public entry point of src/sky/ returns something outside "
        f"{ALLOWED_PUBLIC_RETURNS} or 'struct sky_*':\n" + "\n".join(offenders)
    )


def test_only_internal_helpers_take_an_integer_return_type():
    """Integer returns survive only inside a unit, where the caller can read the body.
    The PRD-decided speed-ladder index step is the one named exception."""
    offenders = []
    for path in _sky_paths():
        for record in _signatures(path):
            returned = record["return"]
            if _integer_return(returned) is None and not returned.startswith("enum"):
                continue
            kind = "integer" if _integer_return(returned) else "enum"
            if not record["static"]:
                if kind == "integer" and record["name"] in PUBLIC_INTEGER_RETURNS:
                    continue
                offenders.append(
                    f"{path.relative_to(ROOT)}:{record['line']}: {kind} return "
                    f"{record['return']} {record['name']} is not static"
                )
    assert not offenders, (
        "a non-static function of src/sky/ returns an integer or enum type, which is how a "
        "status code would enter the public surface:\n" + "\n".join(offenders)
    )


def test_an_internal_integer_return_is_a_computed_value_or_an_assert_trap():
    """Inside a unit an int is a column index or a day count -- an error literal needs an assert."""
    offenders = []
    for path in _sky_paths():
        for record in _signatures(path):
            if _integer_return(record["return"]) is None:
                continue
            if record["brace_at"] is None:
                continue  # a sky.h declaration has no body to check
            body = _body(path, record)
            for match in _INT_LITERAL_RETURN_RE.finditer(body):
                if "assert(" not in body[: match.start()]:
                    offenders.append(
                        f"{path.relative_to(ROOT)}:{record['line']}: {record['name']} returns "
                        f"{match.group(1)} with no assert() before it"
                    )
    assert not offenders, (
        "a bare integer literal is returned as a status, with no assert() trap ahead of it:\n"
        + "\n".join(offenders)
    )


def test_no_return_is_a_negative_number_or_null():
    """The two shapes an error code takes in C are absent from the library entirely."""
    offenders = []
    for path in _sky_paths():
        offenders.extend(_scan(path, _NEGATIVE_INT_RETURN_RE.pattern))
        offenders.extend(_scan(path, _NULL_RETURN_RE.pattern))
    assert not offenders, "src/sky/ returns a negative number or NULL:\n" + _where(offenders)


def test_assert_is_the_only_guard_mechanism_in_src_sky():
    """Guards trap the run; they do not route a failure back to the caller."""
    guards = []
    for path in _sky_paths():
        guards.extend(_scan(path, r"(?<![A-Za-z0-9_])assert\s*\("))
    assert guards, "src/sky/ holds no assert() guard at all"
    alternatives = (
        r"|".join(GUARD_TOKENS)
        + r"|errno|NULL|__builtin_trap|raise"
    )
    offenders = []
    for path in _sky_paths():
        offenders.extend(_scan(path, rf"(?<![A-Za-z0-9_])(?:{alternatives})(?![A-Za-z0-9_])"))
    assert not offenders, (
        f"src/sky/ holds {len(guards)} assert() guards and must not mix in "
        f"{GUARD_TOKENS} or errno/NULL as a second error channel:\n" + _where(offenders)
    )


def test_no_branch_returns_an_error_value():
    """A validity branch either traps with assert or classifies; it never hands back a code."""
    offenders = []
    for path in _sky_paths():
        code = _code_text(path)
        for match in _IF_RETURN_RE.finditer(code):
            expression = " ".join(match.group("value").split())
            line = code[: match.start()].count("\n") + 1
            looks_like_status = (
                re.fullmatch(r"-?\d+", expression)
                or expression.upper().startswith("NULL")
                or "ERR" in expression.upper()
            )
            if looks_like_status:
                offenders.append(f"{path.relative_to(ROOT)}:{line}: ... return {expression};")
    assert not offenders, (
        "a validity branch returns a status value instead of trapping with assert():\n"
        + "\n".join(offenders)
    )


def test_no_enum_or_macro_of_src_sky_is_an_error_status():
    """An enum here names a kind of thing (a lunar series), never the outcome of a call."""
    offenders = []
    for path in _sky_paths():
        for name, members in _ENUM_RE.findall(_code_text(path)):
            if _ENUM_ERROR_WORD_RE.search(members):
                offenders.append(f"{path.relative_to(ROOT)}: enum {name} {{ {members} }}")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            match = re.match(r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)", line)
            if match and _ENUM_ERROR_WORD_RE.search(match.group(1)):
                offenders.append(f"{path.relative_to(ROOT)}:{number}: #define {match.group(1)}")
    assert not offenders, (
        "src/sky/ names an error status type, which is a return channel in disguise:\n"
        + "\n".join(offenders)
    )
