# N64P-17 one-time sensitivity demonstration

A one-time demonstration that the `make smoke` reference gate bites (ticket N64P-17
EPIC-4, "Gate rules, documentation and the one-time sensitivity demonstration"). A single
line of the shared display path was moved above the gate's tolerance, the gate was run,
the failure recorded, the line reverted, and the gate rerun green. No reference was
regenerated, no permanent test was added from this, and the edit is not committed: this
record is the only artifact the demonstration leaves behind.

## Header

| Field | Value |
| --- | --- |
| Ticket | N64P-17 |
| Bead | sensitivity-demo |
| Date (UTC) | 2026-12-08 |
| Base commit | b52601a1db68e5c27f3563b2760da9fc4610e9ad |
| Edited file | src/render/starfield.c (line 197) |
| Gate | `make smoke`, all four scenes, against tests/references/scene0.png .. scene3.png |
| Tolerance | SMOKE_MAX_DIFF_PIXELS 1000 differing pixels at 6% fuzz (Makefile; derivation in docs/MEASUREMENTS.md) |
| Run logs | the two runs were teed to build/sensitivity-demo-fail.log and build/sensitivity-demo-revert.log; the repository's own test suite runs `make clean` (tests/test_make_gate.py) partway through, which deleted those build-output copies. The full verbatim output of both runs persists in the ticket's runtime log .ticket/runtime/execution-log.ai.jsonl (runtime state, not a committed artifact); every gate line that decides the verdict is quoted verbatim below. |

## The edited line

One line of the shared display path, the screen half-width every projection and the
horizon line are built from (src/render/starfield.c:197). `STARFIELD_SCREEN_HALF_WIDTH`
is read by `starfield_project`, `starfield_project_vector` and `starfield_horizon_line`,
so the change moves the whole drawn sky -- stars, planets, Moon, labels and the horizon
line -- 16 px to the right in every scene, which is the "every scene's picture shifts"
the PRD's implementation step asks of the demonstration. It is far above the tolerance:
the measured AE counts below are 7x to 10x the 1000-pixel ceiling.

```diff
-#define STARFIELD_SCREEN_HALF_WIDTH (STARFIELD_SCREEN_WIDTH * 0.5f)
+#define STARFIELD_SCREEN_HALF_WIDTH (STARFIELD_SCREEN_WIDTH * 0.55f)
```

## The failing run (edit in place)

`make smoke` with the line above applied. The statistical checker PASSed every scene
(the picture is still a lit, coloured star field on black -- the edit moves stars, it
does not blank them), and every one of the four reference comparisons failed above the
ceiling. Verbatim gate output, one block per scene:

```text
PASS build/smoke_scene0.png: 320x240, 3205 lit of 69120 counted pixels (7680 excluded in the text box, 889 lit there), 197 blue-white and 359 orange-red of the lit pixels, non-black fraction 0.0917, max luma 248
gate: smoke scene 0: the capture differs from tests/references/scene0.png in 9800 pixels (AE at 6% fuzz), above the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
gate: smoke scene 0: diff image build/smoke_scene0_diff.png; the run evaluates the remaining scenes before exiting 1.
```

```text
PASS build/smoke_scene1.png: 320x240, 2481 lit of 69120 counted pixels (7680 excluded in the text box, 884 lit there), 219 blue-white and 372 orange-red of the lit pixels, non-black fraction 0.0581, max luma 248
gate: smoke scene 1: the capture differs from tests/references/scene1.png in 6953 pixels (AE at 6% fuzz), above the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
gate: smoke scene 1: diff image build/smoke_scene1_diff.png; the run evaluates the remaining scenes before exiting 1.
```

```text
PASS build/smoke_scene2.png: 320x240, 2793 lit of 69120 counted pixels (7680 excluded in the text box, 942 lit there), 402 blue-white and 445 orange-red of the lit pixels, non-black fraction 0.0714, max luma 247
gate: smoke scene 2: the capture differs from tests/references/scene2.png in 8643 pixels (AE at 6% fuzz), above the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
gate: smoke scene 2: diff image build/smoke_scene2_diff.png; the run evaluates the remaining scenes before exiting 1.
```

```text
PASS build/smoke_scene3.png: 320x240, 2855 lit of 69120 counted pixels (7680 excluded in the text box, 866 lit there), 86 blue-white and 144 orange-red of the lit pixels, non-black fraction 0.0914, max luma 248
gate: smoke scene 3: the capture differs from tests/references/scene3.png in 8476 pixels (AE at 6% fuzz), above the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
gate: smoke scene 3: diff image build/smoke_scene3_diff.png; the run evaluates the remaining scenes before exiting 1.
make: *** [Makefile:588: smoke] Error 1
```

First reported failing scene: scene 0, 9800 differing pixels (AE at 6% fuzz). All four
scenes failed:

| Scene | AE count at 6% fuzz | Ceiling | Diff image written |
| --- | --- | --- | --- |
| 0 | 9800 | 1000 | build/smoke_scene0_diff.png |
| 1 | 6953 | 1000 | build/smoke_scene1_diff.png |
| 2 | 8643 | 1000 | build/smoke_scene2_diff.png |
| 3 | 8476 | 1000 | build/smoke_scene3_diff.png |

Exit status: the gate recipe exited 1 (`make: *** [Makefile:588: smoke] Error 1` is
make reporting the recipe's own exit status 1), the verdict the PRD's api_contracts
names -- "0 all scenes pass; 1 a reference comparison or checker failure". GNU make's
own process then exits 2, its fixed code for any failed recipe, so the shell saw
`make smoke` exit 2 while the gate verdict was 1; the demonstration records both as
observed.

The four diff images were verified on disk immediately after the failing run, before
the revert (`ls -la build/smoke_scene*_diff.png`; the images' own mtimes are 2026-12-08
13:00-13:02 UTC):

```text
-rw-r--r-- 1 node node 24840 Dec  8 13:00 build/smoke_scene0_diff.png
-rw-r--r-- 1 node node 20366 Dec  8 13:01 build/smoke_scene1_diff.png
-rw-r--r-- 1 node node 24693 Dec  8 13:01 build/smoke_scene2_diff.png
-rw-r--r-- 1 node node 18831 Dec  8 13:02 build/smoke_scene3_diff.png
```

They are build output under the gitignored `build/` directory, not committed: the green
rerun below deletes each one on its pass path (`rm -f` before and after a passing
compare), which is the gate's designed behaviour -- diff images are kept only for
scenes that fail in the run that wrote them. The evidence this record carries is the
verbatim gate output above, which names each scene's measured count and diff path, plus
the listing above; regenerating the images would mean re-applying the edit, which the
demonstration does not do.

## The revert and the green rerun

The line was reverted with `git checkout -- src/render/starfield.c` (the file is back to
`#define STARFIELD_SCREEN_HALF_WIDTH (STARFIELD_SCREEN_WIDTH * 0.5f)` at line 197, and
`git status` shows no modification), and `make smoke` was rerun unchanged. Verbatim
per-scene verdicts:

```text
smoke scene 0: AE 0 differing pixels at 6% fuzz, within the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
smoke scene 1: AE 0 differing pixels at 6% fuzz, within the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
smoke scene 2: AE 0 differing pixels at 6% fuzz, within the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
smoke scene 3: AE 0 differing pixels at 6% fuzz, within the SMOKE_MAX_DIFF_PIXELS ceiling of 1000.
```

`make smoke` exited 0. No reference was regenerated: the run writes nothing under
tests/references/ (the gate only compares against it), `git status --short
tests/references/` is empty after the rerun, and the four committed references keep the
blob hashes of the base commit. Each scene's AE 0 also confirms the capture chain is
run-for-run identical to the references again, so the failing run's counts were the
edit's, not the machine's.

## What this demonstration does not leave behind

- The edit is reverted and not committed; src/render/starfield.c is byte-identical to
  the base commit after the demonstration.
- No permanent test asserts the failure: the gate's failure path is already covered by
  tests/test_smoke_gate_integration.py's synthetic compare fixtures and
  tests/test_make_gate_smoke.py's recipe assertions, so this demonstration adds no test.
- No reference was regenerated, so docs/DECISIONS.md gains no regeneration entry from
  this.