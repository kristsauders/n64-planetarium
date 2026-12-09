# N64P-18 gardening — baseline gate snapshot

Recorded before any deletion. This bead changes no test and no reference; it captures
the baseline that the later gardening beads measure against.

## Run record

- Captured (UTC): `2026-12-09T01:03:10Z`
- BASE (`git rev-parse HEAD`): `dfa95f0cfbaff8431f5678e177774156e6affb7e`
- Scope: baseline only. `make test`, `make cross` and `make smoke` were run as-is; no
  reference, vector or measurement was regenerated. A Vulkan-less `make smoke` would be
  recorded as an environment gap, not a failure — this run had a working Vulkan RDP
  renderer, so all four scenes were captured and compared.

## Baseline gates

All three gates pass at BASE. Verdicts as printed by the runs:

### `make test` — PASS (exit 0)

- lint: `python3 -m ruff check src tools tests` → `All checks passed!`
- vectors-check: `python3 tools/generate_vectors.py --check` → all four committed vector
  files unchanged:
  - `OK tests/vectors/instants.json: 99 lines unchanged`
  - `OK tests/vectors/model_outputs.json: 11567 lines unchanged`
  - `OK tests/vectors/site_crosscheck.json: 17737 lines unchanged`
  - `OK tests/vectors/sky_vectors.h: 2772 lines unchanged`
- pytest: `1926 passed, 11 skipped in 424.16s (0:07:04)`
- `make test-c` sky harness (`build/c/sky_harness`, argument-free):
  `checks 16787 failures 0`, `result PASS`. Worst-error table holds 28 quantities, all
  `failures 0`; the tightest band use is `jd` at `band_used 0.500`
  (absolute error 4.997e-07 against a 1.0e-06 band), then `planets.distance_au` at
  `0.167` and `lst_hours` at `0.111`. Worst-error table written to `build/worst_errors.txt`.
- `make test-c` render harness (`build/c/render_harness`, argument-free):
  `render harness checks 183 failures 0`, `result PASS`.

### `make cross` — PASS (exit 0)

Every `src/sky/` unit plus the generated `build/mips_stub.c` compiled with
`/opt/libdragon/bin/mips64-elf-gcc` and linked into `build/mips/mips_stub.elf`.
`/opt/libdragon/bin/mips64-elf-nm -u build/mips/mips_stub.elf` reports no undefined
symbol, so the linked ELF would run on the console.

### `make smoke` — PASS (exit 0)

ROM staged, built and booted in ares under Xvfb; each scene captured, cropped and
point-resized to 320x240, checked by `tools/check_screenshot.py`, and compared against
its committed reference with `compare -metric AE -fuzz 6%`. All four scenes are within
the `SMOKE_MAX_DIFF_PIXELS` ceiling of 1000 at AE 0:

| scene | lit pixels | non-black fraction | max luma | AE differing pixels | verdict |
| --- | --- | --- | --- | --- | --- |
| 0 | 3378 | 0.0972 | 248 | 0 | PASS (within ceiling 1000) |
| 1 | 2508 | 0.0603 | 248 | 0 | PASS (within ceiling 1000) |
| 2 | 2843 | 0.0735 | 243 | 0 | PASS (within ceiling 1000) |
| 3 | 2877 | 0.0903 | 248 | 0 | PASS (within ceiling 1000) |

No environment gap: ares produced a Vulkan RDP renderer and every capture was compared
against its reference. `build/smoke.png` remains scene 0's capture.

## Line counts

Measured before any deletion with the same command the after-count will use:

```
find tests -name "*.py" -o -name "*.c" | xargs wc -l | tail -1
```

Result at BASE:

```
  73113 total
```

This is the measured before count, not a quoted figure.

## Removed or replaced tests

None. This is the baseline captured before any deletion; no test was removed, replaced
or weakened in this bead.

## N64P-6 end-to-end gate fold (commit 469e9ba and follow-ups)

`tests/test_n64p6_end_to_end.py` (1031 lines) was deleted. Its checks were folded into
`tests/test_render_harness_c.py` and `tests/test_label_harness_c.py`:

**Moved to feature files:**
- `test_body_planet_names_are_accepted_by_planets_c` (render): checks that the five
  planet names the harness places (mercury, venus, mars, jupiter, saturn) are accepted
  by `src/sky/planets.c`'s `BODY_NAMES` table. This pins the contract that the harness
  asks the library for names the library carries.
- `test_body_instant_matches_the_harness_source` (render): anchors to
  `tests/c/render_main.c`'s `test_body_placement` function body and checks that the
  `sky_time_build` call within it uses `BODY_INSTANT` (2026-11-29 03:00 UTC). This
  catches drift if the body-placement clock moved.

**Already held by feature files:**
- Reserved readout rectangle as a label-cull row: `test_label_harness_c.py` has
  `test_reserved_rule_is_load_bearing`, `test_reserved_x_bound_is_load_bearing`,
  `test_reserved_y_bound_is_load_bearing` and `test_label_rows_cover_every_culling_rule`.

**Dropped per bead spec:**
- `rom/main.c` `g_bodies` catalog and stage-macro greps (their observable equivalents
  live in the ares log and the render harness rows).
- Startup stage-count tables.
- Cross-checks of `rom/main.c`'s six `SKY_*` defines against the spec.

The render and label harness tests now hold all the observable contracts the end-to-end
gate proved.

## Kept structural checks

The following are committed contract inputs and harness snapshots that the later
gardening beads must keep intact. None was regenerated to make a gate pass.

- `tests/vectors/` (four files), `tests/references/scene0..3.png` and
  `docs/MEASUREMENTS.md` — checksummed below; a later bead that changes any of them must
  record why, and `make smoke` / `make test` must still pass against them.
- The argument-free stdout of `build/c/sky_harness` and `build/c/render_harness`, with
  their per-section row counts, captured under `build/gardening_baseline/` (uncommitted
  scratch). The later argv-mode bead proves those two runs are unchanged by diffing its
  runs against these snapshots.

## Baseline checksums

`sha256sum` of the contract inputs, recorded in `build/gardening_baseline.sha256`
(uncommitted scratch) and quoted here:

```
89a7076e01ff06d8f3cd86ba417e1878f129bf2a94e2297d793436e845230e14  tests/vectors/instants.json
a4ab2850f6b7007d5e88d32065a13b09a02dc728fd60625efb244e4063b8a3cb  tests/vectors/model_outputs.json
47a8ec7a97c7f2a253231993b3c2f3de179d371d205735ae4b14c0911f251c81  tests/vectors/site_crosscheck.json
42cd40f8b96f166efad6017b0a9b0d4e21e1d3ad12f5595fdc27ee138f03ec16  tests/vectors/sky_vectors.h
4d7a8453deb97595e24acaafce0ddc08fbeca06cfeb19686d6cb1f5a40642192  tests/references/scene0.png
50a91806d5869755b8bc313eea6e2470031f19f6f68ebbec4191c7787aad9a19  tests/references/scene1.png
83377a78d4a244fc90fb058421da467f9cfe43f082cac8433a84b147f4ea6138  tests/references/scene2.png
0cdfbf672c3e6f87dc76f88af6e5b7f42d2f8d462bb5a3234186f12f7dfc17b2  tests/references/scene3.png
9076915cd2c079c9871736c6c9d9b2ba9a94a0018832a351b3db0203874b2f8e  docs/MEASUREMENTS.md
```

## Harness baseline snapshots

The exact argument-free stdout of the two `make test-c` binaries is captured under
`build/gardening_baseline/` (uncommitted scratch):

- `build/gardening_baseline/sky_harness.stdout` — 130 lines, `checks 16787 failures 0`,
  `result PASS`.
- `build/gardening_baseline/render_harness.stdout` — 600 lines,
  `render harness checks 183 failures 0`, `result PASS`.
- `build/gardening_baseline/section_row_counts.txt` — per-section row counts.
- `build/gardening_baseline/harness_stdout.sha256` — digests of the two snapshots:

```
9bf51ce5b8a8fdbd9904a598b3f9dffaffcca3c7465a48745070749cdd95cc08  sky_harness.stdout
048692a11c08da023cc5b281bf5af1740adb450379a2e8e33fcfe2d8143fcb93  render_harness.stdout
```

Per-section row counts (the argv-mode bead's unchanged-run fingerprint):

- `sky_harness`: section sub-check tallies `speed ladder checks 29 failures 0` and
  `jd-to-local checks 358 failures 0`; worst-error table 28 quantities; total
  `checks 16787 failures 0`.
- `render_harness`: 183 PASS rows across 27 sections — tint 17, tonight fixed 11,
  tonight dst 11, tonight day 11, rotation 11, title-safe 8, moon phase 8, label 8,
  horizon 8, fade 8, compass 8, zoom edge rows 7, luma order 7, fov edge 7, bodies 7,
  apply_view 7, zoom rows 6, zoom 6, magnitude 6, twilight 5, readout 4, fov span 3,
  fov direction 3, sidereal parity 2, cull 2, off-screen 1, centre 1; total
  `render harness checks 183 failures 0`.

Both snapshots were re-run argument-free after capture and diff clean against the
recorded files, so they reproduce the current runs.

## Removals — C source-rule, accuracy-doc and review-record gates (US-2)

The bead that deleted `tests/test_c_source_rules.py`, `tests/test_accuracy_doc.py`
and `tests/test_n64p13_review_record.py`, swept the cross-ticket artifact test out
of `tests/test_n64p12_final_acceptance.py` and inspected
`tests/test_n64p17_final_acceptance.py`. Each removal names the gate that now
covers the property, or records it as deleted and not observable (the recorded
decision, docs/DECISIONS.md N64P-18: no replacement source grep).

### `tests/test_c_source_rules.py` — deleted outright

No residual file-set or include-list check.

- No undefined symbols and no libdragon reach in the console link: covered by the
  real `make cross` run and its `mips64-elf-nm -u` ELF inspection, held by
  `tests/test_make_gate.py` (`test_cross_elf_leaves_no_symbol_undefined`,
  `test_cross_links_the_stub_elf_with_libm_and_no_undefined`).
- No stdio and no allocation in `src/sky/`: covered by the host harnesses
  compiling with `-std=c99 -Wall -Wextra -Werror -O2` and running against the
  committed vectors (`make test-c`, `tests/test_sky_harness_c.py`).
- Frozen file set, allowed-include list, wrapper seam, guard-mechanism,
  status-code and double-comment rules: deleted, not observable.

### `tests/test_accuracy_doc.py` — deleted outright

No doc-parsing replacement (PRD EPIC-1/US-2 keeps none).

- `docs/ACCURACY.md` table shape, measured-worst cells, omissions,
  porting-contract, formula-source and doubles-used-table checks: deleted, not
  observable; the document stays as prose.
- The committed-band-versus-worst-error comparison now lives in
  `tests/test_sky_harness_c.py` as a data comparison:
  `test_worst_table_covers_every_published_band_inside_its_band` holds the live
  run's table against the bands in `tests/vectors/sky_vectors.h`, and
  `test_make_test_c_builds_and_runs_the_harness` holds the same bands against the
  `build/worst_errors.txt` the real `make test-c` writes. A scratch perturbation
  of a band fails exactly that field
  (`test_a_tightened_band_fails_only_that_field_and_still_prints_the_table`), and
  a loosened band is reported as the loosened number.

### `tests/test_n64p13_review_record.py` — deleted outright

- Review-record shape, verdict tokens, triage tallies and wall-time fields in
  `docs/reviews/N64P-13-*`: deleted, not observable; the records stay as prose.
- Render and ROM constants at their spec values: covered by the render harness
  rows — FOV 90.0/67.5, size 1.0/3.0, cull 90, the guard band, the five-rung zoom
  count and the vmag 6.5 magnitude limit are pinned by
  `tests/test_render_starfield_c.py`, `tests/test_render_harness_c.py` and
  `tests/test_horizon_harness_c.py` (PRD US-2).
- The spec-record registration and digest checks: obsolete since the US-8 bead
  reduced `tests/test_spec_records.py` to parse-and-list — the file failed on
  those two tests before this deletion, so the suite was red without it.

### `tests/test_n64p12_final_acceptance.py::test_the_ticket_artifacts_agree_on_the_ladder` — swept out

The file's behavioural rung-oracle tests are intact; the module-level path
constants the swept test alone used (`README`, `PRD`, `ROM_MAKEFILE`,
`ROM_MAIN_C`, `PACK_CATALOG`) went with it.

- README/PRD/`rom/Makefile`/`rom/main.c` ladder agreement, the frame-time table's
  rung medians and the doc-stated vmag limit: deleted, not observable (doc-text
  matching).
- The compiled ladder's behaviour: held by the file's remaining rung-oracle tests
  (the walk, pan and basis rows judge the harness against the ladder table
  itself). Rung 0 = `STARFIELD_FOV_X_DEGREES` (90.0) and the five-rung count are
  pinned by `tests/test_render_starfield_c.py`; the packer's 6.5 cut by
  `tests/test_catalog_pack.py`.

### `tests/test_n64p17_final_acceptance.py` — inspected, nothing swept

Both of its tests replay the real `make smoke` recipe against stubbed emulator
tools and judge the run's own verdict lines; the file holds no review-verdict or
spec-copy identity check, so nothing was removed from it.

## Removals — N64P-9 frame-cost gate and its parity main (EPIC-3 / US-6)

The bead that deleted `tests/test_n64p9_frame_cost.py` and `tests/c/n64p9_cost_main.c`
confirmed the parity sweep the C main duplicated is already held by feature-named
gates, folded the main's one unique property -- the forward-component cull witness --
into the shared pipeline harness, and renamed the ares-log budget gate by feature.

### `tests/test_n64p9_frame_cost.py` — deleted outright

- The ares-log budget checks -- the `stage: frame timing:` tick budgets (781250 for
  60 fps, 1562500 for 30 fps) and the skip-when-no-emulator-ran rule -- now live in
  `tests/test_frame_cost.py`, which carries the budgets as its own named constants
  (`BUDGET_60FPS`, `BUDGET_30FPS`) and parses the log through `tests/oracle.py`.
  The renamed gate carries the stage timing parse and the tick budgets PRD EPIC-3
  names; the old file's further live-log checks (per-stage non-negativity,
  ticks-to-ms consistency, stage-window nesting, the once-per-second rate limit)
  were not ported -- EPIC-3 scopes the renamed file to the parse and the budgets.
  The idle cache-hit property those checks witnessed is held host-side by the
  view-cache mirror rows of `tests/test_catalog_render_pipeline.py`
  (`cache_idle_rebuilds`, `cache_reuse_identical`).
- The cached-versus-reference parity sweep (18 synthetic stars at the opening view
  and the views a pan walks it through, |dx|/|dy| <= 0.05 px): confirmed as already
  covered, not ported. `tests/test_render_starfield_c.py`'s PAIR_TOL_PX rows pair
  the two paths over the projection cases and over six pan views starting at the
  opening view (reaching the azimuth wrap and the altitude clamp), with a per-view
  far-hemisphere forward-cull witness whose zeroed records the same file asserts;
  `tests/c/pipeline_main.c`'s pair_pass pairs them over the packed catalog at four
  look directions. The cost main's exact 18-star coordinate set is not ported --
  the ticket's anti-pattern bars a second parity sweep -- but the covered property
  is the same: same 0.05 px band, same opening-and-pan view structure, same cull
  contract, same 18-star synthetic cardinality, plus the catalog-wide sweep the
  cost main never had. Consequence for later beads: that 18-star/pan-walk parity
  coverage now lives only in `tests/test_render_starfield_c.py`'s rows, so a change
  dropping those rows would silently lose the witness coverage.
- `test_cached_projection_does_no_per_star_trig`: replaced by
  `tests/test_render_starfield_c.py::test_the_cached_projection_function_body_is_trig_free`.
  `test_basis_build_holds_the_per_frame_trig`: replaced by
  `tests/test_render_starfield_c.py::test_the_basis_stores_the_two_fixed_half_field_tangents`.
- The rom/main.c greps (allow-listed tick APIs, the cached vector path) and the
  README/measurements table checks: deleted, not observable -- source- and doc-text
  matching is what the ticket removes (US-6: "No retained frame-cost test reads
  docs/specs/N64P-9-measurements.md or rom/main.c as text"); the documents stay as
  prose and the stage lines the tick APIs produce are parsed by
  `tests/test_frame_cost.py`.

### `tests/c/n64p9_cost_main.c` — deleted outright

- Its unique forward-cull witness -- a far-hemisphere star culled on the forward
  component, reported invisible with x and y exactly 0, no division taken -- is
  folded into `tests/c/pipeline_main.c`'s pair_pass as per-phase
  `pair_<phase>_witness_index` and `pair_<phase>_witness_forward` rows: the culled
  star deepest behind the tangent plane, the one a cull that never ran could least
  afford to leave zeroed, and -1 where a look direction culls nothing (the zenith).
  `tests/test_catalog_render_pipeline.py` asserts them: witness presence tracks the
  phase's culled count, the witness is a kept star at or below the forward-component
  cull band, and the zenith phase names none.
- Those rows are proven by the pipeline gate's own scratch build of
  `tests/c/pipeline_main.c` with the Makefile's HOST_CFLAGS
  (`-std=c99 -Wall -Wextra -Werror -O2`) against the staged packed catalog;
  `tests/c/pipeline_main.c` is not in C_HARNESS_SOURCES or RENDER_HARNESS_SOURCES,
  so no `make test-c` verdict is claimed for them. This is a stated narrowing of
  PRD US-4's blanket "Folded harness modes run under make test-c" claim to the two
  mains `make test-c` actually links and runs: `build/c/sky_harness` (tests/c/main.c
  against src/sky/) and `build/c/render_harness` (tests/c/render_main.c against
  src/render/starfield.c and the sky units).
- The parity rows bite: a scratch perturbation of `STARFIELD_CULL_FORWARD_EPSILON`
  (1e-6f -> -1e30f, disabling the cached path's cull) was run and reverted before
  commit; with it in place the pipeline harness reported 1405/1353/1351 mismatches
  at the opening, pushed and wrapped views (the zenith view culls nothing and stayed
  green), three `check FAIL` rows per culled phase and `result FAIL`. The committed
  tree is unperturbed.

## Observations recorded, not fixed here

- `tests/test_frame_cost.py`'s live gate is red against the
  `build/ares_stdout.log` left by the 2026-12-09T03:52Z `make smoke` run (scene 3,
  a run this bead did not start): its pan-frame totals 1777084..1844256 ticks sit
  over the 1562500 30 fps fallback. That is the same over-budget moving-frame class
  the README's N64P-12 section records as pre-existing and "reported rather than
  fixed" -- the deleted file's
  `test_emulator_log_pan_sequence_moves_the_view_within_the_30fps_fallback` is
  named there as one of the two pre-existing red gates. The budgets are pinned by
  the PRD, so the verdict belongs to the EPIC-5 gate-parity record, not to this
  bead; the log is a build artifact and was left untouched.
- README.md and docs/MEASUREMENTS.md still name `tests/test_n64p9_frame_cost.py`
  and `tests/c/n64p9_cost_main.c`. The review of this bead flagged them; they are
  not fixed here because `tests/test_readme.py` -- deleted by US-1's bead, not this
  one -- still pins the phrase "tests/test_n64p9_frame_cost.py" into README.md, so
  editing the README now would fail a gate this bead does not remove. The bead
  that deletes `tests/test_readme.py` owns the README sweep.

## Removals — tests/test_rom_source.py (EPIC-1 / US-1)

The bead that deleted `tests/test_rom_source.py` triaged its tests against the
observable sources the PRD names: the harness rows, the ares smoke log
(`tests/test_startup_stage_log.py`, `tests/test_frame_cost.py`), the committed scene
references through `tools/check_screenshot.py`, and the `make` dry runs. The bead text
says 68 tests; the file had grown to 119 `def test_` functions by this BASE
(`674d353`), and all 119 are triaged below. The file's `ROM_MAIN`, `STARFIELD_C/H`,
`SKY_HEADER`, `PRD`, `DRAGONFS_HEADER`, `DEBUG_HEADER` and `_libdragon_header`
machinery went with it.

One structural check is retained, and it was already provided elsewhere: the
`-DNDEBUG` absence, held by `tests/test_make_gate.py::test_rom_dry_run_never_defines_ndebug`
over `make -n -C rom` (its one-line reason comment states why only make can answer
it). The stale `rom/Makefile` comment now names that check instead of the deleted
file.

Two startup verdict values no feature file held were ported into
`tests/test_startup_stage_log.py`'s boot-block assertion -- the tinted-draw-table
line's `pairing_violations=0` with its `records` equal to the sky line's
`above_horizon`, and the disc-geometry line's `disc_violations=0` -- each with a
synthetic bite test, so the ROM's own startup self-checks on the finished draw table
stay observable through the log they print to. Everything else is either covered by
an existing observable source or recorded as deleted and not observable (the
recorded decision, docs/DECISIONS.md N64P-18: no replacement source grep).

One dependent file needed a repair the bead text did not name: `tests/test_n64p10_round_coloured_stars.py`
imported `RDPQ_RECT_HEADER` and `_rdpq_subpixel_drop_rule` -- the libdragon `rdpq_rect.h`
reader -- from the deleted file, to hold its star-colour harness's `SC_SUBPIXELS`/`SC_THIN`
constants and its primitive replay to the real subpixel drop rule. With the file gone that
import dangled (and ruff re-classified the unresolvable import, failing the lint gate), so
the reader is inlined into `tests/test_n64p10_round_coloured_stars.py` as its only remaining
consumer, unchanged in behaviour. The pending `fold-n64p10-colour-gate` bead deletes that
file outright, so the inlined reader goes with it; this repair only keeps the suite green in
the interim. No coverage was added or removed by the repair.

Shorthand used in the table: **render harness** = `tests/test_render_harness_c.py`
over `tests/c/render_main.c` rows; **starfield gate** = `tests/test_render_starfield_c.py`
over `tests/c/starfield_main.c`; **label gate** = `tests/test_label_harness_c.py`;
**pipeline gate** = `tests/test_catalog_render_pipeline.py` over `tests/c/pipeline_main.c`;
**horizon gate** = `tests/test_horizon_harness_c.py`; **startup gate** =
`tests/test_startup_stage_log.py`; **frame-cost gate** = `tests/test_frame_cost.py`;
**sky harness** = `tests/test_sky_harness_c.py` over `tests/c/main.c`; **make gate** =
`tests/test_make_gate.py`; **scene references** = `tests/references/scene0..3.png`
through `tools/check_screenshot.py`; **DFS-assets gate** = `tests/test_rom_dfs_assets.py`.

### Triage table

| test (line) | why removed | named replacement |
| --- | --- | --- |
| test_the_rom_opens_on_the_view_the_prd_names (196) | source pin on g_view's initializer | starfield gate's opening-view constants and pan-view rows; pipeline gate's opening-view projection |
| test_the_opening_view_comment_states_the_same_numbers (208) | comment-text pin | deleted, not observable |
| test_the_opening_view_is_inside_the_view_ranges_and_shows_the_horizon (218) | source pin on the initializer's ranges | starfield gate's pan-view range rows; the horizon-reach consequence in scene0's reference |
| test_every_dfs_init_call_checks_its_status_against_dfs_esuccess (236) | source pin on the dfs_init status check | startup gate: a failed dfs_init stops the ROM before any stage line, so the catalog line is the mount's evidence |
| test_the_dfs_status_check_matches_the_header_that_declares_it (254) | libdragon header-signature pin | deleted, not observable; the mount is evidenced by the startup gate's catalog line |
| test_the_rom_opens_the_emulator_debug_channel_the_header_declares (308) | header/API pin on debug_init_emulog | startup gate: the log's stage lines are the emulator channel's evidence |
| test_the_stage_debugf_lines_report_the_startup_counts (338) | source pin on the debugf call counts | startup gate: the ten stage lines in order with the catalog/label counts; the call-count structure deleted, not observable |
| test_no_body_sky_entry_point_runs_in_the_frame_loop (425) | source pin on call sites | render harness's bodies rows hold the placement; the call-site pin deleted, not observable |
| test_the_seven_body_markers_are_seven_distinct_sizes_and_colours (529) | source pin on the marker constants | scene references: the drawn markers; the distinctness pin deleted, not observable |
| test_the_body_screen_cache_is_projected_only_in_the_cached_refresh (595) | source pin on the cache tables | pipeline gate's idle-view-cache rows hold the cache behaviour host-side; the table/stamp pin deleted, not observable |
| test_the_body_cache_culls_the_bodies_below_the_horizon (650) | source pin on the horizon fold | scene references: a below-horizon body would add a marker the references do not carry; the fold pin deleted, not observable |
| test_draw_bodies_marks_each_visible_body_once_in_its_own_colour (702) | source pin on the draw stage | scene references: the drawn markers; the source pin deleted, not observable |
| test_the_moon_marker_is_a_phase_shaded_disc_drawn_from_the_lit_rows_helper (782) | source pin on the draw stage | render harness's moon-phase rows hold the lit-rows geometry; the drawn disc in the scene references |
| test_the_rom_build_does_not_define_ndebug (869) | kept -- the one retained structural check | make gate::test_rom_dry_run_never_defines_ndebug over make -n -C rom |
| test_n64_mk_console_flags_keep_debugf_live (887) | toolchain/header pin | deleted, not observable; the ROM-side absence is the kept make -n -C rom check |
| test_the_rom_draws_to_the_screen_the_projection_maps_onto (1071) | source pin on the screen defines | starfield gate's 320x240 screen constants; the scene references' 320x240 captures |
| test_the_display_setup_is_the_one_the_diagnosis_left_settled (1098) | header/API and settled-setup pin | scene references: the captured picture is what display_init produced; the parameter pin deleted, not observable |
| test_each_frame_reestablishes_fill_mode_before_the_star_primitives (1158) | RDP state-plumbing pin | deleted, not observable; the drawn stars sit in the scene references |
| test_the_text_layer_registers_the_builtin_font_in_the_slot_that_font_names (1228) | font-slot pin | deleted, not observable; the printed text sits in the scene references |
| test_the_panel_font_loads_into_its_own_slot_or_stops_the_rom_by_name (1258) | font-load/slot pin | DFS-assets gate stages the font; startup gate: a failed load stops the ROM before the stage lines; the slot pin deleted, not observable |
| test_no_star_primitive_is_thinner_than_the_pixel_the_rdp_would_drop (1398) | source pin on the primitives | starfield gate's magnitude rows hold the 1..3 px band; the drawn stars in the scene references; the clamp pin deleted, not observable |
| test_the_timing_line_is_gated_to_one_second_of_cpu_ticks (1697) | source pin on the gate | frame-cost gate parses the per-second timing lines; the gate structure deleted, not observable |
| test_the_measurement_window_is_anchored_at_the_frame_loop_not_at_boot (1743) | source-structure pin | deleted, not observable |
| test_the_rdp_stage_is_synchronised_only_on_the_measurement_frame (1785) | source-structure pin | deleted, not observable; the frame costs sit under the frame-cost gate's budgets |
| test_the_stage_ticks_come_from_the_n64sys_tick_api (1812) | API pin | deleted, not observable; the tick numbers the API produces are parsed by the frame-cost gate |
| test_the_tick_bookkeeping_is_file_scope_static (1861) | source-structure pin | deleted, not observable |
| test_the_timing_format_documents_every_stage_with_ticks_and_milliseconds (1875) | format-string pin | frame-cost gate's parser test over tests/oracle.py's parse_frame_timing; startup gate's shape gate |
| test_the_smoke_log_carries_the_documented_stage_timing_line (1892) | live-log check | startup gate::test_the_smoke_log_carries_the_frame_time_readout_in_the_documented_shape; frame-cost gate |
| test_the_smoke_log_reports_the_tinted_draw_table_as_paired (1934) | live-log verdict values no feature file held | ported into the startup gate's boot block: pairing_violations=0 and records == above_horizon, with a bite test |
| test_the_view_cache_is_a_file_scope_table_and_stamp (2000) | source-structure pin | deleted, not observable; the cache behaviour is held host-side by the pipeline gate's cache rows |
| test_the_view_cache_is_reused_only_when_the_stamped_view_is_unchanged (2032) | source pin on the stamp | pipeline gate's cache rows (replays the same night / rebuilds only when moved); the stamp pin deleted, not observable |
| test_the_frame_loop_projects_through_the_cache_before_it_draws (2101) | source-structure pin | deleted, not observable; the cache-hit cost sits under the frame-cost gate's budgets |
| test_draw_stars_draws_from_the_cache_and_projects_nothing (2138) | source-structure pin | deleted, not observable |
| test_the_rom_loads_and_validates_constellations_bin (2199) | source pin on the loader | startup gate: the labels line's constellation count is the load's evidence; DFS-assets gate stages the asset; the validation pins deleted, not observable |
| test_the_constellation_tables_are_static_with_a_cap_above_the_packed_count (2271) | source-structure pin | deleted, not observable; the packed count is held by tests/test_constellation_pack.py |
| test_the_rom_precesses_each_constellation_endpoint_once_at_startup (2335) | source pin on the precompute | scene references: the drawn stick figures; the precession call-site pin deleted, not observable |
| test_the_label_anchors_are_precomputed_once_at_startup (2483) | source pin on label_precompute | label gate's anchor rows (every committed star anchor is the unit vector of its star); the call-site pin deleted, not observable |
| test_the_label_anchors_are_projected_only_in_the_cached_refresh (2565) | source pin on the refresh | label gate's placement/culling rows; the cache pin deleted, not observable |
| test_draw_labels_walks_every_label_table_through_the_registered_font (2677) | source pin on the draw stage | label gate's rows over the committed table; the drawn labels in the scene references; the font pin deleted, not observable |
| test_no_label_printf_targets_the_reserved_rectangle (2727) | source pin on the printf | label gate's culling rows and the reserved-rule load-bearing tests; the printf pin deleted, not observable |
| test_label_rectangle_sits_above_the_baseline_it_is_printed_at (2770) | source pin on the rectangle | label gate's reserved-rectangle rows; the baseline pin deleted, not observable |
| test_the_label_tier_is_a_file_scope_static_that_opens_on_all_labels (2860) | source-structure pin | scene references: scene1 is the bodies-only tier; the static/cycle pin deleted, not observable |
| test_c_up_advances_one_tier_per_press_through_the_transition_api (2916) | button-edge source pin | deleted, not observable |
| test_draw_labels_walks_each_table_only_as_far_as_the_tier_allows (2972) | source pin on the gating | scene references: scene1 carries the bodies-only tier's labels; the gating pin deleted, not observable |
| test_the_tier_never_reaches_the_line_stage_and_the_two_toggles_stay_independent (3023) | control-flow pin | deleted, not observable |
| test_the_segment_screen_cache_is_a_file_scope_table_of_the_segment_cap (3106) | source-structure pin | deleted, not observable |
| test_the_segment_cache_reuses_the_star_view_stamp_and_validity (3136) | source-structure pin | deleted, not observable |
| test_view_cache_refresh_reprojects_the_whole_segment_table_once_per_moved_view (3156) | source pin on the refresh | render harness's zoom-edge rows hold the segment projection geometry; the cache pin deleted, not observable |
| test_only_the_cached_refresh_projects_segments (3210) | source-structure pin | deleted, not observable |
| test_the_line_colour_is_named_and_dimmer_than_the_faintest_star (3295) | source pin on the colour constants | scene references: the drawn lines; the constant pin deleted, not observable |
| test_the_line_quad_is_the_half_pixel_wide_quad_the_header_draws (3355) | source pin on the quad | scene references: the drawn 1 px lines; the quad pin deleted, not observable |
| test_the_line_stage_only_reaches_the_rdpq_triangle_rdpq_actually_has (3407) | libdragon API pin | deleted, not observable |
| test_draw_constellations_queues_only_cached_drawable_segments_in_guard_band (3460) | source pin on the queue | render harness's zoom-edge rows hold the guard-band/below-horizon/behind-view skips; the queue pin deleted, not observable |
| test_the_line_stage_sits_between_the_cache_and_the_star_fill_stage (3525) | source-structure pin | deleted, not observable |
| test_the_line_toggle_is_a_file_scope_static_that_opens_on (3578) | source-structure pin | lines-knob gate (tests/test_lines_knob.py) holds the LINES default; the static pin deleted, not observable |
| test_c_down_flips_the_flag_once_per_press_through_the_transition_api (3604) | button-edge source pin | deleted, not observable |
| test_the_toggle_is_not_part_of_the_stick_pan (3669) | control-flow pin | deleted, not observable |
| test_only_the_line_stage_is_gated_on_the_toggle (3702) | source-structure pin | deleted, not observable |
| test_the_toggle_is_written_from_the_button_api_joypad_h_declares (3762) | libdragon API pin | deleted, not observable |
| test_the_draw_table_carries_three_packed_channels_per_star (3796) | source-structure pin | deleted, not observable; the tinted channels are held by the render harness's tint rows |
| test_the_tint_comes_from_the_bv_of_the_star_it_tints (3822) | source pin on the bv copy | render harness's tint rows hold starfield_bv_to_rgb over the B-V range; the copy pin deleted, not observable |
| test_the_luma_order_pass_runs_over_the_tinted_records_once_at_startup (3854) | source pin on the pass | render harness's luma-order rows hold the pass; the startup-once pin deleted, not observable |
| test_the_write_back_returns_each_repair_to_the_record_it_was_tinted_for (3908) | source pin on the write-back | render harness's luma-order rows (a repaired record keeps its grey and moves only its channels); the write-back pin deleted, not observable |
| test_no_frame_tints_a_star_or_reorders_the_table (3950) | source-structure pin | deleted, not observable; the per-frame cost sits under the frame-cost gate's budgets |
| test_the_rom_holds_every_cached_tint_against_the_grey_it_was_tinted_from (3979) | live-log verdict values no feature file held | ported into the startup gate's boot block (pairing_violations=0); the render harness's tint rows hold the luma-vs-grey property |
| test_the_disc_strip_table_is_a_round_dot_no_row_of_which_the_rdp_drops (4101) | source pin on the strip table | scene references: the drawn disc stars; the table pin deleted, not observable |
| test_the_disc_lookup_holds_every_bigger_star_and_only_bigger_stars_to_a_table_entry (4234) | source pin on the lookup | scene references: the drawn discs; the lookup pin deleted, not observable |
| test_the_disc_geometry_report_is_startup_work_that_names_what_it_counted (4310) | live-log verdict values no feature file held | ported into the startup gate's boot block (disc_violations=0), with a bite test; the check-rules pin deleted, not observable |
| test_draw_stars_tints_each_star_from_its_own_rgb_once_before_its_primitives (4386) | source pin on the draw stage | render harness's tint rows; the drawn stars in the scene references; the ordering pin deleted, not observable |
| test_draw_stars_scales_the_star_channels_by_its_fade_factor_and_skips_the_vanished (4434) | source pin on the fade | render harness's fade rows hold starfield_star_fade; the scaling pin deleted, not observable |
| test_draw_stars_stacks_a_bigger_star_into_clamped_disc_strips (4562) | source pin on the disc path | scene references: the drawn discs; the stacking pin deleted, not observable |
| test_the_rom_resolves_the_time_source_once_at_boot_and_never_writes_the_clock (4715) | source pin on the resolution | startup gate: the time-source line is the resolution's evidence; the clock-write pins deleted, not observable |
| test_the_rtc_path_fills_g_time_through_the_library_jd_entry_points (4783) | source pin on the JD chain | tests/test_sky_time.py and the sky harness hold the library JD chain; the ROM-side pin deleted, not observable |
| test_the_frame_loop_prints_the_applied_instant_readout_the_prd_names (4841) | source pin on the readout | scene references carry the printed instant; render harness's title-safe and readout rows hold the text bounds and direction line; the format pin deleted, not observable |
| test_the_precompute_chain_is_one_function_called_at_startup_and_behind_the_dirty_flag (5043) | source pin on the chain | startup gate: the sky/bodies/labels/tint/disc/recompute lines in order are the chain's evidence; the call-site pin deleted, not observable |
| test_the_clock_poll_is_gated_by_the_sixty_frame_counter (5116) | source-structure pin | deleted, not observable |
| test_the_sky_stamp_dirty_flag_and_recompute_counter_drive_the_gate (5201) | source-structure pin | deleted, not observable; the recompute's evidence is the startup gate's sky-recomputed line |
| test_the_start_branch_opens_and_closes_the_set_time_screen_through_the_transition_api (5281) | control-flow pin | deleted, not observable |
| test_the_dpad_edits_the_cursor_field_while_the_set_time_screen_is_open (5322) | control-flow pin | deleted, not observable |
| test_the_set_time_state_is_file_scope_static (5371) | source-structure pin | deleted, not observable |
| test_the_set_time_screen_leaves_the_sky_unchanged_while_it_is_open (5405) | control-flow pin | deleted, not observable |
| test_the_c_toggles_are_inert_while_the_set_time_screen_is_open (5488) | control-flow pin | deleted, not observable |
| test_the_set_time_screen_shows_the_edited_fields_offset_and_dst (5517) | screen-content pin | deleted, not observable; the screen is not in any committed scene |
| test_the_z_branch_opens_and_closes_the_tonight_panel_without_disturbing_the_field (5637) | control-flow pin | deleted, not observable |
| test_the_a_branch_aims_the_view_through_starfield_view_aim_and_nothing_else (5733) | control-flow pin | starfield gate's aim rows (tests/c/starfield_main.c, judged by the fixture's exit-0 verdict) hold starfield_view_aim; the branch pin deleted, not observable |
| test_the_tonight_list_is_built_on_open_and_on_recompute_never_per_frame (5800) | source pin on the build sites | render harness's tonight rows hold starfield_tonight_build; the call-site pin deleted, not observable |
| test_the_tonight_panel_draws_the_cursor_row_and_the_empty_list_reason (5858) | screen-content pin | deleted, not observable; the panel is not in any committed scene |
| test_the_tonight_dpad_moves_the_cursor_and_pages_the_window (5946) | control-flow pin | deleted, not observable |
| test_the_start_z_and_a_branches_read_the_pressed_edge_joypad_h_declares (6040) | libdragon API pin | deleted, not observable |
| test_the_rtc_and_time_includes_are_confined_to_rom_main_c (6100) | include-placement pin | deleted, not observable |
| test_no_rtc_write_symbol_appears_in_any_rom_source (6128) | symbol pin | deleted, not observable |
| test_the_utc_offset_default_define_is_read_by_the_session_offset (6161) | source pin on the define | UTC-offset knob gate (tests/test_utc_offset_knob.py) holds the knob's default; the session-offset pin deleted, not observable |
| test_the_shoulder_ladder_steps_one_rung_per_press_and_resets_on_both (6225) | source pin on the branch | sky harness's speed-ladder rows hold the ladder; tests/test_time_speed_knob.py holds the knob; the branch pin deleted, not observable |
| test_the_live_time_reset_reanchors_to_the_boot_source_and_resumes_the_poll (6320) | control-flow pin | deleted, not observable |
| test_the_running_clock_statics_and_the_de421_bounds_are_file_scope (6401) | source-structure pin | deleted, not observable |
| test_the_running_advance_uses_the_boot_bounds_and_the_library_jd_chain (6486) | source pin on the advance | tests/test_sky_time.py and the sky harness hold skytime_advance_jd; the ROM-side pin deleted, not observable |
| test_the_clock_poll_is_suspended_while_the_ladder_runs_or_the_instant_is_scrubbed (6595) | control-flow pin | deleted, not observable |
| test_a_manual_ladder_step_marks_the_scrubbed_flag_and_the_reset_clears_it (6633) | control-flow pin | deleted, not observable |
| test_the_recompute_chain_records_the_sun_altitude_and_the_moon_phase_state (6665) | source pin on the recording | tests/test_sun.py and tests/test_moon.py (and their C harnesses) hold the quantities; the recording pin deleted, not observable |
| test_the_bright_limb_side_stores_the_values_starfield_reads_as_left_and_right (6771) | source pin on the ternary | render harness's moon-phase rows hold the left/right interpretation; the ternary pin deleted, not observable |
| test_the_frame_clears_with_the_twilight_colour_of_the_recomputed_sun_altitude (6840) | source pin on the clear | render harness's twilight rows hold the ramp; the background colour in the scene references; the clear pin deleted, not observable |
| test_the_running_frame_rotates_the_frozen_vectors_instead_of_recomputing_places (6953) | source pin on the rotation | render harness's rotation and sidereal-parity rows hold starfield_rotate_around_axis; starfield gate's rotation oracle; the freeze pin deleted, not observable |
| test_the_horizon_cache_is_a_file_scope_static_declared_before_main (7159) | source-structure pin | deleted, not observable |
| test_the_horizon_is_rebuilt_in_view_cache_refresh_under_the_stamp_guard (7176) | source pin on the rebuild | horizon gate's rows hold starfield_horizon_line; the cache pin deleted, not observable |
| test_the_frame_loop_never_calls_the_horizon_entry_point (7205) | source-structure pin | deleted, not observable |
| test_draw_horizon_queues_nothing_unless_the_cached_horizon_is_visible (7254) | source pin on the queue gate | horizon gate's visible-0 rows; the queue pin deleted, not observable |
| test_the_ground_fill_is_named_and_counts_as_black_under_the_smoke_checker (7311) | source pin on the constant | scene references' black-pixel counts (tools/check_screenshot.py); the constant pin deleted, not observable |
| test_the_horizon_line_is_the_n64p5_thin_quad_in_the_stars_line_band (7361) | source pin on the quad | horizon gate's rows hold the line geometry; the drawn horizon in scene3's reference; the quad pin deleted, not observable |
| test_the_compass_cache_is_a_file_scope_static_declared_before_main (7442) | source-structure pin | deleted, not observable |
| test_the_compass_table_is_rebuilt_in_view_cache_refresh_under_the_stamp_guard (7464) | source pin on the rebuild | render harness's compass rows hold starfield_compass_place; the cache pin deleted, not observable |
| test_draw_compass_labels_is_gated_on_the_horizon_and_prints_with_stars_font (7538) | source pin on the draw stage | render harness's compass rows hold the culling; the drawn compass in scene3's reference; the font pin deleted, not observable |
| test_the_compass_stage_sits_between_the_bodies_and_the_readout (7636) | source-structure pin | deleted, not observable |
| test_the_info_panel_toggle_is_a_hidden_by_default_file_scope_static (7666) | source-structure pin | deleted, not observable; the panel is hidden at boot, so no committed scene carries it |
| test_d_down_toggles_the_panel_only_in_the_sky_view_after_the_ladder_branch (7687) | control-flow pin | deleted, not observable |
| test_the_info_panel_prints_the_frame_time_and_direction_when_shown (7792) | source pin on the printfs | render harness's readout rows hold starfield_view_readout; the frame-time pin deleted, not observable |
| test_the_info_panel_baselines_are_derived_below_the_readouts_and_verified (7916) | source pin on the baselines | render harness's title-safe rows hold starfield_text_inside_bounds; the derivation pin deleted, not observable |
| test_the_zoom_branches_step_one_rung_per_press_through_the_transition_api (8009) | source pin on the branches | render harness's zoom rows hold starfield_zoom; tests/test_zoom_knob.py holds the knob; the branch pin deleted, not observable |
| test_the_zoom_rung_is_the_view_field_and_the_two_branches_are_its_only_step (8094) | source pin on the field | render harness's zoom rows; tests/test_zoom_knob.py; the field pin deleted, not observable |
| test_the_stick_pan_rate_is_scaled_by_the_views_field_of_view (8148) | source pin on the rate | render harness's zoom rows hold starfield_pan_scale at the rungs; the deadzone/rate pin deleted, not observable |

Tally: 119 tests triaged -- 1 kept (the `-DNDEBUG` absence, via the make gate), 3
ported into the startup gate's boot block (the tint-pairing and disc-geometry
verdict values, two properties over three tests), and 115 deleted: each either
covered by a named observable source above or recorded as deleted and not observable
(source-structure, control-flow, button-edge, API, comment and screen-content pins
with no observable). No removed assertion was replaced by a new source grep.

### Observations recorded, not fixed here

- `tests/test_simulated_pan.py`, `tests/test_lines_knob.py`, `tests/test_zoom_knob.py`,
  `tests/test_time_speed_knob.py`, `tests/test_utc_offset_knob.py` and
  `tests/test_smoke_scene_knob.py` still read `rom/main.c` and `rom/Makefile` as
  text. They are not on the PRD's delete list and no bead in this ticket owns them,
  so this bead left them; the bead text's "no retained test reads rom/main.c or
  src/render/*.c as text" is read here as scoped to this bead's triage outcome (the
  deleted file's coverage is not replaced by a source grep, and the ports read the
  log, not the source). A later bead or the final review should decide whether the
  knob files fold into their feature gates too.
- Several surviving files still name `tests/test_rom_source.py` in docstrings
  (`tests/test_catalog_render_pipeline.py`, the knob files, the `tests/test_n64p*.py`
  fold targets, `tests/test_smoke_gate_integration.py`): prose mentions, not imports
  or file reads, so the deletion breaks nothing. The fold beads that own those files
  sweep the mentions; the documents stay as prose per the ticket's decision.

## Removals — tests/test_readme.py (EPIC-1 / US-1)

The bead deleted `tests/test_readme.py` outright: 2,110 lines and 63 tests, every one
of them reading README.md (and docs/PLAN.md, docs/ACCURACY.md and
docs/specs/N64P-9-measurements.md) as text and matching wording, section headings,
layout tables, citations and numbers against the sources they describe -- the class
US-1 removes ("delete the wording, section and number-matching tests"). The file's
machinery went with it: `EXPECTED_MAKE_TARGETS`, `REQUIRED_PATHS`,
`REQUIRED_SECTIONS`, `C_API_ENTRIES`, `C_API_RANGES`, `REQUIRED_OMISSIONS`,
`REQUIRED_SOURCES`, `RUNNING_CLAIMS`, `SMOKE_CLAIMS`, `STARS_BIN_CLAIMS`/
`STARS_BIN_FIELDS`, `MAKE_TARGET_RE`, `README_MAKE_REF_RE`, `PYTEST_REF_RE`,
`TOL_NAME_RE`, `NUMBER_RE`, `PACK_CONST_RE`, `TWILIGHT_RGB_RE`, `CITED_SOURCE_RE`,
the table-header constants, and the pinned measurement rows
(`N64P8_MEASURED_ROWS`, `N64P11_MEASURED_ROWS` and the lines/star/zoom table parsers).

### The one surviving check: target existence

`tests/test_make_gate.py::test_every_target_the_readme_names_exists` is the keeper,
and it predates this deletion (added by `make-gate-order-and-flag-checks`), so no
move was needed: it probes every `` `make <target>` `` reference the README names
with `make -n <target> SHELL=/bin/true` (its one-line reason: only make proves a
target exists, and `SHELL=/bin/true` no-ops the `$(MAKE)` lines, so the `smoke`
probe never boots an emulator). The README names the eleven frozen gate targets --
`lint`, `lint-python`, `typecheck`, `vectors`, `vectors-check`, `test`, `test-c`,
`cross`, `rom`, `smoke`, `clean` -- so all eleven are probed, and a target removed
from the Makefile fails the probe with "No rule to make target".

The reverse direction -- every Makefile target named in the README -- was a wording
check and is deleted, not observable. The frozen gate-name list lives on as the make
gate's `GATE_TARGETS`/`HOST_GATE_TARGETS` tuples, which drive its flag, dry-run and
network checks, so a gate that silently disappeared from the Makefile still fails
those.

### The README sweep

With the wording gate gone, this bead swept the stale test-file references the
earlier deletions left behind -- the sweep the observation under the N64P-9 fold
section above assigns to this bead:

- `tests/test_n64p9_frame_cost.py` -> `tests/test_frame_cost.py` (five mentions in
  README.md, one in docs/MEASUREMENTS.md). The two red gate names the old file held
  are now named as the renamed file's
  `test_smoke_log_frame_totals_stay_inside_the_tick_budgets`. The 46,875-tick
  idle-cache bound sentence now reads "the former N64P-9 cost gate judged on": the
  renamed gate splits idle from pan runs on the `stage: simulated pan:` lines, and
  the stage-window check that judged the bound was not ported (the fold bead's
  record above). One deliberate mention survives as history -- the N64P-11 section's
  "the former `tests/test_n64p9_frame_cost.py`" -- beside the living file's name.
- The layout table's `n64p9_cost_main.c` clause is gone; the `pipeline_main.c`
  clause now names the folded parity and forward-cull witness.
- `tests/test_accuracy_doc.py` (deleted by the US-2 bead): the three README mentions
  now name the surviving checks -- the oracle re-check for the tolerance rows, and
  `tests/test_sky_harness_c.py` re-reading the C table against the committed bands
  in `tests/vectors/sky_vectors.h` -- and the doubles-table sync clause is dropped
  (deleted, not observable, per US-2's "keep no doc-parsing replacement").
- `tests/test_make_gate_smoke.py` (merged into `tests/test_make_gate.py` by the
  merge bead): docs/MEASUREMENTS.md now says the make gate replays the gate's
  above-ceiling verdict against the Makefile's ceiling -- the merged file reads the
  ceiling and replays the verdict; it does not pin the value as text.

Shorthand used in the table: **make gate** = `tests/test_make_gate.py`;
**frame-cost gate** = `tests/test_frame_cost.py`; **starfield gate** =
`tests/test_render_starfield_c.py`; **sky harness** =
`tests/test_sky_harness_c.py`; **packer gate** = `tests/test_catalog_pack.py`;
**startup gate** = `tests/test_startup_stage_log.py`; **scene references** =
`tests/references/scene0..3.png` through `tools/check_screenshot.py`.

### Triage table

| test (line) | why removed | named replacement |
| --- | --- | --- |
| test_readme_documents_every_make_target (242) | wording pin: every Makefile target named in the README | deleted, not observable; the reverse direction is the make gate's existence keeper |
| test_readme_expected_target_names_are_the_makefile_targets (249) | EXPECTED_MAKE_TARGETS list pinned to the Makefile text | deleted; the frozen gate names live on as the make gate's GATE_TARGETS tuples |
| test_readme_names_no_make_target_that_does_not_exist (256) | README target refs matched against the Makefile text | make gate::test_every_target_the_readme_names_exists -- the surviving keeper, a make -n existence probe |
| test_readme_links_the_plan_and_the_accuracy_doc (262) | link-text pin | deleted, not observable |
| test_readme_has_the_sections_a_later_ticket_needs (268) | heading-text pin | deleted, not observable |
| test_readme_maps_every_model_module (273) | layout-table pin | deleted, not observable; the module set is exercised by the Python suite's own imports |
| test_readme_maps_the_supporting_directories (279) | layout-table pin | deleted, not observable |
| test_readme_documents_running_the_rom (297) | running-section wording claims | the "smoke is not a prerequisite of test" half is held by the make gate's test-target dry run (make -n test never reaches ares, Xvfb or the MIPS build); the wording half deleted, not observable |
| test_readme_no_longer_claims_that_no_emulator_runs_here (310) | stale-wording check | deleted, not observable |
| test_plan_doc_makes_the_emulator_gate_a_done_gate (333) | docs/PLAN.md wording pin | deleted, not observable |
| test_readme_documents_the_stars_bin_format (356) | format-section wording pin | deleted, not observable; the format is held by the packer gate's pack/unpack rows |
| test_readme_stars_bin_numbers_are_the_packer_constants (362) | README numbers matched against the packer's constants | deleted, not observable; the constants are held by the packer gate itself |
| test_readme_stars_bin_fields_are_the_rom_record_fields (373) | README fields matched against struct star_entry | deleted, not observable; the record fields are held by the packer gate's record rows |
| test_readme_maps_every_c_unit_and_harness (384) | layout-table pin | deleted, not observable; every src/sky unit is compiled by make test-c and make cross |
| test_readme_documents_the_c_api_and_its_ranges (392) | C-API section wording and range pins | deleted, not observable; the entry points are held by the make gate's cross-ELF symbol check and the host harnesses |
| test_readme_c_api_names_no_entry_point_the_header_lacks (401) | header grep | deleted, not observable; the same make gate symbol check holds the entry points against the linked library |
| test_readme_links_the_doubles_used_table_instead_of_repeating_it (407) | link-text and duplication pin | deleted, not observable |
| test_readme_c_worst_errors_quote_the_measured_c_table (414) | README numbers matched against docs/ACCURACY.md | deleted, not observable; the measured C table is held by the sky harness against the committed bands |
| test_readme_documents_a_single_file_pytest_invocation (423) | README pytest refs matched against the test files | deleted, not observable |
| test_readme_accuracy_summary_quotes_measured_numbers_only (435) | README numbers matched against docs/ACCURACY.md | deleted, not observable; the measured numbers are held by the oracle gates' recorded-worst-error checks |
| test_readme_tolerance_names_exist_in_the_tests (443) | README tolerance names matched against the test sources | deleted, not observable; the TOL_* constants live in the tests that use them |
| test_readme_states_the_ignored_effects (453) | wording pin | deleted, not observable |
| test_readme_states_the_formula_sources (459) | wording pin | deleted, not observable |
| test_readme_reports_frame_time_with_the_lines_on_and_off (505) | README table pin | deleted, not observable; the 60/30 fps budget verdicts are held by the frame-cost gate over build/ares_stdout.log |
| test_readme_lines_on_total_costs_more_ticks_than_lines_off (534) | README table pin | deleted, not observable; the LINES knob is held by tests/test_lines_knob.py |
| test_readme_compares_the_lines_on_total_with_the_60fps_budget (545) | README numbers matched against the budget | deleted, not observable; the budget verdicts are held by the frame-cost gate |
| test_readme_lines_rows_are_mirrored_in_the_measurements_file (574) | docs-mirroring pin | deleted, not observable |
| test_readme_documents_the_star_colour_mapping_and_its_sources (768) | wording and citation pins | deleted, not observable; the mapping is held by the starfield gate's rows |
| test_readme_names_what_it_changed_and_what_it_kept_from_the_prd (797) | README-prose pin about the PRD departure | deleted, not observable |
| test_readme_cites_only_sources_the_render_layer_itself_names (813) | citation-text pin | deleted, not observable |
| test_readme_star_boost_limits_and_luma_weights_are_the_render_layers (833) | README numbers matched against the #defines | deleted, not observable; the render-layer constants stay pinned by the starfield and render harness rows |
| test_readme_star_disc_shapes_are_the_rom_disc_table (855) | README table matched against g_star_disc_geometry | deleted, not observable; the drawn discs sit in the scene references and the disc primitive is held by the starfield gate |
| test_readme_star_disc_reach_is_the_size_cap_the_render_layer_has (899) | README reach claim computed from the source | deleted, not observable; the starfield gate's magnitude rows hold the 1..3 px size band |
| test_readme_star_tick_table_is_measured_and_within_its_own_budgets (932) | README table pin | deleted, not observable; the budget verdicts are held by the frame-cost gate |
| test_readme_star_tick_overrun_is_stated_not_hidden (958) | README prose pin | deleted, not observable; the overrun class is recorded in this file and the frame-cost gate reads the live log |
| test_readme_star_ticks_are_read_against_the_lines_on_baseline (980) | docs-mirroring pin | deleted, not observable |
| test_readme_star_hue_counts_clear_the_screenshot_checker_minima (1003) | README counts matched against the checker minima | deleted, not observable; the hue minima are held by tools/check_screenshot.py's classification and tests/test_screenshot_checker.py, and the measured pictures are the scene references |
| test_readme_star_section_names_the_blank_bv_records_the_packer_makes (1039) | README census matched against a fresh packer run | deleted, not observable; the packer's blank-BV-to-NaN behaviour is held by the packer gate |
| test_readme_no_longer_claims_that_the_rom_leaves_bv_unused (1059) | stale-wording check | deleted, not observable |
| test_readme_names_the_time_source_rules_the_rom_implements (1128) | README wording matched against rom/main.c | deleted, not observable; the time-source stage line is held by the startup gate over the ares log |
| test_readme_names_the_utc_offset_knob_the_makefile_has (1153) | README wording matched against rom/Makefile | tests/test_utc_offset_knob.py holds the knob's CFLAGS, stamp and override behaviour |
| test_readme_documents_the_start_z_a_controls (1179) | README wording matched against the joypad branches | deleted, not observable; a headless gate cannot press the pad |
| test_readme_records_the_smoke_shift_as_a_measured_decision (1192) | README Decision prose and table pins | deleted, not observable; the picture properties are held by the scene references through tools/check_screenshot.py |
| test_readme_status_records_real_time_and_the_recompute_departure (1242) | status-section prose pin | deleted, not observable |
| test_readme_documents_the_speed_ladder_and_the_live_time_reset (1332) | README wording matched against src/sky/time.c and rom/main.c | deleted, not observable; the four rungs and the clamped advance are held by tests/test_sky_time.py's speed rows |
| test_readme_names_the_twilight_rung_colours_and_the_faint_first_fade (1360) | README wording matched against the rung constants | deleted, not observable; the ramp colours are held by the starfield gate's twilight rows and the class decisions by tests/test_twilight.py |
| test_readme_names_the_moon_phase_drawing_rule (1389) | README wording matched against rom/main.c | deleted, not observable; the lit-rows geometry is held by tests/test_sky_moon_c.py and tests/test_moon.py |
| test_readme_names_the_time_speed_knob_the_makefile_has (1406) | README wording matched against rom/Makefile | tests/test_time_speed_knob.py holds the knob's CFLAGS, stamp and rung behaviour |
| test_readme_reports_the_per_rung_frame_times (1422) | README table pin | deleted, not observable; the stage-line parse and the 60/30 fps budgets are held by the frame-cost gate |
| test_readme_states_the_156250_tick_budget_result (1456) | README prose pin | deleted, not observable; the 156,250 added-work result is N64P-8's recorded measurement history, and the frame-cost gate parses the added_ticks field |
| test_readme_per_rung_numbers_are_the_measured_stage_timing_rows (1486) | README table pinned to the logged runs | deleted, not observable; the stage lines are held by the frame-cost gate over build/ares_stdout.log |
| test_readme_records_the_n64p8_smoke_pixel_shift_decisions (1521) | README Decision prose pins | deleted, not observable; the pictures are the scene references through tools/check_screenshot.py |
| test_readme_n64p11_frame_rows_are_the_measured_ones (1633) | README table pinned to the logged runs | deleted, not observable; the frame-cost gate holds the stage-line parse |
| test_readme_n64p11_panel_shown_costs_more_than_hidden (1676) | README table pin | deleted, not observable; the panel cost is measurement history, recorded in docs/MEASUREMENTS.md |
| test_readme_n64p11_section_names_the_budget_gates_and_conditions (1696) | README prose pin | deleted, not observable |
| test_readme_n64p11_font_provenance_is_the_builds (1721) | README wording matched against the staging recipe | deleted, not observable; the font build is held by tests/test_rom_dfs_assets.py |
| test_readme_n64p11_run_record_is_mirrored_in_the_measurements_file (1746) | docs-mirroring pin | deleted, not observable |
| test_readme_d_down_control_points_at_the_panel_frame_time (1793) | README prose pin | deleted, not observable |
| test_readme_zoom_extreme_rows_are_the_measured_ones (1897) | README table pinned to the logged runs | deleted, not observable; the frame-cost gate holds the stage-line parse |
| test_readme_zoom_fov_column_is_the_ladder (1951) | README wording matched against the FOV ladder | deleted, not observable; the five rungs are held by tests/test_zoom_knob.py |
| test_readme_zoom_relation_narrow_rung_is_cheaper_and_not_redder (1973) | README table pin | deleted, not observable; measurement history |
| test_readme_zoom_section_names_the_runs_conditions_and_capture_decision (2012) | README prose pin -- the one that pinned the stale test_n64p9_frame_cost.py phrase | deleted, not observable; this bead's README sweep removes the stale phrase it pinned |
| test_readme_documents_the_zoom_controls_and_the_per_rung_magnitude_limit (2052) | README wording pin | deleted, not observable; the zoom controls and the ZOOM_STEP knob are held by tests/test_zoom_knob.py |

Tally: 63 tests triaged -- 1 kept (target existence, via the make gate's
pre-existing README keeper), and 62 deleted: each either covered by a named
observable source above or recorded as deleted and not observable (heading, link,
layout-table, stale-wording, docs-mirroring and prose pins with no observable). No
removed assertion was replaced by a new source grep.

### Observations recorded, not fixed here

- `docs/PLAN.md` (the accuracy paragraph) and `tests/test_ticket_c_integration.py`
  (the `test_accuracy_doc_c_table_is_the_table_the_run_printed` name and its
  docstring) still name `tests/test_accuracy_doc.py`, deleted by the US-2 bead.
  The review of this bead flagged them; they are not swept here because the sweep
  the observation under the N64P-9 fold section assigned to this bead covers
  README.md and docs/MEASUREMENTS.md, and the test file's mention is a name and
  docstring on a behavioural test that reads docs/ACCURACY.md and the live
  `make test-c` run, not the deleted file -- renaming it is an identity change for
  the bead that owns that file, per the pattern above. The PLAN.md sentence's
  second clause ("the tests that produced its numbers re-measure them on every
  run") still holds; its first clause names the deleted gate. Resolved for the
  test file by the US-5 fold below: `tests/test_ticket_c_integration.py` is
  deleted there, and its mention went with it; the `docs/PLAN.md` mention stays.

## Removals — tests/test_n64p5_end_to_end.py (EPIC-2 / US-3)

The bead that deleted `tests/test_n64p5_end_to_end.py` (1,240 lines, 16 tests) diffed its
checks against the four feature files the ticket names -- `tests/test_constellation_pack.py`,
`tests/test_catalog_pack.py`, `tests/test_constellation_clip.py` and
`tests/test_catalog_render_pipeline.py` -- and moved only the checks no feature file held.
Three checks were ported (below); the rest were duplicates of assertions the feature files
already make, or the source-/doc-greps, out-of-repository comparisons and cross-ticket
bookkeeping the ticket removes. The file's out-of-repository imports (`ASSET_DIR`, the
staged d3-celestial asset, and `N64P9_GATE_DIR`, the restored N64P-9 gate source) and its
module-level machinery (`ROM_MAIN`, `STARFIELD_H/C`, the README stage-table parsers,
`_function_body`, the star-report parser) went with it, so no retained test imports a path
outside the repository.

Shorthand used in the table: **packer gate** = `tests/test_constellation_pack.py`;
**clip gate** = `tests/test_constellation_clip.py`; **catalog packer gate** =
`tests/test_catalog_pack.py`; **frame-cost gate** = `tests/test_frame_cost.py`;
**lines-knob gate** = `tests/test_lines_knob.py`; **scene references** =
`tests/references/scene0..3.png` through `tools/check_screenshot.py`.

### The three ported checks and their destinations

- The packed-bytes-in-`rom/build/rom.dfs` search (old test at line 443) is now
  `tests/test_constellation_pack.py::test_make_rom_ships_the_packed_bytes_inside_the_filesystem_image`:
  after `make rom` the staged `rom/filesystem/constellations.bin` must be the packer's own
  blob byte for byte, the DragonFS image must carry those bytes exactly once and no second
  `N64C` asset, and `rom/rom.z64` must exist. It reuses the DFS-assets gate's `_make` and
  `NEEDS_TOOLCHAIN` build helpers (imported, not copied) and skips without the toolchain,
  as the old test did.
- The lying record count from `test_every_lie_in_the_header_is_refused_by_the_unpacker`
  (old test at line 274) is now a case inside
  `tests/test_constellation_pack.py::test_unpack_constellations_rejects_a_truncated_body`:
  a header whose count promises 999,999 segments over a body that never grew is refused by
  `unpack_constellations` with the same named error as a cut body. The other seven lies
  that old test listed (magic, version, record size, reserved flags, truncated, padded,
  header-only) were already refused-by-name tests in the packer gate.
- The tampered-header refusal at the clip link (`test_the_clip_harness_refuses_the_same_lies_instead_of_projecting_them`,
  old test at line 309) is now shipped-blob cases inside
  `tests/test_constellation_clip.py::test_harness_rejects_a_file_whose_header_lies`: the
  harness must exit nonzero with `result FAIL` and a named failed check on a copy of the
  shipped blob whose magic is flipped, whose version is 2, or whose record count lies --
  staged through the file's own `_stage` helper. The synthetic wrong-magic, lying-count and
  header-only cases the test already held stay, and the version lie is new to that file.
- The bead's required-test wording "the clip harness over the shipped packed bytes rejects
  a flipped endpoint" is recorded here as a **deviation, not met as worded**, because the
  rejection it names does not exist and the deleted file never asserted it either: its
  tamper cases flipped the header's magic, version and record count, never an endpoint.
  A probe over the shipped blob -- flipping dec1's high byte, setting dec1 to NaN or
  +Inf, setting ra2 to 1e30, zeroing the last record -- exits every variant 0 with
  `result PASS`, the affected segment moving between buckets: the harness's refusal
  contract is the header alone, and a garbage endpoint is what the whole-segment rule is
  for -- the segment is skipped with four zero coordinates and never drawn, which is the
  "never drawn as garbage" the PRD holds. The covering property is asserted over the
  shipped blob by the clip gate's `test_skipped_segments_carry_four_zero_coordinates`
  and `test_no_drawn_segment_has_a_culled_or_below_horizon_endpoint` rows (and by the
  harness's own drawn-endpoint and skipped-not-zeroed invariants, which fail the run if
  garbage is ever drawn); a test demanding a nonzero exit on an endpoint flip would
  assert a refusal the harness does not have, so none was added.

### Triage table

| test (line) | why removed | named replacement |
| --- | --- | --- |
| test_the_committed_figures_pack_into_the_format_the_rom_names (216) | loader-constant greps of rom/main.c (magic, version, record size, header size, reserved flags, record cap) -- the bead text deletes them | the format contract's packer side is held by the packer gate (header fields, size-matches-count, count-derived-from-file rows); the ROM-side cap pin deleted, not observable; the ROM's load is evidenced by the startup gate's labels line (precedent: the test_rom_source.py triage above) |
| test_packing_the_same_figures_twice_gives_the_same_bytes_and_the_drift_gate_holds (251) | duplicate | packer gate: test_packing_the_committed_geojson_twice_gives_identical_bytes, test_check_accepts_a_freshly_packed_file, test_check_detects_drift |
| test_every_lie_in_the_header_is_refused_by_the_unpacker (274) | seven of the eight lies duplicate packer-gate refusal tests; the lying record count is unique | ported into the packer gate's test_unpack_constellations_rejects_a_truncated_body (above); the rest held by the packer gate's rejects-bad-magic / unsupported-version / foreign-record-size / reserved-flags / trailing-bytes / truncated-body / short-or-empty-blob tests |
| test_the_clip_harness_refuses_the_same_lies_instead_of_projecting_them (309) | the version lie and the shipped-bytes basis are unique; the magic and count lies duplicate the clip gate's synthetic cases | ported into the clip gate's test_harness_rejects_a_file_whose_header_lies (above) |
| test_the_clip_draws_only_records_the_packer_recorded_and_never_garbage (348) | duplicate -- the clip behaviour over the shipped bytes the feature file already holds | clip gate: test_harness_compiles_and_runs (PASS, drawn and skipped both positive, one segment line per drawn record), test_drawn_plus_skipped_is_the_record_count (drawn+skipped == total, the three skip reasons summing to skipped), test_every_bucket_matches_the_python_reference, test_drawn_segments_and_their_endpoints_match_the_reference (drawn indices are packed records), test_no_drawn_segment_has_a_culled_or_below_horizon_endpoint (the guard band) |
| test_one_packed_endpoint_projects_to_one_screen_position_whenever_a_segment_uses_it (411) | duplicate -- shared-vertex projection consistency | the clip gate judges every drawn endpoint against the coordinate-pure double oracle (test_drawn_segments_and_their_endpoints_match_the_reference), so two segments sharing a vertex cannot drift apart without disagreeing with the reference; the harness's cached-vs-starfield_project rows (cached_mismatches, max_dx/max_dy <= 0.05 px) hold the cached path to the same oracle |
| test_make_rom_ships_the_packed_bytes_inside_the_filesystem_image (443) | unique | ported into the packer gate (above) |
| test_the_line_style_is_one_contract_across_the_render_layer_and_the_rom (472) | source pins on rom/main.c and src/render (line colour, 1 px half width, quad structure, guard-band bounds) -- EPIC-1 removes source greps | the drawn 1 px lines sit in the scene references; the guard band and segment geometry are held by the starfield gate's rows (precedent: the test_rom_source.py triage above) |
| test_cdown_and_the_build_knob_drive_the_one_line_flag (543) | rom/main.c frame-loop pins and the rom/Makefile LINES-knob grep -- the bead text deletes them | the LINES default is held by the lines-knob gate (tests/test_lines_knob.py); the C-down press edge and the token-order pin deleted, not observable |
| test_the_round_disc_shape_is_one_contract_across_the_render_layer_the_rom_and_readme (636) | source pins on rom/main.c's disc table, starfield.c's size range and README's disc table | the drawn discs sit in the scene references; the disc primitive and the 1..3 px size band are held by the starfield gate's rows (precedent: the test_rom_source.py triage above) |
| test_the_rom_tints_each_star_with_the_render_mapping_of_its_own_packed_bv (788) | source pins on rom/main.c, starfield.h/c and README's B-V span | starfield_bv_to_rgb over the B-V range is held by the render harness's tint rows; the blank-BV NaN sentinel is held by the catalog packer gate's B-V tests; the drawn tinted stars sit in the scene references (precedent: the test_rom_source.py triage above) |
| test_readme_reports_the_lines_on_and_off_frame_time_against_both_budgets (978) | README stage-table checks -- the bead text deletes them | the 60/30 fps budget verdicts are held by the frame-cost gate over build/ares_stdout.log (precedent: the test_readme.py triage above) |
| test_the_shipped_figures_are_the_staged_source_byte_for_byte (1094) | imports the out-of-repository ASSET_DIR; data/README.md provenance greps | the byte-for-byte comparison against the off-host staged source is not observable in-repo (out-of-repo paths are the ticket's anti-pattern); the provenance wording deleted, not observable |
| test_the_gate_the_lines_build_on_is_restored_byte_identically (1115) | imports the out-of-repository N64P9_GATE_DIR; README naming greps | the restored-gate byte identity is not observable in-repo; the N64P-9 gate's behaviour is held by the frame-cost gate (EPIC-3); the README naming deleted, not observable |
| test_the_ticket_is_recorded_in_the_spec_index_and_named_in_the_readme (1130) | cross-ticket spec-index and README policing -- the bead text deletes them | spec-index membership is held by tests/test_spec_records.py's parse-and-list (US-8); the README wording deleted, not observable |
| test_readme_star_report_holds_against_this_tickets_budgets_and_gate (1172) | README star-report table checks and N64P-10 cross-ticket policing -- the bead text deletes them | the hue-count minima are held by tools/check_screenshot.py's classification and tests/test_screenshot_checker.py over the scene references; the tick budgets are held by the frame-cost gate (precedent: the test_readme.py triage above) |

Tally: 16 tests triaged -- 3 ported (the rom.dfs search, the lying record count, the
tampered shipped-blob refusal), 3 duplicates (the determinism/drift gate, the clip
behaviour over the shipped bytes, the shared-vertex projection), and 10 deleted: each
either covered by a named observable source above or recorded as deleted and not
observable (loader-constant, LINES-knob, README stage-table, disc, tint, spec-policing
and out-of-repo pins). No removed assertion was replaced by a new source grep.

## argv-mode dispatch in the two Makefile-linked mains

The two harness mains `make test-c` links and runs -- `tests/c/main.c` (into
`build/c/sky_harness`) and `tests/c/render_main.c` (into `build/c/render_harness`) --
are now `int main(int argc, char **argv)` with mode dispatch in the style of
`tests/c/final_acceptance_main.c`: with no argv each main prints exactly its fixed
sections as before, and with a recognised mode argv it prints only that mode's rows
in the existing row format, then the harness's checks tally and its `result
PASS|FAIL` line. An unknown mode names itself on stderr (`harness: unknown mode <m>`
/ `render harness: unknown mode <m>`) and exits 1, each main's failure status. No
Makefile variable, target or recipe changed: the modes land in source sets those
targets already compile.

### Which mains gained modes

- **`tests/c/main.c` (sky_harness), nine modes.** Six vector modes, one committed
  -field family of `run_instant` each: `time` (jd, gmst_hours, lst_hours), `stars`,
  `sun`, `twilight` (twilight.sun_altitude_degrees and the twilight class), `moon`,
  `planets`. Three section modes: `kepler` (the Kepler diagnostics), `speed` (the
  speed-ladder rows) and `jdlocal` (the JD-to-local readout rows). `run_instant`
  grew a field mask; the fixed run passes `FIELD_ALL`, so its checks run in the
  original order. A mode run prints no header, no other section and no
  worst-error report -- a partial table must not overwrite `build/worst_errors.txt`.
- **`tests/c/render_main.c` (render_harness), twenty-four modes**, one per fixed
  section and named for it: `centre`, `fov-span`, `zoom-ladder`, `zoom-rows`,
  `zoom-edge`, `cull`, `off-screen`, `magnitude`, `tint`, `bv-oracle`, `luma-order`,
  `apply-view`, `bodies`, `labels`, `tonight`, `rotation`, `sidereal-parity`,
  `twilight`, `fade`, `moon`, `title-safe`, `horizon`, `compass`, `readout`. Each
  mode calls its section's test function and nothing else.

### How the mode rows are run

The feature pytest files invoke the `make test-c` binaries with the mode argv:
`tests/test_render_harness_c.py` runs `build/c/render_harness <mode>` -- the binary
`make test-c` links -- over all 24 modes plus an unknown mode, asserting each mode
prints exactly its documented check group's rows and that the 24 counters sum to the
documented check set (183); `tests/test_sky_harness_c.py` runs the same source set
(it builds it in its own temporary directory, the file's existing pattern, so its
worst-error copy stays its own) over the nine modes plus an unknown mode, asserting
the nine counters sum to the fixed run's total. `make test-c` itself still runs both
binaries argument-free. The scratch-built feature mains (`tests/c/time_main.c`,
`utc_main.c`, `twilight_main.c`, `moon_main.c`, `pipeline_main.c`) keep their argv
conventions untouched and stay scratch-built by their own pytest files.

### The argument-free contract is unchanged

Both mains' argument-free stdout was captured before the change and diffed after
it: byte-identical, with the baseline-gate snapshot's counts -- sky_harness
`checks 16787 failures 0` (speed ladder `29`, jd-to-local `358`, 28-quantity
worst-error table), render_harness `render harness checks 183 failures 0` across
its 27 sections. The mode runs partition those totals exactly: the nine sky modes
sum to `16787` and the 24 render modes to `183`, so no mode drops or duplicates a
comparison, and every row a mode prints is an ordered row of the argument-free run
(`tests/test_sky_harness_c.py::test_the_modes_partition_the_fixed_runs_checks`,
`tests/test_render_harness_c.py::test_the_render_modes_partition_the_documented_check_set`,
and the per-mode row-shape tests beside them). A scratch header with the `jd` band
broken fails the `time` mode and leaves the `moon` mode green
(`test_a_vector_mode_fails_when_its_committed_field_breaks`), so the vector modes
are not vacuous. The one docstring the change touched: `tests/test_render_starfield_c.py`'s
B-V fixture now says render_main.c takes an optional mode argv and that the fixture
itself runs it argument-free, as before.

## Removals — tests/test_n64p7_end_to_end.py (EPIC-2 / US-3)

The bead that deleted `tests/test_n64p7_end_to_end.py` (1,132 lines, 8 tests) diffed its
checks against the feature files the ticket names -- `tests/test_sky_utc_c.py`,
`tests/test_localtime.py`, `tests/test_render_harness_c.py` and the ticket's own
`tests/test_n64p7_final_acceptance.py` -- and moved only the checks no feature file held.
Two checks were ported (below); the rest were duplicates of assertions the feature files
already make, or the rom/main.c source-structure greps EPIC-1 removes. The file's
module-level machinery (`ROM_MAIN`, the Makefile variable parsers, the PRD contract
parser, the star-table and body-table parsers, the tracer template) went with it, so no
retained test reads rom/main.c or the specs YAML as a source of truth.

Shorthand used in the table: **utc gate** = `tests/test_sky_utc_c.py`; **localtime
gate** = `tests/test_localtime.py`; **final acceptance** = `tests/test_n64p7_final_acceptance.py`;
**render gate** = `tests/test_render_harness_c.py`.

### The two ported checks and their destinations

- The fallback-instant trace (old test at line 672) is now
  `tests/test_sky_utc_c.py::test_the_fallback_instant_traces_to_the_committed_localtime_row_whose_jd_is_the_n64p3_reference`:
  the fixed instant is read out of the committed vectors -- `tests/vectors/instants.json`'s
  `reference_instant` and `sky_vectors.h`'s `SKY_REFERENCE_INSTANT`, which must agree --
  traced as a Beacon wall reading at the committed base offset, held to be a committed row
  of the local-time family the utc harness walks (standard side, at the base offset
  itself), and that row's JD held to the N64P-3 reference JD carried by both
  `model_outputs.json` and the header's own `SKY_INSTANTS` row, inside the band the header
  commits. The old test read the instant and the session offset out of rom/main.c's
  `SKY_*` defines; the port reads them out of the committed vectors instead, per the bead.
- The computed half (old test at line 732) is now
  `tests/test_sky_utc_c.py::test_the_two_entry_points_reproduce_the_n64p3_reference_jd_from_the_committed_fallback_row`:
  a tracer built from the committed local-time row's own literals -- the fallback instant
  as a Beacon local reading at the committed base offset -- is linked against
  `src/sky/localtime.c` and run, and the two `src/sky/sky.h` entry points answer with the
  base offset exactly and the JD inside the committed band of the N64P-3 reference. The
  old tracer's literals came from rom/main.c's defines; the port's come from the committed
  family row. The Python side of the same chain is anchored in
  `tests/test_localtime.py::test_the_n64p7_fallback_reading_converts_to_the_reference_instant`:
  the fallback reading 2026-11-28 22:00 is standard-side, and `jd_from_local` of it at
  -5.0 lands exactly on the reference instant 2026-11-29T03:00:00Z.

### Triage table

| test (line) | why removed | named replacement |
| --- | --- | --- |
| test_the_fallback_defines_and_the_session_offset_are_the_inputs_the_library_contract_states (606) | source pins on rom/main.c's `SKY_*` defines, `SKY_UTC_OFFSET_DEFAULT`, `time_source_boot` body and sky.h's contract prose -- EPIC-1 removes source greps | the two entry points' contract is exercised by the utc harness build (`tests/c/utc_main.c` calls both by name; a missing or renamed declaration fails the build) and by the ported fallback trace above |
| test_the_fallback_instant_traces_to_the_committed_localtime_row_whose_jd_is_the_n64p3_reference (672) | unique | ported into the utc gate (above), expressed through the committed vectors instead of rom/main.c defines |
| test_the_two_new_entry_points_reproduce_the_n64p3_reference_jd_from_the_fallback_defines (732) | unique computed half | ported into the utc gate (above) with the committed row's literals, plus the localtime gate's Python-side anchor (above) |
| test_the_utc_harness_walks_the_same_family_through_the_same_two_entry_points (766) | duplicate plus a source pin | the harness-output half (OK line, zero offset/DST mismatches, worst JD inside the band) is held by the utc gate's test_the_offset_family_is_exact_with_zero_mismatches and test_every_committed_local_pair_converts_within_the_band; the utc_main.c helper-name grep deleted, not observable (the build is the check) |
| test_the_tonight_capacity_gate_and_star_cap_are_one_contract_across_the_chain_files (818) | source pins on the PRD's numbers against starfield.h/c, render_main.c and rom/main.c -- EPIC-1 removes source greps | the tonight list contract (capacity, ten-degree gate, ten-row star cap, compass points) is held by the final acceptance's tonight sweep and the render harness's own tonight checks |
| test_the_helper_names_are_one_contract_across_the_rom_the_two_headers_and_the_utc_harness (908) | identifier sweep over five files -- source pin | the helper names are exercised by the builds: utc_main.c and render_main.c call them, and a rename breaks the build |
| test_the_render_harness_tonight_rows_hold_the_header_contract_at_the_rom_fallback_instant (984) | duplicate | the final acceptance's test_the_tonight_sweep_holds_the_list_contract_at_every_instant holds the same contract at nine instants including the ROM's fixed fallback instant (2026-11-29 03:00 UTC), plus test_the_tonight_entries_sit_where_the_python_sky_model_puts_them for the Moon/planet placements; the harness-instant-literal and body-label-order pins deleted, not observable |
| test_the_rom_holds_the_tonight_list_the_header_declares_and_builds_it_at_g_time (1082) | source pins on rom/main.c's g_tonight_list and starfield.h's struct fields -- EPIC-1 removes source greps | the tonight list's observable behaviour is held by the final acceptance's sweep and the render harness's tonight checks; the struct contract is exercised by the build (render_main.c includes starfield.h and uses the structs) |

Tally: 8 tests triaged -- 2 ported (the fallback-instant trace and its computed half,
plus the Python-side anchor in the localtime gate), 1 duplicate (the utc harness walk),
and 5 deleted: each either covered by a named observable source above or recorded as
deleted and not observable (rom/main.c define and structure pins, the helper-name sweep,
the harness-instant and body-label pins). No removed assertion was replaced by a new
source grep.

The bead's required-test wording -- "Utc harness rows built from the committed local-time
family reproduce the N64P-3 reference JD within the committed 1e-6-day band" -- is met by
the two ported utc-gate tests: the data-level tie holds the committed family row (the one
the utc harness walks) to the reference JD inside the band, and the tracer reproduces the
same JD through the two C entry points on the committed row's literals.

One stale reference was updated: `tests/test_n64p7_final_acceptance.py`'s module docstring
named `tests/test_rom_source.py` and `tests/test_n64p7_end_to_end.py` as the holders of
the console-only behaviour; both files are now deleted, and the docstring names the ares
log (`tests/test_startup_stage_log.py`) and `make smoke` instead.

## Removals — tests/test_n64p7_final_acceptance.py (EPIC-2 / US-4)

The bead that deleted `tests/test_n64p7_final_acceptance.py` (1,005 lines, 8 tests) kept
`tests/c/final_acceptance_main.c` (the ticket does not delete it) and moved its session
build into `tests/oracle.py` as the shared helper for that main: `build_final_acceptance_harness()`
compiles the eight portable units plus the emitter warning-free, `run_final_acceptance_mode()`
runs one workload and asserts the closing `final acceptance OK` line, and the
`final_acceptance_harness` session fixture caches the executable at module level, so the
session pays for one build however many feature gates inherit the modes.  The shared row
regexes (`LOCALTIME_ROW_RE`, `TONIGHT_ROW_RE`, `TONIGHT_ENTRY_ROW_RE`), the nine swept
instants (`TONIGHT_SWEEP_NIGHT_INSTANTS`, `TONIGHT_SWEEP_DAY_INSTANTS`) and the localtime
workload (`localtime_sweep_readings()`) live there too; the wrap regex stays local to the
localtime gate and the chain and offs regexes local to the utc gate, each used in one file
only.  Every behavioural assertion then got a named home before the file was deleted; the
file's three source-grep helpers were deleted with their numbers restated as named
constants (below).

Shorthand used in the table: **localtime gate** = `tests/test_localtime.py`; **utc gate** =
`tests/test_sky_utc_c.py`; **render gate** = `tests/test_render_harness_c.py`; **twilight
gate** = `tests/test_sky_twilight_c.py`.

### Triage table

| test (line) | destination | what moved |
| --- | --- | --- |
| test_the_localtime_sweep_matches_the_python_reference_across_the_whole_rule_range (575) | localtime gate as test_the_localtime_sweep_matches_the_python_rule | the whole sweep: 1,326 readings, applied offsets exact, JDs inside the committed `localtime.jd_tolerance_days` band against `localtime.jd_from_local`, read-back rows, 2025/2031 standard-side rows, the DST-side floor and the transition-day coverage.  The chain line it also printed is judged once, in the utc gate (below); no JD assertion is made twice. |
| test_the_wrap_sweep_matches_independent_calendar_arithmetic (640) | localtime gate, same name | the whole sweep plus its reference (`_wrap_cases`, `_PINNED_WRAP_ROWS`, `_step_reference`, `_wrapped_year`, `_days_in_month`, `_WRAP_FIELD_INDICES`, local `WRAP_ROW_RE`): five fields against independent `datetime`/`calendar` arithmetic, the pinned documented rows, all five fields seen. |
| test_the_offset_step_sweep_clamps_in_whole_hours_to_the_civil_range (683) | utc gate, same name | the whole sweep plus `_OFFSET_CASES` and `_offset_reference`: whole hours kept whole, clamped to UTC-12..UTC+14, both clamp ends witnessed. |
| test_the_tonight_sweep_holds_the_list_contract_at_every_instant (719) | render gate, same name | the whole sweep at the nine instants: count inside the capacity, strictly-above-gate altitudes, descending order, no body twice, star entries at most the cap, compass direction re-derived from the header's bucketing rule, non-empty builds carrying no reason, the scenario rows' Sun side, and the four-per-instant anti-vacuity floor.  The PRD's three numbers are restated as named constants (`TONIGHT_LIST_CAPACITY` 16, `TONIGHT_ALTITUDE_GATE_DEGREES` 10.0, `TONIGHT_STAR_ROW_CAP` 10) instead of read from the sources; star entries are counted as the entries whose name is not one of the six committed body labels.  The per-name membership assertion is the one deleted check, with the named replacement below. |
| test_the_tonight_entries_sit_where_the_python_sky_model_puts_them (822) | render gate, same name | the whole sweep: every Moon and planet entry inside the committed `moon.*`/`planets.*` bands of model_outputs.json, azimuth the short way round through the gate's existing `_azimuth_gap_degrees` oracle, the Moon-appearance, all-five-planets and twenty-banded-entries floors.  The label-to-catalog pairs are restated as `TONIGHT_PLANET_CATALOGS` instead of read from starfield.c's planet table. |
| test_the_sun_under_the_reason_contract_matches_the_python_model (894) | twilight gate, same name | the whole sweep: the emitter's Sun altitude at the nine instants inside the committed `sun.altitude_degrees` band (5e-3 degrees) against `twilight.sun_altitude` -- the number the empty-build reason branches on. |
| test_the_fallback_chain_links_the_local_conversion_to_the_built_instant (923) | utc gate, same name | the whole chain: the emitter's `chain` row (jd_utc, jd_local, jd_built) one instant inside the committed band, on the N64P-3 reference JD, with the reading standard-side and the Python conversion of it and of the instant landing on the chain's JD.  The pasted FALLBACK_* literals are replaced by the gate's existing `_reference_instant()`, `_traced_local_reading()`, `_reference_jd()` and `_localtime_block()` helpers, which read the instant and the base offset out of the committed vectors. |
| test_the_harness_refuses_an_unknown_mode_and_a_malformed_row (981) | split across the three gates that now drive the modes | the unknown-mode argv is asserted in the localtime gate (`test_the_harness_refuses_an_unknown_mode_and_a_bad_workload`), with a non-integer field and a size mismatch on the localtime and wrap modes; the utc gate adds `test_the_offsetstep_mode_refuses_a_malformed_row_and_a_size_mismatch` for the offsetstep mode; the render gate adds `test_the_tonight_mode_refuses_a_malformed_row_and_a_size_mismatch` for the tonight mode.  Each refusal asserts exit 2 *and* that stderr names the problem ("unknown mode", "malformed", "mismatch"), the wording the bead's test list asks for; the original asserted the exit code alone. |

### The deleted source-grep halves and their named replacements

- `_starfield_capacity()` (575-era read of `STARFIELD_TONIGHT_CAPACITY` from
  `src/render/starfield.h`) and `_tonight_gate_and_star_rows()` (read of the altitude gate
  and star-row cap from `src/render/starfield.c`): deleted.  The PRD's three numbers are
  restated as named constants in the render gate (`TONIGHT_LIST_CAPACITY`,
  `TONIGHT_ALTITUDE_GATE_DEGREES`, `TONIGHT_STAR_ROW_CAP`), the way that file already
  restates the screen centre and the size bounds, so a silently changed constant still
  cannot walk through the sweep unchallenged; the C-side twin of each number is held by
  `tests/c/render_main.c`'s own tonight rows, which restate the 10.0f gate and the 10-entry
  star cap as the rules the bead documents.
- `_committed_tonight_names()` (read of the Moon literal, the planet table and the generated
  star name table from `src/render/starfield.c`): deleted.  The six body labels are restated
  as `TONIGHT_BODY_LABELS` and the five label-to-catalog pairs as `TONIGHT_PLANET_CATALOGS`
  in the render gate.  The per-name committed-membership assertion (`name in allowed`) is
  the one swept assertion without a Python home: its named replacement is
  `tests/c/render_main.c`'s own check "every name is a committed body or star name", held at
  the harness's three committed instants -- the ROM fallback instant among them.  The
  builder may only draw names from the committed planet table and the generated star name
  table, sets that do not depend on the instant, so those three instants witness the
  contract at every instant.
- No removed assertion was replaced by a new source grep, and the emitter itself is
  unchanged: the deleted file was its only builder, and the shared oracle helper builds the
  identical set of translation units with the identical flags.

### The bead's "against the C rows" clause

The bead's description puts the DST-transition localtime sweep "into tests/test_localtime.py
against the calendar/datetime reference and into tests/test_sky_utc_c.py against the C
rows", while its acceptance criteria place the sweep in tests/test_localtime.py and its
anti-patterns forbid duplicating the localtime oracle arithmetic a second time in the C
side.  Resolution: the full sweep, judged against the Python reference, lives in the
localtime gate; the utc gate -- the file that owns the committed band and the C
session-offset conversions -- takes the localtime mode's chain row (the fallback instant
against the N64P-3 reference JD), the offset-step clamp sweep and the offsetstep refusals.
The C rows the sweep prints are judged exactly once, in the file named for them.

### Verification

The four gates were run together after the last home existed and before the file was
deleted: `python3 -m pytest -q tests/test_localtime.py tests/test_sky_utc_c.py
tests/test_render_harness_c.py tests/test_sky_twilight_c.py` → 333 passed.  The deleted
file's own 8 tests passed one last time before `git rm`.  `make test` runs the whole
`tests/` directory, so the deletion needs no Makefile change.

Two stale references were updated: `tests/c/final_acceptance_main.c`'s header comment named
the deleted file as the workload source and now names the feature gates and the shared
build; `README.md`'s `tests/c/` table row named the deleted file as the emitter's feeder and
now names the gates.  `docs/specs/N64P-18-prd.yaml` names the file in its deletion scope --
a historical record of the ticket's scope, left as written.

## Removals — tests/test_n64p8_final_acceptance.py (N64P-8 fold)

The N64P-8 final acceptance gate -- `tests/test_n64p8_final_acceptance.py` and its emitter
`tests/c/n64p8_final_main.c` -- is deleted.  Its time-side half (the ladder, advance,
readout, round-trip and both flow sweeps) had already been folded into the feature files
and the `tests/c/main.c` argv modes by the earlier fold commits; this bead folds the
render-side half -- the rotate, parity, phase and moon lit-rows emitters -- into
`tests/c/render_main.c` as four more argv modes, gives the remaining oracles their homes,
and deletes the gate.  No check the gate held is lost: every row format is unchanged, so
the oracles keep their parse shape, and the argument-free runs of both harness mains are
byte-identical to their baselines (render_harness `checks 183 failures 0`, verified after
the emitter modes landed).

### The emitter modes in tests/c/render_main.c

Four workload-driven modes join the 24 fixed section modes, each printing one row per
input in the deleted emitter's exact format, the C-side invariants checked through a
`mode_check` tally like `tests/c/main.c`'s emitters, and a malformed workload or a size
mismatch naming the mode and problem on stderr and exiting 2:

- `rotate <n>` then n groups of nine numbers (vector n/e/u, axis n/e/u, angle degrees) --
  `rot i=... n=... e=... u=... len=...` rows;
- `parity <n>` then n groups of ten numbers (ra, dec, six calendar ints, sidereal delta
  hours) -- `par i=... fn=... ... du=...` rows, the frozen-vector-plus-rotation path
  against the direct horizon conversion;
- `phase <n>` then n groups of six calendar ints -- `ph i=... f=... sun_ra=... sun_dec=...
  moon_ra=... moon_dec=...` rows through the C sky chain;
- `moon-rows <n>` then n groups of three numbers (fraction, bright side, radius) -- one
  `mn i=... count=... area=... r=...` summary row per input followed by its `ms i=...
  row=... x0=... x1=...` span rows.

**Naming decision:** the mode is `moon-rows`, not `moon`.  The name `moon` is already
taken in `tests/c/render_main.c` by the fixed-section mode `moon` (`test_moon_phase`),
which `tests/test_render_harness_c.py::MODE_CHECK_GROUPS` asserts over all 24 modes; the
emitter mode prints the lit-row mn/ms rows of `starfield_moon_lit_rows`, hence `moon-rows`.
The unknown-mode refusal keeps the harness's own convention: stderr plus exit 1.

### Triage table — the gate's 11 tests

| Deleted test | Home |
| --- | --- |
| `test_the_ladder_sweep_matches_the_clamp_and_carries_the_tickets_steps` | `tests/test_time_speed_knob.py::test_the_folded_ladder_sweep_matches_the_clamp_over_every_index` (earlier fold commit) |
| `test_the_advance_sweep_matches_the_clamped_arithmetic_and_the_de421_bounds` | `tests/test_sky_time.py::test_the_folded_advance_sweep_matches_the_clamped_arithmetic_and_the_de421_bounds` (earlier fold commit) |
| `test_the_readout_sweep_matches_the_independent_split_and_decide_rule` | `tests/test_sky_utc_c.py::test_the_folded_readout_sweep_matches_the_independent_rule` (earlier fold commit) |
| `test_the_noon_round_trip_survives_the_local_to_jd_and_back_chain` | `tests/test_sky_utc_c.py::test_the_folded_noon_round_trip_survives_the_chain` (earlier fold commit) |
| `test_the_daylight_flow_walks_the_class_ladder_and_fades_faint_first` | `tests/test_twilight.py::test_the_folded_daylight_flow_walks_the_class_ladder_and_fades_faint_first` (earlier fold commit) |
| `test_the_clamped_flow_sticks_at_the_2050_bound_and_keeps_computing` | `tests/test_twilight.py::test_the_folded_clamped_flow_sticks_at_the_2050_bound_and_keeps_computing` (earlier fold commit) |
| `test_the_rotation_rows_match_the_double_rodrigues_oracle` | `tests/test_render_starfield_c.py::test_the_folded_rotation_rows_match_the_double_rodrigues_oracle` |
| `test_the_parity_chain_rotates_the_frozen_vector_to_where_the_sky_puts_it` | `tests/test_render_starfield_c.py::test_the_folded_parity_chain_rotates_the_frozen_vector_to_where_the_sky_puts_it` |
| `test_the_phase_chain_matches_the_python_moon_at_the_committed_instants` | `tests/test_sky_moon_c.py::test_the_phase_chain_matches_the_python_moon_at_the_committed_instants` |
| `test_the_moon_rows_at_the_phase_state_hold_the_area_side_and_span_contract` | `tests/test_render_starfield_c.py::test_the_folded_moon_rows_at_the_phase_state_hold_the_area_side_and_span_contract` |
| `test_the_harness_refuses_an_unknown_mode_and_malformed_rows` | split: the unknown mode by `tests/test_render_harness_c.py::test_unknown_render_mode_names_itself_on_stderr_and_exits_one` (exit 1, the harness convention, where the deleted emitter exited 2); the ladder refusals by `tests/test_time_speed_knob.py::test_the_ladder_mode_refuses_a_malformed_row_and_a_size_mismatch`; the flow refusals by `tests/test_twilight.py::test_the_flow_mode_refuses_a_malformed_workload`; the four new emitter modes gained their own malformed-and-mismatch refusal tests beside their oracles |

### Placement decisions

- **The rotation oracle reuses `_oracle_rotate`.**  The deleted gate's rotation oracle
  evaluated Rodrigues in the (north, east, up) storage order with the componentwise cross
  at the positive angle; `tests/test_render_starfield_c.py` already holds the fixed rotate
  rows against `_oracle_rotate`, the right-handed frame at the negated angle.  The two
  formulations were checked to agree exactly (worst componentwise difference 0.0) over the
  folded workload before the reuse, so the folded test imports no second formula and the
  bands (`TOL_ROTATE_COMPONENT` 1e-5, `TOL_ROTATE_NORM` 1e-6) are the fixed rows' own.
- **The moon-rows oracle lives in `tests/test_render_starfield_c.py`, not
  `tests/test_moon.py`.**  The fold plan first aimed it at the moon model's Python gate;
  it landed beside the fixed moonarea/moonspan/moonphase cases instead, because that file
  owns `starfield_moon_lit_rows` -- the code under test -- and already commits the marker
  radius (`MOON_ROW_RADIUS_PX`), the area band (`MOON_AREA_TOL`), the three phase instants
  (`MOON_PHASE_INSTANTS`, `MOON_INSTANT_ORDER`) and the side derivation
  (`_moon_phase_side`, `_moon_phase_oracle`), while `tests/test_moon.py`'s docstring scopes
  it to `skymodel.moon` and it builds no C harness.  The ported test keeps the gate's
  contract band for band, including the full-end skip of the side check (at fraction 1 the
  disc shows no limb, so the side is meaningless there).
- **The phase test imports its committed constants.**  `tests/test_sky_moon_c.py` imports
  `MOON_PHASE_INSTANTS`, `MOON_INSTANT_ORDER` and `_moon_phase_side` from
  `tests/test_render_starfield_c.py` -- the single committed source of the three instants
  -- and keeps only the places-variant of the side derivation local, so no oracle is
  restated.  Its harness builder, runner and the render gate's are the same import, built
  once per session into its own temporary directory.
- **The phase mode's workload carries the instants, the moon-rows mode's carries
  fractions.**  The deleted moon-rows test read its fractions and sides from the C phase
  rows but judged them against the Python model anyway; the ported test feeds the Python
  phase state straight in, which is the same contract with one less hop.

### Verification

The six new render-side tests, the two phase tests and the two refusal tests were run
where they were written and pass; the argument-free `render_harness` still prints
`render harness checks 183 failures 0` / `result PASS`, byte-identical to the baseline
snapshot above, and the four emitter modes were smoke-run with valid, malformed and
short workloads (exit 0, 2, 2).  The full gates were run after the deletion:
`make test-c` → both harnesses `result PASS`; `make test` → lint, vectors-check and
`1519 passed, 1 skipped`; `make typecheck` → clean; `make smoke` → all four scenes
AE 0 against their references.

### Observation: the frame-cost gate reads a log the suite itself rewrites

`tests/test_frame_cost.py` judges whatever `build/ares_stdout.log` the last smoke run
left, and `tests/test_simulated_pan.py` runs `make smoke SIMULATED_PAN_FRAMES=N` and
rewrites that log with its pan run (its docstring says the overwrite is deliberate).
On a loaded host the pan run's frames can sit over the 30 fps tick budget, so a
`make test` that follows one whose pan test ran late can fail the frame-cost gate on
a log the suite itself wrote -- seen twice in this worktree (pan frames at 1.77-1.84M
ticks against the 1,562,500 budget, once during the N64P-8 fold and again during the
N64P-11 fold) and cleared by re-running `make smoke` and the suite; the ROM was
untouched throughout (the only rom/ change since the baseline snapshot is a comment in
rom/Makefile).  Not fixed here: it is the suite's own
ordering, outside this bead's scope, and the gate's skip rules do not cover a slow
-but-real log.

Two stale references were updated: `tests/c/main.c`'s two comments named the deleted
emitter as the format source and now say the folded emitter is since deleted;
`README.md`'s `tests/c/` table row named the deleted pair as the N64P-8 sweep and now
names the folded modes and their feature homes.  `docs/specs/N64P-18-prd.yaml` names both
files in its deletion scope -- a historical record of the ticket's scope, left as written.

## Removals — tests/test_n64p11_final_acceptance.py (N64P-11 fold)

The N64P-11 final acceptance gate -- `tests/test_n64p11_final_acceptance.py` and its
emitter `tests/c/n64p11_final_main.c` -- is deleted.  This bead folds its two emitter
modes into `tests/c/render_main.c` as two more argv modes, gives the workload, the
oracles and the four gate tests their homes in the two feature files that own the code
under test, and deletes the gate.  No check the gate held is lost: every row format is
unchanged -- the folded modes' 930 data rows (93 `fin`, 744 `cmp`, 93 `rdo`) over the
93-view workload are byte-identical to the deleted emitter's, and its `guard` rows match
at both witness views -- and the argument-free run of `render_harness` is unchanged
(600 stdout lines, `render harness checks 183 failures 0`, `result PASS`, empty stderr).

### The emitter modes in tests/c/render_main.c

Two workload-driven modes join the fixed section modes and the N64P-8 fold's four, each
printing the deleted emitter's exact rows, the C-side contract rules checked through a
`mode_check` tally, and a malformed workload or a size mismatch naming the mode and
problem on stderr and exiting 2:

- `sweep <n>` then n pairs of floats (azimuth altitude) -- per view one
  `fin view=... az=... alt=... x0=... y0=... x1=... y1=... visible=...` row of
  `starfield_horizon_line`, eight `cmp view=... b=... chars=... ax=... ay=... av=...
  x=... y=... visible=...` rows of `starfield_compass_place` over their
  `starfield_project_vector` anchors (bucket order 0..7, the names and character counts
  from `starfield_compass_direction`, no second table in the harness), and one
  `rdo view=... az=... alt=... text=...` row of `starfield_view_readout`; the mode's
  views carry no rung of their own (a zero-initialised `struct star_view`), so
  `starfield_fov_degrees` answers the rung-0 field every fixed section projects
  through;
- `guard <az> <alt>` -- one `guard small_untouched=... exact=...` row: a buffer one
  byte short of `STARFIELD_READOUT_MAX_BYTES` pre-filled with 'x' must be left
  untouched, not one byte of it, and a buffer of exactly the maximum receives the full
  line.

The C side holds the two rules the rows must never break -- no printed coordinate a NaN
or an infinity, and a not-visible horizon or placement leaving its coordinates at 0 --
through the tally; the comparison against the double oracles is the pytest side's, as in
the N64P-8 fold.  The two modes are not added to `MODE_CHECK_GROUPS`: like the N64P-8
emitters their check counts are dynamic, and the 24 fixed modes still partition the
documented check set.  The unknown-mode refusal keeps the harness's own convention:
stderr plus exit 1.

### Triage table — the gate's 4 tests

| Deleted test | Home |
| --- | --- |
| `test_the_sweep_rows_match_the_double_oracle` | split by stage: the fin half by `tests/test_horizon_harness_c.py::test_the_folded_sweep_horizon_rows_match_the_double_oracle` (with the anti-vacuity floors fin_strict >= 60, fin_visible >= 50, fin_invisible >= 10); the cmp half by `tests/test_render_harness_c.py::test_the_folded_sweep_compass_rows_match_the_double_oracle` (with cmp_strict >= 400, cmp_asymptote >= 10, cmp_visible >= 20); the rdo half by `tests/test_render_harness_c.py::test_the_folded_sweep_readout_rows_are_the_exact_direction_lines` |
| `test_the_cross_stage_invariants_hold_for_every_view` | split: the horizon line's own levelness and frame span by `tests/test_horizon_harness_c.py::test_the_folded_sweep_horizon_lines_are_level_and_span_the_frame`; the label-side invariants -- no label where the horizon is not visible, the baseline one glyph height above the printed line and its own anchor, the column within the line's span, the title-safe box and the reserved rectangle -- by `tests/test_render_harness_c.py::test_the_folded_sweep_cross_stage_invariants_hold_for_every_view` |
| `test_the_ticket_example_and_the_witness_views_hold` | split: the `fin_visible` half of the witness table by `tests/test_horizon_harness_c.py::test_the_folded_sweep_witness_views_hold_their_horizon_verdicts`; the `visible_buckets` and `readout` halves, the example view's S-label placement and the reserved-rectangle witness by `tests/test_render_harness_c.py::test_the_folded_sweep_witness_views_hold_their_compass_verdicts` |
| `test_the_readout_buffer_guard_holds` | `tests/test_render_harness_c.py::test_the_readout_buffer_guard_holds`, run through the folded `guard` mode |

The deleted gate tested no refusals -- its `_run` helper asserted exit 0 and the OK
line only.  The two modes gained their own refusal tests beside their oracles, the way
the N64P-8 emitters did: `tests/test_render_harness_c.py::test_the_folded_sweep_mode_refuses_a_malformed_row_and_a_size_mismatch` and
`tests/test_render_harness_c.py::test_the_folded_guard_mode_refuses_a_missing_or_malformed_pair`,
each exit 2 with the problem named on stderr.

### Placement decisions

- **The workload, the witness table and the sweep run live in
  `tests/test_horizon_harness_c.py`.**  The sweep's fin half is the horizon code under
  test, so the 93 views (`SWEEP_AZIMUTHS`/`SWEEP_ALTITUDES`/`SWEEP_VIEWS`/
  `SPECIAL_VIEWS`/`FINAL_VIEWS`), `EXPLICIT_VIEW_TABLE`, the sweep tolerances
  (`TOL_SWEEP_POS_PX` 1e-2, `TOL_LEVEL_PX` 1e-2, `AMBIGUITY_MARGIN_PX` 0.05), the
  `SWEEP_FIN_ROW_RE` shape, the `folded_sweep_output` session fixture and the
  `_folded_fin_rows` parser are committed there; `tests/test_render_harness_c.py`
  imports those names -- specific names only, fixture included, the arrangement
  `tests/test_sky_moon_c.py` sets for the N64P-8 fold -- so the views are committed
  once and the two halves of the sweep cannot drift apart.
- **The rows are read from the `build/c/render_harness` binary, not a scratch
  build.**  The deleted gate built its own copy of the emitter against
  `RENDER_HARNESS_SOURCES` minus `render_main.c`; the folded modes live in
  `render_main.c` itself, so the fixture builds the Makefile's own source list into
  `build/c` under the `make test-c` names and runs `sweep` over the workload once per
  session, asserting exit 0, empty stderr and the trailing `result PASS`.  The row
  counts are held to the workload pytest-side (one `fin` and one `rdo` row per view,
  eight `cmp` rows per view in bucket order, no duplicates), so a truncated or
  duplicated walk fails before any row is judged.
- **The fin rows are judged against the horizon file's own `_horizon_reference`.**
  The deleted gate's horizon oracle was the level-line special case with an assert that
  the right vector's site-up component vanishes; the horizon file's reference runs the
  general path and agrees with the special case on every sweep view (the right vector
  is horizontal by construction, so every view takes the level path).  The rows are
  held at the gate's wider 1e-2 px conditioning band -- three orders below the error a
  wrong basis or skipped cull costs -- with the gate's ambiguity margin and counted
  skips, and the gate's quirk that a zeroed reference verdict is itself ambiguous (its
  y sits on the frame bound) moves with them: the zeroed record is still asserted
  whenever the harness says not visible, and the anti-vacuity floors keep the strict
  majority honest.
- **The compass and readout oracles are ported, not reused.**  The render file's
  fixed-section `_compass_reference` returns `(x, y, visible, zeroed)` -- no anchor, no
  asymptote-versus-forward-cull category -- while the sweep's ambiguity skips and
  anti-vacuity counts need the anchor (`ax`, `ay`, `av`) and the categories; the ported
  `_sweep_compass_reference` keeps the deleted gate's shape.  `_readout_reference` is
  the gate's own double formatter: `tests/test_label_harness_c.py`'s `_readout_text`
  is a float32-conditioned restatement holding the fixed readout rows, and the sweep's
  rdo rows are judged at exact string equality, so the gate's oracle moves with them.
  The bucketing constants and the compass names are read back out of the sources
  (`STARFIELD_COMPASS_BUCKET_DEGREES`, `STARFIELD_COMPASS_FIRST_BOUNDARY_DEGREES`,
  `STARFIELD_COMPASS_POINT_COUNT`, the `starfield_compass_points` table) rather than
  restated, as the deleted gate read them.
- **The guard mode's rows are judged in the render file, its buffer size read from the
  header.**  `READOUT_MAX_BYTES` is `_source_int_define`d from `src/render/starfield.h`
  as the gate read it, and the exact-size line is held to `_readout_reference` at exact
  string equality plus the one-byte-terminator fit, at both witness views the gate used
  ((135.0, -95.0) the longest line the formatter can build, (0.0, 0.0) a short one).

### Verification

The folded modes were first held against the deleted emitter itself: over the same
93-view workload the two binaries' 930 data rows are byte-identical (`diff` clean), and
the `guard` rows match at (135.0, -95.0) and (0.0, 0.0).  The argument-free run is
unchanged: 600 stdout lines, 183 PASS rows, `render harness checks 183 failures 0`,
`result PASS`, empty stderr.  The refusals were smoke-run (malformed row, size mismatch,
missing count, missing guard pair: exit 2 each, problem named; unknown mode: exit 1).
After the deletion the full gates were run: `make test-c` → `render_harness`
`checks 183 failures 0` / `result PASS`, warning-free; `make lint` and `make typecheck`
→ clean; `make smoke` → all four scenes AE 0 against their references;
`python3 -m pytest -q tests` → `1525 passed, 1 skipped` (the baseline's 1519 + 1
skipped, minus the gate's 4 tests, plus the 10 folded ones).  The first suite run hit
the frame-cost flake recorded above -- the suite's own pan run left frames at
1.78-1.84M ticks against the 1,562,500 budget -- cleared by re-running `make smoke`
and the gate, after which the suite rerun was clean; the ROM was untouched throughout.

One stale reference was updated: `README.md`'s `tests/c/` table row named the deleted
pair as the N64P-11 sweep and now names the folded modes and their feature homes.
`docs/specs/N64P-18-prd.yaml` and `docs/reviews/N64P-12-final-review.md` name the
deleted files in their historical records of the ticket's scope, left as written.

## Removals — tests/test_n64p10_round_coloured_stars.py (N64P-10 colour fold)

The N64P-10 catalog-wide colour gate -- `tests/test_n64p10_round_coloured_stars.py`,
18 tests -- is deleted.  Its emitter `tests/c/star_colour_main.c` is not on the delete
list and stays: `tests/test_catalog_render_pipeline.py` -- the feature file that owns
the packed-catalog pipeline -- builds and runs it over the staged packed catalog once
per session, and the catalog-wide checks the gate held move into it.  No second
full-catalog pass is added: the folded `colour` fixture is the one pass the deleted
gate already performed, and the file's own `pipeline` fixture is unchanged.

### The folded checks and their homes

| Deleted test | Home |
| --- | --- |
| `test_every_packed_record_is_tinted_as_the_double_reference_says` | `tests/test_catalog_render_pipeline.py::test_every_packed_record_is_tinted_as_the_double_reference_says` -- every packed record's tint bytes against `tests/test_render_harness_c.py`'s `_tint_reference`, imported rather than copied, at `TINT_BYTE_TOL` = 1 byte per channel |
| `test_the_luma_order_pass_is_the_double_pass_on_the_same_array` | same file, same name -- `tests/test_render_starfield_c.py`'s `_luma_order_reference` replayed in double over the array the harness says it was handed (the grey-bucket reconstruction reads `STARS_GREY_MIN`/`STARS_GREY_MAX` out of `rom/main.c`, as the deleted gate read them), at `LUMA_ORDER_BYTE_TOL` = 1 byte per channel, with the repaired-count agreement |
| `test_harness_states_every_ticket_check_and_passes_it` | same file::`test_the_colour_harness_states_every_catalog_check_and_passes_it` -- the sixteen `sc check` invariants, among them the disc-versus-single-rectangle shape split (`bigger_stars_stack_a_disc_not_a_square`, `smaller_stars_keep_one_rectangle`) and `tint_reaches_both_hue_classes`, held per record over the whole catalog; a check that disappears or fails is a gate failure |
| `test_harness_follows_the_rom_and_checker_constants` | same file::`test_the_colour_harness_restates_the_rom_and_layer_constants` -- narrowed, see the placement decisions below |
| `test_the_drawn_catalog_clears_the_screenshot_checker_minima` | replaced, as the bead directs: same file::`test_the_shipped_scene_captures_clear_the_hue_minima` -- the four committed scene captures through `tools/check_screenshot.py`'s `check_image` (each with its scene profile), the blue-white and orange-red pixel minima asserted on the shipped pictures instead of a Python re-render of the draw table |

### The deletions the bead names

- The `g_star_disc_geometry` parse of `rom/main.c` and everything it fed: the Python
  disc-table mirror (`_rom_disc_table`, `_expected_diameter`, `_disc_entry`), the
  `_star_rectangles` primitive replay, and the three tests that consumed them
  (`test_stars_above_two_pixels_stack_a_round_disc_of_their_size`,
  `test_stars_at_or_below_two_pixels_keep_one_rectangle`,
  `test_no_primitive_is_thinner_than_the_rdp_drops_or_leaves_the_screen`).  The shape
  rule itself is not lost: the harness states and the folded gate holds, per record over
  the whole catalog, `bigger_stars_stack_a_disc_not_a_square`,
  `smaller_stars_keep_one_rectangle`, `disc_table_covers_every_bigger_star`,
  `no_primitive_is_thinner_than_the_rdp_drops`, `every_primitive_stays_on_the_screen`
  and `primitive_count_stays_bounded`, and the drawn dots sit in the scene references.
- The review-verdict and spec-copy policing (`test_the_mapping_sources_are_the_two_the_render_layer_names`,
  `test_the_unverifiable_cubic_is_recorded_but_never_implemented`).  The docs records of
  the N64P-10 departure stay as written; the mapping itself is held by the starfield
  gate's rows and the folded per-record tint check.
- The inlined `rdpq_rect.h` subpixel-drop reader went with the file, as the
  test_rom_source.py removals section above recorded it would; the harness's
  `SC_SUBPIXELS`/`SC_THIN` are no longer pinned against the header (its comment says
  so), and its `no_primitive_is_thinner_than_the_rdp_drops` check still runs over every
  queued strip.  No coverage was added or removed by that loss beyond what the reader
  itself policed.

### Triage table — the gate's remaining 13 tests

| Deleted test | why removed | named replacement |
| --- | --- |
| `test_luma_order_holds_for_every_pair_of_the_draw_table` | the pair-dip measurement restates the harness's own float32 measurement over the same rows | the harness's `luma_order_holds_for_every_pair` check, held by the folded REQUIRED_CHECKS test; the folded replay test holds the pass itself over every record |
| `test_the_luma_guard_has_real_work_on_the_shipped_catalog` | anti-vacuity numbers the harness states itself | `catalog_shows_a_cross_colour_inversion_before_the_pass` (inversions before the pass) and the folded replay's repaired-count agreement (the pass repairs the records the double pass repairs) |
| `test_point_size_and_grey_follow_magnitude` | order measurement over the rows | `point_size_order_follows_magnitude` and `sizes_are_inside_the_render_band`, per record |
| `test_the_blank_bv_records_draw_their_own_grey` | NaN-sentinel draws and the packed NaN count | `packed_blank_bv_draws_untinted`, per record; the packed NaN field is the packer's output, held by `tests/test_catalog_pack.py`'s sentinel tests |
| `test_the_tint_never_brightens_a_star_past_its_grey` | luma-budget measurement | `tint_luma_stays_at_its_grey` and `clamped_stars_stay_inside_their_luma_budget`, per record |
| `test_the_packed_bv_ends_reach_their_own_end_colour` | endpoint colours | the folded per-record tint check against the double reference (which clamps to the mapped ends) and `tint_reaches_both_hue_classes` |
| `test_the_two_hue_classes_are_separated_by_bv` | hue-class balance and B-V separation | `tint_reaches_both_hue_classes` and the folded per-record tint check -- the reference is monotone in B-V, so a per-record match carries the separation |
| `test_rom_startup_tints_and_orders_the_table_draw_stars_uses` | source pin on `rom/main.c`'s chain | the startup gate's boot block (the tinted-draw-table `pairing_violations=0` and the disc-geometry `disc_violations=0` lines, ported in the test_rom_source.py fold); the harness mirrors the chain and the folded checks measure its rows |
| `test_the_mapping_sources_are_the_two_the_render_layer_names` | review-verdict policing, deleted by the bead | the README and the review record stay as written; the mapping is held by the starfield gate's rows and the folded tint check |
| `test_the_unverifiable_cubic_is_recorded_but_never_implemented` | spec-copy policing, deleted by the bead | `docs/specs/N64P-10-prd.yaml`'s Decision and `docs/reviews/N64P-10-final-review.md`'s rejection stay as written |

### Placement decisions

- **The emitter stays, the gate file goes.**  `tests/c/star_colour_main.c` is the only
  emitter that measures the tint and the order pass on the whole packed catalog, and the
  bead keeps it, so the pipeline feature file grows a `colour` session fixture that
  builds it into `build/c/star_colour/` against the same `src/` units the pipeline link
  reaches and runs it over a `pack_catalog`-staged `stars.bin`, as the deleted gate did.
- **The hue minima are measured on the shipped captures, per scene profile.**  Scene 3's
  altitude-2 view draws 97 blue-white and 164 orange-red pixels -- under the global 100
  and 200 minima, over its horizon profile's 50 and 80 -- so the folded test goes
  through `check_image`'s per-scene profile rather than restating the global minima, and
  asserts the two hue counts explicitly on top of the tool's verdict.
- **The constants pin stays, narrowed.**  The folded Python checks are self-consistent
  with the harness's own greys, sizes and margins: if a restated constant drifted from
  `rom/main.c` or `starfield.c`, the rows would still agree with the references and
  nothing else would see it.  The pin -- the harness's `SC_*` constants against
  `rom/main.c`, `src/render/starfield.c`, `tools/pack_catalog.py` and
  `tools/check_screenshot.py`'s module attributes -- is the only drift guard, and the
  pipeline file already source-pins its own harness the same way.  Gone with the bead's
  deletions: the `rdpq_rect.h` reader, the `g_star_disc_geometry` mirror comparison, the
  `starfield.h` "tens of units" wording check and the checker-text greps.
- **The grey-bucket bounds are still read out of `rom/main.c`.**  The luma-order replay
  rebuilds the array the counting sort hands the pass, which needs `STARS_GREY_MIN` and
  `STARS_GREY_MAX`; the bead deletes the disc-geometry parse, not this one, and the fold
  precedent reads constants back out of the sources rather than restating them.

### Verification

`python3 -m pytest -q tests/test_catalog_render_pipeline.py` → 16 passed (the file's 11
plus the 5 folded).  `make lint` and `make typecheck` → clean.  `make smoke` → all four
scenes pass their captures (scene 3 at 97 blue-white and 164 orange-red pixels against
its horizon profile).  The full suite's first run hit the frame-cost flake recorded
above -- the suite's own pan run left frames at 1.78-1.84M ticks against the 1,562,500
budget, its third sighting in this worktree -- cleared by re-running `make smoke` and
the gate, after which the suite rerun was clean: `python3 -m pytest -q tests` →
`1512 passed, 1 skipped` (the N64P-11 fold's 1525 + 1 skipped, minus the gate's 18
tests, plus the 5 folded ones).  `make test-c` → `render_harness` `checks 183 failures
0` / `result PASS`, warning-free.  The ROM was untouched throughout.

Two stale references were updated: `tests/c/star_colour_main.c`'s header comment names
`tests/test_catalog_render_pipeline.py` as the gate that builds and runs it, and its
`SC_SUBPIXELS`/`SC_THIN` comment says the numbers are no longer pinned against
`rdpq_rect.h`; `README.md`'s star-colour section and its `tests/c/` row name the folded
home.  `docs/specs/N64P-18-prd.yaml` names the deleted file in its historical record of
the ticket's scope, left as written.

## Removals — tests/test_ticket_integration.py and tests/test_ticket_c_integration.py (EPIC-2 / US-5)

The two ticket integration gates -- `tests/test_ticket_integration.py` (15 test
functions, 22 cases with the planet parametrization; the step-1 vector contract) and
`tests/test_ticket_c_integration.py` (10 tests; the step-2 C port) -- are deleted.
Their unique checks are folded into the feature files the ticket names; the rest were
duplicates of assertions the feature files already make, or the source-/doc-reads the
ticket removes.  The MIPS ELF inspection had already moved into
`tests/test_make_gate.py` (the merge-smoke-and-cross-gate-files bead); this bead
confirmed it covers the C-integration gate's cross claims -- one real `make cross` run
feeding the o64 big-endian ELF identity, the empty `nm -u`, the float32 trig defined in
text and one entry point per library area -- and changed nothing there.

### The folded checks and their homes

| Deleted test | Home |
| --- | --- |
| `test_committed_twilight_follows_from_committed_sun_altitude` | `tests/test_twilight.py::test_committed_twilight_class_follows_from_its_own_sun_altitude` -- every committed record's class is the ladder's class of its own committed Sun altitude and is in `twilight.LADDER`, and the twilight block's altitude is the Sun block's altitude inside the committed `sun.altitude_degrees` band |
| `test_committed_lst_is_gmst_plus_beacon_longitude` | `tests/test_vectors.py::test_record_time_fields_come_from_the_model_s_own_sidereal_chain` -- strengthened: the committed LST minus the committed GMST is Beacon's east-negative longitude (`longitude_degrees / 15`) mod 24 at 1e-5 h, where the old assertion went through the `lst_offset_hours` block at 2e-5; the `longitude_degrees < 0` sign assertion the old test carried is already `tests/test_vectors.py::test_instants_document_observer_is_beacon`'s |
| `test_committed_values_reproduce_the_model_inside_their_bands` | `tests/test_vectors.py::test_committed_values_reproduce_the_model_inside_their_bands` -- the band-satisfiability check: each record rebuilt from its instant with the live model, every committed field inside the band the contract states for it, in the band's own unit (absolute, relative-to-value or unitless), over all 20 records |
| `test_c_gmst_at_the_window_endpoints_carries_the_fixed_series` | `tests/test_sky_time.py::test_gmst_full_rows_carry_the_fixed_precession_series`, over a row `tests/c/time_main.c` now prints per instant (`gmst full <instant> jd <jd> gmst <gmst>` at `%.17g`): all 20 rows hold `skymodel.timeutils.gmst_hours` of the row's own jd to 1e-12 h, and the two window endpoints are shown to sit further than the 5e-11 h sign-fix gap floor from the same chain rebuilt with the pre-fix (cubic and quartic subtracted) signs, so the tight band cannot pass either side by accident.  The row is verified through the pytest file that scratch-builds `time_main.c` with the Makefile's `HOST_CFLAGS`, not under `make test-c`, which does not link that main |

### The checks that were already held

| Deleted test | Named replacement |
| --- | --- |
| `test_committed_altaz_follows_from_committed_radec_and_lst` | `tests/test_vectors.py::test_committed_altaz_follow_from_the_committed_radec_and_lst` -- the same per-record RA/Dec-through-committed-LST horizon check over all 60 samples of every record |
| `test_committed_reference_instant_is_deep_night_with_a_pole_star` | `tests/test_vectors.py::test_reference_instant_is_deep_night_over_beacon` and `::test_required_instant_and_bright_stars_present` (Polaris above 88.5 deg dec, Sirius the committed brightest) |
| `test_integration_covers_every_committed_instant` | `tests/test_vectors.py::test_vectors_schema_and_counts` -- 20 records in the committed instant order, the committed planet names and 50-star set per record, every class in `twilight.LADDER` |
| the eight Skyfield-accuracy tests (committed star/Sun/Moon/planet alt-az, the geocentric Moon RA/Dec, the omitted-parallax gap, the illuminated fraction, LST within 1 s, the twilight class away from the edges) | the chain the PRD names: `tests/test_vectors.py`'s byte-identity regeneration (`test_generator_writes_the_committed_bytes`, `test_committed_vectors_are_reproducible`, `make vectors-check`) proves the committed file is what the model writes, and `tests/test_oracle_stars.py`, `tests/test_oracle_sun_moon.py` and `tests/test_oracle_planets.py` re-derive the model against Skyfield inside the PRD bands (0.05 deg stars/Sun, 0.3 deg Moon, 0.5 deg per planet, 0.005 illuminated, 1 s LST) |
| `test_host_gate_measures_every_committed_field_with_zero_failures` | `make test-c`'s own exit code, held by `tests/test_make_gate.py::test_test_c_builds_and_runs_both_host_harnesses`, and `tests/test_sky_harness_c.py::test_worst_table_covers_every_published_band_inside_its_band` -- every committed band appears in the worst-error table inside its band at zero failures |
| `test_worst_error_report_on_disk_agrees_with_the_console_run` | `tests/test_sky_harness_c.py::test_worst_error_report_matches_the_printed_table` over the `build/worst_errors.txt` the real `make test-c` writes |
| the three cross-gate artifact tests (ELF identity, empty `nm -u`, trig and one entry point per area) | `tests/test_make_gate.py::test_cross_elf_is_a_big_endian_mips_binary_of_the_o64_abi`, `::test_cross_elf_leaves_no_symbol_undefined` and `::test_cross_elf_defines_the_trig_and_one_entry_point_per_area`, over the file's single shared `make cross` run.  The per-unit object claim rides on the gate's own recipe -- every `src/sky/` unit is a compile and link input and the run asserts `returncode == 0` -- and the no-diagnostics claim on `-Werror` under that same assertion; the stub main's `-Wl,-e,main` link flag is what makes "the ELF has an entry point" part of the link itself |

### The deletions the ticket's anti-patterns name

- `test_accuracy_doc_c_table_is_the_table_the_run_printed` and
  `test_readme_c_summary_quotes_the_live_run` read `docs/ACCURACY.md` and `README.md`
  to validate a live gate result -- the anti-pattern the ticket removes.  The doc
  tables' numbers are the harness's own printed rows, and
  `tests/test_sky_harness_c.py` holds the worst-error table against the run.
- `test_ported_horner_nesting_keeps_every_precession_term_added` read the nesting of
  `src/sky/time.c` as text -- the compiled-source-probe anti-pattern.  The property
  survives numerically: a subtracted term moves GMST by at least the 5e-11 h gap floor
  at the window endpoints, two orders above the 1e-12 h band the folded row judges.
- `test_model_modules_do_not_import_skyfield` was a package-wide AST import sweep of
  `src/skymodel/`.  The per-module import checks stay where the modules that do the
  horizon math live: `tests/test_coordinates.py`, `tests/test_moon.py` and
  `tests/test_twilight.py` each assert their module's imports carry no Skyfield.

### Verification

`python3 -m pytest -q tests/test_vectors.py tests/test_coordinates.py
tests/test_twilight.py tests/test_sky_time.py` → 202 passed.
`test ! -e tests/test_ticket_integration.py && test ! -e
tests/test_ticket_c_integration.py` → holds.  `make lint` and `make typecheck` →
clean.  The full suite's first run hit the documented frame-cost flake again --
the suite's own pan run left frames over the 1,562,500 budget, this worktree's
fourth sighting -- cleared the recorded way, by re-running `make smoke` (all four
scenes PASS) and the gate, after which the rerun was clean:
`python3 -m pytest -q tests` → `1483 passed, 1 skipped`.

## Final gate-parity record (EPIC-5 / US-10)

This bead ran the three gates against the final tree, compared the committed contract
inputs against the baseline digests, verified the two harness mains' argument-free runs,
re-measured the tests/ line count and completed this record. It changed no test, no
reference, no vector and no measurement; the only edit is this section.

### Run record

- Captured (UTC): `2026-12-09T13:03:39Z`
- HEAD at run time (this bead's BASE): `64e4c037a3b7d5aba2807a1449beee9cf3f49112`
- Scope: `make cross`, then `make smoke`, then `make test`, each run as-is against the
  final tree; no reference, vector or measurement was regenerated to make a comparison
  pass. The Vulkan RDP renderer was available, so all four scenes were captured and
  compared — no environment gap. The suite's pan run rewrote `build/ares_stdout.log`
  as its docstring says it does, and the frame-cost gate passed against it on the first
  run: the flake recorded above did not recur.

### Final gates — all three PASS, the same behavioural verdicts as the baseline

| gate | baseline (`dfa95f0`) | final (this HEAD) | parity |
| --- | --- | --- | --- |
| `make test` | PASS — pytest `1926 passed, 11 skipped`; sky harness `checks 16787 failures 0`; render harness `checks 183 failures 0` | PASS — pytest `1483 passed, 1 skipped`; sky harness `checks 16787 failures 0`; render harness `checks 183 failures 0` | identical behavioural verdicts |
| `make cross` | PASS — `nm -u` reports no undefined symbol | PASS — `nm -u` reports no undefined symbol | identical |
| `make smoke` | PASS — four scenes AE 0 against their references | PASS — four scenes AE 0 against their references | identical |

#### `make test` — PASS (exit 0)

- lint: `python3 -m ruff check src tools tests` → `All checks passed!`
- vectors-check: all four committed vector files unchanged, the same line counts as the
  baseline: `instants.json` 99, `model_outputs.json` 11567, `site_crosscheck.json`
  17737, `sky_vectors.h` 2772.
- pytest: `1483 passed, 1 skipped in 315.33s (0:05:15)` against the baseline's `1926
  passed, 11 skipped in 424.16s`; the drop is the deleted gates net of the folded tests
  the triage tables above name, test by test.
- sky harness (`build/c/sky_harness`, argument-free): `checks 16787 failures 0`,
  `result PASS`. Worst-error table holds 28 quantities, all `failures 0`; the tightest
  band use is `jd` at `band_used 0.500` (absolute error 4.997e-07 against a 1.0e-06
  band), then `planets.distance_au` at `0.167` and `lst_hours` at `0.111` — identical
  to the baseline.
- render harness (`build/c/render_harness`, argument-free): `render harness checks 183
  failures 0`, `result PASS`.

#### `make cross` — PASS (exit 0)

Every `src/sky/` unit plus the generated `build/mips_stub.c` compiled with
`/opt/libdragon/bin/mips64-elf-gcc` and linked into `build/mips/mips_stub.elf`;
`mips64-elf-nm -u` reports no undefined symbol, as at the baseline.

#### `make smoke` — PASS (exit 0)

ROM staged, built and booted in ares under Xvfb; each scene captured, cropped and
point-resized to 320x240, checked by `tools/check_screenshot.py`, and compared against
its committed reference with `compare -metric AE -fuzz 6%`. All four scenes are within
the `SMOKE_MAX_DIFF_PIXELS` ceiling of 1000 at AE 0, with picture statistics identical
to the baseline table:

| scene | lit pixels | non-black fraction | max luma | AE differing pixels | verdict |
| --- | --- | --- | --- | --- | --- |
| 0 | 3378 | 0.0972 | 248 | 0 | PASS (within ceiling 1000) |
| 1 | 2508 | 0.0603 | 248 | 0 | PASS (within ceiling 1000) |
| 2 | 2843 | 0.0735 | 243 | 0 | PASS (within ceiling 1000) |
| 3 | 2877 | 0.0903 | 248 | 0 | PASS (within ceiling 1000) |

No environment gap: ares produced a Vulkan RDP renderer and every capture was compared
against its reference. `build/smoke.png` remains scene 0's capture.

### Contract-input digests — baseline versus final

`sha256sum` re-run over the contract inputs. The eight vector and reference files are
byte-identical to the baseline checksums quoted above: `tests/vectors/instants.json`,
`model_outputs.json`, `site_crosscheck.json`, `sky_vectors.h`,
`tests/references/scene0.png`, `scene1.png`, `scene2.png`, `scene3.png` — every digest
matches, and none was regenerated.

`docs/MEASUREMENTS.md` is **not** byte-identical to the baseline digest, and that is the
one deviation from the baseline snapshot, recorded here rather than forced. The only
change since the baseline is commit `0c33a64`'s stale-reference sweep — the two edits
the README-sweep section above assigns to that bead: the idle-cache bound sentence now
reads "the former N64P-9 cost gate judged on" in place of the deleted
`tests/test_n64p9_frame_cost.py`, and the smoke-calibration sentence now names
`tests/test_make_gate.py` in place of the merged `tests/test_make_gate_smoke.py`. Two
hunks, three lines added, two removed; no measured value, table row or Decision changed.
Reverting it would re-name deleted test files, so the file stays as swept. Its current
digest is
`8ab661fd1f6277f01230003c9224700fb831bd7e0eb714e7b38974f2f8cc1206`
(the baseline quoted `9076915cd2c079c9871736c6c9d9b2ba9a94a0018832a351b3db0203874b2f8e`).

### Harness argument-free parity

Both `make test-c` binaries were rebuilt by the final `make test` run and re-run
argument-free; each exited 0 with empty stderr, and each stdout is byte-identical to
the baseline snapshot digests the baseline section quotes:

- `build/c/sky_harness`: 130 lines, `checks 16787 failures 0`, `result PASS`, digest
  `9bf51ce5b8a8fdbd9904a598b3f9dffaffcca3c7465a48745070749cdd95cc08` — matches the
  baseline. Section tallies unchanged: speed ladder `checks 29 failures 0`, jd-to-local
  `checks 358 failures 0`.
- `build/c/render_harness`: 600 lines, `render harness checks 183 failures 0`, `result
  PASS`, digest `048692a11c08da023cc5b281bf5af1740adb450379a2e8e33fcfe2d8143fcb93` —
  matches the baseline: 183 PASS rows across its 27 sections.
- `build/worst_errors.txt` (written by the argument-free sky run): 28 quantities, every
  row `failures 0`; `jd` `band_used 0.500`, `planets.distance_au` `0.167`, `lst_hours`
  `0.111`.

### Line counts

The same command the baseline used:

```
find tests -name "*.py" -o -name "*.c" | xargs wc -l | tail -1
```

- Before (BASE `dfa95f0`): `73113 total`
- After (this HEAD): `56641 total`

16,472 lines lower — 22.5% below the before count, materially lower as the ticket
requires. The figure is measured by the recorded command, not quoted from the ticket
(docs/DECISIONS.md N64P-18).

### Completed removed/replaced table

Every test file and C main the ticket removed or replaced, with why it went and its
named replacement. Each individual test removed is named with its reason and its
replacement in the per-deletion triage tables above (the `test_rom_source.py`,
`test_readme.py`, `test_n64p5_end_to_end.py`, `test_n64p7_end_to_end.py`,
`test_n64p7_final_acceptance.py`, N64P-8, N64P-11, N64P-10 and ticket-integration
sections); this table completes the file-level picture, including the make-gate merge
and the spec-record reduction, which had no section of their own. No removed assertion
was replaced by a new source grep (docs/DECISIONS.md N64P-18).

| removed/replaced file | tests at baseline | why removed | named replacement (home) |
| --- | --- | --- | --- |
| `tests/test_c_source_rules.py` | 23 (691 lines) | deleted outright — EPIC-1/US-2 source-grep class | the real `make cross` run and its `nm -u` ELF inspection (make gate) and the host harnesses compiled `-Wall -Wextra -Werror` against the committed vectors (`make test-c`, `tests/test_sky_harness_c.py`); the file-set/include/status rules deleted, not observable |
| `tests/test_accuracy_doc.py` | 24 (666 lines) | deleted outright — US-2 doc-parsing class, "keep no doc-parsing replacement" | the committed-band-versus-worst-error comparison in `tests/test_sky_harness_c.py` (`test_worst_table_covers_every_published_band_inside_its_band`, `test_make_test_c_builds_and_runs_the_harness`, the perturbation tests); the doc-shape checks deleted, not observable |
| `tests/test_n64p13_review_record.py` | 12 (238 lines) | deleted outright — US-2 review-record policing | the render-harness rows pin the render and ROM constants (`tests/test_render_starfield_c.py`, `tests/test_render_harness_c.py`, `tests/test_horizon_harness_c.py`); the record-shape and verdict-token checks deleted, not observable |
| `tests/test_n64p12_final_acceptance.py` (one test swept; file kept) | 1 swept | doc/README/ROM ladder agreement is text matching (US-2) | the file's remaining rung-oracle tests; rung 0 and the five-rung count in `tests/test_render_starfield_c.py`; the packer's 6.5 cut in `tests/test_catalog_pack.py` |
| `tests/test_n64p6_end_to_end.py` | 11 (1031 lines) | deleted — EPIC-2/US-3 per-ticket end-to-end gate | two checks moved to `tests/test_render_harness_c.py`; the label-cull rows already in `tests/test_label_harness_c.py`; the rom greps, stage-count tables and `SKY_*` define cross-checks dropped per the bead spec (the N64P-6 section above) |
| `tests/test_rom_source.py` | 119 (8194 lines) | deleted — EPIC-1/US-1 source-structure pins | 1 kept (the `-DNDEBUG` absence, via the make gate's `test_rom_dry_run_never_defines_ndebug`), 3 ported into `tests/test_startup_stage_log.py`'s boot block, 115 deleted — each with a named observable source or recorded deleted, not observable; the full triage table is above |
| `tests/test_readme.py` | 63 (2110 lines) | deleted — EPIC-1/US-1 wording and number matching | 1 kept (target existence, via the make gate's `test_every_target_the_readme_names_exists`); 62 deleted; the README and `docs/MEASUREMENTS.md` sweep done; the full triage table is above |
| `tests/test_make_gate_c.py` | 13 (261 lines) | merged — EPIC-4/US-7 one make-gate file | the keepers in `tests/test_make_gate.py`: the C-flag and dry-run checks driven by `make -n test-c` and `make -n cross`, each with its one-line reason |
| `tests/test_make_gate_cross.py` | 15 (314 lines) | merged — EPIC-4/US-7 | the real `make cross` run and the ELF inspection in `tests/test_make_gate.py` (big-endian o64, empty `nm -u`, float32 trig defined in text, one entry point per area) |
| `tests/test_make_gate_smoke.py` | 20 (593 lines) | merged — EPIC-4/US-7 | the stubbed smoke-tool guard replays, the RDP guard exit 2 and the four 320x240 reference PNG header reads in `tests/test_make_gate.py`; the constant-value pins dropped because the real runs exercise them |
| `tests/test_n64p9_frame_cost.py` | 23 (592 lines) | deleted — EPIC-3/US-6 ticket-named frame-cost gate | renamed to the feature gate `tests/test_frame_cost.py` (stage-timing parse and the 781250/1562500 tick budgets); the idle-cache property via the cache rows of `tests/test_catalog_render_pipeline.py`; the trig-free pins via `tests/test_render_starfield_c.py`; the rom/README greps deleted, not observable |
| `tests/c/n64p9_cost_main.c` | 206 lines | deleted — the parity sweep it duplicated is held elsewhere | the forward-cull witness folded into `tests/c/pipeline_main.c`'s `pair_pass` rows, asserted by `tests/test_catalog_render_pipeline.py`; the 18-star/pan-walk parity already in `tests/test_render_starfield_c.py` |
| `tests/test_n64p5_end_to_end.py` | 16 (1240 lines) | deleted — EPIC-2/US-3 | 3 ported (the `rom.dfs` shipped-bytes search and the lying record count into `tests/test_constellation_pack.py`; the tampered shipped-blob refusal into `tests/test_constellation_clip.py`), 3 duplicates, 10 deleted; the full triage table is above |
| `tests/test_n64p7_end_to_end.py` | 8 (1132 lines) | deleted — EPIC-2/US-3 | 2 ported into `tests/test_sky_utc_c.py` (the fallback-instant trace and its computed half), with the Python-side anchor in `tests/test_localtime.py`; 1 duplicate; 5 deleted; the full triage table is above |
| `tests/test_n64p7_final_acceptance.py` | 8 (1005 lines) | deleted — EPIC-2/US-4 | all 8 relocated: the localtime sweep and wrap into `tests/test_localtime.py`; the offset clamp and fallback chain into `tests/test_sky_utc_c.py`; the tonight sweep into `tests/test_render_harness_c.py`; the Sun reason into `tests/test_sky_twilight_c.py`; the refusals split across those three gates; the shared build and row regexes into `tests/oracle.py`; `tests/c/final_acceptance_main.c` kept; the full triage table is above |
| `tests/test_n64p8_final_acceptance.py` + `tests/c/n64p8_final_main.c` | 11 (1184 lines + 589 lines) | deleted — fold, per-ticket acceptance gate | the time-side half folded earlier (`tests/test_time_speed_knob.py`, `tests/test_sky_time.py`, `tests/test_sky_utc_c.py`, `tests/test_twilight.py`); the render-side half folded into the `rotate`/`parity`/`phase`/`moon-rows` modes of `tests/c/render_main.c`, judged in `tests/test_render_starfield_c.py` and `tests/test_sky_moon_c.py`; the refusals split; the full triage table is above |
| `tests/test_n64p11_final_acceptance.py` + `tests/c/n64p11_final_main.c` | 4 (970 lines + 255 lines) | deleted — fold, per-ticket acceptance gate | the `sweep` and `guard` folded into modes of `tests/c/render_main.c`; the fin half into `tests/test_horizon_harness_c.py`; the cmp, rdo, guard and cross-stage halves into `tests/test_render_harness_c.py`; the full triage table is above |
| `tests/test_n64p10_round_coloured_stars.py` | 18 (969 lines) | deleted — fold; `tests/c/star_colour_main.c` kept | 5 checks folded into `tests/test_catalog_render_pipeline.py` (the per-record tint, the luma-order replay, the sixteen `sc check` invariants, the narrowed constants pin, the scene-capture hue minima); the `g_star_disc_geometry` parse, the review/spec policing and the inlined rdpq reader deleted per the bead; the full triage table is above |
| `tests/test_ticket_integration.py` | 15 tests, 22 cases (507 lines) | deleted — EPIC-2/US-5 step-1 vector contract | the twilight class into `tests/test_twilight.py`; the LST chain and the band-satisfiability check into `tests/test_vectors.py`; the Skyfield-accuracy class into the oracle re-derivation chain (`tests/test_oracle_stars.py`, `tests/test_oracle_sun_moon.py`, `tests/test_oracle_planets.py`, `make vectors-check`); the full table is above |
| `tests/test_ticket_c_integration.py` | 10 (660 lines) | deleted — EPIC-2/US-5 step-2 C port | the `gmst full` rows into `tests/test_sky_time.py` over `tests/c/time_main.c`'s rows; the cross-gate artifact claims into `tests/test_make_gate.py`'s single `make cross` run; the doc-reading and source-nesting checks deleted per the ticket's anti-patterns; the full table is above |
| `tests/test_spec_records.py` | 12 → 2 tests | reduced — EPIC-4/US-8 hand-maintained tables | parse-and-list: the directory-scan YAML parse and the `docs/specs/README.md` index membership, held by the two surviving tests; the `RECORDED_TICKETS`/`EXPECTED_TITLE`/`EXPECTED_SUMMARY` and digest tables deleted; no in-repo call site exists to update (docs/DECISIONS.md N64P-18) |

`tests/test_n64p17_final_acceptance.py` was inspected and nothing swept (the US-2
section above): both its tests replay the real `make smoke` recipe against stubbed
emulator tools, so it stays as a feature file.

### Kept structural checks

Per the recorded decision (docs/DECISIONS.md N64P-18), the retained structural checks
are capped at what make alone can prove. Each lives in `tests/test_make_gate.py` and
carries its one-line reason:

- Target existence and ordering (`make -n test`, `make -n cross`) — only make proves a
  target exists and that lint, vectors-check, pytest and test-c run in that order.
- The host C flags including the absence of `-ffast-math`/`-Ofast` (`make -n test-c`) —
  only make's dry run shows the flags the harnesses actually compile with.
- The cross ABI flags and the `--no-undefined` link (`make -n cross`) — only make shows
  the link flags the console build uses.
- The `-DNDEBUG` absence in the ROM flags (`make -n -C rom`) — it silently disables
  assert-based guards, and only the ROM's own dry run shows them.
- The `CC_PROBE` failure with a bogus CC — only a real run with a bogus compiler proves
  the gate fails with exit 2 naming the missing thing.
- The smoke tool guards naming missing tools — the same property for the seven smoke
  tools, proven by stubbed replay so `make test` never boots an emulator.
- The four `tests/references/scene<n>.png` read as 320x240 PNGs from their headers —
  only the files themselves prove the committed reference geometry the smoke gate
  compares against.

Alongside them, the non-make structural inputs this record keeps:

- `test_every_target_the_readme_names_exists` (make gate) — only `make -n` proves every
  `` `make <target>` `` reference the README names exists; the surviving keeper of the
  deleted README gate.
- `tests/vectors/` (four files) and `tests/references/scene0..3.png` — the committed
  contract the gates compare against; verified byte-identical above, and regenerated
  only deliberately with a reason recorded (docs/DECISIONS.md).
- The argument-free stdout of the two harness mains — the argv-mode contract; verified
  byte-identical above.
- `MODE_CHECK_GROUPS` in `tests/test_render_harness_c.py` — the 24 fixed modes must
  keep partitioning the documented 183-check set, so a folded mode can never shrink a
  declared count silently (docs/DECISIONS.md).
- `tests/c/final_acceptance_main.c` and `tests/c/star_colour_main.c` kept as emitters —
  folded modes ride the mains `make test-c` already links, and these two emitters need
  no new link inputs (docs/DECISIONS.md).

### Harness-mode routing note

Which folded modes run as modes of the two `make test-c` mains, which stay with the
scratch-built feature mains, and which pytest file builds each.

**`tests/c/main.c` → `build/c/sky_harness`** (linked and run argument-free by
`make test-c`). Nine argv modes: the six vector modes `time`, `stars`, `sun`,
`twilight`, `moon`, `planets` — one committed field family of `run_instant` each — and
the three section modes `kepler`, `speed`, `jdlocal`. Run by
`tests/test_sky_harness_c.py`, which builds the same source set in its own temporary
directory (the file's existing pattern, so its worst-error copy stays its own) over the
nine modes plus an unknown mode; the nine counters sum to the fixed run's `16787`.

**`tests/c/render_main.c` → `build/c/render_harness`** (linked and run argument-free by
`make test-c`). Thirty argv modes: the 24 fixed-section modes, the four N64P-8 emitters
(`rotate`, `parity`, `phase`, `moon-rows`) and the two N64P-11 emitters (`sweep`,
`guard`). Routing:

- The 24 fixed modes plus the unknown-mode refusal: `tests/test_render_harness_c.py`,
  whose `harness_build` fixture compiles the Makefile's own source list into `build/c`
  under the `make test-c` names and runs that binary; `MODE_CHECK_GROUPS` asserts the
  24 counters sum to 183.
- N64P-11 `sweep`: `tests/test_horizon_harness_c.py`'s `folded_sweep_output` fixture
  (the same `build/c` build) runs it once per session; the fin half is judged there and
  the cmp and rdo halves import into `tests/test_render_harness_c.py`. `guard`:
  `tests/test_render_harness_c.py::test_the_readout_buffer_guard_holds`.
- N64P-8 `rotate`, `parity` and `moon-rows`: `tests/test_render_starfield_c.py`'s
  `render_modes_harness` fixture, which builds `render_main.c` with the same units and
  flags `make test-c` uses into its own temporary directory, neither clobbering nor
  depending on `build/c/render_harness`; `tests/test_sky_moon_c.py` imports that
  fixture and its `_run_render_mode` for the `phase` mode.

**Scratch-built feature mains** — not in `C_HARNESS_SOURCES` or
`RENDER_HARNESS_SOURCES`, so no `make test-c` verdict is claimed for them; each pytest
file builds the main with the Makefile's `HOST_CFLAGS` and holds the oracle:

- `tests/c/starfield_main.c` → `tests/test_render_starfield_c.py`
- `tests/c/coords_main.c` → `tests/test_sky_coords.py`
- `tests/c/sun_main.c` → `tests/test_sky_sun_c.py`
- `tests/c/planets_main.c` → `tests/test_sky_planets_c.py`
- `tests/c/time_main.c` → `tests/test_sky_time.py` (carries the folded `gmst full` rows)
- `tests/c/utc_main.c` → `tests/test_sky_utc_c.py`
- `tests/c/twilight_main.c` → `tests/test_sky_twilight_c.py` (carries the folded flow modes)
- `tests/c/moon_main.c` → `tests/test_sky_moon_c.py`
- `tests/c/pipeline_main.c` → `tests/test_catalog_render_pipeline.py` (carries the folded forward-cull witness)
- `tests/c/star_colour_main.c` → `tests/test_catalog_render_pipeline.py` (the `colour` fixture)
- `tests/c/constellation_clip_main.c` → `tests/test_constellation_clip.py`
- `tests/c/n64p12_final_main.c` → `tests/test_n64p12_final_acceptance.py`
- `tests/c/final_acceptance_main.c` → `tests/oracle.py`'s
  `build_final_acceptance_harness()` and the `final_acceptance_harness` session fixture,
  inherited by `tests/test_localtime.py`, `tests/test_sky_utc_c.py`,
  `tests/test_render_harness_c.py` and `tests/test_sky_twilight_c.py`.

### Verdict

The three gates pass before and after with identical behavioural verdicts: the
worst-error table (28 quantities, the same tightest bands), the vectors-check result
(four files, the same line counts) and the four scene comparisons (AE 0, the same
picture statistics) match the baseline exactly. The contract inputs are byte-identical
except for the documented `docs/MEASUREMENTS.md` reference sweep, recorded above as the
one deviation. The tests/ line count is 56,641 against the baseline's 73,113 — 22.5%
lower. EPIC-5 / US-10's parity criterion is met, and the gardening ticket's record is
complete.

## review-fixes bead — triage of the final review (2026-12-09)

The final review (`docs/reviews/N64P-18-final-review.md`, reviewer-hy4, one call)
returned two findings; this bead triaged them, fixed the real one, and re-ran the
gate chain. The full per-finding verdicts, with the verified evidence, are recorded
in that file's "Triage verdicts" section; this section records only what changes
the gardening record's own picture.

- **Finding 1 (high, residual source reads) — rejected as a fix request.** The
  observation is true (six knob files read `rom/main.c` + `rom/Makefile`; ~ten more
  retained files read `src/render/starfield.c`), but the fix the review asks for
  conflicts with the PRD's retained set (US-2 names the pin-owner files, the
  reliability constraint keeps assertions with no observable replacement, the knob
  files are on no delete list) and would lose coverage EPIC-5 promises to keep.
  The conflict is a spec-internal one — US-1's literal wording vs US-2 / the
  reliability constraint / the retained set — and is recorded in the review file
  for the operator, with a recommended US-1 wording amendment. This bead narrows
  the same way the "Observations recorded, not fixed here" note at the top of this
  record did; no code changed.
- **Finding 2 (medium, frame-cost live gate red on the leftover pan log) —
  confirmed and fixed.** This closes the frame-cost flake recorded four times
  above (first sighting here, then the N64P-10 colour fold, the N64P-11 fold and
  the EPIC-2 / US-5 fold records, and the reviewer's fifth sighting). Root cause,
  proven by experiment: the suite's own
  `test_make_smoke_with_the_pan_frames_logs_the_fixed_sequence` ran
  `make smoke SIMULATED_PAN_FRAMES=120`, which overwrote the shared
  `build/ares_stdout.log` with scene 3's measurement log (moving frames at
  1.78–1.84M ticks, the pre-existing projection-rebuild class the README records
  as "reported rather than fixed"), so the next `make test` failed on a log
  `make smoke` never left. The fix (commit `cbe1601`) gives the measurement run a
  `SMOKE_ARES_LOG` override to `build/pan_ares_stdout.log` and asserts the shared
  log's bytes stay untouched across the run; the gate's own rules, budgets and
  skip conditions are untouched. The flake cannot recur from a suite run: two
  consecutive `make test` runs now both pass.
- **No test moved.** The fix extends one existing test's isolation; the removal
  tables, the fold mapping and the parity counts above stand unchanged. The suite
  is still 1484 tests; the post-fix runs are `make test` PASS (exit 0) after
  `make smoke` (frame-cost judging the canonical log, verified passing against it
  immediately before), then a second `make test` PASS against the state the first
  left — `1480 passed, 4 skipped in 313.80s`, the same tests as the parity run's
  `1483 passed, 1 skipped`, the three extra skips being the frame-cost and
  startup live gates' sanctioned no-judgeable-log skips on the stub-replay state.
  `make cross` PASS (no undefined symbol); `make smoke` PASS (four scenes, scene 3
  AE 0 at the parity statistics: 2877 lit, non-black 0.0903, max luma 248).
- **Observation, not fixed here:** the pan test's `rc == 0` success path is
  unreachable in this tree — the pan-enabled smoke run fails the display checks
  (scenes 0–2 differ from the committed references by 13089–17799 px AE; scene 3's
  post-pan capture fails `mostly_black_sky` at 0.1006 against the `<= 0.1`
  threshold), so the recipe exits non-zero and the test reports the documented
  skip. That is the parity run's "1 skipped" and the reviewer's "one skip at 77%".
  The measurement log now lives in `build/pan_ares_stdout.log`, owned by this test
  and overwritten on each run; the frame-cost gate does not read it.
