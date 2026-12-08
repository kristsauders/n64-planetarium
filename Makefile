# Quality gates for n64-planetarium. Run from the repository root.
#
#   make lint          python3 -m ruff check src tools tests
#   make typecheck     compileall over every Python file, plus the annotation gate
#   make vectors       regenerate the reference vectors in tests/vectors/
#   make vectors-check regenerate them into a scratch copy and fail on any drift
#   make test          lint, then vectors-check, then python3 -m pytest -q tests,
#                      then test-c
#   make test-c        build tests/c/main.c against every src/sky/ unit with the
#                      library's own flags and run the whole-library vector harness,
#                      then build tests/c/render_main.c against src/render/starfield.c
#                      and the src/sky/ units it reaches and run the render harness
#   make cross         compile every src/sky/ unit and a MIPS stub main written
#                      into build/mips_stub.c with the VR4300 cross compiler, link
#                      the stub ELF with -lm and --no-undefined and fail on any
#                      symbol nm -u still reports
#   make rom           stage the packed star catalog and the packed constellation lines
#                      into rom/filesystem/stars.bin and rom/filesystem/constellations.bin
#                      with tools/pack_catalog.py and tools/pack_constellations.py, build
#                      the panel font rom/filesystem/DejaVuSansMono.font64 with
#                      $(N64_MKFONT), then build the console ROM by delegating to
#                      rom/Makefile with $(MAKE) -C rom
#   make clean         delete caches and build output; never touches tests/vectors/
#
# No target reaches the network: nothing here runs pip install, a skyfield data
# download or any other fetch. Every input is either committed in the repo
# (src/, tools/, tests/, data/) or produced by another target in this file.
#
# ruff is used as a Python module (`python3 -m ruff`) because no ruff
# console-script is guaranteed to be on PATH. Every ruff-using gate first probes
# that $(PYTHON) can actually import ruff: if it cannot, the gate stops with an
# explanatory message instead of reporting a vacuous success.
#
# make typecheck is the static gate that is available offline on this machine:
# no mypy/pyright/pytype is installed and installing one is not allowed. It
# checks what can be checked here -- that every Python file in the repository
# compiles, and that the src/ and tools/ APIs carry type annotations (ruff's
# flake8-annotations rules). A real type checker replaces this target when one
# becomes available; nothing else about the gates changes.
#
# The target names below are frozen: the console (C) side of the build appends a
# test-c target to `test` rather than restructuring these, so keep `lint`,
# `vectors`, `vectors-check`, `test` and `clean` as they are.
#
# ROM builds get their own Makefile in rom/, which is the only Makefile in the
# repository that includes n64.mk: the ROM link inputs and the console compile
# flags stay inside that sub-make, so nothing in this file links against them.
# `make rom` is the delegation target that reaches it -- it stages the packed
# catalog, the packed constellations and the panel font the DragonFS image packs and
# then hands the build over.
#
# `make cross` is the only host gate that touches the MIPS toolchain, and nothing
# in `make test` depends on it: the host gates stay runnable on a machine with no
# cross compiler, and cross says so out loud when the toolchain is missing.  The
# same is true of `make rom`: it needs $(N64_INST) and $(N64_INST)/include/n64.mk,
# and it is deliberately not a prerequisite of `test`.

PYTHON ?= python3

LINT_PATHS := src tools tests
COMPILE_PATHS := src tools tests conftest.py
ANNOTATED_PATHS := src tools

VECTOR_GENERATOR := tools/generate_vectors.py
VECTOR_DIR := tests/vectors

# The C harness gate: tests/c/main.c built against every src/sky/ translation
# unit with the library's own flags, so the gate builds the library exactly the
# way the console does.  Everything it writes stays under $(C_BUILD_DIR); the
# harness itself writes its worst-error report under build/.
CC ?= gcc
HOST_CFLAGS := -std=c99 -Wall -Wextra -Werror -O2
SKY_SRCS := src/sky/time.c src/sky/localtime.c src/sky/coords.c \
src/sky/observer.c src/sky/sun.c src/sky/moon.c src/sky/planets.c \
src/sky/twilight.c
C_HARNESS_SOURCES := $(SKY_SRCS) tests/c/main.c
C_BUILD_DIR := build/c
C_HARNESS_OBJECTS := $(addprefix $(C_BUILD_DIR)/,$(addsuffix .o,$(notdir $(basename $(C_HARNESS_SOURCES)))))

# The render harness gate: tests/c/render_main.c built against src/render/starfield.c,
# the three src/sky/ units that link reaches from there -- coords.c for the trig
# wrappers the projection uses, time.c for the angle normalization the look control
# wraps through, observer.c for the horizon basis -- and the three src/sky/ units the
# body placement rows call, sun.c, moon.c and planets.c -- with the same host flags and
# the same $(C_BUILD_DIR).  The twilight unit is not part of it: neither the projection
# nor the body rows call it, so it stays out of the link.
SRC_RENDER_SRCS := src/render/starfield.c
RENDER_HARNESS_SOURCES := src/sky/coords.c src/sky/time.c src/sky/observer.c \
src/sky/sun.c src/sky/moon.c src/sky/planets.c \
$(SRC_RENDER_SRCS) tests/c/render_main.c
RENDER_HARNESS_OBJECTS := $(addprefix $(C_BUILD_DIR)/,$(addsuffix .o,$(notdir $(basename $(RENDER_HARNESS_SOURCES)))))

# Shared guard for the C gate: with no working host compiler nothing is compiled
# and nothing is compared, so the gate says so instead of passing.  It probes
# what the gate actually needs -- that $(CC) compiles a trivial C file -- so a
# name that exists but is not a compiler is caught here too, not just a missing
# one.  The probe source and object live under $(C_BUILD_DIR) so clean removes
# them and nothing the probe writes escapes build/.
CC_PROBE := mkdir -p $(C_BUILD_DIR); \
printf 'int main(void) { return 0; }\n' > $(C_BUILD_DIR)/cc_probe.c; \
if ! $(CC) -std=c99 -c $(C_BUILD_DIR)/cc_probe.c -o $(C_BUILD_DIR)/cc_probe.o >/dev/null 2>&1; then \
echo "gate: $(CC) cannot compile a trivial C file, so tests/c/main.c was not compiled and no vector was compared." >&2; \
echo "gate: install a host C compiler, or point the gate at one: make test-c CC=/path/to/cc." >&2; \
echo "gate: this gate fails rather than passing without a compiler." >&2; \
rm -f $(C_BUILD_DIR)/cc_probe.c $(C_BUILD_DIR)/cc_probe.o; \
exit 2; fi; \
rm -f $(C_BUILD_DIR)/cc_probe.c $(C_BUILD_DIR)/cc_probe.o

# The cross gate: every src/sky/ unit plus a stub main written into
# $(CROSS_STUB_SOURCE), compiled with the VR4300 CPU/ABI flags n64.mk:80 uses on
# top of the library's own C flags, linked into an ELF under $(CROSS_BUILD_DIR)
# with the math library, and then checked for undefined symbols with nm -u.  It
# proves the library itself compiles and links for the console before any ROM
# target exists.
#
# The flags come from n64.mk:80 but n64.mk is deliberately *not* included: only
# -march=vr4300 -mtune=vr4300 -mabi=o64 are taken from it, and the rest of
# N64_CFLAGS and N64_LDFLAGS stays out on purpose -- -ffast-math would change the
# trig the committed vectors were generated with, -std=gnu17 is not the C99 the
# library is written in, -include ktls.h needs the libdragon headers, and
# -ldragon -ldragonsys -Tn64.ld needs a ROM layout this gate does not produce.
# The link is done by the compiler driver with -lm and -Wl,--no-undefined only;
# -Wl,-e,main names the entry because no crt0 is linked (neither libdragon's nor
# a newlib one is wanted here).
N64_INST ?= /opt/libdragon
CROSS_CC ?= $(N64_INST)/bin/mips64-elf-gcc
CROSS_NM ?= $(N64_INST)/bin/mips64-elf-nm
CROSS_LIBDIR := $(N64_INST)/mips64-elf/lib
CROSS_ABI_FLAGS := -march=vr4300 -mtune=vr4300 -mabi=o64
CROSS_FLAGS := $(CROSS_ABI_FLAGS) -std=c99 -Wall -Wextra -Werror -O2
CROSS_BUILD_DIR := build/mips
CROSS_STUB_SOURCE := build/mips_stub.c
CROSS_STUB_OBJECT := $(CROSS_BUILD_DIR)/mips_stub.o
CROSS_ELF := $(CROSS_BUILD_DIR)/mips_stub.elf
CROSS_SOURCES := $(SKY_SRCS) $(CROSS_STUB_SOURCE)
CROSS_OBJECTS := $(addprefix $(CROSS_BUILD_DIR)/,$(addsuffix .o,$(notdir $(basename $(CROSS_SOURCES)))))

# Shared guard for the cross gate: the cross compiler and the cross nm are what
# the gate needs, so a missing one is named by its expected path and the gate
# fails instead of compiling nothing and reporting success.
CROSS_PROBE := if [ ! -f "$(CROSS_CC)" ]; then \
echo "gate: the MIPS cross compiler $(CROSS_CC) does not exist, so no src/sky/ unit was compiled for the VR4300." >&2; \
echo "gate: install libdragon, or point the gate at a cross compiler: make cross N64_INST=/path/to/libdragon, or CROSS_CC=/path/to/mips64-elf-gcc." >&2; \
echo "gate: this gate fails rather than passing without a cross compiler." >&2; \
exit 2; fi; \
if [ ! -f "$(CROSS_NM)" ]; then \
echo "gate: $(CROSS_NM) does not exist, so the linked MIPS ELF cannot be checked for undefined symbols." >&2; \
echo "gate: install libdragon, or point the gate at an nm: make cross N64_INST=/path/to/libdragon, or CROSS_NM=/path/to/mips64-elf-nm." >&2; \
echo "gate: this gate fails rather than passing without the undefined-symbol check." >&2; \
exit 2; fi

# Shared guard for every gate that shells out to ruff.
RUFF_PROBE := if ! $(PYTHON) -c "import ruff" >/dev/null 2>&1; then \
echo "gate: $(PYTHON) cannot import the ruff module, so nothing was checked." >&2; \
echo "gate: install it into that interpreter (python3 -m pip install ruff)," >&2; \
echo "gate: or point PYTHON at one that has it: make lint PYTHON=/path/to/python." >&2; \
echo "gate: these gates fail rather than passing without a checker." >&2; \
exit 2; fi

# Shared guard for the vector gates: the generator is the only thing that writes
# $(VECTOR_DIR), so a missing generator is a hard gate failure, not a pass.
VECTOR_PROBE := if [ ! -f $(VECTOR_GENERATOR) ]; then \
echo "gate: $(VECTOR_GENERATOR) does not exist, so $(VECTOR_DIR) cannot be checked." >&2; \
echo "gate: the vector gates fail rather than passing without vectors to check." >&2; \
exit 2; fi

# The panel font staging (docs/specs/N64P-11-prd.yaml EPIC-3's Decision): the `rom`
# and `smoke` recipes build rom/filesystem/DejaVuSansMono.font64 from the committed
# DejaVu Sans Mono TTF with $(N64_MKFONT) -- the mkfont n64.mk:73 names -- limited to
# the glyphs the ROM prints by --charset data/fonts/panel-charset.txt, with the flag
# set /opt/libdragon-src/src/rdpq/mkfontbuiltin.sh uses (-s point size, --outline,
# --compress 0, -o output directory).  No build-time download and no whole-font build:
# the glyph limit is what keeps the texture small, and the staged .font64 is build
# output like the two packed binaries beside it -- rom/filesystem/ is gitignored and
# `make clean` removes it.
N64_MKFONT ?= $(N64_INST)/bin/mkfont

# Shared guard for the font staging step: the TTF and the charset file are the two
# committed inputs the panel font is built from, so a missing one is named by its path
# and the step fails before mkfont runs -- the same present-or-named voice SMOKE_PROBE
# and CC_PROBE use.
FONT_PROBE := missing_font_sources=""; \
for source in data/fonts/DejaVuSansMono.ttf data/fonts/panel-charset.txt; do \
[ -f "$$source" ] || missing_font_sources="$$missing_font_sources $$source"; \
done; \
if [ -n "$$missing_font_sources" ]; then \
echo "gate: the panel font build is missing its input$${missing_font_sources}." >&2; \
echo "gate: data/fonts/DejaVuSansMono.ttf and data/fonts/panel-charset.txt are the committed inputs" >&2; \
echo "gate: of the rom/filesystem/DejaVuSansMono.font64 staging step; this step fails rather than" >&2; \
echo "gate: staging a missing or partial font." >&2; \
exit 2; fi

# The emulator smoke gate: build the ROM the way `rom` does, boot it in ares under
# Xvfb with no audio, capture the emulated picture out of the ares window, scale it
# back to the 320x240 the ROM renders and hand it to tools/check_screenshot.py.  It
# is deliberately not a prerequisite of `test` and not a member of the host gate
# chain: it needs ares, Xvfb, ImageMagick and xwininfo, which the host gates never
# do.  Everything it writes stays under $(SMOKE_BUILD_DIR), which clean removes.
#
# The named constants are the tuning knobs the PRD (docs/specs/N64P-4-prd.yaml)
# freezes: the ROM the smoke runs, the captured-and-cropped picture the checker
# reads, and the three time bounds (window poll, fixed settle, hard wall-clock
# ceiling).  SMOKE_DISPLAY is the Xvfb display the whole run uses.
SMOKE_BUILD_DIR := build
SMOKE_ROM := rom/rom.z64
SMOKE_IMAGE := $(SMOKE_BUILD_DIR)/smoke.png
SMOKE_ARES_LOG := $(SMOKE_BUILD_DIR)/ares_stdout.log
SMOKE_CAPTURE := $(SMOKE_BUILD_DIR)/smoke_capture.png
SMOKE_CROP := $(SMOKE_BUILD_DIR)/smoke_crop.png
SMOKE_XVFB_LOG := $(SMOKE_BUILD_DIR)/xvfb_stdout.log
SMOKE_WAIT_SECONDS := 20
SMOKE_WINDOW_TIMEOUT_SECONDS := 30
SMOKE_TIMEOUT_SECONDS := 90
SMOKE_DISPLAY := :99

# The per-scene loop the smoke gate runs (docs/specs/N64P-17-prd.yaml EPIC-2).  The ROM
# boots into one fixed scene per SMOKE_SCENE build-knob row (rom/Makefile), so the gate
# captures each of these scene ids in turn; SMOKE_REFERENCE_DIR is where the committed
# 320x240 reference PNGs live (tests/references/scene0.png .. scene3.png); SMOKE_DIFF_FUZZ
# is the fuzz percentage compare measures the capture under, and SMOKE_MAX_DIFF_PIXELS is
# the per-scene differing-pixel ceiling the reference comparison allows at that fuzz.
#
# SMOKE_MAX_DIFF_PIXELS is calibrated, not guessed (docs/MEASUREMENTS.md's N64P-17
# section records the whole derivation): 17 captures of the four fixed scenes (scene 0
# five times, scenes 1-3 four times) through this same capture chain give 28 pairwise
# `compare -metric AE -fuzz 6%` counts, and every nonzero one is 296 or 298 differing
# pixels -- the one per-run variable a fixed-source boot has, the frame-time readout
# line ("%.1f" of ares' wall-clock delta_time; observed 16.7 and 33.4 ms), whose digits
# differ between runs.  Every identical-readout pair compares 0, and the diff bounding
# boxes of the nonzero pairs stay inside that one text row, so the star field, the
# horizon and the labels are run-for-run identical.  A differing glyph cell in that
# line costs about 99 pixels at 6% fuzz (296 and 298 over the three cells that change),
# and the widest plausible pair of "%.1f" readings -- a four-character reading against
# a five-character one, five cells changing -- bounds an unmeasured capture at about
# 495.  The ceiling is 1000: about twice that bound and about 3.4x the largest measured
# spread, so a host whose frame timing lands the readout on an unmeasured reading still
# passes while a real picture regression (which moves far more than one text row) fails.
SMOKE_SCENES := 0 1 2 3
SMOKE_REFERENCE_DIR := tests/references
SMOKE_MAX_DIFF_PIXELS := 1000
SMOKE_DIFF_FUZZ := 6

SMOKE_TOOLS := ares Xvfb import convert compare xwininfo timeout

# Shared guard for the smoke gate: every tool the recipe shells out to is probed with
# command -v (the same voice CC_PROBE and RUFF_PROBE use), so a launcher that is
# absent is named by its command name and the gate fails before Xvfb or ares start.
# The list is exactly what the recipe runs: `import` grabs the screen, `convert` crops
# and scales the grab (and is the checker's own fallback decode route), `compare`
# measures the scaled capture against the scene's committed reference, `timeout` bounds
# each of those steps, `xwininfo` finds the render surface, `ares` and `Xvfb` are the
# emulator and its display.
SMOKE_PROBE := missing=""; \
for tool in $(SMOKE_TOOLS); do \
command -v "$$tool" >/dev/null 2>&1 || missing="$$missing $$tool"; \
done; \
if [ -n "$$missing" ]; then \
echo "gate: make smoke needs$${missing}, and command -v cannot find it on PATH." >&2; \
echo "gate: install ares, Xvfb, ImageMagick (import, convert and compare), coreutils timeout," >&2; \
echo "gate: or make the launcher visible on PATH: make smoke PATH=/path/to/tools:$$PATH." >&2; \
echo "gate: this gate fails rather than starting a partial smoke run." >&2; \
exit 2; fi

# The second smoke guard reads the emulator's own words.  ares presents the N64 picture
# through paraLLEl-RDP, which needs a Vulkan driver; when it cannot get one it logs one of
# these lines and then shows a black canvas whatever the ROM draws (observed with ares
# 0aafd85 and no libvulkan.so.1 on PATH: "Vulkan init failed: No RDP rendering support",
# and the known-good examples/rdpqdemo ROM captured just as black).  Naming that here keeps
# an environment gap from being reported as a ROM that draws nothing, and exits 2, the code
# the checker also uses for an unusable environment.
SMOKE_RDP_FAILURE_PATTERN := No RDP rendering support|Vulkan init failed|Failed to create Vulkan instance|Found no Vulkan GPU
SMOKE_RDP_GUARD := rdp_failure="$$(grep -E -m1 '$(SMOKE_RDP_FAILURE_PATTERN)' $(SMOKE_ARES_LOG) 2>/dev/null || true)"; \
if [ -n "$$rdp_failure" ]; then \
echo "gate: smoke: ares reported no RDP renderer, so the emulated picture is black whatever the ROM draws." >&2; \
echo "gate: smoke: $(SMOKE_ARES_LOG) says: $$rdp_failure" >&2; \
echo "gate: smoke: ares' N64 core renders through paraLLEl-RDP and needs a Vulkan driver" >&2; \
echo "gate: smoke: (libvulkan.so.1 plus a Vulkan device, e.g. Mesa lavapipe); install one," >&2; \
echo "gate: smoke: or run make smoke where ares can create a Vulkan device." >&2; \
exit 2; fi

# `test` must run lint, then the vector check, then pytest, in that order, even
# under `make -j`; .NOTPARALLEL keeps every recipe in this file serialized.
.NOTPARALLEL:

.PHONY: lint lint-python typecheck vectors vectors-check test test-c cross rom smoke clean

lint: lint-python

lint-python:
	@set -e; \
	$(RUFF_PROBE); \
	echo "lint: $(PYTHON) -m ruff check $(LINT_PATHS)"; \
	$(PYTHON) -m ruff check $(LINT_PATHS)

typecheck:
	@set -e; \
	$(RUFF_PROBE); \
	echo "typecheck: $(PYTHON) -m compileall -q $(COMPILE_PATHS)"; \
	$(PYTHON) -m compileall -q $(COMPILE_PATHS); \
	echo "typecheck: $(PYTHON) -m ruff check --select ANN $(ANNOTATED_PATHS)"; \
	$(PYTHON) -m ruff check --select ANN $(ANNOTATED_PATHS)

vectors:
	@set -e; \
	$(VECTOR_PROBE); \
	echo "vectors: $(PYTHON) $(VECTOR_GENERATOR)"; \
	$(PYTHON) $(VECTOR_GENERATOR)

vectors-check:
	@set -e; \
	$(VECTOR_PROBE); \
	echo "vectors-check: $(PYTHON) $(VECTOR_GENERATOR) --check"; \
	$(PYTHON) $(VECTOR_GENERATOR) --check

test: lint vectors-check
	$(PYTHON) -m pytest -q tests
	$(MAKE) test-c

# The two host harnesses, built and run one after the other with the library's own
# flags and no ROM link input on either line.
#
# First the whole-library sky harness: compile every src/sky/ unit and tests/c/main.c,
# link them into build/c/sky_harness and run it.  It compares every committed vector at
# Beacon and at the cross-check sites inside the bands tests/vectors/sky_vectors.h
# publishes, prints its worst-error table on success and on failure alike, and exits
# nonzero on any band violation.
#
# Then the render harness: compile the src/sky/ units the render harness's link reaches
# -- the projection's three plus the sun, moon and planets the body placement rows call
# -- that unit itself and tests/c/render_main.c, link them into build/c/render_harness
# and run it.  It holds the gnomonic projection, the field of view, the off-screen rule,
# the magnitude map and the seven body places to what src/render/starfield.h and
# src/sky/sky.h document, and exits nonzero on any failed check.  Its objects share
# $(C_BUILD_DIR) with the sky harness and are built with the identical flags, so the two
# harnesses see the same compiled sky units.
test-c:
	@set -e; \
	$(CC_PROBE); \
	mkdir -p $(C_BUILD_DIR) build; \
	for source in $(C_HARNESS_SOURCES); do \
	object=$(C_BUILD_DIR)/`basename $$source .c`.o; \
	echo "test-c: $(CC) $(HOST_CFLAGS) -I . -c $$source -o $$object"; \
	$(CC) $(HOST_CFLAGS) -I . -c $$source -o $$object; \
	done; \
	echo "test-c: $(CC) $(HOST_CFLAGS) -o $(C_BUILD_DIR)/sky_harness $(C_HARNESS_OBJECTS) -lm"; \
	$(CC) $(HOST_CFLAGS) -o $(C_BUILD_DIR)/sky_harness $(C_HARNESS_OBJECTS) -lm; \
	echo "test-c: $(C_BUILD_DIR)/sky_harness"; \
	$(C_BUILD_DIR)/sky_harness; \
	for source in $(RENDER_HARNESS_SOURCES); do \
	object=$(C_BUILD_DIR)/`basename $$source .c`.o; \
	echo "test-c: $(CC) $(HOST_CFLAGS) -I . -c $$source -o $$object"; \
	$(CC) $(HOST_CFLAGS) -I . -c $$source -o $$object; \
	done; \
	echo "test-c: $(CC) $(HOST_CFLAGS) -o $(C_BUILD_DIR)/render_harness $(RENDER_HARNESS_OBJECTS) -lm"; \
	$(CC) $(HOST_CFLAGS) -o $(C_BUILD_DIR)/render_harness $(RENDER_HARNESS_OBJECTS) -lm; \
	echo "test-c: $(C_BUILD_DIR)/render_harness"; \
	$(C_BUILD_DIR)/render_harness

# The cross gate: write the stub main, compile every src/sky/ unit and the stub
# with $(CROSS_FLAGS) into $(CROSS_BUILD_DIR), link the ELF with the compiler
# driver and -lm --no-undefined, then fail on any symbol nm -u still reports.
# The stub calls one entry point per area (time, coords, sun, moon, planets,
# twilight, observer, localtime) and keeps every argument and result volatile:
# -O2 folds constant arguments and drops unused results, and a stub that folded
# away would link nothing and prove nothing.
cross:
	@set -e; \
	$(CROSS_PROBE); \
	mkdir -p $(CROSS_BUILD_DIR)
	@printf '%s\n' \
	'/* build/mips_stub.c -- the MIPS stub main written by the cross target. */' \
	'/* Generated by make cross: change the Makefile recipe, not this file. */' \
	'#include "sky.h"' \
	'' \
	'/* The gate links neither libc nor libdragon, which is the point of it, so' \
	' * the two platform entry points the library and the math library reach for' \
	' * live in this stub: __errno for the libm domain-error paths, and' \
	' * __assert_func for the assert() in src/sky/planets.c.  On the console both' \
	' * come from libdragon, whose nm output shows T __assert_func, and a fired' \
	' * assertion halts here because this stub has nothing to report it with. */' \
	'int *__errno(void);' \
	'void __assert_func(const char *file, int line, const char *func, const char *expr);' \
	'' \
	'int *__errno(void)' \
	'{' \
	'    static int err;' \
	'    return &err;' \
	'}' \
	'' \
	'void __assert_func(const char *file, int line, const char *func, const char *expr)' \
	'{' \
	'    volatile int halt;' \
	'' \
	'    (void)file;' \
	'    (void)line;' \
	'    (void)func;' \
	'    (void)expr;' \
	'    halt = 1;' \
	'    while (halt) {' \
	'    }' \
	'}' \
	'' \
	'/* One entry point per area, every argument and result volatile so that' \
	' * constant folding cannot turn this stub into one that links nothing. */' \
	'int main(void)' \
	'{' \
	'    const struct sky_observer *obs = &SKY_OBSERVER_BEACON;' \
	'    struct sky_time instant;' \
	'    struct sky_radec place;' \
	'    struct sky_altaz horizon;' \
	'    struct sky_vector unit;' \
	'    struct sky_state helio;' \
	'    struct sky_geocentric geo;' \
	'    struct sky_horizon_basis basis;' \
	'    struct sky_local_time local;' \
	'    volatile float ra;' \
	'    volatile float dec;' \
	'    volatile float degrees;' \
	'    volatile float radians;' \
	'    volatile float sidereal;' \
	'    volatile float axis;' \
	'    volatile float angle;' \
	'    volatile float distance;' \
	'    volatile const char *phase;' \
	'    volatile const char *twilight;' \
	'    volatile float offset;' \
	'    volatile double jd;' \
	'' \
	'    ra = 6.5f;' \
	'    dec = 24.0f;' \
	'    degrees = -12.5f;' \
	'    radians = 0.75f;' \
	'' \
	'    /* time (src/sky/time.c) */' \
	'    sky_time_build(2026, 3, 20, 12, 30, 0, obs, &instant);' \
	'    sidereal = instant.gmst_hours;' \
	'    sidereal = instant.lst_hours;' \
	'' \
	'    /* coords (src/sky/coords.c) */' \
	'    sky_unit_vector(ra, dec, &unit);' \
	'    axis = unit.x;' \
	'    angle = sky_sinf(radians);' \
	'    horizon = sky_altaz_from_equatorial(ra, dec, &instant, obs);' \
	'    angle = horizon.azimuth_degrees;' \
	'' \
	'    /* observer (src/sky/observer.c) */' \
	'    sky_observer_horizon_basis(obs, &basis);' \
	'    axis = basis.cos_latitude;' \
	'' \
	'    /* sun (src/sky/sun.c) */' \
	'    place = sky_sun_apparent_position(&instant);' \
	'    angle = place.dec_degrees;' \
	'    angle = sky_sun_altitude(&instant, obs);' \
	'' \
	'    /* moon (src/sky/moon.c) */' \
	'    place = sky_moon_geocentric_position(&instant);' \
	'    angle = place.ra_hours;' \
	'    distance = sky_moon_distance_km(&instant);' \
	'    phase = sky_moon_phase_name(&instant);' \
	'' \
	'    /* planets (src/sky/planets.c) */' \
	'    sky_heliocentric_state_vector("mars", &instant, &helio);' \
	'    distance = helio.distance_au;' \
	'    sky_geocentric_state_vector("mars", &instant, &geo);' \
	'    distance = geo.distance_au;' \
	'    place = sky_planet_geocentric_radec("mars", &instant);' \
	'    angle = place.dec_degrees;' \
	'    horizon = sky_planet_altaz("mars", &instant, obs);' \
	'    angle = horizon.altitude_degrees;' \
	'' \
	'    /* twilight (src/sky/twilight.c) */' \
	'    twilight = sky_twilight_class(degrees);' \
	'' \
	'    /* localtime (src/sky/localtime.c) */' \
	'    local.year = 2026;' \
	'    local.month = 11;' \
	'    local.day = 29;' \
	'    local.hour = 22;' \
	'    local.minute = 0;' \
	'    local.second = 0;' \
	'    offset = sky_us_eastern_offset_hours(&local);' \
	'    jd = skytime_jd_from_local(&local, -5.0f);' \
	'' \
	'    /* the volatile results are also summed so no store is dead */' \
	'    if (sidereal + axis + angle + distance + offset + jd != 0.0f) {' \
	'        return phase == twilight ? 0 : 0;' \
	'    }' \
	'    return 0;' \
	'}' > $(CROSS_STUB_SOURCE)
	@set -e; for source in $(CROSS_SOURCES); do \
	object=$(CROSS_BUILD_DIR)/`basename $$source .c`.o; \
	echo "cross: $(CROSS_CC) -c $$source -o $$object"; \
	$(CROSS_CC) $(CROSS_FLAGS) -I src/sky -c $$source -o $$object; \
	done
	@set -e; \
	echo "cross: $(CROSS_CC) -o $(CROSS_ELF) $(CROSS_OBJECTS) -lm"; \
	$(CROSS_CC) $(CROSS_ABI_FLAGS) -o $(CROSS_ELF) $(CROSS_OBJECTS) -L$(CROSS_LIBDIR) -lm -Wl,--no-undefined -Wl,-e,main; \
	undefined=`$(CROSS_NM) -u $(CROSS_ELF)`; \
	if [ -n "$$undefined" ]; then \
	echo "gate: $(CROSS_NM) -u $(CROSS_ELF) reports undefined symbols, so the linked ELF would not run on the console:" >&2; \
	echo "$$undefined" >&2; \
	exit 2; \
	fi; \
	echo "cross: $(CROSS_NM) -u $(CROSS_ELF) reports no undefined symbol."

# The console build: stage the packed catalog, the packed constellation lines and the
# panel font into rom/filesystem/ first -- that directory is rom/Makefile's
# N64_MKDFS_ROOT, so mkdfs packs stars.bin, constellations.bin and
# DejaVuSansMono.font64 into the DragonFS image rom/main.c opens -- and then hand the
# ROM build to rom/Makefile, the only Makefile here that includes
# n64.mk.  The packers and mkfont run from this file because the catalog, the stick
# figures and the font are inputs of the console build, never something rom/ can
# produce: rom/Makefile stops with a message if stars.bin, constellations.bin or
# DejaVuSansMono.font64 is not staged.
#
# The staging recipe is the dependency: `set -e` makes a packer or mkfont failure stop
# the target before the sub-make runs, so rom/ is never built against a missing or
# stale catalog, constellation or font binary.  --out-dir names the directory the same
# way make vectors names the vector directory for tools/generate_vectors.py, and
# mkfont's -o names it for the font.  FONT_PROBE runs before mkfont and names the
# committed font source that is missing when the TTF or the charset file is not there.
#
# `rom` is not a prerequisite of `test` and no recipe here repeats a ROM link
# input: -ldragon, -ldragonsys and -Tn64.ld belong to n64.mk inside rom/, and the
# host gates stay runnable with no MIPS toolchain because nothing in `test`
# reaches this target.  `rom` is the target that does need $(N64_INST).
#
# What a successful run leaves behind, per n64.mk's rules: the objects, the
# linked ELF and the packed DragonFS image under rom/build/ (rom/build/rom.elf,
# rom/build/rom.dfs), and the finished ROM where the sub-Makefile that asked for
# it lives (rom/rom.z64) -- n64.mk's %.z64 rule builds it as
# $(BUILD_DIR)/rom.z64.tmp and moves it out of $(BUILD_DIR).  The ROM outputs are
# gitignored, `make clean` removes rom/build/, rom/filesystem/stars.bin,
# rom/filesystem/constellations.bin, rom/filesystem/DejaVuSansMono.font64 and every
# *.z64 the find below names, and the next `make rom` regenerates stars.bin from
# data/bsc5.dat.gz, constellations.bin from
# data/constellations/constellations.lines.json byte for byte, and
# DejaVuSansMono.font64 from data/fonts/ with $(N64_MKFONT).
rom:
	@set -e; \
	mkdir -p rom/filesystem; \
	echo "rom: $(PYTHON) tools/pack_catalog.py --out-dir rom/filesystem"; \
	$(PYTHON) tools/pack_catalog.py --out-dir rom/filesystem; \
	echo "rom: $(PYTHON) tools/pack_constellations.py --out-dir rom/filesystem"; \
	$(PYTHON) tools/pack_constellations.py --out-dir rom/filesystem; \
	$(FONT_PROBE); \
	echo "rom: $(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16 --outline 1 --compress 0 -o rom/filesystem data/fonts/DejaVuSansMono.ttf"; \
	$(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16 --outline 1 --compress 0 -o rom/filesystem data/fonts/DejaVuSansMono.ttf; \
	echo "rom: $(MAKE) -C rom"; \
	$(MAKE) -C rom

# The emulator smoke gate.  It reaches the console build exactly the way `rom` does
# -- stage the packed catalog, the packed constellations and the panel font, then
# $(MAKE) -C rom -- and adds the capture pipeline on top, once per scene.  It is not a
# prerequisite of `test` and names no ROM link input; the only thing it adds beyond `rom`
# is ares under Xvfb and the ImageMagick/xwininfo capture.
#
# The gate loops over $(SMOKE_SCENES) (docs/specs/N64P-17-prd.yaml EPIC-2): one Xvfb for
# the whole run, and per scene $(MAKE) -C rom SMOKE_SCENE=n, an ares boot, the window
# poll, the RDP guard, the settle, the capture cropped and point-resized to
# $(SMOKE_BUILD_DIR)/smoke_scene<n>.png, the statistical checker, and the reference
# comparison: `compare -metric AE -fuzz $(SMOKE_DIFF_FUZZ)%` against
# $(SMOKE_REFERENCE_DIR)/scene<n>.png, with the diff image kept only when the scene
# fails.  A scene whose AE count is above SMOKE_MAX_DIFF_PIXELS -- or a compare error
# other than the documented mismatch exit or a timeout -- is reported with its scene id,
# measured count, threshold and diff path, and the loop moves on to the next scene,
# exiting 1 at the end so one run reports every broken scene; a missing reference, or a
# comparison the time bound killed, exits 2 and stops the run instead of blaming the
# display.  build/smoke.png stays as an alias for scene 0's capture.
#
# The whole pipeline runs in one shell so a single trap can kill ares and Xvfb on
# every exit path (build failure, window-not-found, timeout, checker failure): the
# EXIT trap reaps both PIDs, and the INT and TERM traps reap them and then exit with
# 130 and 143, so a signalled run never resumes the recipe and capture a dead emulator.
#
# $(SMOKE_TIMEOUT_SECONDS) is a real per-scene ceiling, not a checkpoint check: `start`
# is reset at the top of every scene so each gets a fresh window, `remaining` recomputes
# the time left after every phase, exits 2 once it is spent, and the five steps that can
# block (import, the two converts, the checker, the reference comparison) each run under
# `timeout -k 5 <seconds left>` so no single one of them can hang the gate.
#
# The ares window is located by its title (ares names it after the ROM file basename,
# "rom" for rom/rom.z64), and the crop is derived at runtime from xwininfo: the
# render surface is the largest unnamed child of that window, so the menu and status
# bars (named chrome, and the 10x10 class-ares helper) are excluded without any
# hardcoded pixel offset or a fixed scale assumption.  The cropped rectangle is then
# point-resized to the 320x240 the checker expects.
smoke:
	@set -e; \
	$(SMOKE_PROBE); \
	mkdir -p $(SMOKE_BUILD_DIR); \
	ares_pid=""; xvfb_pid=""; compare_failed=0; \
	cleanup() { \
	if [ -n "$$ares_pid" ]; then kill "$$ares_pid" 2>/dev/null || true; wait "$$ares_pid" 2>/dev/null || true; fi; \
	if [ -n "$$xvfb_pid" ]; then kill "$$xvfb_pid" 2>/dev/null || true; wait "$$xvfb_pid" 2>/dev/null || true; fi; \
	}; \
	trap cleanup EXIT; \
	trap 'cleanup; exit 130' INT; \
	trap 'cleanup; exit 143' TERM; \
	remaining() { left=$$(( $(SMOKE_TIMEOUT_SECONDS) - ($$(date +%s) - start) )); if [ $$left -le 0 ]; then echo "gate: smoke: the run passed its $(SMOKE_TIMEOUT_SECONDS) s wall-clock ceiling before $$1." >&2; exit 2; fi; }; \
	echo "smoke: staging the catalog, the constellations and the panel font"; \
	mkdir -p rom/filesystem; \
	$(PYTHON) tools/pack_catalog.py --out-dir rom/filesystem; \
	$(PYTHON) tools/pack_constellations.py --out-dir rom/filesystem; \
	$(FONT_PROBE); \
	echo "smoke: $(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16 --outline 1 --compress 0 -o rom/filesystem data/fonts/DejaVuSansMono.ttf"; \
	$(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16 --outline 1 --compress 0 -o rom/filesystem data/fonts/DejaVuSansMono.ttf; \
	echo "smoke: Xvfb $(SMOKE_DISPLAY) -screen 0 1280x960x24"; \
	Xvfb $(SMOKE_DISPLAY) -screen 0 1280x960x24 > $(SMOKE_XVFB_LOG) 2>&1 & \
	xvfb_pid=$$!; \
	ready=0; i=0; \
	while [ $$i -lt $(SMOKE_WINDOW_TIMEOUT_SECONDS) ]; do \
	if DISPLAY=$(SMOKE_DISPLAY) xwininfo -root >/dev/null 2>&1; then ready=1; break; fi; \
	sleep 1; i=$$((i+1)); \
	done; \
	if [ $$ready -ne 1 ]; then echo "gate: smoke: Xvfb $(SMOKE_DISPLAY) never became ready within $(SMOKE_WINDOW_TIMEOUT_SECONDS) s." >&2; exit 2; fi; \
	for scene in $(SMOKE_SCENES); do \
	start=$$(date +%s); \
	echo "smoke scene $$scene: $(MAKE) -C rom SMOKE_SCENE=$$scene"; \
	$(MAKE) -C rom SMOKE_SCENE=$$scene; \
	echo "smoke scene $$scene: DISPLAY=$(SMOKE_DISPLAY) ares --setting Audio/Driver=None $(SMOKE_ROM) (stdout -> $(SMOKE_ARES_LOG))"; \
	DISPLAY=$(SMOKE_DISPLAY) ares --setting Audio/Driver=None $(SMOKE_ROM) > $(SMOKE_ARES_LOG) 2>&1 & \
	ares_pid=$$!; \
	rom_win=""; i=0; \
	while [ $$i -lt $(SMOKE_WINDOW_TIMEOUT_SECONDS) ]; do \
	rom_win=$$(DISPLAY=$(SMOKE_DISPLAY) xwininfo -root -tree 2>/dev/null | sed -n 's/^[[:space:]]*\(0x[0-9a-fA-F]*\) "rom":.*/\1/p' | head -n 1); \
	if [ -n "$$rom_win" ]; then break; fi; \
	sleep 1; i=$$((i+1)); \
	done; \
	if [ -z "$$rom_win" ]; then echo "gate: smoke scene $$scene: the ares window \"rom\" was not found within $(SMOKE_WINDOW_TIMEOUT_SECONDS) s." >&2; exit 2; fi; \
	$(SMOKE_RDP_GUARD); \
	remaining the settle wait; \
	crop=$$(DISPLAY=$(SMOKE_DISPLAY) xwininfo -id $$rom_win -children 2>/dev/null | awk '{ if (match($$0, /has no name/)==0) next; if (match($$0, /[0-9]+x[0-9]+[+-][0-9]+[+-][0-9]+/)==0) next; geo=substr($$0, RSTART, RLENGTH); split(geo, g, /[x+-]/); area=(g[1]+0)*(g[2]+0); if (area <= best) next; abs=$$NF; if (match(abs, /^[+-][0-9]+/)==0) next; ax=substr(abs, RSTART, RLENGTH); tail=substr(abs, RSTART+RLENGTH); if (match(tail, /^[+-][0-9]+/)==0) next; ay=substr(tail, RSTART, RLENGTH); best=area; crop=g[1] "x" g[2] ax ay } END { print crop }'); \
	if [ -z "$$crop" ]; then echo "gate: smoke scene $$scene: xwininfo reported no render-surface geometry for $$rom_win." >&2; exit 2; fi; \
	sleep $(SMOKE_WAIT_SECONDS); \
	scene_image=$(SMOKE_BUILD_DIR)/smoke_scene$$scene.png; \
	echo "smoke scene $$scene: import -window root -> $(SMOKE_CAPTURE); crop $$crop -> $$scene_image"; \
	remaining capture; \
	echo "smoke scene $$scene: the remaining steps are each bounded by timeout -k 5 $$left s"; \
	rc=0; DISPLAY=$(SMOKE_DISPLAY) timeout -k 5 $$left import -window root $(SMOKE_CAPTURE) || rc=$$?; \
	if [ $$rc -ne 0 ]; then echo "gate: smoke scene $$scene: the screen capture failed with exit $$rc (bounded to $$left s)." >&2; exit 2; fi; \
	remaining crop; \
	rc=0; timeout -k 5 $$left convert $(SMOKE_CAPTURE) -crop $$crop +repage $(SMOKE_CROP) || rc=$$?; \
	if [ $$rc -ne 0 ]; then echo "gate: smoke scene $$scene: cropping the capture failed with exit $$rc (bounded to $$left s)." >&2; exit 2; fi; \
	remaining resize; \
	rc=0; timeout -k 5 $$left convert $(SMOKE_CROP) -filter point -resize 320x240! $$scene_image || rc=$$?; \
	if [ $$rc -ne 0 ]; then echo "gate: smoke scene $$scene: scaling the crop to 320x240 failed with exit $$rc (bounded to $$left s)." >&2; exit 2; fi; \
	if [ $$scene -eq 0 ]; then cp $$scene_image $(SMOKE_IMAGE); fi; \
	remaining the screenshot checker; \
	rc=0; timeout -k 5 $$left $(PYTHON) tools/check_screenshot.py --image $$scene_image --scene $$scene || rc=$$?; \
	if [ $$rc -eq 124 ] || [ $$rc -eq 137 ]; then echo "gate: smoke scene $$scene: the screenshot checker was killed by its $$left s bound." >&2; rc=2; fi; \
	kill "$$ares_pid" 2>/dev/null || true; wait "$$ares_pid" 2>/dev/null || true; ares_pid=""; \
	if [ $$rc -ne 0 ]; then exit $$rc; fi; \
	remaining the reference comparison; \
	reference=$(SMOKE_REFERENCE_DIR)/scene$$scene.png; \
	diff_image=$(SMOKE_BUILD_DIR)/smoke_scene$${scene}_diff.png; \
	if [ ! -f "$$reference" ]; then \
	echo "gate: smoke scene $$scene: the reference file $$reference does not exist, so the scene cannot be compared." >&2; \
	echo "gate: smoke: every scene in $(SMOKE_SCENES) is compared against its committed reference under $(SMOKE_REFERENCE_DIR)/." >&2; \
	echo "gate: smoke: a missing reference is an environment gap, not a display regression, so the run stops here." >&2; \
	exit 2; \
	fi; \
	rm -f "$$diff_image"; \
	rc=0; ae=$$(timeout -k 5 $$left compare -metric AE -fuzz $(SMOKE_DIFF_FUZZ)% "$$reference" "$$scene_image" "$$diff_image" 2>&1) || rc=$$?; \
	count=$$ae; case $$count in ''|*[!0-9]*) count="";; esac; \
	if [ -n "$$count" ] && [ $$rc -le 1 ] && [ $$count -le $(SMOKE_MAX_DIFF_PIXELS) ]; then \
	echo "smoke scene $$scene: AE $$count differing pixels at $(SMOKE_DIFF_FUZZ)% fuzz, within the SMOKE_MAX_DIFF_PIXELS ceiling of $(SMOKE_MAX_DIFF_PIXELS)."; \
	rm -f "$$diff_image"; \
	elif [ -n "$$count" ] && [ $$rc -le 1 ]; then \
	echo "gate: smoke scene $$scene: the capture differs from $$reference in $$count pixels (AE at $(SMOKE_DIFF_FUZZ)% fuzz), above the SMOKE_MAX_DIFF_PIXELS ceiling of $(SMOKE_MAX_DIFF_PIXELS)." >&2; \
	echo "gate: smoke scene $$scene: diff image $$diff_image; the run evaluates the remaining scenes before exiting 1." >&2; \
	compare_failed=1; \
	elif [ $$rc -eq 124 ] || [ $$rc -eq 137 ]; then \
	echo "gate: smoke scene $$scene: the reference comparison was killed by its $$left s bound." >&2; \
	echo "gate: smoke scene $$scene: a comparison timeout is an environment gap, not a display regression, so the run stops here." >&2; \
	exit 2; \
	else \
	echo "gate: smoke scene $$scene: the reference comparison failed with compare exit $$rc: $$ae" >&2; \
	echo "gate: smoke scene $$scene: SMOKE_MAX_DIFF_PIXELS is $(SMOKE_MAX_DIFF_PIXELS); diff image $$diff_image." >&2; \
	compare_failed=1; \
	fi; \
	done; \
	cleanup; \
	if [ $$compare_failed -ne 0 ]; then exit 1; fi; \
	exit 0

clean:
	rm -rf build .pytest_cache .ruff_cache
	rm -rf rom/build
	rm -f rom/filesystem/stars.bin
	rm -f rom/filesystem/constellations.bin
	rm -f rom/filesystem/DejaVuSansMono.font64
	find . -type d -name '__pycache__' -prune -exec rm -rf '{}' +
	find . -type f -name '*.pyc' -delete
	find . -type f \( -name '*.o' -o -name '*.d' -o -name '*.z64' -o -name '*.v64' \
	-o -name '*.n64' -o -name '*.dfs' -o -name '*.elf' \) -delete
