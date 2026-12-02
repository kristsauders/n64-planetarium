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

# rom/main.c reports its startup stages with debugf, which debug.h turns into the
# no-op macro only when NDEBUG is defined.  n64.mk's console flags are
# -DN64 -O2 -Wall -Werror (n64.mk:84) and no -DNDEBUG, and this file adds no
# -DNDEBUG either, so those stage lines stay live in the ROM that is built here
# and reach ares' stdout through debug_init_emulog.  If a build ever adds
# -DNDEBUG, tests/test_rom_source.py fails rather than letting the log go silent.

src := main.c $(notdir $(wildcard ../src/sky/*.c)) starfield.c
obj := $(src:%.c=$(BUILD_DIR)/%.o)

all: rom.z64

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

-include $(wildcard $(BUILD_DIR)/*.d)

.PHONY: all clean
