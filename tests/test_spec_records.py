"""Gate for docs/specs/ and the decision history that quotes the specs.

The record checks are driven by directory scans of docs/specs/ -- the tickets
are discovered from the files that are there, never from a hand-maintained
list, so adding a spec file requires only adding its README row:

1. **Every record parses.**  Each ``<ID>-prd.yaml`` loads as YAML and carries a
   non-empty ``artifact`` field and a ``ticket_id`` matching the ticket part of
   its filename, so a corrupt or mislabeled record fails here.
2. **Every record is indexed.**  Each ``<ID>-prd.yaml``'s ticket has a row in
   the docs/specs/README.md index, so a record nobody can find fails here.
3. **Every companion decision is quoted.**  Each ``*-measurements.md`` marks
   its decisions as ``## Decision:`` headings or ``Decision:`` paragraphs;
   docs/DECISIONS.md's section for that ticket quotes every one of them
   verbatim (N64P-19 PRD EPIC-2/US-3), so a decision the history drops or
   paraphrases fails here.
4. **Every PRD decision is quoted.**  Each ``<ID>-prd.yaml``'s ``Decision:``
   items -- top-level, nested in epic or user-story trees, and the ones the PRD
   writes as quoted scalars -- appear in docs/DECISIONS.md's section for that
   ticket quoting the spec wording verbatim (N64P-19 PRD EPIC-2/US-3), so a
   decision the history drops or paraphrases fails here.

The history's shape is checked on top of the scans: one section per completed
ticket in ticket order with no duplicates, the N64P-12 supersession kept
verbatim with its dated retirement note, a one-line key-choice summary for each
PRD-less ticket, and the history linked from docs/specs/README.md.  These are
the ticket-tracker facts no directory scan can derive; they are pinned as the
constants the completed tickets recorded, not as a hand-maintained index.
"""

import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    # PyYAML is not a system package on the build machines; execution-only
    # Python tooling is installed under the project's approved tool cache (the
    # temp root named by .ticket/runtime/execution-setup-profile.json).  This
    # is a module-resolution fallback only -- no test reads .ticket/ artifacts.
    _tool_cache = (
        Path(__file__).resolve().parent.parent
        / ".ticket"
        / "runtime"
        / "execution-setup"
        / "tool-cache"
        / "pyyaml"
    )
    if _tool_cache.is_dir():
        sys.path.insert(0, str(_tool_cache))
    try:
        import yaml
    except ImportError:
        raise ImportError(
            "tests/test_spec_records.py needs PyYAML to parse the docs/specs/ "
            "records: install it for this interpreter, e.g. "
            "python3 -m pip install --target "
            ".ticket/runtime/execution-setup/tool-cache/pyyaml pyyaml"
        ) from None

ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = ROOT / "docs" / "specs"
SPECS_README = SPECS_DIR / "README.md"
DECISIONS_MD = ROOT / "docs" / "DECISIONS.md"

#: The completed tickets docs/DECISIONS.md must cover, one section each, in
#: ticket order (N64P-19 PRD EPIC-2/US-3).  N64P-14, N64P-15 and N64P-16 have
#: no spec file, no commit in the git log and no ticket-tracker entry -- the
#: history's own header records that absence -- so no section is expected for
#: them; DEMO-1 is the tracker-only ticket and comes last.
EXPECTED_TICKET_ORDER: tuple[str, ...] = (
    "N64P-1",
    "N64P-2",
    "N64P-3",
    "N64P-4",
    "N64P-5",
    "N64P-6",
    "N64P-7",
    "N64P-8",
    "N64P-9",
    "N64P-10",
    "N64P-11",
    "N64P-12",
    "N64P-13",
    "N64P-17",
    "N64P-18",
    "N64P-19",
    "DEMO-1",
)

#: The tickets with no ``<ID>-prd.yaml``: each carries a one-line key-choice
#: summary instead of decision bullets (N64P-19 PRD EPIC-2/US-3).
PRD_LESS_TICKETS: tuple[str, ...] = ("N64P-1", "N64P-2", "DEMO-1")


def _prd_files() -> list[Path]:
    """Every ``docs/specs/<ID>-prd.yaml``, discovered from the directory."""
    return sorted(SPECS_DIR.glob("*-prd.yaml"))


def _ticket_of(prd: Path) -> str:
    """The ticket id the ``<ID>-prd.yaml`` filename declares."""
    return prd.name.removesuffix(".yaml").removesuffix("-prd")


def _readme_ticket_ids() -> set[str]:
    """The ticket ids docs/specs/README.md carries as index rows."""
    ids: set[str] = set()
    for line in SPECS_README.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 3 or cells[0] in ("Ticket", "---") or set(cells[0]) == {"-"}:
            continue
        ids.add(cells[0])
    return ids


def test_every_prd_parses_with_artifact_and_matching_ticket_id() -> None:
    prds = _prd_files()
    assert prds, f"no *-prd.yaml found in {SPECS_DIR}"
    for prd in prds:
        data = yaml.safe_load(prd.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{prd.name} did not parse to a YAML mapping"
        artifact = data.get("artifact")
        assert isinstance(artifact, str) and artifact.strip(), (
            f"{prd.name} has no non-empty artifact field: {artifact!r}"
        )
        ticket = data.get("ticket_id")
        expected = _ticket_of(prd)
        assert expected, f"{prd.name} declares no ticket id in its filename"
        assert ticket == expected, (
            f"{prd.name} carries ticket_id {ticket!r}, expected {expected!r}"
        )


def test_every_prd_is_listed_in_the_specs_readme_index() -> None:
    prds = _prd_files()
    assert prds, f"no *-prd.yaml found in {SPECS_DIR}"
    listed = _readme_ticket_ids()
    for prd in prds:
        ticket = _ticket_of(prd)
        assert ticket in listed, (
            f"{prd.name} is not indexed: docs/specs/README.md has no {ticket} row "
            f"(rows: {sorted(listed)})"
        )


def _measurements_files() -> list[Path]:
    """Every ``docs/specs/*-measurements.md``, discovered from the directory."""
    return sorted(SPECS_DIR.glob("*-measurements.md"))


def _decision_items(text: str) -> list[str]:
    """Every decision item of a companion spec file, in source order.

    Two shapes mark a decision: a ``## Decision:`` heading, quoted here without
    its marker, and a paragraph whose first line starts with ``Decision:`` or
    ``**Decision:``, joined into one line with its bold markers kept.
    """
    items: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        first = lines[0].strip()
        if first.startswith("## Decision:"):
            items.append(first.removeprefix("## "))
        elif first.startswith(("Decision:", "**Decision:")):
            items.append(" ".join(line.strip() for line in lines))
    return items


def _decisions_section(ticket: str) -> str:
    """The body of docs/DECISIONS.md's ``## <ticket>:`` section, heading excluded."""
    text = DECISIONS_MD.read_text(encoding="utf-8")
    match = re.search(rf"(?ms)^## {re.escape(ticket)}:.*?\n(.*?)(?=^## |\Z)", text)
    assert match is not None, f"docs/DECISIONS.md has no '## {ticket}:' section"
    return match.group(1)


def test_every_companion_decision_is_quoted_verbatim_in_the_decisions_history() -> None:
    # Reason: the PRD (docs/specs/N64P-19-prd.yaml EPIC-2/US-3) requires every
    # companion-file decision to appear as a bullet quoting the spec wording
    # verbatim, and the N64P-9 final review found the section quoting only the
    # '## Decision:' headings and paraphrasing the rest.  The property is
    # observable only in the two documents, which this check reads directly.
    companions = _measurements_files()
    assert companions, f"no *-measurements.md found in {SPECS_DIR}"
    for path in companions:
        ticket = path.name.removesuffix("-measurements.md")
        section = _decisions_section(ticket)
        for item in _decision_items(path.read_text(encoding="utf-8")):
            assert item in section, (
                f"{path.name} records a decision that docs/DECISIONS.md's "
                f"{ticket} section does not quote verbatim: {item[:100]!r}..."
            )


def _walk_strings(node: object):
    """Every string in a parsed YAML document, in document order."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _walk_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk_strings(value)


def _prd_decision_items(data: object) -> list[str]:
    """Every 'Decision:' item of a parsed PRD, from the marker to the end of
    the containing item -- top-level, nested and quoted-scalar ones alike.

    A decision the PRD writes as a double-quoted scalar keeps its enclosing
    quotes in the parsed string; resolving those quotes and their backslash
    escapes is the quoting rule docs/DECISIONS.md's header states for 'items
    the PRD writes as quoted scalars'.  Nothing else is reworded: an item that
    mentions 'Decision:' mid-sentence is sliced from the marker on.
    """
    items: list[str] = []
    for text in _walk_strings(data):
        raw = text.strip()
        if "Decision:" not in raw:
            continue
        item = raw
        if item.startswith('"') and item.endswith('"') and len(item) > 1:
            inner = re.sub(r"\\(.)", r"\1", item[1:-1]).strip()
            if inner.startswith("Decision:"):
                item = inner
        else:
            item = raw[raw.index("Decision:") :].strip()
        items.append(item)
    return items


def test_every_prd_decision_is_quoted_verbatim_in_the_decisions_history() -> None:
    # Reason: the PRD (docs/specs/N64P-19-prd.yaml EPIC-2/US-3) requires every
    # PRD decision item -- top-level, nested and companion-file -- to appear as
    # a bullet quoting the spec wording verbatim, and the companion half of
    # that rule is only half pinned without this check.  The property is
    # observable only in the two documents, which this check reads directly.
    prds = _prd_files()
    assert prds, f"no *-prd.yaml found in {SPECS_DIR}"
    checked = 0
    for prd in prds:
        ticket = _ticket_of(prd)
        section = _decisions_section(ticket)
        data = yaml.safe_load(prd.read_text(encoding="utf-8"))
        for item in _prd_decision_items(data):
            checked += 1
            assert item in section, (
                f"{prd.name} records a decision that docs/DECISIONS.md's "
                f"{ticket} section does not quote verbatim: {item[:100]!r}..."
            )
    assert checked, f"no decision item found in any {SPECS_DIR.name} PRD"


def test_decisions_history_covers_every_completed_ticket_in_order() -> None:
    # Reason: the completed-ticket set is ticket-tracker knowledge no directory
    # scan derives, so the order is pinned as the recorded constant; the scan
    # above proves each spec'd ticket's decisions, this proves the history's
    # shape -- one section per completed ticket, in order, no duplicates.
    headings = re.findall(
        r"(?m)^## (N64P-\d+|DEMO-\d+):", DECISIONS_MD.read_text(encoding="utf-8")
    )
    assert headings == list(EXPECTED_TICKET_ORDER), (
        f"docs/DECISIONS.md's sections are {headings}, not exactly "
        f"{list(EXPECTED_TICKET_ORDER)} in that order"
    )


def test_n64p12_supersession_is_kept_with_its_retirement_note() -> None:
    # Reason: PRD EPIC-2/US-3 and the beads' rule -- a superseded statement is
    # kept verbatim and annotated, never erased -- so the N64P-12 line claiming
    # docs/DECISIONS.md does not exist must survive with the dated note that
    # N64P-19 retires it.
    section = _decisions_section("N64P-12")
    assert "that file does not exist" in section, (
        "docs/DECISIONS.md's N64P-12 section no longer keeps the superseded "
        "statement verbatim"
    )
    assert "this supersession is retired" in section, (
        "docs/DECISIONS.md's N64P-12 section does not carry the dated note "
        "retiring the supersession"
    )


def test_prd_less_tickets_carry_a_key_choice_summary() -> None:
    # Reason: PRD EPIC-2/US-3 -- a ticket with no PRD file gets a one-line
    # key-choice summary (or a stated absence) instead of decision bullets, so
    # an empty or bullet-only section for one of them fails here.
    for ticket in PRD_LESS_TICKETS:
        section = _decisions_section(ticket)
        assert "Key choice" in section, (
            f"docs/DECISIONS.md's {ticket} section has no one-line key-choice "
            f"summary, but {ticket} has no PRD file to quote decisions from"
        )


def test_specs_readme_links_the_decisions_history() -> None:
    # Reason: PRD EPIC-2/US-3 requires docs/specs/README.md to link the
    # decision history; the link is the reader's way from a spec to its
    # decisions, and only the document witnesses it.
    text = SPECS_README.read_text(encoding="utf-8")
    assert "../DECISIONS.md" in text, (
        "docs/specs/README.md does not link docs/DECISIONS.md"
    )
