# rom/Makefile -- the console build of "Star Field", mirroring
# /opt/libdragon-src/examples/rdpqdemo/Makefile.
#
# Build it with `make rom` from the repository root (the root target stages the
# packed catalog and the packed constellation lines into
# $(N64_MKDFS_ROOT)/stars.bin and $(N64_MKDFS_ROOT)/constellations.bin, builds the
# panel font into $(N64_MKDFS_ROOT)/DejaVuSansMono.font64, and only then runs this
# file), or directly here with `make -C rom` once those files are staged.  This is the only
# Makefile in the repository that includes n64.mk, so the ROM link inputs (-ldragon,
# -ldragonsys, -Tn64.ld) and n64.mk's console flags (-ffast-math, -std=gnu17,
# -include ktls.h) stay out of the host gates in the root Makefile; they apply
# here, where the console build wants exactly them.
#
# n64.mk drives the chain: %.z64 attaches the VR4300 CPU/ABI flags and the
# libdragon link to every target beneath it, $(BUILD_DIR)/%.o compiles with
# them, %.dfs packs $(N64_MKDFS_ROOT) with mkdfs, and rom.z64 hands the .elf
# and the .dfs to n64tool to make the .z64.

BUILD_DIR := build

# n64.mk's DragonFS root directory (its own default, spelled out here because
# the DFS path a ROM opens is this directory's contents: stars.bin,
# constellations.bin and DejaVuSansMono.font64 all end up at the DFS root, so
# dfs_open("stars.bin") finds the catalog, dfs_open("constellations.bin") finds
# the stick figures and rdpq_font_load("rom:/DejaVuSansMono.font64") finds the
# panel font).
N64_MKDFS_ROOT := filesystem

include $(N64_INST)/include/n64.mk

# The library units live outside this directory.  n64.mk's own compile rule can
# only see $(SOURCE_DIR)/%.c -- a source next to this Makefile -- so the sky and
# render units are put on VPATH and compiled by the rule below.  -I.. travels in
# the global CFLAGS instead of a single recipe so that whichever of the two
# compile rules make picks for a given object, the include path is the same one
# the host harness uses (root Makefile: -I .), which is how
# "src/sky/sky.h" and "src/render/starfield.h" resolve.
VPATH := ../src/sky:../src/render
CFLAGS += -I..

# The compile-time simulated pan (docs/specs/N64P-9-prd.yaml US-7's Decision): build the
# measurement ROM with `make -C rom SIMULATED_PAN_FRAMES=120` (or `make rom
# SIMULATED_PAN_FRAMES=120` / `make smoke SIMULATED_PAN_FRAMES=120` from this repository's
# root, which hands the command-line variable down to this file through $(MAKE) -C rom) and
# rom/main.c's stick_delta_degrees feeds the frame loop a fixed azimuth/altitude delta for
# that many frames, so ares measures a fixed pan sequence with no runtime control added.
#
# The default is 0, and SIMULATED_PAN_FRAMES > 0 is the only condition under which any of
# that code exists in main.c, so the default build compiles the same frame loop it compiled
# before this variable existed: `make rom` with no command line gets -DSIMULATED_PAN_FRAMES=0
# and every simulated line is dropped by the preprocessor.  This is a build-time knob, so it
# travels in CFLAGS like -I.. rather than in a recipe, where n64.mk's %.z64 rule would miss it.
SIMULATED_PAN_FRAMES ?= 0
CFLAGS += -DSIMULATED_PAN_FRAMES=$(SIMULATED_PAN_FRAMES)

# The starting state of the constellation lines, for measurement only: `make rom LINES=0`
# (or `make -C rom LINES=0` / `make smoke LINES=0` from this repository's root, which hands
# the command-line variable down through $(MAKE) -C rom) builds a ROM whose very first frame
# already draws no stick figures, so a screenshot or a frame-time run compares the
# line-drawn field with the field without the line stage without asking anybody to press
# C-down on an emulated console mid-capture.  The default is 1, which is the state the
# shipping ROM opens in (docs/specs/N64P-5-prd.yaml's reliability constraint), so `make rom`
# builds the ROM it always built.
#
# LINES_DEFAULT is the value of rom/main.c's g_lines_on initializer and nothing else: the C-down
# toggle of rom/main.c flips that same flag at runtime in every build, LINES=0 does not remove the
# line stage, the clipping or the star drawing, and no acceptance criterion of N64P-5 depends on
# this variable.  It is a measurement aid, not a player-facing feature.
LINES ?= 1
CFLAGS += -DLINES_DEFAULT=$(LINES)

# The default UTC offset of the session, in hours (docs/specs/N64P-7-prd.yaml's Decision):
# `make rom UTC_OFFSET=-8` (or `make -C rom UTC_OFFSET=-8` / `make smoke UTC_OFFSET=-8` from
# this repository's root, which hands the command-line variable down through $(MAKE) -C rom)
# builds a ROM whose default session offset is -8, carried into the session by rom/main.c's
# single default-offset source SKY_UTC_OFFSET_DEFAULT; the set-time screen overrides the
# session offset in RAM only, never this define, and an edited instant is lost on reset.
#
# The default is -5, US Eastern standard time -- the offset the Beacon site keeps with DST
# off -- so `make rom` builds the ROM the session starts in without asking anybody to pass a
# value.  Like the two knobs above it travels in CFLAGS rather than in a recipe, where
# n64.mk's %.z64 rule would miss it.
UTC_OFFSET ?= -5
CFLAGS += -DSKY_UTC_OFFSET_DEFAULT=$(UTC_OFFSET)

# The starting rung of the shoulder-button time-speed ladder, for measurement only
# (docs/specs/N64P-8-prd.yaml's Decision): the rung index 0..3 selects the speed the
# session opens at -- 0 = 1x (live time), 1 = 60x, 2 = 600x, 3 = 3600x, the rungs of
# src/sky/sky.h's skytime_speed_steps -- so `make smoke TIME_SPEED=<rung>` (or
# `make -C rom TIME_SPEED=<rung>`, or `make rom TIME_SPEED=<rung>` from this repository's
# root, which hands the command-line variable down through $(MAKE) -C rom) measures a
# running frame deterministically, with no controller press on an emulated console
# mid-capture.  The default is 0, the live-time rung the session opens in today, so
# `make rom` builds the ROM it always built.  Like the knobs above it travels in CFLAGS
# rather than in a recipe, where n64.mk's %.z64 rule would miss it.
TIME_SPEED ?= 0
CFLAGS += -DSKY_TIME_SPEED_DEFAULT=$(TIME_SPEED)

# The starting rung of the shoulder-button zoom ladder, for measurement only
# (docs/specs/N64P-12-prd.yaml EPIC-1's ladder): the rung index 0..4 selects the
# field of view the session opens at -- 0 = 90 deg, 1 = 60 deg, 2 = 40 deg,
# 3 = 25 deg and 4 = 10 deg, the rungs of src/render/starfield.h's zoom ladder,
# whose own lookup starfield_fov_degrees clamps an out-of-range step onto the end
# it is past -- so `make smoke ZOOM_STEP=<rung>` (or `make -C rom ZOOM_STEP=<rung>`,
# or `make rom ZOOM_STEP=<rung>` from this repository's root, which hands the
# command-line variable down through $(MAKE) -C rom) opens the ROM at that rung and
# measures a frame at it deterministically, with no controller press on an emulated
# console mid-capture.  The default is 0, the widest rung -- the fixed 90 x 67.5
# degree view the ROM shipped with -- so `make rom` builds the ROM it always built.
# Like the knobs above it travels in CFLAGS rather than in a recipe, where n64.mk's
# %.z64 rule would miss it.
ZOOM_STEP ?= 0
CFLAGS += -DZOOM_STEP=$(ZOOM_STEP)

# The fixed smoke scene the ROM boots into, for measurement only
# (docs/specs/N64P-17-prd.yaml EPIC-1): the row index 0..3 of rom/main.c's
# g_smoke_scenes selects the instant, opening view and label tier the session
# boots at -- 0 = today's fixed night (the picture the ROM shipped
# with), 1 = the same instant and view on the bodies-only label tier, 2 = a
# distinct night instant on the bodies-only tier with the bodies that scene
# names above the horizon (Moon, Mars and Jupiter in the opening view, Venus up
# just off its left edge), the Sun below the horizon on purpose because the
# statistical smoke gate measures a night sky (docs/DECISIONS.md records the
# departure from the PRD's Sun-above-the-horizon wording for this scene),
# 3 = the fixed night at altitude 2 on the widest rung so the horizon and
# compass fill the frame -- and `make smoke SMOKE_SCENE=<row>` (or
# `make -C rom SMOKE_SCENE=<row>`, or `make rom SMOKE_SCENE=<row>` from this
# repository's root, which hands the command-line variable down through
# $(MAKE) -C rom) boots the ROM straight into that scene with no controller
# press on an emulated console mid-capture.  The default is 0, the scene the
# ROM already booted, so `make rom` builds the ROM it always built.  Like the
# knobs above it travels in CFLAGS rather than in a recipe, where n64.mk's
# %.z64 rule would miss it.
SMOKE_SCENE ?= 0
CFLAGS += -DSMOKE_SCENE=$(SMOKE_SCENE)

# rom/main.c reports its startup stages with debugf, which debug.h turns into the
# no-op macro only when NDEBUG is defined.  n64.mk's console flags are
# -DN64 -O2 -Wall -Werror (n64.mk:84) and no -DNDEBUG, and this file adds no
# -DNDEBUG either, so those stage lines stay live in the ROM that is built here
# and reach ares' stdout through debug_init_emulog.  If a build ever adds
# -DNDEBUG, tests/test_make_gate.py's test_rom_dry_run_never_defines_ndebug fails
# on the make -n -C rom dry run rather than letting the log go silent.

src := main.c $(notdir $(wildcard ../src/sky/*.c)) starfield.c
obj := $(src:%.c=$(BUILD_DIR)/%.o)

all: rom.z64

# The objects are compiled with -DSIMULATED_PAN_FRAMES in CFLAGS, and a make run decides
# nothing from a command-line variable it has already used: without something on disk naming
# the value, `make rom SIMULATED_PAN_FRAMES=120` straight after a default build would find
# every $(BUILD_DIR)/%.o up to date, relink the objects of the old define and call the
# result a simulated-pan ROM.  This stamp is what those objects depend on for that: its
# contents are the value, it is rewritten only when the value changed, and so it makes the
# objects (and the ROM) rebuild when a build asks for a different N and leave them alone
# when it asks for the same one again.  It lives in $(BUILD_DIR), which .gitignore ignores
# and clean removes.
$(BUILD_DIR)/sim_pan.flags: FORCE
	@mkdir -p $(BUILD_DIR); \
	printf 'SIMULATED_PAN_FRAMES=%s\n' '$(SIMULATED_PAN_FRAMES)' > $@.new; \
	if cmp -s $@ $@.new 2>/dev/null; then rm -f $@.new; else mv $@.new $@; fi

# The same arrangement for the lines knob: without it, `make rom LINES=0` straight after a
# default build would find every $(BUILD_DIR)/%.o up to date, relink the objects compiled with
# -DLINES_DEFAULT=1 and call the result a lines-off ROM.  Separate stamps rather than one file
# holding both values, so a build that changes only one knob rebuilds because of the stamp that
# changed and leaves the other stamp's contents alone.
$(BUILD_DIR)/lines.flags: FORCE
	@mkdir -p $(BUILD_DIR); \
	printf 'LINES_DEFAULT=%s\n' '$(LINES)' > $@.new; \
	if cmp -s $@ $@.new 2>/dev/null; then rm -f $@.new; else mv $@.new $@; fi

# The same arrangement for the UTC-offset knob: without it, `make rom UTC_OFFSET=-8` straight
# after a default build would find every $(BUILD_DIR)/%.o up to date, relink the objects
# compiled with -DSKY_UTC_OFFSET_DEFAULT=-5 and call the result a -8-offset ROM.  One stamp
# per knob, like the two above rather than one file holding all three values, so a build that
# changes only one knob rebuilds because of the stamp that changed and leaves the other
# stamps' contents alone.
$(BUILD_DIR)/utc_offset.flags: FORCE
	@mkdir -p $(BUILD_DIR); \
	printf 'SKY_UTC_OFFSET_DEFAULT=%s\n' '$(UTC_OFFSET)' > $@.new; \
	if cmp -s $@ $@.new 2>/dev/null; then rm -f $@.new; else mv $@.new $@; fi

# The same arrangement for the time-speed knob: without it, `make rom TIME_SPEED=2`
# straight after a default build would find every $(BUILD_DIR)/%.o up to date, relink
# the objects compiled with -DSKY_TIME_SPEED_DEFAULT=0 and call the result a 600x ROM.
# One stamp per knob, like the three above rather than one file holding all four values,
# so a build that changes only one knob rebuilds because of the stamp that changed and
# leaves the other stamps' contents alone.
$(BUILD_DIR)/time_speed.flags: FORCE
	@mkdir -p $(BUILD_DIR); \
	printf 'SKY_TIME_SPEED_DEFAULT=%s\n' '$(TIME_SPEED)' > $@.new; \
	if cmp -s $@ $@.new 2>/dev/null; then rm -f $@.new; else mv $@.new $@; fi

# The same arrangement for the zoom-step knob: without it, `make rom ZOOM_STEP=4`
# straight after a default build would find every $(BUILD_DIR)/%.o up to date,
# relink the objects compiled with -DZOOM_STEP=0 and call the result a 10-degree
# ROM.  One stamp per knob, like the four above rather than one file holding all
# five values, so a build that changes only one knob rebuilds because of the stamp
# that changed and leaves the other stamps' contents alone.
$(BUILD_DIR)/zoom_step.flags: FORCE
	@mkdir -p $(BUILD_DIR); \
	printf 'ZOOM_STEP=%s\n' '$(ZOOM_STEP)' > $@.new; \
	if cmp -s $@ $@.new 2>/dev/null; then rm -f $@.new; else mv $@.new $@; fi

# The same arrangement for the smoke-scene knob: without it, `make rom SMOKE_SCENE=2`
# straight after a default build would find every $(BUILD_DIR)/%.o up to date,
# relink the objects compiled with -DSMOKE_SCENE=0 and call the result a scene-2 ROM.
# One stamp per knob, like the five above rather than one file holding all six values,
# so a build that changes only one knob rebuilds because of the stamp that changed and
# leaves the other stamps' contents alone.
$(BUILD_DIR)/smoke_scene.flags: FORCE
	@mkdir -p $(BUILD_DIR); \
	printf 'SMOKE_SCENE=%s\n' '$(SMOKE_SCENE)' > $@.new; \
	if cmp -s $@ $@.new 2>/dev/null; then rm -f $@.new; else mv $@.new $@; fi

$(obj): $(BUILD_DIR)/sim_pan.flags
$(obj): $(BUILD_DIR)/lines.flags
$(obj): $(BUILD_DIR)/utc_offset.flags
$(obj): $(BUILD_DIR)/time_speed.flags
$(obj): $(BUILD_DIR)/zoom_step.flags
$(obj): $(BUILD_DIR)/smoke_scene.flags

$(BUILD_DIR)/%.o: %.c
	@mkdir -p $(dir $@)
	@echo "    [CC] $<"
	$(CC) -c $(CFLAGS) -o $@ $<

$(BUILD_DIR)/rom.elf: $(obj)

# The catalog, the stick figures and the panel font are inputs of this build, never
# something it can produce: say so plainly rather than letting mkdfs pack an empty or
# half-empty filesystem/.
$(BUILD_DIR)/rom.dfs: $(N64_MKDFS_ROOT)/stars.bin
$(BUILD_DIR)/rom.dfs: $(N64_MKDFS_ROOT)/constellations.bin
$(BUILD_DIR)/rom.dfs: $(N64_MKDFS_ROOT)/DejaVuSansMono.font64
$(BUILD_DIR)/rom.dfs: check-constellations

# A staged constellations.bin that is present but no longer the bytes the committed
# GeoJSON gives would otherwise be packed into the ROM unexamined (the root recipes
# re-stage it, but a direct `make -C rom` after an edit to data/constellations/ would
# not).  The packer's own --check compares the staged file against regenerated bytes in
# memory, prints a DRIFT line naming the file, and exits 1, which stops this build
# before mkdfs runs.  FORCE makes it run on every build: it reads a file this Makefile
# never produces, so make has no timestamp to decide from.
check-constellations: FORCE
	@python3 ../tools/pack_constellations.py --check --out-dir $(N64_MKDFS_ROOT)

$(N64_MKDFS_ROOT)/stars.bin:
	@echo "rom: $(CURDIR)/$(N64_MKDFS_ROOT)/stars.bin does not exist, so the DragonFS image would be packed without the star catalog." >&2
	@echo "rom: build it and stage it first: run 'make rom' from the repository root (that target runs tools/pack_catalog.py into $(N64_MKDFS_ROOT)/stars.bin, then this file)." >&2
	@exit 2

$(N64_MKDFS_ROOT)/constellations.bin:
	@echo "rom: $(CURDIR)/$(N64_MKDFS_ROOT)/constellations.bin does not exist, so the DragonFS image would be packed without the constellation lines." >&2
	@echo "rom: build it and stage it first: run 'make rom' from the repository root (that target runs tools/pack_constellations.py into $(N64_MKDFS_ROOT)/constellations.bin, then this file)." >&2
	@exit 2

$(N64_MKDFS_ROOT)/DejaVuSansMono.font64:
	@echo "rom: $(CURDIR)/$(N64_MKDFS_ROOT)/DejaVuSansMono.font64 does not exist, so the DragonFS image would be packed without the panel font." >&2
	@echo "rom: build it and stage it first: run 'make rom' from the repository root (that target runs mkfont with --charset data/fonts/panel-charset.txt -s 16 --outline 1 --compress 0 into $(N64_MKDFS_ROOT)/DejaVuSansMono.font64, then this file)." >&2
	@exit 2

rom.z64: N64_ROM_TITLE="Star Field"
rom.z64: $(BUILD_DIR)/rom.dfs

clean:
	rm -rf $(BUILD_DIR) rom.z64

# The stamp's prerequisite that is never a file: it is what makes the stamp recipe run on
# every build, so the recipe is the thing that compares the value and decides whether to
# touch the stamp.
FORCE:

-include $(wildcard $(BUILD_DIR)/*.d)

.PHONY: all clean FORCE check-constellations
