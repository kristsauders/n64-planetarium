# N64P-6 final review

Reviewer: `reviewer-hy4` (Tencent Hy4-Flash on Strata), called exactly once for the
`N64P-6-final-review` bead.

## Run record

- Review start (UTC): `2026-12-05T09:07:19Z`
- Review end (UTC): `2026-12-05T09:44:41Z`
- Elapsed: 37 minutes 22 seconds (~37.37 minutes)
- Merge base (`git merge-base origin/main HEAD`): `6dd3e754af6f3a421211db6966ad3af69bb368ac`
- HEAD reviewed: `b0266913b316fee1ab1c99b227de5992eba3d387`

## Scope reviewed

The full ticket diff is 20 files, ~5406 insertions; excluding `docs/specs/` it is still
~4820 lines (>3000), so the review was limited to product code:

- Diff command used: `git diff 6dd3e754af6f3a421211db6966ad3af69bb368ac..HEAD -- rom/ src/ tools/`
  (5 files, 1749 insertions, 26 deletions: `rom/main.c`, `src/render/starfield.c`,
  `src/render/starfield.h`, `tools/generate_constellation_names.py`,
  `tools/generate_star_names.py`).
- Left out due to the ~3000-line limit (not part of the findings): `Makefile`, `README.md`,
  `docs/specs/` (`N64P-6-prd.yaml`, `N64P-6-interview.yaml`, `README.md`) and the `tests/`
  tree (`tests/c/render_main.c`, `tests/test_rom_source.py`, `tests/test_label_harness_c.py`,
  `tests/test_constellation_names.py`, `tests/test_star_names.py`,
  `tests/test_render_harness_c.py`, and others). The reviewer was allowed to read them for
  corroboration only.

Project gates briefed to the reviewer: `make test`.

## Reviewer reply (verbatim)

VERDICT: REQUEST_CHANGES (1 high, 1 medium, 1 low)
FINDINGS:
- [severity: high] rom/main.c:1853 — `draw_bodies()` skips only when `!screen.visible`; `above_horizon` is computed at :1029 and the comment at :1004 explicitly says below-horizon bodies are kept, but PRD reliability_constraints:130 requires below-horizon bodies to be culled. Mars/Jupiter are below the horizon at the fixed instant and become visible to the cached projection when the view is panned toward their azimuth, so false objects are drawn. Smallest fix: skip the body marker and body label when `!g_bodies[i].above_horizon` (or set the projected body screen record invisible when below horizon).
- [severity: medium] tools/generate_constellation_names.py:185 — `"PsA": "Pisces Austrinus"` is not the IAU full name (`Piscis Austrinus`), and the generated table repeats it at src/render/starfield.c:387. PRD data_model requires full IAU constellation names, so the PsA label is wrong on screen; the tests only compare the generator to its own committed output and cannot catch this. Smallest fix: change the mapping to `"Piscis Austrinus"` and regenerate `src/render/starfield.c`.
- [severity: low] rom/main.c:1883 — `label_rectangle_over_readout()` models the glyph rectangle as `y .. y + STARFIELD_GLYPH_HEIGHT_PX`, but `rdpq_text_printf` takes `(x, y)` as a baseline and the built-in font glyphs have negative `yoff` values, so glyphs are drawn above `y`. Labels anchored at `x < 120` and `y` 42–49 therefore land in the reserved y < 42 rectangle and are not skipped, violating US-6 acceptance criterion docs/specs/N64P-6-prd.yaml:378. Smallest fix: test overlap using the glyph rectangle top `y - STARFIELD_GLYPH_HEIGHT_PX` rather than `y`.
TESTS: `make test` passed (ruff, vectors-check, pytest and C harnesses); `make test-c` rerun passed (render harness 69 checks, 0 failures).

## Note

This is the final-review bead: per ticket policy it is a single `reviewer-hy4` call recorded to a
file, with no code changes and no follow-up reviewer calls. The reviewer's findings above are
recorded verbatim for the ticket to act on; they are not fixed here.

## Triage verdicts (review-fixes bead)

Each finding above, verified against the code and `docs/specs/N64P-6-prd.yaml`, then fixed or
rejected. Every confirmed finding carries a regression test that fails before its fix and passes
after. Gates afterwards: `make test` (ruff, vectors-check, 1468 pytest, render harness 69
checks), `make rom` and `make smoke` all pass; the smoke picture is unchanged at 2,818 lit and
0.0870 non-black fraction, the measurement the README's N64P-6 Decision records, because the
default view culls every below-horizon body behind the view already, prints no PsA label
(PsA is below the horizon and off the 320x240 screen at the fixed instant) and prints no label
in the y 42..49 anchor band.

- **[high] rom/main.c:1853 — below-horizon bodies drawn: confirmed and fixed.** Verified:
  `starfield_project_vector` culls only the behind-view and off-screen cases, and at the fixed
  instant Mars (alt -9.09 deg) and Jupiter (alt -5.64 deg) stand below the horizon, so panning
  the view toward their azimuth (az 63.3 / 66.6, inside the 33.75 deg vertical half-field at
  the altitude clamp of 0) reports them visible and `draw_bodies` marks them — against
  `docs/specs/N64P-6-prd.yaml:130` ("Bodies below the horizon or more than 90 degrees from the
  look direction are culled, not clamped onto the screen") and US-2 ("A culled body draws no
  primitive"). Fixed with the finding's second option: `view_cache_refresh` folds the
  `above_horizon` flag `bodies_precompute` stored into the body's screen record (x and y at 0,
  visible 0, the zeroed record every other cull leaves), so `draw_bodies`' visible-flag skip
  culls the body like any other; the `bodies_precompute` comment that claimed the projection
  decides for below-horizon bodies is corrected. The finding's first option — also skipping the
  body *label* — is rejected: the PRD's label culling is exhaustive (behind the view, off the
  screen, the reserved readout rectangle; EPIC-3's implementation step and US-6) and
  `src/render/starfield.h` documents the horizon as not a label rule, so a below-horizon body's
  label draws wherever its anchor is, as the PRD names. Regression test:
  `tests/test_rom_source.py::test_the_body_cache_culls_the_bodies_below_the_horizon`.

- **[medium] tools/generate_constellation_names.py:185 — "Pisces Austrinus": confirmed and
  fixed.** The IAU full name is *Piscis Austrinus* ("the southern fish"); "Pisces Austrinus"
  conflates the neighbouring constellation Pisces with a genitive of it. The PRD data_model
  ("its full name") and US-4 ("the full name, never the three-letter id") ask for the IAU name,
  so the label was wrong on screen. Fixed the mapping and regenerated the committed table with
  `python3 tools/generate_constellation_names.py`; the PsA row at `src/render/starfield.c` is
  the only row that moves. The finding is right that the existing gates cannot catch this class:
  they compare the generator to its own committed output, which agreed on the wrong spelling.
  Regression test:
  `tests/test_constellation_names.py::test_curated_names_are_the_official_iau_spellings` pins
  the mapping's spelling traps (Boo, CVn, CMa, PsA, TrA) to the IAU's own names in both the
  mapping and the committed table.

- **[low] rom/main.c:1883 — glyph rectangle below the anchor: confirmed and fixed.** Verified:
  `rdpq_text_printf` takes (x, y) as the text baseline (`/opt/libdragon-src/include/rdpq_text.h`)
  and the built-in monogram font's glyphs carry yoff -8 / yoff2 +1 (read out of the font64
  `mkfont` builds from the same source the ROM's built-in font is), so a label's glyph band is
  `STARFIELD_GLYPH_HEIGHT_PX` *above* the anchor; the collision test modelled it below, so a
  label anchored at x < 120 and y 42..49 printed glyph tops into the reserved rectangle y < 42 —
  against US-6 ("no label text lands in the reserved rectangle"). Fixed with the finding's
  smallest fix: the overlap test now compares the rectangle's top edge
  `y - STARFIELD_GLYPH_HEIGHT_PX` against `STARFIELD_LABEL_RESERVED_MAX_Y`, and the
  `starfield.h` glyph-metric comment names the baseline. Regression test:
  `tests/test_rom_source.py::test_label_rectangle_sits_above_the_baseline_it_is_printed_at`.