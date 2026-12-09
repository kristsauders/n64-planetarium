"""Gate for docs/specs/: every PRD record parses, and every record is indexed.

Two checks, both driven by a directory scan of docs/specs/ -- the tickets are
discovered from the files that are there, never from a hand-maintained list, so
adding a spec file requires only adding its README row:

1. **Every record parses.**  Each ``<ID>-prd.yaml`` loads as YAML and carries a
   non-empty ``artifact`` field and a ``ticket_id`` matching the ticket part of
   its filename, so a corrupt or mislabeled record fails here.
2. **Every record is indexed.**  Each ``<ID>-prd.yaml``'s ticket has a row in
   the docs/specs/README.md index, so a record nobody can find fails here.
"""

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
