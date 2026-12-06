# N64P-7 final review

Reviewer: `reviewer-hy4` (Tencent Hy4-Flash on Strata), called exactly once for the
`N64P-7-final-review` bead. No follow-up review call (per the final-review bead rules);
the findings below are recorded, not fixed, in this bead.

## Run record

- Review start (UTC): `2026-12-05T21:44:20Z`
- Review end (UTC): `2026-12-05T23:42:38Z`
- Elapsed: 118 minutes 18 seconds (~118.30 minutes)
- Merge base (`git merge-base origin/main HEAD`): `f8cc24776e09f3de05583c03db1c589cbb7dfcbf`
- HEAD reviewed: `aacb256887f582842aa0b397e62f844c00b9953b`

## Scope reviewed

The full ticket diff excluding generated/vendored/documentation paths
(`git diff f8cc2477..HEAD -- . ':(exclude)tests/vectors' ':(exclude)docs/specs' ':(exclude)docs/reviews'`)
is 34 files / 8025 insertions (>3000 lines), so the review was limited to product code:

- Diff command used: `git diff f8cc24776e09f3de05583c03db1c589cbb7dfcbf..HEAD -- src/ rom/ tools/`
  (8 files, 2724 insertions / 70 deletions: `rom/main.c`, `rom/Makefile`,
  `src/render/starfield.c`, `src/render/starfield.h`, `src/sky/localtime.c`,
  `src/sky/sky.h`, `src/skymodel/localtime.py`, `tools/generate_vectors.py`).
- Left out due to the ~3000-line limit (the reviewer was allowed to read them as
  corroboration only, and reported no findings on them): the root `Makefile`,
  `README.md`, `docs/ACCURACY.md`, and the whole `tests/` tree (notably
  `tests/test_localtime.py`, `tests/test_rom_source.py`,
  `tests/test_n64p7_end_to_end.py`, `tests/test_utc_offset_knob.py`,
  `tests/c/utc_main.c`).

Spec briefed to the reviewer: `docs/specs/N64P-7-prd.yaml` (ticket N64P-7: real clock
source with cartridge-RTC/fixed-instant fallback, set-time screen, local-to-UTC
conversion with US DST rules for 2026-2030, Z "what's up tonight" list with compass
and altitude, aim-to-body, recompute only on time change). Project test command:
`make test`.

## Verdict

REQUEST_CHANGES (high: 0, medium: 1, low: 3). The findings are recorded here for the
ticket owner; per the bead rules no code was changed and no second review call was made.

## Reviewer reply (verbatim)

VERDICT: REQUEST_CHANGES

FINDINGS:
- [medium] rom/main.c:2963-2985 — C-down/C-up toggle handling runs regardless of `g_ui_mode`, so pressing those buttons while the set-time screen is open changes the drawn sky (`g_lines_on` flips + `g_view_cache_valid` is invalidated, and `g_label_tier` advances). This contradicts `docs/specs/N64P-7-prd.yaml:279` and the test comment that the screen keeps “the drawn sky unchanged while the screen is open”; visible line/label changes on the still visible portions break that acceptance criterion. Smallest fix: guard both toggle branches with `g_ui_mode != UI_MODE_SET_TIME`.
- [low] rom/main.c:2250-2253 — offset provenance is inferred from value equality (`g_set_time_offset_hours != SKY_UTC_OFFSET_DEFAULT`), so if the user edits the offset away and back to the build value, the screen incorrectly prints “BUILD DEFAULT” instead of “SESSION OVERRIDE”; `docs/specs/N64P-7-prd.yaml:272` requires showing whether the displayed offset is a session override. Smallest fix: add a boolean set when the offset field is edited and use it instead of comparing values.
- [low] src/sky/localtime.c:344-351,359-366 — `sky_local_step_year()` and `sky_local_step_month()` loop all steps first and clamp the day only once at the end, so multi-step calls can produce invalid dates (e.g. `2028-02-29` + 2 years yields `2030-02-29`). `src/sky/sky.h:229-236` and the wrap tests treat `steps` as repeated one-step operations, which would clamp after each step. The UI only calls these with ±1, but the library contract is wrong. Smallest fix: clamp the day inside each loop iteration, not after the loop.
- [low] rom/main.c:1147 — boot error defaults to `RTC_ENOCLOCK` whenever `rtc_init()` is false, so an unusable hardware clock that libdragon classifies as `RTC_EBADCLOCK` is logged as “Clock not available” instead of “Clock not operational”; `docs/specs/N64P-7-prd.yaml:132` requires the listed RTC errors to be reported through `rtc_error_str` in the stage log. Smallest fix: obtain/report the actual hardware error where available, or avoid claiming `RTC_EBADCLOCK` is never reportable if the public API hides it.

TESTS: `make test` (lint, vectors-check, pytest 1617 passed/10 skipped, C harnesses PASS) passed; `python3 -m pytest -q` passed 1617/10; `python3 -m ruff check src tools tests` passed. `make smoke` was not run because the tool permission set denied that command.

## Triage and fixes (bead `review-fixes`, 2026-12-05)

Each finding verified against the code at `bbb8dd5` and `docs/specs/N64P-7-prd.yaml`;
no reviewer subagent was called (the bead's own rule). The bead's fix mandate covers
the high and medium findings; the low findings carry verdicts for the record -- two
stay open as unresolved items, one is rejected as mistaken.

- **[medium] rom/main.c C-down/C-up toggles run regardless of `g_ui_mode`** —
  **Confirmed and fixed.** The branches wrote `g_lines_on`, `g_view_cache_valid` and
  `g_label_tier` unconditionally, so a press while the set-time screen was open changed
  the drawn sky behind it, against US-3's "the sky is unchanged while it is open"
  (docs/specs/N64P-7-prd.yaml). Fix: both branches now guard their write with
  `g_ui_mode != UI_MODE_SET_TIME`. Regression test:
  `tests/test_rom_source.py::test_the_c_toggles_are_inert_while_the_set_time_screen_is_open`
  (fails without the guard, passes with it); the source pins that described the
  unguarded branch bodies (`test_c_down_flips_the_flag_once_per_press_through_the_transition_api`,
  `test_c_up_advances_one_tier_per_press_through_the_transition_api`,
  `tests/test_lines_knob.py::test_the_knob_leaves_the_runtime_c_down_toggle_in_place`,
  the fill-mode ordering token in
  `test_each_frame_reestablishes_fill_mode_before_the_star_primitives`) were updated to
  the guarded shape in the same change. `make test` (1618 passed, 10 skipped) and
  `make rom` pass with the fix.

- **[low] rom/main.c offset provenance inferred from value equality** —
  **Open (confirmed real).** `draw_set_time_screen` still decides
  `SESSION OVERRIDE` vs `BUILD DEFAULT` by
  `g_set_time_offset_hours != SKY_UTC_OFFSET_DEFAULT`, so editing the offset away and
  back to the build value mislabels the provenance. Low severity; the bead's fix
  mandate covers the high and medium findings only, so this stays unresolved.

- **[low] src/sky/localtime.c multi-step year/month clamp only after the loop** —
  **Open (confirmed real).** `sky_local_step_year()` / `sky_local_step_month()` step
  `count` times and clamp the day once at the end, and the `*_once` helpers never clamp
  the day, so `2028-02-29` + 2 years yields `2030-02-29`, an invalid date, while the
  sky.h contract reads `steps` as repeated one-step operations. The UI only ever calls
  these with ±1, so no user-visible defect today; unresolved per the bead's scope.

- **[low] rom/main.c boot error defaults to `RTC_ENOCLOCK`** —
  **Rejected.** The boot path's public API cannot hand out `RTC_EBADCLOCK`: libdragon's
  `rtc_init()` returns a `bool` and `rtc_get_source()` a source enum
  (`/opt/libdragon-src/include/rtc.h`, `src/rtc.c`), and `RTC_EBADCLOCK` is only returned
  by `rtc_get_source_supported_range()` / the resync path, which the ROM never calls.
  `rtc_init()` false means no hardware source answered, which is exactly `RTC_ENOCLOCK`
  ("Clock not available"); an operational-but-broken clock that does answer surfaces
  through the reading itself and is reported as `RTC_EBADTIME`. The code already carries
  the finding's own alternative fix as a documented Decision at rom/main.c: the comment
  above `g_time_source_error` states `RTC_EBADCLOCK` is "a hardware state the public API
  never hands out, so it is a code this ROM can only name, never report".