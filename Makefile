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
#   make rom           stage the packed star catalog into rom/filesystem/stars.bin
#                      with tools/pack_catalog.py, then build the console ROM by
#                      delegating to rom/Makefile with $(MAKE) -C rom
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
# catalog the DragonFS image packs and then hands the build over.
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
SKY_SRCS := src/sky/time.c src/sky/coords.c src/sky/observer.c src/sky/sun.c \
src/sky/moon.c src/sky/planets.c src/sky/twilight.c
C_HARNESS_SOURCES := $(SKY_SRCS) tests/c/main.c
C_BUILD_DIR := build/c
C_HARNESS_OBJECTS := $(addprefix $(C_BUILD_DIR)/,$(addsuffix .o,$(notdir $(basename $(C_HARNESS_SOURCES)))))

# The render harness gate: tests/c/render_main.c built against src/render/starfield.c
# and the three src/sky/ units that link reaches from there -- coords.c for the trig
# wrappers the projection uses, time.c for the angle normalization the look control
# wraps through, observer.c for the horizon basis -- with the same host flags and the
# same $(C_BUILD_DIR).  The sun, moon, planets and twilight units are not part of it:
# the projection is pure geometry and calls none of them, so they stay out of the link.
SRC_RENDER_SRCS := src/render/starfield.c
RENDER_HARNESS_SOURCES := src/sky/coords.c src/sky/time.c src/sky/observer.c \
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

# `test` must run lint, then the vector check, then pytest, in that order, even
# under `make -j`; .NOTPARALLEL keeps every recipe in this file serialized.
.NOTPARALLEL:

.PHONY: lint lint-python typecheck vectors vectors-check test test-c cross rom clean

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
# Then the render harness: compile the src/sky/ units src/render/starfield.c reaches,
# that unit itself and tests/c/render_main.c, link them into build/c/render_harness and
# run it.  It holds the gnomonic projection, the field of view, the off-screen rule and
# the magnitude map to what src/render/starfield.h documents, and exits nonzero on any
# failed check.  Its objects share $(C_BUILD_DIR) with the sky harness and are built
# with the identical flags, so the two harnesses see the same compiled sky units.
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
# twilight, observer) and keeps every argument and result volatile: -O2 folds
# constant arguments and drops unused results, and a stub that folded away would
# link nothing and prove nothing.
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
	'    /* the volatile results are also summed so no store is dead */' \
	'    if (sidereal + axis + angle + distance != 0.0f) {' \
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

# The console build: stage the packed catalog into rom/filesystem/ first -- that
# directory is rom/Makefile's N64_MKDFS_ROOT, so mkdfs packs stars.bin into the
# DragonFS image rom/main.c opens -- and then hand the ROM build to rom/Makefile,
# the only Makefile here that includes n64.mk.  The packer runs from this file
# because the catalog is an input of the console build, never something rom/ can
# produce: rom/Makefile stops with a message if stars.bin is not staged.
#
# The staging recipe is the dependency: `set -e` makes a packer failure stop the
# target before the sub-make runs, so rom/ is never built against a missing or
# stale catalog.  --out-dir names the directory the same way make vectors names
# the vector directory for tools/generate_vectors.py.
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
# gitignored, `make clean` removes rom/build/, rom/filesystem/stars.bin and every
# *.z64 the find below names, and the next `make rom` regenerates stars.bin from
# data/bsc5.dat.gz byte for byte.
rom:
	@set -e; \
	mkdir -p rom/filesystem; \
	echo "rom: $(PYTHON) tools/pack_catalog.py --out-dir rom/filesystem"; \
	$(PYTHON) tools/pack_catalog.py --out-dir rom/filesystem; \
	echo "rom: $(MAKE) -C rom"; \
	$(MAKE) -C rom

clean:
	rm -rf build .pytest_cache .ruff_cache
	rm -rf rom/build
	rm -f rom/filesystem/stars.bin
	find . -type d -name '__pycache__' -prune -exec rm -rf '{}' +
	find . -type f -name '*.pyc' -delete
	find . -type f \( -name '*.o' -o -name '*.d' -o -name '*.z64' -o -name '*.v64' \
	-o -name '*.n64' -o -name '*.dfs' -o -name '*.elf' \) -delete
