# rom/Makefile -- the console build of "Star Field", mirroring
# /opt/libdragon-src/examples/rdpqdemo/Makefile.
#
# Build it with `make rom` from the repository root (the root target stages the
# packed catalog into $(N64_MKDFS_ROOT)/stars.bin first), or directly here with
# `make -C rom` once that file is staged.  This is the only Makefile in the
# repository that includes n64.mk, so the ROM link inputs (-ldragon,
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
# the DFS path a ROM opens is this directory's contents: stars.bin ends up at
# the DFS root and dfs_open("stars.bin") finds it).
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

# rom/main.c reports its startup stages with debugf, which debug.h turns into the
# no-op macro only when NDEBUG is defined.  n64.mk's console flags are
# -DN64 -O2 -Wall -Werror (n64.mk:84) and no -DNDEBUG, and this file adds no
# -DNDEBUG either, so those stage lines stay live in the ROM that is built here
# and reach ares' stdout through debug_init_emulog.  If a build ever adds
# -DNDEBUG, tests/test_rom_source.py fails rather than letting the log go silent.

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

$(obj): $(BUILD_DIR)/sim_pan.flags

$(BUILD_DIR)/%.o: %.c
	@mkdir -p $(dir $@)
	@echo "    [CC] $<"
	$(CC) -c $(CFLAGS) -o $@ $<

$(BUILD_DIR)/rom.elf: $(obj)

# The catalog is an input of this build, never something it can produce: say so
# plainly rather than letting mkdfs pack an empty filesystem/.
$(BUILD_DIR)/rom.dfs: $(N64_MKDFS_ROOT)/stars.bin

$(N64_MKDFS_ROOT)/stars.bin:
	@echo "rom: $(CURDIR)/$(N64_MKDFS_ROOT)/stars.bin does not exist, so the DragonFS image would be packed without the star catalog." >&2
	@echo "rom: build it and stage it first: run 'make rom' from the repository root (that target runs tools/pack_catalog.py into $(N64_MKDFS_ROOT)/stars.bin, then this file)." >&2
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

.PHONY: all clean FORCE
