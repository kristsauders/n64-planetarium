# N64P-10 final review

Reviewer: `reviewer-hy4` (Tencent Hy4-Flash on Strata), called exactly once for the
`N64P-10-final-review` bead.

## Run record

- Review start (UTC): `2026-12-04T09:24:43Z`
- Review end (UTC): `2026-12-04T09:48:40Z`
- Elapsed: 23 minutes 57 seconds (~23.95 minutes)
- Merge base (`git merge-base origin/main HEAD`): `b4313eb1f509b05cdac88220222e8fe3d1ff48ab`
- HEAD reviewed: `952ee033e5deae77a34c11e166ec94e5153a7766`

## Scope reviewed

The full ticket diff excluding generated/vendored/data/docs-specs paths
(`git diff b4313eb1..HEAD -- . ':(exclude)tests/vectors' ':(exclude)docs/specs' ':(exclude)data'`)
is ~6127 lines (>3000), so the review was limited to product code:

- Diff command used: `git diff b4313eb1f509b05cdac88220222e8fe3d1ff48ab..HEAD -- rom/ src/ tools/`
  (4 files, ~1213 insertions: `rom/main.c`, `src/render/starfield.c`, `src/render/starfield.h`, `tools/check_screenshot.py`).
- Omitted due to the ~3000-line limit (not part of the findings): `README.md` and the `tests/` tree
  (`tests/c/render_main.c`, `tests/test_*.py`). These were allowed for corroboration only.

Project gates briefed to the reviewer: `make test` and `make rom`.

## Reviewer reply (verbatim)

FINDINGS:
- [high] src/render/starfield.c:642 — the implemented colour mapping is Ballesteros 2012 temperature + Helland 2012 RGB fit, not the ticket-required Mitchell & Charbonneau 2015 cubic base. README.md:582-596 explicitly admits this departure and tests only assert that README *names* M&C (tests/test_readme.py:786), so the acceptance criterion "M&C cubic base + ~1.5 chroma boost" is not met by the shipped mapping. This changes every star's tint and therefore the CRT colour the ticket is meant to fix. Minimal fix: implement the documented M&C cubic coefficients in `starfield_bv_to_rgb` with the same NaN/clamp/boost pipeline and update README to describe the implementation actually shipped.
- [low] src/render/starfield.c:889 (constant src/render/starfield.h:372) — `STARFIELD_LUMA_ORDER_TOLERANCE` (1.0) is applied independently to each adjacent pair, so several small allowed dips can accumulate into a non-adjacent brightness inversion larger than the PRD's 1 LSB rounding band (e.g. luma 100 → 99.4 → 98.8 violates the bright-vs-faint rule by 1.2). Minimal fix: in the faint→bright walk compare each record against the lowest luma already settled (a global floor), not only its immediate fainter neighbour, or tighten the tolerance so accumulation cannot exceed one LSB.

TESTS: `make test` passed — lint (`ruff`), vectors-check, `pytest` 1378 passed/10 skipped, and `make test-c` including `render_harness` (52 checks, 0 failures). `make rom` was blocked by the tool's permission rules, so it was not run; no ROM build verification was performed here.

VERDICT: REQUEST_CHANGES — high 1, medium 0, low 1.

## Note

This is the final-review bead: per ticket policy it is a single `reviewer-hy4` call recorded to a
file, with no code changes and no follow-up reviewer calls. The reviewer's findings are recorded
above for the operator; no product code was modified in this bead.

## Verdicts and fixes (bead `N64P-10-review-fixes`)

Worked on the recorded HEAD `b9bbf4f8748c6eeab50a624d52576b2add074ce8`. No reviewer was called
again; the findings above are the review.

### Finding 1 — [high] colour mapping is not a "Mitchell & Charbonneau 2015 cubic": REJECTED

The finding is false in its premise. No such published cubic exists: the source the PRD Decision
names publishes no B-V to RGB polynomial, so there are no coefficients to implement, and the
"minimal fix" proposed here — inventing coefficients and calling them that source's — would put
numbers no reference states into `src/render/starfield.c` and change every star's tint on the
say-so of a citation that cannot be checked. The shipped mapping (Ballesteros 2012's temperature fit, `bv_temperature_kelvin` in
`src/render/starfield.c:619`, then the Helland 2012 piecewise RGB fit, `helland_red`,
`helland_green` and `helland_blue` at `src/render/starfield.c:630`, `:653`, `:678`) quotes
published constants as float32 literals, and the PRD's own acceptance criteria (blue-white bluer
than red, orange-red redder than blue, NaN to white, out-of-range to the nearest endpoint, the
boost reaching its limits inside [0, 255]) are gated unchanged.

The departure is therefore documented rather than implemented, and the naming that gave the
finding its appearance is removed:

- `README.md` "Where this departs from the PRD" now says the Decision names a cubic attributed to
  a 2015 source that publishes no such cubic, and that there are no published coefficients to
  quote. It no longer names an author, because the test gate that required that name is what made
  the mapping look like a citation the code was answering.
- `tests/test_readme.py`: the `assert "Mitchell" in mapping` gate is replaced by
  `test_readme_cites_only_sources_the_render_layer_itself_names`, which collects every
  `Surname YYYY` citation in the star-colour section and requires each of them to be a constant
  family `src/render/starfield.c` actually quotes. It failed against the README before this
  change (the bogus 2015 citation was in it and not in the code) and passes after.
- `docs/specs/N64P-10-prd.yaml` is left byte-identical to the approved PRD, as
  `docs/specs/README.md` requires, and the README says so; `tests/test_readme.py` asserts the
  departure note says it.

### Finding 2 — [low] neighbour-only tolerance accumulates: CONFIRMED, FIXED

The reviewer is right about the mechanism. `starfield_luma_order_pass` measured each record
against its immediate fainter neighbour, so a run of dips each inside
`STARFIELD_LUMA_ORDER_TOLERANCE` was left in place while adding up into a pair outside it, and
docs/specs/N64P-10-prd.yaml "Brightness ordering" speaks about *any* two stars.

The witness, which fails against the code before the fix and passes after it, is a
three-record array of one grey (250) at B-V 1.65 / 1.60 / 1.55: each neighbour pair dips by
0.93 luma — inside the 1.0 band, so a neighbour-only repair is never asked to run — while the
outer pair is 1.858002 the wrong way round:

```
FAIL luma order: no brighter record is dimmer than any fainter record by a LSB or more
  case 0 (B-V 1.65) luma 229.739990 is under case 2 (B-V 1.55) luma 231.597992 at grey 250:
  the pair is 1.858002 apart, past the 1.000000 band
```

The shipped arrays do not show the defect (scanning their post-pass lumas finds no pair out of
order at all), which is why it needed an array built to have it rather than a looser look at the
existing ones.

Fix: `src/render/starfield.c` walks the array as before, faintest to brightest, and each repair is
now measured against `settled_luma`, the largest luma among the records the walk has already
settled, instead of against the immediate neighbour. A repair can only raise a luma, so the
running maximum is the right floor and no settled pair can be undone. `src/render/starfield.h`
states the guarantee as a property of every pair `i < j` (`max_fainter()`) rather than of adjacent
pairs, and README and `rom/main.c` say the same about what the pass covers.

Gates for it:
- `tests/c/render_main.c`: the chain array, its two checks — that it is a witness (neighbour dips
  inside the band, outer pair outside it) and that the pass leaves no pair of an array inverted
  by a LSB or more — and its `lumaorder kind=chain` data rows. The harness went 52 → 54 checks.
- `tests/test_render_harness_c.py`: the two new check names in `LUMA_ORDER_CHECKS`.
- `tests/test_render_starfield_c.py`:
  `test_luma_order_one_grey_chain_is_a_pair_of_neighbour_dips_that_accumulates` (the witness's
  shape) and
  `test_luma_order_no_brighter_record_is_dimmer_than_any_fainter_record_by_a_lsb_or_more`
  (tolerance `STARFIELD_LUMA_ORDER_TOLERANCE` plus `LUMA_ORDER_LUMA_TOL` 1e-3, the float32 print),
  and `_luma_order_reference` / `_luma_order_repair`, the double oracle, replayed on the same
  floor so `test_luma_order_rows_match_the_double_pass` still agrees byte for byte (worst diff 0).
  `test_luma_order_a_repaired_record_keeps_its_grey_and_only_moves_its_channels_toward_it` also
  walks the chain: the repaired record moved each channel toward its grey, shrank its chroma 93 →
  84 and raised its luma to 231.94.

### Gates after both

- `make test`: exit 0 — `ruff` `All checks passed!`, `pytest` 1383 passed / 10 skipped,
  `make test-c` harness 54 checks, 0 failures.
- `make rom`: exit 0, `rom/rom.z64` built, `stars.bin` 133696 bytes and
  `constellations.bin` 11904 bytes unchanged.
- `make smoke`: exit 0 — `PASS build/smoke.png: 320x240, 1748 lit of 69120 counted pixels, 218
  blue-white and 415 orange-red of the lit pixels, non-black fraction 0.0451, max luma 241`.
