# N64P-19 final review (reviewer-hy4)

- Start: 2026-12-10T09:50:02Z
- End: 2026-12-10T11:16:27Z
- Elapsed: ~86 minutes
- Reviewer: reviewer-hy4 (single call, no follow-up per the final-review bead exception)
- PRD: docs/specs/N64P-19-prd.yaml
- Findings below are recorded as returned; this bead changes no code or docs content.

## Scope

- Base: `git fetch -q origin && git merge-base origin/main HEAD` ->
  `2d7081a6cbb9d441b02f8066ae35739ec9365f91`; HEAD
  `959a97cd815ba3464d5cd5906f487360edbd29a1`.
- Diff command:
  `git diff 2d7081a6cbb9d441b02f8066ae35739ec9365f91..959a97cd815ba3464d5cd5906f487360edbd29a1 -- . ':(exclude)docs/specs/' ':(exclude)tests/references/'`
- Size: 8 files changed, 1119 insertions(+), 1672 deletions(-) — within the ~3,000-line
  budget, so the full diff was reviewed with no reduction: README.md, docs/ACCURACY.md,
  docs/DECISIONS.md, docs/DEVELOPING.md, docs/HARDWARE.md, docs/MEASUREMENTS.md,
  tests/test_constellation_pack.py, tests/test_hardware_doc.py. Excluded pathspecs:
  `docs/specs/` and `tests/references/` (generated/spec copies and reference images).

## Reviewer reply (verbatim)

VERDICT: REQUEST_CHANGES (0 high, 2 medium, 2 low)

FINDINGS:
- [severity: medium] README.md:165-167, docs/DEVELOPING.md:92-94 — These claim only `make rom`/`make cross` need the libdragon toolchain and that `make rom` is the only target reaching `rom/Makefile`, but `make smoke` uses `$(N64_MKFONT)` from `$(N64_INST)` (Makefile:607) and recursively runs `$(MAKE) -C rom SMOKE_SCENE=$$scene` (Makefile:620). This misstates build prerequisites in user-facing docs and violates the PRD requirement that DEVELOPING.md document Makefile targets faithfully. Smallest fix: say `make cross`, `make rom` and `make smoke` need the toolchain, and both `make rom` and `make smoke` reach `rom/Makefile`.
- [severity: medium] docs/DECISIONS.md:119-129 vs docs/specs/N64P-9-measurements.md:8,198,242,369,410,436,595 — The PRD requires Decision items verbatim including companion-spec decisions, but the N64P-9 section paraphrases the companion decision at line 8 ("a named measurements file" instead of `a named `N64P-9-measurements.md``) and omits distinct companion Decision paragraphs such as the inline decisions at 198, 242, 369, 410, 436 and 595. This leaves the decision history incomplete. Smallest fix: replace/add verbatim bullets for every omitted companion Decision item.
- [severity: low] README.md:126-128 — "compiles and links the same units" is false: `make cross` compiles `$(CROSS_SOURCES)`, which is `$(SKY_SRCS)` plus the stub (Makefile:135,490), not the `src/render/` units compiled by `make test-c` (lines 124-125). Readers are misled about the console-side gate. Smallest fix: "compiles and links the `src/sky/` units and stub for the VR4300".
- [severity: low] README.md:182-185 — "boots that same `rom/rom.z64`" is inaccurate: `make smoke` rebuilds per scene through `$(MAKE) -C rom SMOKE_SCENE=$$scene` (Makefile:617-620). This misstates what the smoke gate does. Smallest fix: "builds and boots `rom/rom.z64` once per scene".

TESTS: `make test` PASS (lint, vectors-check, pytest, `test-c`; render harness 183 checks, failures 0); targeted `python3 -m pytest -q tests/test_hardware_doc.py tests/test_constellation_pack.py tests/test_spec_records.py tests/test_suite_contract.py` PASS (138 passed); `make -n cross && make -n smoke` PASS as dry-run only. Actual `make cross` and `make smoke` were not run due permission/environment constraints; no real smoke gate result is available.

## Triage of the findings above (review-fixes bead, 2026-12-10)

Each finding was verified against the code, the docs and docs/specs/N64P-19-prd.yaml
before its verdict below. The full gates re-ran after the fixes and this time on a
real toolchain and emulator: `make test` PASS (lint, vectors-check unchanged,
pytest 1526 passed / 5 skipped — every skip one the suite designs as a clean
skip on build state (emulator-log, emulator-gate or staged-blob gates), both
host harnesses `result PASS`), `make cross`
PASS (`mips64-elf-nm -u` reports no undefined symbol), `make smoke` PASS (all four
scenes compared at AE 0 against their committed references). No environment gap.

- [medium] README.md:165-167, docs/DEVELOPING.md:92-94 — **confirmed and fixed**.
  `make smoke` does reach the toolchain and the console build: its recipe runs
  `$(N64_INST)/bin/mkfont` (Makefile:607) and `$(MAKE) -C rom SMOKE_SCENE=n`
  (Makefile:620), both visible in `make -n smoke SHELL=/bin/true`. README and
  DEVELOPING now name `make rom`, `make cross` and `make smoke` as the targets that
  need the toolchain, and `make rom` + `make smoke` as the ones that reach
  `rom/Makefile`; the amended README keeper in tests/test_make_gate.py pins the
  claim against that dry run.
- [medium] docs/DECISIONS.md:119-129 vs docs/specs/N64P-9-measurements.md —
  **confirmed and fixed**, with one nuance: the bullet the review read as a
  paraphrase of the companion's line-8 decision is actually the N64P-9 PRD's own
  parallel decision quoted verbatim (docs/specs/N64P-9-prd.yaml EPIC-1), so it
  stays. The omissions are real: the companion file's own line-8 decision and the
  inline decisions at 198, 242, 369, 410, 436 and 595 were missing. The section
  now quotes all fourteen companion Decision items — the seven '## Decision:'
  headings and the seven inline 'Decision:' paragraphs — verbatim in source order,
  and tests/test_spec_records.py checks that every decision item of every
  `*-measurements.md` appears verbatim in its ticket's DECISIONS.md section.
- [low] README.md:126-128 — **confirmed and fixed**: `make cross` compiles
  `$(SKY_SRCS)` plus the stub (Makefile:135, 490), not the `src/render/` units
  `make test-c` builds; the README now names what cross compiles, and the keeper
  asserts the cross dry run names no `src/render/` unit.
- [low] README.md:182-185 — **confirmed and fixed**: `make smoke` rebuilds the ROM
  per scene through `$(MAKE) -C rom SMOKE_SCENE=n` (Makefile:617-620), so it does
  not boot one already-built ROM; the README now says it builds and boots
  `rom/rom.z64` once per scene, rebuilding per scene.