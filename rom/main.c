/* rom/main.c -- the console program of "Star Field" (docs/PLAN.md step 4).
 *
 * One night -- the RTC's when a clock answers, the fixed instant otherwise --
 * one pannable window onto it:
 *
 *   1. Load the packed catalog that tools/pack_catalog.py stages into the ROM's
 *      DragonFS image (rom/Makefile's N64_MKDFS_ROOT), validating its header
 *      before a single record is trusted, and the packed stick figures
 *      tools/pack_constellations.py stages into the same image the same way.
 *   2. Resolve the time source once at boot (docs/specs/N64P-7-prd.yaml
 *      EPIC-1): the cartridge RTC when rtc_init() finds a hardware source and
 *      the clock reading is inside the library's calendar range, the fixed
 *      instant docs/specs/N64P-3-prd.yaml fixes (2026-11-29T03:00:00Z)
 *      otherwise -- and compute the sky at the resolved instant over
 *      SKY_OBSERVER_BEACON, keeping the stars above the horizon in a static
 *      table of alt/az places.  The night is rebuilt only when the applied
 *      time changes -- the sky stamp, the dirty flag and the counter-gated
 *      clock poll of docs/specs/N64P-7-prd.yaml EPIC-4 -- and nothing here
 *      recomputes it while you pan: an idle frame reaches no sky_time_build
 *      and no body entry point, and the table never moves under a stick.
 *   3. Show that table through the fixed 90 x 67.5 degree gnomonic view of
 *      src/render/starfield.h, panned by the port-1 analog stick, as fill-mode
 *      rectangles sized and brightened by visual magnitude, with the frame time
 *      in the top-left corner.
 *   4. Answer the Z button with the "what's up tonight" panel of
 *      docs/specs/N64P-7-prd.yaml EPIC-3: the Moon, the five committed planets
 *      and the ten brightest stars above ten degrees, gathered by
 *      starfield_tonight_build into the static list the panel draws -- once on
 *      open and once per recompute while open, never per frame -- paged by the
 *      D-pad and aimed at by A through starfield_view_aim, a view-only action
 *      that recentres the field behind the panel without marking the sky dirty.
 *
 * Endianness, because it is the one thing here that is not obvious: stars.bin is
 * a little-endian file (tools/pack_catalog.py, and the format table in
 * docs/specs/N64P-3-prd.yaml), while the VR4300 and its o64 ABI are big-endian
 * (the same fact tests/test_ticket_c_integration.py asserts about the linked
 * ELF).  So every header integer and every packed float is assembled byte by
 * byte from the file's own byte order by the le_* helpers below, never by
 * casting a byte buffer onto a struct; the record layout of struct star_entry
 * is used for where the bytes land in memory, not for what they mean.
 *
 * All per-frame, per-star math is single precision (float).  double stays in
 * the time layer -- src/sky/time.c and src/sky/localtime.c -- and in the JD
 * locals of the boot time-source resolution, the running clock's per-frame
 * advance, the once-per-60-frames clock poll, the set-time apply and the
 * readout refreshes between them, none of it reached by an idle frame.
 */

#include <libdragon.h>
#include <rtc.h>
#include <string.h>
#include <time.h>

#include "src/render/starfield.h"
#include "src/sky/sky.h"

/* ---------------------------------------------------------------------------
 * The catalog asset, exactly as tools/pack_catalog.py writes it.
 * ------------------------------------------------------------------------- */

/* The name the packed catalog has inside the ROM's DragonFS image: the file
 * contents of rom/Makefile's N64_MKDFS_ROOT ("filesystem") land at the DFS root,
 * so this path needs no "rom:/" prefix and no directory. */
#define STARS_PATH "stars.bin"

/* Header magic, format revision, header size and record size of the format
 * tools/pack_catalog.py commits (magic 4 + version 2 + record_size 2 +
 * record_count 4 + cutoff 4 = 16 bytes). */
#define STARS_MAGIC "N64P"
#define STARS_FORMAT_VERSION 1
#define STARS_HEADER_BYTES 16
#define STARS_RECORD_BYTES 16

/* The header's record_size and the ROM's record type must be the same size, or
 * the single dfs_read that fills g_stars would not land one record per
 * struct star_entry.  src/render/starfield.h defines that struct to mirror the
 * file layout field for field. */
_Static_assert(sizeof(struct star_entry) == STARS_RECORD_BYTES,
               "struct star_entry does not have the record size stars.bin declares");

/* How many records this program can hold at all.  The capacity is the count of
 * BSC5 rows that carry both a position and a Vmag (data/bsc5-readme.txt: 9110
 * rows, of which the packer reports 14 without either), because a packed catalog
 * is a subset of those rows; a header claiming more records than this is a
 * catalog this ROM cannot hold, and the load says so instead of overflowing
 * g_stars.  8355 records is what the committed catalog packs today. */
#define STARS_MAX_RECORDS 9096

/* The catalog records, in the file's order (brightest first), as host-order
 * floats after catalog_load.  Static because the frame loop allocates nothing,
 * and aligned so dfs_read can DMA straight into it. */
static struct star_entry g_stars[STARS_MAX_RECORDS] __attribute__((aligned(8)));
static int g_star_count;

/* ---------------------------------------------------------------------------
 * The constellation asset, exactly as tools/pack_constellations.py writes it.
 * ------------------------------------------------------------------------- */

/* The name the packed stick figures have inside the same DragonFS image the
 * catalog comes from: rom/Makefile's N64_MKDFS_ROOT is staged with both, so this
 * path needs no "rom:/" prefix and no directory either. */
#define CONSTELLATIONS_PATH "constellations.bin"

/* Header magic, format revision, header size and record size of the format
 * tools/pack_constellations.py commits and README.md's constellations.bin section
 * documents (magic 4 + version 2 + record_size 2 + record_count 4 + reserved
 * flags 4 = 16 bytes, magic "N64C", version 1, 16-byte records). */
#define CONSTELLATIONS_MAGIC "N64C"
#define CONSTELLATIONS_FORMAT_VERSION 1
#define CONSTELLATIONS_HEADER_BYTES 16
#define CONSTELLATIONS_RECORD_BYTES 16

/* The reserved flags the format's header carries at bytes 12-15 and always writes as
 * zero (tools/pack_constellations.py's RESERVED_FLAGS, and the same check
 * tests/c/constellation_clip_main.c's loader applies).  A non-zero value means the file
 * sets a flag this reader does not implement, so it is refused rather than drawn. */
#define CONSTELLATIONS_RESERVED_FLAGS 0u

/* One packed segment: the two endpoints of one pair of consecutive GeoJSON
 * points, as J2000 RA and Dec in degrees (docs/specs/N64P-5-prd.yaml's data
 * model: the endpoints stay degrees on disk, and the ROM does the hours
 * conversion).  Four consecutive float32 fields, 16 bytes, in the order the
 * header's record_size (16) is packed in. */
struct constellation_segment {
    float ra1_degrees;  /* first endpoint, right ascension, degrees */
    float dec1_degrees; /* first endpoint, declination, degrees */
    float ra2_degrees;  /* second endpoint, right ascension, degrees */
    float dec2_degrees; /* second endpoint, declination, degrees */
};

/* The header's record_size and this program's record type must be the same size,
 * or the single dfs_read that fills g_segments would not land one record per
 * struct constellation_segment (the same guarantee STARS_RECORD_BYTES gives the
 * catalog). */
_Static_assert(sizeof(struct constellation_segment) == CONSTELLATIONS_RECORD_BYTES,
               "struct constellation_segment does not have the record size constellations.bin declares");

/* How many segments this program can hold at all, named and above the segment
 * count of the committed data: docs/PLAN.md's "about 700" stick-figure segments
 * are 743 in data/constellations/constellations.lines.json as
 * tools/pack_constellations.py packs them, so the cap leaves room for the file
 * growing while a header claiming more than this stays a file this ROM says no
 * to instead of overflowing g_segments (the same shape as STARS_MAX_RECORDS). */
#define CONSTELLATIONS_MAX_RECORDS 1024

/* The packed segments, in the file's order, as host-order floats after
 * constellation_load.  Static and aligned for the same two reasons the catalog
 * table is: the frame loop allocates nothing, and dfs_read DMA's straight into
 * it. */
static struct constellation_segment g_segments[CONSTELLATIONS_MAX_RECORDS]
    __attribute__((aligned(8)));
static int g_segment_count;

/* The frame loop's half of a stick figure: the site-frame unit vector of one
 * precessed endpoint, built once at startup through the same star render path a
 * star's vector is built by (starfield_unit_vector), and read unchanged by every
 * frame.  above_horizon is the endpoint's classification against the geometric
 * horizon at the fixed instant -- the same altitude test sky_precompute applies
 * to a star -- stored because the whole-segment rule of src/render/starfield.h
 * asks for both ends of a segment above the horizon, so the endpoint's own
 * classification travels with it rather than being re-derived per frame.
 *
 * Two endpoints per segment, at 2 * i and 2 * i + 1 for the segment at index i of
 * g_segments, i.e. in record order with the two ends of one segment adjacent.
 * Static and aligned like the tables above, and sized 2 * CONSTELLATIONS_MAX_RECORDS
 * so a full segment table cannot put an endpoint past the end of this one. */
struct constellation_endpoint {
    struct star_unit_vector vector;
    int above_horizon;
};

static struct constellation_endpoint g_segment_endpoints[2 * CONSTELLATIONS_MAX_RECORDS]
    __attribute__((aligned(8)));

/* ---------------------------------------------------------------------------
 * The screen.
 * ------------------------------------------------------------------------- */

/* The font slot the built-in debug monospace font is registered in.  Slot 1 is
 * also the value FONT_BUILTIN_DEBUG_MONO names in rdpq_text.h, so the font that
 * is loaded and the font every rdpq_text_printf call asks for are the same one.
 * The slot keeps the 8x8 debug mono whatever the panel font does: the set-time
 * and tonight layouts the earlier tickets pinned are printed with this font and
 * are unchanged by docs/specs/N64P-11-prd.yaml EPIC-3's second slot. */
#define STARS_FONT_ID 1

/* The font slot the panel font is registered in (docs/specs/N64P-11-prd.yaml
 * EPIC-3's font loading contract): the glyph-limited DejaVu Sans Mono that
 * mkfont stages into the DragonFS image as DejaVuSansMono.font64 -- the file
 * rom/Makefile's prerequisite names -- loaded with rdpq_font_load off the rom:/
 * path exactly the way rdpq_text.h documents.  Slot 2 is the panel font's own
 * slot, beside the debug font's slot 1 above and never in place of it: a load
 * that returns NULL stops the ROM through fail(), the same named-message stop
 * the stars.bin loader uses, because the readout box and the title-safe bounds
 * are derived from this font's own metrics and a silent fallback to the debug
 * font would draw text at a size those bounds were not derived for. */
#define STARS_PANEL_FONT_ID 2

/* The loaded panel font's glyph advance and glyph height, read once at boot
 * from the font itself through rdpq_font_get_glyph_metrics -- rdpq_font.h's
 * metrics entry point -- and never re-read afterwards: the readout box and the
 * title-safe bounds docs/specs/N64P-11-prd.yaml EPIC-3 / US-6 derive are
 * derived from these two numbers rather than from the 6 x 8 debug-font
 * constants of src/render/starfield.h, so the box is the real font's.  The
 * height is the reference glyph's bounding-box height -- the span of its rows
 * relative to the pen position, the metrics structure's own y1 - y0 -- not the
 * font's line pitch or ascent-plus-descent, so a consumer deriving a line
 * height from it knows what it holds.  The reference glyph is the digit zero:
 * the readout is digits first, and every printable glyph of the committed
 * charset (data/fonts/panel-charset.txt) shares its advance and, with the
 * capitals, its cap-height bounding box.
 * File-scope statics written once at boot because they are the startup state
 * the EPIC-3 readout box and title-safe bounds derivations read, and the frame
 * loop allocates nothing. */
static float g_panel_glyph_advance_px;
static float g_panel_glyph_height_px;

/* The width each of the two always-on readout lines is verified at, in
 * characters: the applied-instant line's format "%04d-%02d-%02d %02d:%02d
 * %+.0f" prints at most "2026-11-29 03:00 -12", 20 characters, and the
 * frame-time line's "%.1f" at most "1000.0", 6.  The two defines carry the
 * widths the band was verified, reserved and smoke-measured at while the lines
 * still carried their units ("... -12h" was 21, "%.1f ms" was 9), so the boot
 * check, the reserved readout rectangle and the render harness's witnesses all
 * keep one recorded band and re-adding a unit cannot widen it silently.  The
 * boot check below holds the derived baselines against these counts through
 * starfield_text_inside_bounds, so the title-safe bounds are verified for every
 * line either can print and not only for the one a frame happens to hold. */
#define READOUT_INSTANT_MAX_CHARS 21
#define READOUT_FRAME_MAX_CHARS 9

/* The width each of the two info-panel lines is verified at, in characters:
 * the frame-time line's "%.1f" over the widest value an int32_t tick
 * distance through TICKS_TO_MS prints -- "-45812.0", 8 characters, the
 * signed range's negative bound, which a frame longer than the counter's
 * ~45 s wrap ambiguity could report -- and the direction line at the
 * formatter's longest line less its NUL terminator, "SW 359 / -90", 12
 * characters, written STARFIELD_READOUT_MAX_BYTES - 1 so the verification
 * width and the formatter's buffer contract can never drift apart.  The
 * boot check below holds the derived panel baselines against these counts
 * through starfield_text_inside_bounds, the same rule the readout pair is
 * held to, so the title-safe bounds are verified for every line either
 * panel line can print and not only for the one a frame happens to hold.
 * The frame-time line carries no unit mark: the panel charset is
 * uppercase-only (data/fonts/panel-charset.txt) and rdpq_text_printf
 * skips a glyph the font does not carry, so the "ms" the old debug-font
 * frame line carried would print as a hole where the unit was -- the
 * N64P-11-10 Decision keeps the units off every panel-font line, and the
 * milliseconds the line does carry come from TICKS_TO_MS itself. */
#define PANEL_MS_MAX_CHARS 8
#define PANEL_DIR_MAX_CHARS (STARFIELD_READOUT_MAX_BYTES - 1)

/* The screen this program draws to: the resolution display_init is called with
 * below, and the resolution src/render/starfield.h projects onto
 * (STARFIELD_SCREEN_WIDTH/HEIGHT there, so a mismatch here would draw the field
 * where starfield_project does not think the screen is). */
#define STARS_SCREEN_WIDTH 320
#define STARS_SCREEN_HEIGHT 240

/* Degrees per second the look direction moves at a full stick deflection.
 * JOYPAD_RANGE_N64_STICK_MAX (90) is the deflection that reaches this rate, so a
 * stick reads as a fraction of a full push, not as a raw count. */
#define STARS_PAN_DEGREES_PER_SECOND 60.0f
#define STARS_STICK_MAX JOYPAD_RANGE_N64_STICK_MAX

/* Stick counts below this do not pan: an unworn N64 stick rests within a few
 * counts of centre, and unhandled jitter would drift the view on its own
 * (the same guard savedoodle.c uses). */
#define STARS_STICK_DEADZONE 8

/* The grey levels a star's rectangle is filled with: starfield_magnitude_scale
 * gives the point size at the ends of the packed magnitude range, and those ends
 * get the ends of this grey ramp -- a dim star is a small, dark dot, a bright one
 * a bigger, whiter dot.  Alpha is always opaque. */
#define STARS_GREY_MIN 96
#define STARS_GREY_MAX 255

/* The one colour of the stick figures, as docs/specs/N64P-5-prd.yaml's US-4 Decision
 * names it: RGBA32(56, 68, 96, 255), a muted blue-grey whose Rec.601 luma
 * (0.299R + 0.587G + 0.114B, the luma tools/check_screenshot.py counts with) is about
 * 67 -- below STARS_GREY_MIN, so a line is dimmer than the faintest star it crosses,
 * and above BLACK_LUMINANCE_MAX (32 there), so the smoke checker still sees it.
 * Blue is the largest component because the night is blue; alpha is opaque because the
 * line stage blends nothing -- RDPQ_COMBINER_FLAT writes the primitive colour out. */
#define STARS_LINE_R 56
#define STARS_LINE_G 68
#define STARS_LINE_B 96

/* Half the width of a line quad, in screen pixels: the quad is the segment pushed this
 * far to each side of itself, so the pair of offsets makes a 1 px wide line -- the
 * "about 1 px wide" of docs/specs/N64P-5-prd.yaml's US-4 acceptance criteria, and thin
 * enough that the stars drawn over it after this stage still read as points. */
#define STARS_LINE_HALF_WIDTH 0.5f

/* The ground fill under the horizon, as docs/specs/N64P-11-prd.yaml's US-2 Decision
 * names it: RGBA32(8, 10, 16, 255), a near-black dark blue whose Rec.601 luma
 * (0.299R + 0.587G + 0.114B, the luma tools/check_screenshot.py counts with) is about
 * 10 -- below that checker's BLACK_LUMINANCE_MAX (32), so the filled ground still
 * counts as black and MAX_NONBLACK_FRACTION is unchanged when the horizon stage lands,
 * while the horizon line itself is drawn over it at the STARS_LINE band above.  Blue is
 * the largest component because the night is blue; alpha is opaque because the fill
 * stage blends nothing -- RDPQ_COMBINER_FLAT writes the primitive colour out. */
#define HORIZON_GROUND_R 8
#define HORIZON_GROUND_G 10
#define HORIZON_GROUND_B 16

/* The rotation cadence the added-work budget forces (docs/specs/N64P-8-prd.yaml
 * EPIC-2 / US-2's 156,250-tick bound, measured with the stage line's added_ticks
 * field): the running pass that rotates and re-projects the kept star vectors
 * costs about 466 ticks a star -- the per-frame sinf/cosf pair inside
 * starfield_rotate_around_axis and the projection's two divisions on top of the
 * Rodrigues form -- so rotating all 4161 kept stars every running frame measures
 * about 1.94M added ticks, thirteen times the budget, and no cull of the pass
 * fits either: the 796 stars the opening view draws alone cost about 370k
 * ticks to rotate and project.  The pass therefore rotates one cadence-th of
 * the kept stars per frame, round-robin from g_rotate_phase, which is the
 * bead's "lower the recompute cadence" cut-back: the measured added work stays
 * at or under the budget at every speed rung.  The price is written down here
 * because it is a behaviour change: a star's drawn place is the place its last
 * update computed and can be up to cadence frames old -- a sub-pixel lag at the
 * 1x and 60x rungs, a few degrees at 600x, and a visible step at 3600x, where
 * the sky itself turns a fraction of a degree every frame and no cadence that
 * fits the budget keeps the sweep smooth.  The cadence is a power of two so the
 * stride loop and the phase wrap need no division. */
#define STARS_ROTATE_CADENCE 64

/* Whether the frame queues the stick figures at all: the state of the C-down toggle,
 * on by default so the opening view is the line-drawn field docs/PLAN.md describes
 * before a single button is pressed (docs/specs/N64P-5-prd.yaml's reliability
 * constraint).  File scope rather than a local of the frame loop because the toggle is
 * the one thing that has to carry over from one frame to the next, exactly like the
 * stage ticks below it.  Only the line stage hangs off this flag: the stars, the frame
 * time text, the stage timing and the stick pan are drawn the same way with the lines
 * off as with them on (docs/specs/N64P-5-prd.yaml's "toggling lines off reproduces the
 * pre-ticket picture exactly").
 *
 * Its initialiser is the measurement knob rom/Makefile names LINES (its own default 1, so
 * `make rom` builds the ROM that opens with the stick figures drawn), and
 * `make rom LINES=0` builds one whose first frame already skips the line stage without
 * anybody pressing C-down on an emulated console mid-capture.  The knob is the initialiser
 * and nothing else: the C-down branch below still flips this same flag in every build, and
 * LINES_DEFAULT names no stage, no clip and no draw call, so it is a measurement aid rather
 * than a player-facing feature. */

#ifndef LINES_DEFAULT
#define LINES_DEFAULT 1
#endif

static int g_lines_on = LINES_DEFAULT;

/* Which labels this frame prints, as the three states of the C-up cycle
 * docs/specs/N64P-6-prd.yaml EPIC-4 names: every label of the fixed night (the
 * seven body names, the 25 star proper names and the constellation full names),
 * the seven solar-system bodies with their text labels only -- the middle tier
 * the interview's Q01 answer defines, Sun, Moon, Mercury, Venus, Mars, Jupiter
 * and Saturn -- and no label text at all.  C-up advances one state per press
 * and wraps, so the advance is a three-state modulo over LABEL_TIER_COUNT, and
 * the default is the all-labels tier: the picture the label stage was drawn for
 * opens before any button is pressed, exactly like the line-drawn field above.
 *
 * Frame-to-frame state like the toggle above, so a file-scope static rather
 * than a local of the frame loop, which would be back to its initialiser every
 * frame.  The tier carries no build-time knob of its own -- the C-down toggle
 * and its LINES knob stay untouched -- and the two controls stay independent
 * (docs/specs/N64P-6-prd.yaml's Decision): this flag is read by the label stage
 * alone, so the none tier hides label text only and never changes g_lines_on or
 * the stick figures, the body markers draw in every tier, and a constellation
 * name follows this flag only, drawn whether or not the lines are on. */
#define LABEL_TIER_ALL 0
#define LABEL_TIER_BODIES 1
#define LABEL_TIER_NONE 2
#define LABEL_TIER_COUNT 3

static int g_label_tier = LABEL_TIER_ALL;

/* The fixed night: 2026-11-29T03:00:00Z, the instant
 * docs/specs/N64P-3-prd.yaml fixes for part 1, over Beacon, NY. */
#define SKY_YEAR 2026
#define SKY_MONTH 11
#define SKY_DAY 29
#define SKY_HOUR 3
#define SKY_MINUTE 0
#define SKY_SECOND 0

/* The default UTC offset of the session, in hours: the one place this file names a
 * default offset, and the single default-offset source every later time step reads
 * from.  The value is the build knob rom/Makefile names UTC_OFFSET (its own default
 * -5, US Eastern standard time, the offset the Beacon site keeps with DST off), so
 * `make rom UTC_OFFSET=-8` builds a ROM whose default session offset is -8, and the
 * set-time screen overrides the session offset in RAM only, never this define
 * (docs/specs/N64P-7-prd.yaml's Decision).  The #ifndef fallback is for a compile
 * that never saw rom/Makefile, exactly like LINES_DEFAULT's above, so the default
 * build carries -5 either way. */
#ifndef SKY_UTC_OFFSET_DEFAULT
#define SKY_UTC_OFFSET_DEFAULT (-5.0f)
#endif

/* The starting rung of the shoulder-button time-speed ladder, for measurement only
 * (docs/specs/N64P-8-prd.yaml's Decision): the build knob rom/Makefile names TIME_SPEED
 * (its own default 0, the live-time rung), fed to the console build as
 * -DSKY_TIME_SPEED_DEFAULT, so `make smoke TIME_SPEED=3` opens the session at the 3600x
 * rung and measures a running frame deterministically.  The #ifndef fallback is for a
 * compile that never saw rom/Makefile, exactly like SKY_UTC_OFFSET_DEFAULT's above, so
 * the default build carries rung 0 either way. */
#ifndef SKY_TIME_SPEED_DEFAULT
#define SKY_TIME_SPEED_DEFAULT 0
#endif

/* The starting rung of the zoom ladder, for measurement only
 * (docs/specs/N64P-12-prd.yaml EPIC-1's ladder): the build knob rom/Makefile names
 * ZOOM_STEP (its own default 0, the widest rung -- today's 90-degree view), fed to
 * the console build as -DZOOM_STEP and read once at boot below, where it writes
 * g_view.fov_degrees through starfield_fov_degrees -- the ladder's own lookup,
 * which clamps an out-of-range step onto the rung it is past -- so
 * `make smoke ZOOM_STEP=4` opens the 10-degree rung and measures a frame at it
 * deterministically.  The #ifndef fallback is for a compile that never saw
 * rom/Makefile, exactly like SKY_TIME_SPEED_DEFAULT's above, so the default build
 * carries rung 0 either way. */
#ifndef ZOOM_STEP
#define ZOOM_STEP 0
#endif

/* The fixed smoke scene the ROM boots into, for measurement only
 * (docs/specs/N64P-17-prd.yaml EPIC-1): the build knob rom/Makefile names
 * SMOKE_SCENE (its own default 0, today's fixed night), fed to the console
 * build as -DSMOKE_SCENE and read once at boot by smoke_scene_apply below,
 * which seeds the opening view, the label tier and the applied instant from
 * the selected row of g_smoke_scenes -- so `make smoke
 * SMOKE_SCENE=<n>` (or `make -C rom SMOKE_SCENE=<n>`, or `make rom
 * SMOKE_SCENE=<n>` from this repository's root, which hands the command-line
 * variable down through $(MAKE) -C rom) boots the ROM straight into that
 * scene's fixed picture with no controller press on an emulated console
 * mid-capture.  The #ifndef fallback is for a compile that never saw
 * rom/Makefile, exactly like ZOOM_STEP's above, so the default build carries
 * scene 0 either way. */
#ifndef SMOKE_SCENE
#define SMOKE_SCENE 0
#endif

/* One fixed smoke scene: the instant the night is built at (the UTC calendar
 * parts sky_time_build takes, the same shape as the SKY_* defines above), the
 * opening look direction, and the label tier the frame opens on -- the three
 * things smoke_scene_apply seeds.  The zoom rung and the line state ride along
 * as the nominal values every row opens on, rung 0 and lines on, which boot's
 * ZOOM_STEP line and the LINES_DEFAULT initialiser already supply and which are
 * pinned to exactly one boot write each, so the scene matches them rather than
 * rewriting them; they are here so a row states the whole opening picture and a
 * future scene that needed a different rung or lines-off would have a field to
 * change.  Compile-time constants only -- no wall clock, no random state, no
 * controller input (docs/specs/N64P-17-prd.yaml's architecture constraint) --
 * and the time speed is not a field: every scene runs on the live-time rung the
 * session opens at, and the site is always SKY_OBSERVER_BEACON. */
struct smoke_scene {
    int year;
    int month;
    int day;
    int hour;
    int minute;
    int second;
    float azimuth_degrees;
    float altitude_degrees;
    int zoom_rung;
    int lines_on;
    int label_tier;
};

/* The four scenes docs/specs/N64P-17-prd.yaml EPIC-1 names, in the order the
 * knob selects them:
 *
 * 0. today's fixed night -- the SKY_* instant above, the opening view
 *    (azimuth 180, altitude 30), the widest rung, the lines on and every
 *    label: the picture the ROM shipped with, so the default build boots the
 *    ROM it always booted;
 * 1. the same instant and view, but the bodies-only label tier, so the seven
 *    body labels are the dominant text against the star field;
 * 2. a distinct instant -- 2026-11-30T09:00:00Z, chosen so the bodies sit above
 *    the geometric horizon at Beacon per tests/oracle.py: the Moon, Mars and
 *    Jupiter land inside the opening view (Moon 55.9 deg at azimuth 145.2,
 *    Mars 54.5 at 136.4, Jupiter 57.4 at 144.1) and Venus is up just off its
 *    left edge (4.2 at 106.4), while Mercury (-17.4) and Saturn (-22.7) are
 *    under the horizon -- with the bodies-only tier, so the solar-system bodies
 *    and their labels are the scene.  The Sun is below the horizon here
 *    (-33.4 deg, astronomical night) on purpose: the statistical gate measures a
 *    night sky, and a Sun-up instant fills the frame with the day colour
 *    starfield_twilight_rgb returns, which no threshold the gate may keep can
 *    pass (docs/DECISIONS.md records the departure from the PRD's
 *    Sun-above-the-horizon wording for this scene);
 * 3. the fixed night at altitude 2 on the widest rung, so the altitude-0
 *    horizon line and the compass letters it carries fill the frame.
 *
 * Scenes 0, 1 and 3 name the SKY_* instant rather than restating it, so the
 * fixed night is one decision in one place; scene 2's instant is the only
 * literal, and it is the instant the oracle check above validated. */
static const struct smoke_scene g_smoke_scenes[] = {
    { SKY_YEAR, SKY_MONTH, SKY_DAY, SKY_HOUR, SKY_MINUTE, SKY_SECOND,
      180.0f, 30.0f, 0, 1, LABEL_TIER_ALL },
    { SKY_YEAR, SKY_MONTH, SKY_DAY, SKY_HOUR, SKY_MINUTE, SKY_SECOND,
      180.0f, 30.0f, 0, 1, LABEL_TIER_BODIES },
    { 2026, 11, 30, 9, 0, 0,
      180.0f, 30.0f, 0, 1, LABEL_TIER_BODIES },
    { SKY_YEAR, SKY_MONTH, SKY_DAY, SKY_HOUR, SKY_MINUTE, SKY_SECOND,
      180.0f, 2.0f, 0, 1, LABEL_TIER_ALL },
};

/* The knob selects a row of the table above, so a value outside 0..3 is a
 * build mistake rather than a runtime clamp: the same compile-time trap the
 * record-size checks above are, and the message names the knob. */
_Static_assert(SMOKE_SCENE >= 0 && SMOKE_SCENE <= 3,
               "SMOKE_SCENE selects a row of g_smoke_scenes, which holds scenes 0..3");

/* The ladder rung the session is at: the build knob's value the session opens
 * on, and the rung the R/L shoulder control in the frame loop steps with
 * skytime_speed_index_step (src/sky/sky.h) -- one press is one rung, clamped
 * into [0, 3] by the library's own step, so stepping up from 3600x stays at
 * 3600x and stepping down from 1x stays at 1x -- and that the L+R live-time
 * reset returns to rung 0, the live-time rung.  The speed the rung names is
 * skytime_speed_steps[index]: the running clock advances by it and the
 * readout line prints the rung's speed tag out of that same table, so the tag
 * on screen is the ladder's own rung value and never a second copy of it
 * (docs/specs/N64P-8-prd.yaml's Decision: the ladder and its step/clamp logic
 * live in src/sky/time.c so the host tests cover them, and rom/main.c holds
 * only the index, never a duplicated list of the rungs). */
static int g_time_speed_index = SKY_TIME_SPEED_DEFAULT;

/* The running-clock state docs/specs/N64P-8-prd.yaml's data_model names beside
 * the speed index, declared here together because all of it is the state the
 * speed ladder's running clock carries and the 4 Hz recompute refreshes, and
 * all of it is written and read by the steps of this ticket that follow the
 * ladder control: the scrubbed flag by the ladder's single-bit step branches
 * and the live-time reset, the frozen sidereal angle by the per-frame star
 * rotation, and the sun altitude and the moon's phase state by the phase-state
 * step of the recompute chain below.  None of them carries the unused
 * attribute any more: every one has the lines of the program that write or
 * read it -- the console build runs -Wall -Werror, so a static no line of the
 * program mentions would fail it -- and the readers of the sun altitude and
 * the moon's phase state (the twilight ramp and the per-star fade of EPIC-3,
 * the phase-shaded moon disc of EPIC-4) read what the chain records when they
 * land. */

/* The scrubbed flag: 1 while the instant the sky is built at is a scrubbed
 * one -- the frame clock has carried it past the live source with the speed
 * ladder -- and 0 while the session runs on the live source.  Any manual step
 * on the ladder, R or L, marks it, so the clock poll's RTC application is
 * suspended from the first rung the session moves under manual control
 * (docs/specs/N64P-8-prd.yaml's Decision: the poll never fights a scrubbed
 * instant), and the live-time reset the L+R both-bits press runs clears it,
 * re-anchors the session to the boot source and resumes the poll. */
static int g_scrubbed;

/* The sidereal angle the kept star draw vectors were frozen at: the freeze
 * anchor of the per-frame rotation docs/specs/N64P-8-prd.yaml's Decision
 * names -- while the speed ladder runs, the frame rotates those precomputed
 * vectors around the north celestial pole axis by the sidereal angle accrued
 * since this freeze instead of re-running any star position entry point, so
 * the anchor is the sidereal angle of the instant the table was built at.
 * sky_precompute records g_time.lst_hours into it every time the chain builds
 * the table -- the recompute re-freezes it with the newest vectors, so the
 * angle the frame accrues is always the one since the table on screen -- and
 * view_cache_refresh's running pass reads it as the other end of the accrued
 * angle, in hours, the projection pass turning the delta into degrees at the
 * 15 degrees an hour of sidereal time names. */
static float g_frozen_sidereal_angle;

/* The north celestial pole axis the per-frame rotation turns the frozen star
 * vectors around: the site-frame direction of the pole, built once at boot by
 * starfield_unit_vector(observer.latitude_degrees, 0.0f) -- altitude = the
 * observer's latitude, azimuth north, the direction docs/specs/N64P-8-prd.yaml
 * EPIC-2's Decision fixes the axis at, and never hand-computed from sin/cos
 * components -- and read unchanged by every frame.  Static and aligned like
 * the tables above, because the frame loop allocates nothing. */
static struct star_unit_vector g_pole_axis __attribute__((aligned(8)));

/* The round-robin phase of the rotation cadence above: the running pass rotates
 * the kept stars whose index is congruent to this phase modulo
 * STARS_ROTATE_CADENCE, and moves the phase on by one every running frame, so
 * every kept star is rotated once per cadence frames and no star is ever
 * rotated twice in a row.  File scope like the pole axis, because the frame
 * loop allocates nothing and the phase has to carry from frame to frame. */
static int g_rotate_phase;

/* The latest recomputed sun altitude: the geometric Sun altitude in degrees at
 * the applied instant, written at every recompute by sky_phase_state_refresh
 * below for the twilight background ramp and the per-star fade to read
 * (docs/specs/N64P-8-prd.yaml's EPIC-3), rather than re-derived per frame --
 * no star, sun or moon position entry point runs per frame while time runs
 * (the PRD's performance constraint). */
static float g_sun_altitude_degrees;

/* The Moon's illuminated fraction and bright-limb side, written at every
 * recompute by sky_phase_state_refresh below for the phase-shaded disc to
 * draw (docs/specs/N64P-8-prd.yaml's EPIC-4): the fraction the lit area
 * matches, and the side of the disc the bright limb faces -- the limb facing
 * the Sun, derived from the Sun-Moon position angle the PRD's Decision names
 * -- so a waxing and a waning quarter light the correct side. */
static float g_moon_illuminated_fraction;
static int g_moon_bright_side;

/* The lit rows the phase-shaded Moon disc is drawn from, rebuilt by
 * starfield_moon_lit_rows wherever draw_bodies draws the Moon from the phase
 * state above (docs/specs/N64P-8-prd.yaml EPIC-4).  File scope and aligned like
 * every other table here, because the frame loop allocates nothing, and sized by
 * the helper's own bound of 2 * STARFIELD_MOON_MAX_RADIUS_PX spans (src/render/
 * starfield.h). */
static struct moon_lit_rows g_moon_rows __attribute__((aligned(8)));

/* The DE421 JD bounds the speed ladder's clamped advance sticks at, computed
 * once at boot from skytime_jd_from_utc (docs/specs/N64P-8-prd.yaml's US-1:
 * "the DE421 JD bounds come from skytime_jd_from_utc once at boot"): the
 * 1900-01-01 and 2050-01-01 midnights src/sky/sky.h's RANGE calendar fixes as
 * the window the committed element table was fitted to (JD 2415020.5 through
 * 2469807.5), the years SKY_RTC_YEAR_MIN and SKY_RTC_YEAR_MAX name for the
 * library calendar's bounds.  skytime_advance_jd clamps the per-frame advance
 * into them, so the clock sticks at a bound instead of wrapping past it and no
 * out-of-range ephemeris call is ever made (the PRD's reliability constraint);
 * the advance that reads them lands with the running clock, so both carry the
 * double of the JD layer with their reason comment. */
static double g_de421_min_jd; /* double: JD spacing at 2.4e6 */
static double g_de421_max_jd; /* double: JD spacing at 2.4e6 */

/* The EPIC-2 throttle of the running clock docs/specs/N64P-8-prd.yaml's
 * EPIC-1 / US-1 names: how many frames of a changed jd pass between two dirty
 * markings -- 15, the 4 Hz cadence the PRD's Decision sets for the recompute
 * while time runs ("a 15-frame counter sets g_sky_dirty while running"), at
 * any frame rate the ladder drives.  The counter is file-scope state like the
 * dirty flag it marks, so the frame loop allocates nothing, and it counts only
 * the frames whose jd actually moved: a clock stuck at a DE421 bound has an
 * instant no recompute would change, and a stuck instant marks nothing. */
#define SKY_RUN_RECOMPUTE_FRAMES 15
static int g_run_recompute_frames;

/* The one instant, built at boot -- by time_source_boot from the RTC reading
 * when a hardware clock answered, or by sky_precompute's fixed-source branch
 * from the SKY_* defines above -- rebuilt only when the applied time changes
 * (the sky stamp and dirty flag below), and read by every star. */
static struct sky_time g_time;

/* ---------------------------------------------------------------------------
 * The time source: which clock the night was built from, resolved once at boot
 * by time_source_boot below (docs/specs/N64P-7-prd.yaml EPIC-1 / US-1).
 *
 * The ROM boots from the cartridge RTC when rtc_init() returns true and the
 * source it names is a hardware one (not RTC_SOURCE_NONE), and from the fixed
 * instant otherwise -- and also otherwise when the reading the clock gives
 * cannot be applied: a gmtime that hands back nothing, or a year outside the
 * library calendar's 1900-2050 range (src/sky/sky.h's RANGE calendar: the
 * window the committed element table was fitted to).  Bad clock data never
 * halts the ROM (the PRD's error_handling_rules): it selects the fixed
 * fallback, and the screen and the stage log say which source was applied.
 * ------------------------------------------------------------------------- */

/* The fixed-source flag: 1 while the applied instant is the fixed fallback --
 * the SKY_* defines above, built by sky_precompute's one sky_time_build call --
 * and 0 once time_source_boot has applied an RTC reading and built g_time from
 * it through the library's JD entry points.  It opens at 1, the safe default:
 * the night is the fixed one until a clock proves otherwise. */
static int g_fixed_source = 1;

/* The name the on-screen readout and the stage log carry for the source in
 * use: "joybus", "dd" or "bb" -- the three hardware sources /opt/libdragon-src/
 * include/rtc.h names -- or "fixed" for the fallback. */
static const char *g_time_source_name = "fixed";

/* The RTC error the stage log reports through rtc_error_str: RTC_ESUCCESS when
 * the reading was applied, RTC_ENOCLOCK when no hardware source answered
 * rtc_init or rtc_get_source, RTC_EBADTIME when a reading arrived that the
 * library calendar cannot hold (an unrepresentable time or an out-of-range
 * year).  rtc.h's third error, RTC_EBADCLOCK -- "clock not operational" -- is
 * a hardware state the public API never hands out, so it is a code this ROM
 * can only name, never report. */
static int g_time_source_error = RTC_ESUCCESS;

/* The session UTC offset in hours the boot resolution starts from: the build
 * knob's value, carried by the one default-offset source above.  The set-time
 * screen (a later step of this ticket) overrides the session offset in RAM
 * only, never the define. */
static float g_session_offset_hours = SKY_UTC_OFFSET_DEFAULT;

/* The applied instant's own fields, what the stage log names beside the
 * source: the wall-calendar fields the night was built from -- the RTC
 * reading's local fields on the hardware path, the SKY_* defines on the fixed
 * one -- plus the offset in hours actually applied to build it (the library's
 * -4 inside the DST window, the session offset on the RTC path everywhere
 * else, and zero on the fixed one, which sky_time_build builds from the
 * SKY_* fields with skytime_jd_from_utc and no offset at all) and the DST
 * state that offset comes from.  The offset and the DST state are also the
 * two of them the readout line prints beside the source; the line's date and
 * time fields are not these, they are the civil reading below, because the
 * running clock moves the instant these fields were taken at. */
static struct sky_local_time g_applied_local;
static float g_applied_offset_hours;
static int g_applied_dst;

/* The readout line's own civil reading: the applied instant's local fields,
 * the struct sky_local_time docs/specs/N64P-8-prd.yaml's data_model reuses
 * as the JD-to-calendar helper's output shape, filled by
 * sky_local_time_from_jd from the instant g_time carries and the session UTC
 * offset -- not from the boot reading's own fields, because the running clock
 * moves the instant every frame the speed ladder drives it and the readout
 * has to follow it.  readout_local_refresh below refills it wherever the
 * applied instant changes: the boot resolution's RTC path, the fixed-source
 * build, the running clock's per-frame advance -- so a clamped instant keeps
 * the fields of the bound it stuck at, the reading skytime_advance_jd
 * returned -- the clock poll's application and the set-time screen's apply.
 * The stage log keeps naming g_applied_local's fields: the log reports the
 * instant the tables were built at, and the readout reports the instant's
 * civil reading now. */
static struct sky_local_time g_readout_local;

/* ---------------------------------------------------------------------------
 * The recompute state docs/specs/N64P-7-prd.yaml EPIC-4 names: the sky stamp,
 * the dirty flag, the recompute counter and the clock-poll counter.
 *
 * The stamp is the minute-resolution key of the applied UTC instant -- the
 * whole minutes of its JD, sky_jd_minute_key below -- and it is what the clock
 * poll compares a reading against: the flag goes dirty only when a reading's
 * whole minute differs from the instant the night was built at, so a recompute
 * happens at most once a minute plus once per user edit, never per frame (the
 * PRD's Decision).  time_source_boot pins the stamp to the reading it applies;
 * the fixed fallback leaves the stamp at its zero initialiser, because the
 * poll is guarded by g_fixed_source and a run on the fixed night never goes
 * dirty.
 *
 * The flag and the two counters are frame-to-frame state like the toggles
 * above, so file-scope statics: the flag is set by the poll -- and, when the
 * set-time screen and the offset edit land with EPIC-2, by those edits too --
 * cleared by the frame loop's recompute gate after it has run the chain once,
 * and the recompute counter counts the chain's runs for the stage log's
 * recompute line.  View-only actions (the stick pan, the button toggles)
 * refresh the view cache and never write this flag.
 * ------------------------------------------------------------------------- */

/* How many frames pass between two clock polls: the poll reads the clock at
 * most once per this many frames and never every frame, so no rtc-reading or
 * conversion call runs per frame however often the loop turns. */
#define SKY_CLOCK_POLL_FRAMES 60

static int64_t g_sky_stamp;
static int g_sky_dirty;
static int g_sky_recompute_count;
static uint32_t g_sky_poll_frames;

/* The tonight panel's open state and the list the panel draws: EPIC-3's
 * gathering, built once by tonight_open when the Z branch opens the panel and
 * rebuilt by the recompute gate only while the panel is open, so the list
 * reflects the newest applied instant (US-6) and never feeds or modifies any
 * precompute table.  The panel starts closed -- the flag opens at 0 and the
 * mode at UI_MODE_SKY below -- and the list at the empty build the static's
 * zero initialiser gives it, which nothing draws until the first open or
 * recompute fills it. */
static int g_tonight_panel_open;
static struct star_tonight_list g_tonight_list;

/* The panel's cursor and the list row its first visible row shows.  The
 * cursor is the entry A aims at and the D-pad moves one row per press; the
 * page is what the panel draws from when the list runs longer than the rows
 * the reserved rectangle shows -- the list holds up to
 * STARFIELD_TONIGHT_CAPACITY entries, the rectangle TONIGHT_PANEL_VISIBLE_ROWS
 * -- so a list past the page's end pages under the cursor instead of walking
 * off the panel.  tonight_fit_cursor keeps both inside the list, because a
 * recompute can shrink the count under a cursor that stood near its end, and
 * it runs after every D-pad move and after every rebuild, the only two ways
 * either number's list can change under it.  File-scope statics like the mode
 * and the toggles above: the frame loop allocates nothing, and a local of the
 * frame loop would be back to its initialiser every frame. */
static int g_tonight_cursor;
static int g_tonight_page;

/* The tonight panel's reserved rectangle and its text layout, named the way
 * the disc table's constants are so the draw stage and a gate read one set of
 * numbers.  The rectangle sits wholly below the reserved readout rectangle
 * (STARFIELD_LABEL_RESERVED_MAX_Y in src/render/starfield.h, the band the
 * frame-time and time-source readouts own), so the panel and the readouts
 * never share a pixel; its width clears the widest row the format prints --
 * the two-column cursor marker, a name padded to fifteen columns, the compass
 * point, the integer altitude and the "deg" label, at STARFIELD_GLYPH_ADVANCE_PX
 * per character -- and its height clears the last visible row's baseline plus
 * the margin below it.  The rows run from the header's baseline down at a
 * fixed pitch in the same text stage the set-time screen prints in. */
#define TONIGHT_PANEL_X0 4.0f
#define TONIGHT_PANEL_Y0 54.0f
#define TONIGHT_PANEL_X1 184.0f
#define TONIGHT_PANEL_Y1 168.0f
#define TONIGHT_PANEL_HEADER_Y 64.0f
#define TONIGHT_PANEL_ROW_Y0 76.0f
#define TONIGHT_PANEL_ROW_PITCH 12.0f
#define TONIGHT_PANEL_VISIBLE_ROWS 8

/* The UI mode docs/specs/N64P-7-prd.yaml EPIC-2 names: the one state the
 * frame loop's button branches drive.  UI_MODE_SKY is the pannable night --
 * the mode the ROM boots in, and the mode every view-only action belongs to;
 * UI_MODE_SET_TIME is the Start-opened edit screen, in which the clock poll is
 * paused, the stick pan is frozen and the edited reading is shown until Start
 * applies it; UI_MODE_TONIGHT is the Z-opened tonight panel, which the Z
 * branch opens with tonight_open and closes with tonight_close (EPIC-3 /
 * US-5): while it is open the D-pad moves the list's cursor instead of
 * editing anything, A aims the view at the selection, and the clock poll
 * keeps running so a recompute rebuilds the list behind the panel.  The two
 * screens are exclusive -- Start does nothing in the tonight mode and Z does
 * nothing in the set-time mode.  Frame-to-frame state like the toggles above,
 * so a file-scope static rather than a local of the frame loop, which would
 * be back to its initialiser every frame. */
#define UI_MODE_SKY 0
#define UI_MODE_SET_TIME 1
#define UI_MODE_TONIGHT 2

static int g_ui_mode = UI_MODE_SKY;

/* The info panel's open state (docs/specs/N64P-11-prd.yaml EPIC-4 / US-7): 1
 * while the panel is shown over the sky view and 0 while it is hidden, the state
 * the frame loop's D-down toggle flips -- one press is one toggle, on the same
 * pressed-edge snapshot every other branch reads -- and what the panel's draw
 * stage -- the ticket's US-8, the step that prints the panel -- gates its printfs
 * on when it lands: until then the toggle carries the state and no text hangs
 * off it.  It opens hidden: the initialiser is 0, so the default picture -- the
 * one `make smoke` judges with no button pressed -- shows no panel text at all.
 * The toggle acts only in UI_MODE_SKY, which is what keeps it free of the D-pad's
 * two other jobs: the set-time field step and the tonight cursor walk keep their
 * own d_down handling in their own mode blocks below, and D-down is clash-free
 * precisely because it is free in UI_MODE_SKY.  Frame-to-frame state like the
 * toggles above, so a file-scope static rather than a local of the frame loop,
 * which would be back to its initialiser every frame. */
static int g_panel_on = 0;

/* The set-time editor's state, the fields the D-pad edits while the screen is
 * open (docs/specs/N64P-7-prd.yaml EPIC-2 / US-3): the edited local reading,
 * the edited session UTC offset in whole hours, and the cursor -- the field
 * the next D-pad up/down press moves.  Start opens the screen by seeding the
 * two edit values from the applied reading and the session offset, and closes
 * it by applying them back to those same statics and marking the sky dirty;
 * nothing on either path is passed to settimeofday, rtc_set_source or any RTC
 * write, so the edited instant lives in RAM only and is lost on reset (the
 * PRD's US-3).  File-scope statics like the mode above: no dynamic allocation
 * for the field cursor or labels, and the frame loop's button branches read
 * them without resetting them every frame. */
#define SET_TIME_FIELD_YEAR 0
#define SET_TIME_FIELD_MONTH 1
#define SET_TIME_FIELD_DAY 2
#define SET_TIME_FIELD_HOUR 3
#define SET_TIME_FIELD_MINUTE 4
#define SET_TIME_FIELD_OFFSET 5
#define SET_TIME_FIELD_COUNT 6

static struct sky_local_time g_set_time_local;
static float g_set_time_offset_hours;
static int g_set_time_cursor;

/* The year range an accepted RTC reading must fall inside: the library
 * calendar's bounds (src/sky/sky.h: 1900-01-01 through 2050-01-01, and its
 * RANGE local time names 1900-2050 for accepted RTC readings).  A Joybus or
 * 64DD clock left at an arbitrary epoch reports years well outside it (rtc.h:
 * the sources span 1900 through 2099), and such a reading is refused for the
 * fixed fallback rather than fed to skytime_jd_from_local.  The year is the
 * only field this bound has to police: gmtime hands back NULL when it cannot
 * break a time down at all -- which the caller refuses as RTC_EBADTIME -- and
 * otherwise returns month, day, hour, minute and second already inside
 * struct sky_local_time's RANGE (src/sky/sky.h: month 1-12, day a real day of
 * that month, hour 0-23, minute and second 0-59). */
#define SKY_RTC_YEAR_MIN 1900
#define SKY_RTC_YEAR_MAX 2050

/* The J2000 epoch skytime_julian_centuries is documented to be called with
 * (src/sky/sky.h: "Pass skytime_julian_centuries(jd, 2451545.0) for centuries
 * of J2000"), the same epoch src/sky/time.c builds t_centuries on: the boot
 * resolution fills g_time through those entry points directly, because it
 * arrives with a JD rather than the calendar parts sky_time_build takes. */
#define SKYTIME_J2000_EPOCH_JD 2451545.0

/* The offset the library applies inside the 2026-2030 DST window whatever the
 * base offset says (src/sky/sky.h's skytime_jd_from_local contract), and the
 * value sky_us_eastern_offset_hours returns exactly when the window is in
 * effect: the readout's DST state and applied offset are read from that
 * function's answer, never restated as a second rule. */
#define SKY_DST_OFFSET_HOURS (-4.0f)

/* A catalog record with its horizon place at the fixed instant: what the frame
 * loop projects.  vmag travels with it because the drawn point's size and grey
 * level come from magnitude (src/render/starfield.h, starfield_magnitude_scale),
 * and bv travels with it because the tint of that point comes from the packed
 * colour index (the same header, starfield_bv_to_rgb).  Both are read once, by
 * draw_precompute; the packed pair is what sky_precompute copies out of the
 * catalog record it kept, so the colour of a drawn star is the colour of the star
 * at the same place in the catalog rather than of whatever record happens to
 * share its index -- only the stars above the horizon are kept, and they are kept
 * in catalog order with holes. */
struct sky_star {
    struct sky_altaz altaz;
    float vmag;
    float bv;
};

/* The stars with altitude > 0 at the fixed instant, filled once by sky_precompute
 * and read-only from then on. */
static struct sky_star g_sky_stars[STARS_MAX_RECORDS] __attribute__((aligned(8)));
static int g_sky_star_count;

/* What one kept star needs to be drawn, computed once at startup in the same
 * order as g_sky_stars and read unchanged by every frame:
 *
 *   vector -- the star's unit direction in the site's north/east/up frame
 *            (starfield_unit_vector of the alt/az sky_precompute found), so no
 *            frame ever derives the star's direction again;
 *   size   -- starfield_magnitude_scale of the magnitude that travels with the
 *            record, which is the point size the dot is drawn at;
 *   grey   -- grey_level of that size, i.e. the fill channel the dot gets;
 *   rgb    -- the tinted red, green and blue of that grey, which starfield_bv_to_rgb
 *            wrote from the star's packed B-V index and that grey, with the render
 *            layer's cross-colour luma order pass already applied to it.  Every
 *            channel is a uint8 inside [0, 255], and the triple's Rec. 601 luma is
 *            the grey the magnitude layer gave the star -- the tint spends the grey's
 *            luma between the channels, it never adds any.
 *
 * This is the draw cache docs/specs/N64P-9-prd.yaml's architecture states for
 * this ticket: the per-star trig (the star's own sinf/cosf pair) moves out of the
 * frame loop into startup, leaving the frame loop's per-star work the three dot
 * products, the forward-component cull and the two divisions of
 * starfield_project_vector.  Static and aligned like the two tables above,
 * because the frame loop allocates nothing. */
struct star_draw_data {
    struct star_unit_vector vector;
    float size;
    int grey;
    uint8_t rgb[3];
};

static struct star_draw_data g_star_draw[STARS_MAX_RECORDS] __attribute__((aligned(8)));

/* The look direction's screen basis with the two fixed half-field tangents:
 * rebuilt once per frame from g_view by starfield_build_basis and read by every
 * star of that frame.  File scope rather than a local of the frame loop for the
 * same reason the star tables are -- the frame loop allocates nothing -- and one
 * basis per frame is what replaces the per-star trig the old per-star
 * starfield_project call did. */
static struct star_basis g_basis;

/* The look direction at the centre of the gnomonic view.  Started looking south
 * and 30 degrees up (azimuth 180, altitude 30), the opening view docs/specs/
 * N64P-3-prd.yaml names for this ROM, which is inside the ranges
 * src/render/starfield.h states for struct star_view; starfield_apply_view keeps
 * it there as the stick pans.  fov_degrees is left at its zero initialiser here
 * and written once at boot through starfield_fov_degrees(ZOOM_STEP), then stepped
 * one rung at a time from there by the C-left/C-right zoom branches through
 * starfield_zoom -- the zero initialiser is the rung-0 fallback the projection path
 * takes either way, so the field the basis is built from is the ladder's rung,
 * never a second literal. */
static struct star_view g_view = {
    .azimuth_degrees = 180.0f,
    .altitude_degrees = 30.0f,
};

/* The idle-view redraw cache docs/specs/N64P-9-prd.yaml's data_model names: where
 * every kept star lands on the screen for one look direction, and the look direction
 * those positions were computed for.
 *
 * g_star_screen holds the projection of the star at the same index of g_star_draw,
 * in that same order, for the look direction in g_view_stamp.  A frame that looks
 * where the previous frame looked therefore draws the same dots without projecting a
 * single one of them: the night never moves while you pan, so a star's screen place
 * depends on nothing but the look direction it was seen through.
 *
 * The stamp is the triple the frame's writers leave in g_view -- the azimuth
 * starfield_apply_view wrapped into [0, 360), the altitude it clamped into [0, 90]
 * and the fov_degrees the C-left/C-right zoom branches step through the render
 * layer's ladder -- which is what makes the comparison in view_cache_refresh exact
 * float equality rather than a tolerance: for a stick inside the deadzone both
 * deltas are 0.0f, and adding 0.0f to a value that is already inside those ranges
 * leaves every bit of it alone through skytime_normalize_deg and the two clamps,
 * while a rung's field always comes from the ladder table, bit-identical to the rung
 * it steps to.  A stick outside the deadzone, a wrap at 360, a clamp at 0 or 90 or a
 * real zoom rung step all change at least one of the three numbers, and that is what
 * invalidates the cache; a press at either end of the ladder changes none of them.
 *
 * g_view_cache_valid says whether the cache holds a view at all: 0 until a frame has
 * projected the field into it, 1 from then on.  Without it the first frame of a run
 * would compare g_view against an all-zero stamp, find them different by luck, and
 * depend on that luck to draw anything.
 *
 * Static and aligned like the three tables above, because the frame loop allocates
 * nothing. */
static struct star_screen g_star_screen[STARS_MAX_RECORDS] __attribute__((aligned(8)));

/* The stick figures' half of the same cache: where segment i of g_segments lands on
 * the screen for the look direction in g_view_stamp, i.e. one struct
 * star_segment_screen per segment, in the segment table's own order, sized
 * CONSTELLATIONS_MAX_RECORDS so a full segment table has a slot per segment.
 *
 * It is a separate table from g_star_screen because a segment is not a star: the
 * render layer projects a segment as a pair of endpoints and decides the whole-
 * segment rule (src/render/starfield.h), so what the frame caches for it is both
 * screen coordinates plus the drawable flag rather than one position.  The index is
 * the segment index all the same, so segment i's endpoints in g_segment_endpoints
 * at 2 * i and 2 * i + 1 land in the slot of the same i.
 *
 * The cache holds the segment table for exactly the same look direction, and for
 * exactly the same reason, the star table does: a stick figure is made of endpoints
 * the night never moves, so its screen place depends on nothing but the look
 * direction it was seen through.  docs/specs/N64P-5-prd.yaml states this as the
 * rule -- lines reuse g_view_stamp and g_view_cache_valid, and the segment table is
 * rebuilt only when the cached view is stale, never per frame while idle -- which is
 * why there is no second stamp and no second validity flag here. */
static struct star_segment_screen g_segment_screen[CONSTELLATIONS_MAX_RECORDS]
    __attribute__((aligned(8)));

static struct star_view g_view_stamp;
static int g_view_cache_valid;

/* The altitude-0 horizon line of the view: the one record
 * docs/specs/N64P-11-prd.yaml EPIC-1 caches beside the tables above -- the
 * clipped endpoints and the visible flag starfield_horizon_line computes from
 * the view basis, for the look direction in g_view_stamp, rebuilt by
 * view_cache_refresh only when that stamp changes.  The horizon is a property
 * of the look direction alone -- the gnomonic image of the altitude-0 great
 * circle, the same straight line for every frame that looks the same way --
 * so it is cached for exactly the same reason the stars, the bodies and the
 * segments are: one rebuild per view, never per frame, and no second stamp and
 * no second validity flag here.  File scope like every table above, because
 * the frame loop allocates nothing, and starfield_horizon_line writes it
 * through a caller-provided pointer, so the rebuild allocates nothing either.
 * The visible flag is what the drawing stage gates the ground fill and the
 * line quad on, the same flag a culled star or a skipped segment leaves at 0. */
static struct star_horizon g_horizon;

/* The eight compass label placements of docs/specs/N64P-11-prd.yaml EPIC-2:
 * one struct star_screen per 45-degree azimuth -- 0, 45, 90, 135, 180, 225,
 * 270 and 315 at altitude 0, the horizon point each label hangs over -- for
 * the look direction in g_view_stamp.  Rebuilt by view_cache_refresh under
 * the same stamp guard as every table above, and skipped entirely while the
 * cached g_horizon reports not visible, because a compass point stands on
 * the horizon: a view that hides the horizon hides all eight labels with it,
 * and the slots the skip leaves stale are never drawn, the draw stage gating
 * on the same flag.  The cost is therefore eight projections per rebuilt
 * view and zero per frame, the cached-view rule the other tables reuse.
 *
 * The point an azimuth names is never stored here: the draw stage reads it
 * from starfield_compass_direction's existing 45-degree buckets, so no
 * second name table exists (the PRD's US-3 rule), and the placement itself
 * is starfield_compass_place's -- the projection cull, the one-glyph-height
 * anchor offset, the reserved readout rectangle and the title-safe bounds
 * folded into the record's visible flag, the zeroed record a culled label
 * leaves with x and y at 0.  File scope and aligned like the tables above,
 * because the frame loop allocates nothing. */
static struct star_screen g_compass_screen[8] __attribute__((aligned(8)));

/* ---------------------------------------------------------------------------
 * Stage logging: how far startup got, on the emulator's own stdout.
 *
 * docs/specs/N64P-4-prd.yaml keeps this scaffolding in the ROM permanently: the
 * screen can only show one failure at a time, and an all-black frame shows
 * nothing at all, so the three numbers below are what separates "the catalog
 * never loaded" from "the catalog loaded but nothing was drawn".  debugf is
 * declared in /opt/libdragon-src/include/debug.h and becomes the no-op macro
 * only when NDEBUG is defined; n64.mk's flags define -DN64 but never -DNDEBUG,
 * and rom/Makefile adds none either, so these lines are live in the ROM build.
 * ------------------------------------------------------------------------- */

/* The stage names the log lines carry, so a reader can grep ares' output for
 * them and see which of the startup stages is missing.  The bodies line is the
 * third: it reports how many of the seven solar-system bodies
 * bodies_precompute placed at the fixed instant, and how many of those stood
 * above the horizon.  The tint line is the fourth:
 * it reports the draw table's own pairing check (draw_tint_pairing_violations), which
 * is the only place the ROM states that the colour a star is drawn in is the colour
 * computed from that star's own colour index and its own grey.  The disc line is the
 * fifth: it reports the round-disc geometry of draw_stars (draw_disc_geometry_check),
 * i.e. how many stars of the night are discs at all and whether the strip table the
 * discs are stacked from is one the RDP cannot drop a row of.  The label line is the
 * sixth: it reports the three startup anchor tables label_precompute filled -- the
 * 25 name-table stars, the committed constellation rows and the seven bodies.  The
 * time line is the seventh: time_source_boot logs it from inside the boot
 * resolution itself, reporting the source the resolution chose, the rtc_error_str
 * of its outcome and the fields of the instant it applied.  The recompute line
 * is the eighth: sky_recompute_chain logs it every time the chain runs -- once
 * at startup and once per applied time change -- reporting the recompute count
 * and the applied instant, so a run can confirm the chain ran at most once a
 * minute (docs/specs/N64P-7-prd.yaml US-6).  The set-time line is the ninth:
 * set_time_open and set_time_close log it on the two ends of the edit screen,
 * reporting the instant the screen opened on and the instant it applied, so a
 * run can confirm the screen recomputed the sky exactly once per edit
 * (docs/specs/N64P-7-prd.yaml EPIC-2).  The tonight line is the tenth:
 * tonight_open and tonight_close log it on the two ends of the Z panel,
 * reporting the count the gathered list holds, so a run can confirm the
 * gathering ran once per open and once per recompute while the panel was open
 * (docs/specs/N64P-7-prd.yaml EPIC-3). */
#define STAGE_LOG_CATALOG "stage: catalog loaded"
#define STAGE_LOG_SKY "stage: sky precomputed"
#define STAGE_LOG_BODIES "stage: bodies placed"
#define STAGE_LOG_TINT "stage: draw table tinted"
#define STAGE_LOG_DISC "stage: disc geometry"
#define STAGE_LOG_LABELS "stage: labels anchored"
#define STAGE_LOG_TIME "stage: time source"
#define STAGE_LOG_SCENE "stage: smoke scene"
#define STAGE_LOG_RECOMPUTE "stage: sky recomputed"
#define STAGE_LOG_SET_TIME "stage: set time"
#define STAGE_LOG_TONIGHT "stage: tonight"
#define STAGE_LOG_FIRST_FRAME "stage: first frame presented"

/* ---------------------------------------------------------------------------
 * Per-stage tick timing: what one frame of this ROM actually costs.
 *
 * docs/specs/N64P-9-prd.yaml gates this ticket on emulated CPU ticks rather than
 * on what ares' wall-clock readout says (its Decision from interview Q01: ares
 * stops emulated time while the host is busy, so its frame time is not a CPU
 * measurement).  The four numbers below are therefore read from the CPU's own
 * tick counter: TICKS_READ (n64sys.h:226, COP0 COUNT), TICKS_SINCE (n64sys.h:244,
 * which is TICKS_DISTANCE against a fresh TICKS_READ and so survives the counter's
 * 91.625 s overflow) and TICKS_TO_MS (n64sys.h:278).  No timer.h TIMER object is
 * used: a TIMER reschedules, which is exactly what a measurement loop must not do.
 *
 * The stages are the two costs the frame has, plus the whole of it:
 *
 *   cpu  -- starfield_apply_view, the fill-mode setup and the draw_stars and
 *           draw_bodies drawing loops: everything the R4300 itself executes before
 *           handing the frame over, bounded by a TICKS_READ taken as soon as the
 *           last draw stage returns.
 *   proj -- the projection stage on its own, the sub-stage of cpu that docs/specs/
 *           N64P-9-prd.yaml's stage list names "projection": starfield_apply_view and
 *           the view-cache decision of view_cache_refresh, i.e. re-projecting the
 *           whole field when the look direction changed, or nothing at all when the
 *           stick sat in its deadzone and the cache was reused.  It is bounded by the
 *           frame's own start tick and a TICKS_READ taken before the frame is drawn,
 *           so it holds no part of the fill-mode setup or of the rectangle queueing.
 *   rdp  -- the time the RDP is still busy with the display list the draw stages
 *           queued, measured by rspq_wait (rspq.h:713: it blocks until the RSP has executed
 *           every queued command, including the RDP drawing) followed by a second
 *           TICKS_READ.  rspq_wait serialises CPU and RDP, so this is a synchronised
 *           cost, not the overlapped one the frame really pays -- which is why it is
 *           asked for only on the once-per-second measurement frame and never in the
 *           steady-state path.
 *   text -- rdpq_text_printf's own cost: building that display list on the CPU --
 *           the label stage's printfs and the frame-time readout alike.
 *   total-- the frame from the TICKS_READ before starfield_apply_view to the one
 *           after rdpq_detach_show.  On a measurement frame this total includes the
 *           rspq_wait the rdp stage needed; the cpu/rdp/text stages alone do not.
 *
 * The added field is not a stage window of its own but a sum of the four windows
 * docs/specs/N64P-8-prd.yaml EPIC-2 / US-2 bounds this ticket's addition with,
 * each taken with a TICKS_READ pair around the work it names and accumulated into
 * g_ticks_added from inside the stage that runs it, the accumulator reset once per
 * frame ahead of the first window:
 *
 *   added-- the sidereal rotation and projection pass (the running half of
 *           view_cache_refresh, which only the speed ladder reaches), the per-star
 *           fade scaling (the starfield_star_fade call and the channel scaling of
 *           draw_stars, windowed per star on both the drawn and the vanished path),
 *           the twilight colour (the starfield_twilight_rgb call) and the moon
 *           phase strips (the whole of draw_moon_disc, which replaced the Moon's
 *           single marker rectangle).  It is printed appended after the existing
 *           fields so a reader of the older shape keeps reading the old ones, and
 *           it is the number the 156,250-tick added-work budget is judged on.
 *
 * The line is rate-limited to one per second of CPU ticks by comparing
 * TICKS_SINCE(g_tick_last_timing_log) with TICKS_PER_SECOND (n64sys.h:233) before
 * anything is logged: debugf itself writes over the emulator channel, so a line
 * per frame would both bury the three startup counts and put its own cost inside
 * the numbers it is measuring.
 * ------------------------------------------------------------------------- */

/* The stage name the timing line carries, in the same "stage: ..." shape as the
 * three startup names above. */
#define STAGE_LOG_TIMING "stage: frame timing"

/* The one documented shape of that line, so a reader (and US-2 of
 * docs/specs/N64P-9-prd.yaml, which tabulates it out of build/ares_stdout.log)
 * can parse each stage's ticks and milliseconds out of it:
 *
 *   stage: frame timing: cpu_ticks=<long> cpu_ms=<long> proj_ticks=<long> proj_ms=<long>
 *            rdp_ticks=<long> rdp_ms=<long> text_ticks=<int> text_ms=<int>
 *            total_ticks=<int> total_ms=<int> delta_ms=<float>
 *            added_ticks=<long> added_ms=<long>
 *
 * The added_ticks/added_ms pair is appended after the fields above -- the shape
 * docs/specs/N64P-9-prd.yaml's log parsing reads ends at delta_ms -- and carries
 * the sum of this ticket's four added-work windows (the rotation-and-projection
 * pass, the per-star fade scaling, the twilight colour and the moon phase strips)
 * in the same raw-ticks-and-TICKS_TO_MS shape as the stages.
 *
 * The ticks are the raw counter distances; the *_ms values are those ticks through
 * TICKS_TO_MS, which is whole milliseconds (integer division of ticks by
 * ticks-per-millisecond), so a stage under a millisecond reads 0 ms and its ticks
 * are the number to read.  delta_ms is display_get_delta_time's own frame time.
 *
 * The tick fields print with %ld rather than %d because this toolchain's int32_t
 * (what TICKS_DISTANCE yields) is a long int: a %d there is a -Wformat error in the
 * -Wall -Werror ROM build. */
#define STAGE_LOG_TIMING_FORMAT                                                     \
    "%s: cpu_ticks=%ld cpu_ms=%ld proj_ticks=%ld proj_ms=%ld rdp_ticks=%ld "       \
    "rdp_ms=%ld text_ticks=%ld text_ms=%ld total_ticks=%ld total_ms=%ld "          \
    "delta_ms=%.3f added_ticks=%ld added_ms=%ld\n"

/* The tick the last timing line was measured at: the gate above compares every
 * frame against it and moves it to that frame's own start tick when it logs, so
 * the window is one second of frame starts and the cost of debugf itself falls
 * outside the window it is gating.  main() sets it once before the first frame,
 * which is what keeps the startup stage lines ahead of the measurement lines;
 * see the anchor above the frame loop. */
static uint32_t g_tick_last_timing_log;

/* The stage ticks of the frame that last logged, i.e. the last measurement this
 * ROM made.  Static alongside the star tables because the frame loop allocates
 * nothing; on a non-measurement frame the rdp stage is left at its previous value
 * because rspq_wait is not called there. */
static int32_t g_ticks_cpu;
static int32_t g_ticks_proj;
static int32_t g_ticks_rdp;
static int32_t g_ticks_text;
static int32_t g_ticks_total;

/* The sum of this ticket's four added-work windows -- the running rotation and
 * projection pass, the per-star fade scaling, the twilight colour and the moon
 * phase strips -- accumulated with TICKS_DISTANCE sums from inside the stages
 * that run them and reset once per frame by the frame loop ahead of the first
 * window (docs/specs/N64P-8-prd.yaml EPIC-2 / US-2's 156,250-tick budget is
 * judged on it). */
static int32_t g_ticks_added;

/* ---------------------------------------------------------------------------
 * The simulated pan: measuring the frame loop while the view moves.
 *
 * docs/specs/N64P-9-prd.yaml US-7 measures the stage ticks "at the opening view and
 * while panning", and its Decision says how panning is produced without shipping a
 * control for it: rom/Makefile defines SIMULATED_PAN_FRAMES (its own default 0, so
 * `make rom` builds the ROM it always built), and `make rom SIMULATED_PAN_FRAMES=120`
 * builds a ROM in which stick_delta_degrees feeds the view a fixed delta for that many
 * frames.  Nothing here is reached when SIMULATED_PAN_FRAMES is 0: the preprocessor
 * drops the branch in stick_delta_degrees and the log below, so the default ROM has no
 * pan code, no pan counters and no pan line at all.
 *
 * The delta is per frame, not per second, because a fixed *sequence* is what the
 * measurement needs: N simulated frames always move the view the same number of
 * degrees, whatever ares' wall clock (or lavapipe's shader compiles) made of each
 * frame, so two runs over the same N frames are directly comparable.  The altitude
 * step is the smaller one so that 120 frames lift the opening view from altitude 30 to
 * 42 and stay inside the [0, 90] altitude starfield_apply_view clamps to.  The steps
 * below are the rung-0 numbers: stick_delta_degrees carries the rung's
 * starfield_pan_scale factor on every step it returns, so a run at a narrower rung
 * pans at that rung's slower rate and the rung-0 sequence is unchanged.
 * ------------------------------------------------------------------------- */

#ifndef SIMULATED_PAN_FRAMES
#define SIMULATED_PAN_FRAMES 0
#endif

/* The rung-0 base step the pan moves one axis by in one frame -- the step
 * stick_delta_degrees returns carries the rung's pan-scale factor on top -- and
 * the stage name the pan line carries, in the same "stage: ..." shape as the
 * startup and timing names, with its documented shape:
 *
 *   stage: simulated pan: frames=<int> az_delta_deg=<float> alt_delta_deg=<float>
 *            az_deg=<float> alt_deg=<float>
 *
 * frames is the simulated frame count reached so far (at most SIMULATED_PAN_FRAMES),
 * az_delta_deg and alt_delta_deg are the azimuth and altitude the pan has added to the
 * opening view so far -- both non-zero from the first simulated frame on -- and az_deg /
 * alt_deg are the look direction the view is at now, i.e. where in the fixed sequence
 * that line was printed.  Guarded as the code that reads them is, so a build of the
 * default 0 frames carries no pan macro, no pan counters, no pan branch and no pan
 * line. */
#if SIMULATED_PAN_FRAMES > 0
#define SIMULATED_PAN_AZIMUTH_DEGREES 0.5f
#define SIMULATED_PAN_ALTITUDE_DEGREES 0.1f

#define SIM_PAN_LOG_NAME "stage: simulated pan"
#define SIM_PAN_LOG_FORMAT                                                  \
    "%s: frames=%d az_delta_deg=%.3f alt_delta_deg=%.3f az_deg=%.3f "      \
    "alt_deg=%.3f\n"
#endif

/* How far the simulated pan has got.  g_sim_pan_calls counts the axis calls made (two
 * per frame, azimuth first and altitude second, exactly as main's frame loop calls
 * stick_delta_degrees), so SIMULATED_PAN_FRAMES frames is 2 * SIMULATED_PAN_FRAMES
 * calls; the rest is what the log line reports, and g_sim_pan_reported is the frame
 * count the last line printed, which is what keeps the line to one per measurement
 * window without printing a line per simulated frame.  Guarded as the code that reads
 * them is: in the default build these would be statics no line of the program uses,
 * which -Wall -Werror is a error for. */
#if SIMULATED_PAN_FRAMES > 0
static int g_sim_pan_calls;
static int g_sim_pan_frames;
static float g_sim_pan_azimuth_delta;
static float g_sim_pan_altitude_delta;
static int g_sim_pan_reported;
#endif

/* ---------------------------------------------------------------------------
 * Errors: an on-screen line and a stop.
 *
 * A catalog that is missing, truncated or of another format says so on the
 * screen rather than drawing whatever happens to be in memory.  These run after
 * display_init, rdpq_init and the font registration, which is why main does
 * those before it touches DragonFS.
 * ------------------------------------------------------------------------- */

static void fail(const char *headline, const char *detail)
{
    surface_t *surface = display_get();

    rdpq_attach_clear(surface, NULL);
    rdpq_set_mode_fill(RGBA32(0, 0, 0, 255));
    rdpq_text_printf(NULL, STARS_FONT_ID, 8, 12, "%s", headline);
    rdpq_text_printf(NULL, STARS_FONT_ID, 8, 28, "%s", detail);
    rdpq_detach_show();

    /* The shown frame is the report: hold it on screen. */
    for (;;) {
    }
}

/* ---------------------------------------------------------------------------
 * Little-endian field readers (see the file header).
 * ------------------------------------------------------------------------- */

/* The u16 the two bytes of b mean, whatever order this CPU stores them in. */
static uint16_t le_u16(const uint8_t *b)
{
    return (uint16_t)((uint32_t)b[0] | ((uint32_t)b[1] << 8));
}

/* The u32 the four bytes of b mean. */
static uint32_t le_u32(const uint8_t *b)
{
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) |
           ((uint32_t)b[3] << 24);
}

/* The IEEE-754 binary32 the four little-endian bytes of b mean: rebuild the bit
 * pattern as an integer, then copy those bits into a float.  memcpy is the
 * aliasing-safe way to do that; the bit pattern is what travels, not the bytes
 * of a float this CPU would have made. */
static float le_f32(const uint8_t *b)
{
    uint32_t bits = le_u32(b);
    float value;

    memcpy(&value, &bits, sizeof(value));
    return value;
}

/* Converts the file-order bytes dfs_read put into g_stars into host-order
 * records.  Each record's bytes are copied out before its fields are written, so
 * a record never reads bytes its own conversion has already overwritten.  bv is
 * converted and kept although part 1 never reads it: a blank B-V is packed as the
 * float32 NaN, so reading it here would only have to ignore it later. */
static void catalog_convert(int count)
{
    const uint8_t *raw = (const uint8_t *)g_stars;

    for (int i = 0; i < count; i++) {
        uint8_t bytes[STARS_RECORD_BYTES];

        memcpy(bytes, raw + (size_t)i * STARS_RECORD_BYTES, sizeof(bytes));
        g_stars[i].ra_hours = le_f32(bytes);
        g_stars[i].dec_degrees = le_f32(bytes + 4);
        g_stars[i].vmag = le_f32(bytes + 8);
        g_stars[i].bv = le_f32(bytes + 12);
    }
}

/* ---------------------------------------------------------------------------
 * Loading the catalog: the header first, and the records only once the header
 * has been believed.
 *
 * The checks are the ones docs/specs/N64P-3-prd.yaml states for US-6, and each
 * one is what a mismatch in stars.bin would otherwise cost the frame loop: a
 * wrong record size would slice the records at the wrong stride, a count that
 * does not follow from dfs_size would read past the end of the file or leave
 * records unread, and either would draw positions that were never packed.
 * ------------------------------------------------------------------------- */

static void catalog_load(void)
{
    uint8_t header[STARS_HEADER_BYTES];
    int handle;
    int size;
    int record_count;
    int body_bytes;

    handle = dfs_open(STARS_PATH);
    if (handle < 0) {
        fail("stars.bin missing", "dfs_open returned no handle for stars.bin");
    }

    size = dfs_size((uint32_t)handle);
    if (size < STARS_HEADER_BYTES) {
        fail("stars.bin too short", "the file is shorter than its 16-byte header");
    }

    if (dfs_read(header, 1, STARS_HEADER_BYTES, (uint32_t)handle)
        != STARS_HEADER_BYTES) {
        fail("stars.bin unreadable", "the header bytes could not be read");
    }
    if (memcmp(header, STARS_MAGIC, sizeof(STARS_MAGIC) - 1) != 0) {
        fail("stars.bin is not a packed catalog", "the magic is not N64P");
    }
    if (le_u16(header + 4) != STARS_FORMAT_VERSION) {
        fail("stars.bin has another version",
             "this ROM reads version 1 only");
    }
    if (le_u16(header + 6) != STARS_RECORD_BYTES) {
        fail("stars.bin has another record size",
             "this ROM reads 16-byte records only");
    }

    body_bytes = size - STARS_HEADER_BYTES;
    if (body_bytes % STARS_RECORD_BYTES != 0) {
        fail("stars.bin is truncated", "the records do not fill a whole record");
    }
    record_count = (int)le_u32(header + 8);
    if (record_count != body_bytes / STARS_RECORD_BYTES) {
        fail("stars.bin count does not match its size",
             "record_count is not (file size - 16) / record_size");
    }
    if (record_count <= 0) {
        fail("stars.bin has no records", "there is nothing to draw");
    }
    if (record_count > STARS_MAX_RECORDS) {
        fail("stars.bin has too many records", "this ROM holds at most 9096");
    }

    if (dfs_read(g_stars, STARS_RECORD_BYTES, record_count, (uint32_t)handle)
        != record_count * STARS_RECORD_BYTES) {
        fail("stars.bin is truncated", "fewer record bytes than the header says");
    }

    /* The read is complete, so the handle has nothing left to give.  The failure
     * paths above never get here: fail() holds its error frame forever. */
    dfs_close((uint32_t)handle);

    catalog_convert(record_count);
    g_star_count = record_count;
}

/* Converts the file-order bytes dfs_read put into g_segments into host-order
 * records, on the same rule catalog_convert follows: each record's bytes are
 * copied out before its fields are written, so a record never reads bytes its own
 * conversion has already overwritten. */
static void constellation_convert(int count)
{
    const uint8_t *raw = (const uint8_t *)g_segments;

    for (int i = 0; i < count; i++) {
        uint8_t bytes[CONSTELLATIONS_RECORD_BYTES];

        memcpy(bytes, raw + (size_t)i * CONSTELLATIONS_RECORD_BYTES, sizeof(bytes));
        g_segments[i].ra1_degrees = le_f32(bytes);
        g_segments[i].dec1_degrees = le_f32(bytes + 4);
        g_segments[i].ra2_degrees = le_f32(bytes + 8);
        g_segments[i].dec2_degrees = le_f32(bytes + 12);
    }
}

/* ---------------------------------------------------------------------------
 * Loading the stick figures: the header first, and the records only once the
 * header has been believed.
 *
 * The checks are the ones docs/specs/N64P-5-prd.yaml's api_contracts names for
 * constellations.bin -- magic, version, record size, the reserved flags the format
 * writes as 0, count-versus-size consistency, a zero count and an over-cap count --
 * and they are the same ones,
 * in the same order and the same fail(headline, detail) style, catalog_load
 * applies to stars.bin: a wrong record size would slice the segments at the wrong
 * stride, and a count that does not follow from dfs_size would read past the end
 * of the file or leave segments unread, either of which would draw a line between
 * coordinates that were never packed.
 * ------------------------------------------------------------------------- */

static void constellation_load(void)
{
    uint8_t header[CONSTELLATIONS_HEADER_BYTES];
    int handle;
    int size;
    int record_count;
    int body_bytes;

    handle = dfs_open(CONSTELLATIONS_PATH);
    if (handle < 0) {
        fail("constellations.bin missing",
             "dfs_open returned no handle for constellations.bin");
    }

    size = dfs_size((uint32_t)handle);
    if (size < CONSTELLATIONS_HEADER_BYTES) {
        fail("constellations.bin too short",
             "the file is shorter than its 16-byte header");
    }

    if (dfs_read(header, 1, CONSTELLATIONS_HEADER_BYTES, (uint32_t)handle)
        != CONSTELLATIONS_HEADER_BYTES) {
        fail("constellations.bin unreadable", "the header bytes could not be read");
    }
    if (memcmp(header, CONSTELLATIONS_MAGIC, sizeof(CONSTELLATIONS_MAGIC) - 1) != 0) {
        fail("constellations.bin is not a packed line set", "the magic is not N64C");
    }
    if (le_u16(header + 4) != CONSTELLATIONS_FORMAT_VERSION) {
        fail("constellations.bin has another version",
             "this ROM reads version 1 only");
    }
    if (le_u16(header + 6) != CONSTELLATIONS_RECORD_BYTES) {
        fail("constellations.bin has another record size",
             "this ROM reads 16-byte records only");
    }
    if (le_u32(header + 12) != CONSTELLATIONS_RESERVED_FLAGS) {
        fail("constellations.bin has reserved flags",
             "the header's reserved flags are not the 0 this format writes");
    }

    body_bytes = size - CONSTELLATIONS_HEADER_BYTES;
    if (body_bytes % CONSTELLATIONS_RECORD_BYTES != 0) {
        fail("constellations.bin is truncated", "the records do not fill a whole record");
    }
    record_count = (int)le_u32(header + 8);
    if (record_count != body_bytes / CONSTELLATIONS_RECORD_BYTES) {
        fail("constellations.bin count does not match its size",
             "record_count is not (file size - 16) / record_size");
    }
    if (record_count <= 0) {
        fail("constellations.bin has no records", "there are no segments to draw");
    }
    if (record_count > CONSTELLATIONS_MAX_RECORDS) {
        fail("constellations.bin has too many records", "this ROM holds at most 1024");
    }

    if (dfs_read(g_segments, CONSTELLATIONS_RECORD_BYTES, record_count,
                 (uint32_t)handle)
        != record_count * CONSTELLATIONS_RECORD_BYTES) {
        fail("constellations.bin is truncated", "fewer record bytes than the header says");
    }

    /* The read is complete, so the handle has nothing left to give.  The failure
     * paths above never get here: fail() holds its error frame forever. */
    dfs_close((uint32_t)handle);

    constellation_convert(record_count);
    g_segment_count = record_count;
}

/* ---------------------------------------------------------------------------
 * The time source, resolved once at boot.
 * ------------------------------------------------------------------------- */

/* The name the readout and the stage log carry for one rtc.h source: the three
 * hardware names docs/specs/N64P-7-prd.yaml US-1 lists -- joybus, dd or bb --
 * or "fixed" for anything else.  RTC_SOURCE_NONE is the software source the
 * subsystem falls back to, so it never earns a hardware name: it is the
 * fallback's, and the fallback is named "fixed". */
static const char *time_source_name(rtc_source_t source)
{
    switch (source) {
    case RTC_SOURCE_JOYBUS:
        return "joybus";
    case RTC_SOURCE_DD:
        return "dd";
    case RTC_SOURCE_BB:
        return "bb";
    default:
        return "fixed";
    }
}

/* The minute-resolution key of a UTC instant: the whole minutes since the JD
 * epoch, the truncated jd * 1440.  double carries it exactly -- the product
 * sits near 3.6e9, far inside the 2^53 its mantissa holds exactly -- and two
 * instants inside the same whole minute share the key, which is what makes the
 * sky stamp comparison "the whole minute changed" and nothing finer. */
static int64_t sky_jd_minute_key(double jd)
{
    return (int64_t)(jd * 1440.0);
}

/* One refresh of the readout's civil reading: sky_local_time_from_jd splits
 * the applied instant g_time carries against the session UTC offset -- the
 * base offset and the 2026-2030 DST rule of src/sky/localtime.c deciding the
 * applied offset, the contract src/sky/sky.h states for the helper -- and
 * writes the whole-second civil fields into g_readout_local, the reading the
 * applied-instant readout line prints.  The double JD stays in this call's
 * argument, the time layer's own domain; what lands in the static are the
 * whole-second
 * ints the console prints.  The refresh runs only where the applied instant
 * changed -- the boot resolution's RTC path, the fixed-source build, the
 * running clock's advance, the clock poll's application and the set-time
 * apply -- so an idle frame reaches no double arithmetic here, the rule the
 * JD locals of this file are held to. */
static void readout_local_refresh(void)
{
    sky_local_time_from_jd(g_time.jd, /* double: JD spacing at 2.4e6 */
                           g_session_offset_hours, &g_readout_local);
}

/* The boot resolution docs/specs/N64P-7-prd.yaml EPIC-1 / US-1 names, run once
 * from main() before the night is computed: rtc_init() is called here and only
 * here, its bool kept beside rtc_get_source(), and the clock is read as
 * wall-calendar fields -- time(NULL) plus gmtime, the newlib hooks rtc_init
 * installs -- into a struct sky_local_time, per the ticket's "treat the RTC as
 * local time" rule (the PRD's risk note records that rtc.h documents the
 * hardware clocks as UTC-based time_t; both readings are kept as written).
 *
 * The reading is applied only when it can be: a hardware source answered,
 * gmtime handed back a broken-down time, and the year inside the library
 * calendar's 1900-2050.  Then skytime_jd_from_local converts the wall reading
 * to the UTC JD with the session offset -- the DST window overriding it with
 * the library's -4, the contract of src/sky/localtime.c -- and g_time is
 * populated from that JD through the same downstream path sky_time_build runs:
 * the Julian centuries against the J2000 epoch sky.h documents, the GMST and
 * the site's LST, each downcast to float exactly where sky_time_build
 * downcasts it.  sky_time_build itself takes calendar parts and is not called
 * here: the one call it gets is the fixed-source branch of sky_precompute
 * below, which this resolution leaves for the fallback.
 *
 * Every failure -- rtc_init() false, RTC_SOURCE_NONE, a gmtime that hands back
 * nothing, an out-of-range year -- leaves g_fixed_source at 1 and the SKY_*
 * defines as the applied instant, exactly as N64P-3 recorded them: a bad clock
 * never halts the ROM, it labels the source and keeps the fixed night.  The
 * readout the frame loop prints and the stage line below carry whatever this
 * resolution landed on, the RTC error named through rtc_error_str. */
static void time_source_boot(void)
{
    bool hardware = rtc_init();
    rtc_source_t source = rtc_get_source();
    int error = RTC_ENOCLOCK;

    /* The readout opens on the fixed fallback: the SKY_* fields, the zero
     * offset that instant is built with -- sky_time_build converts them with
     * skytime_jd_from_utc, so no session offset ever touches the fixed night
     * and naming one there would claim an offset the build never applied --
     * and the DST state of that date as the library's own rule answers it:
     * 2026-11-29 sits after the first Sunday of November, so the state reads
     * STD.  The RTC path below overwrites all of it when a reading is
     * applied. */
    g_fixed_source = 1;
    g_time_source_name = "fixed";
    g_applied_local.year = SKY_YEAR;
    g_applied_local.month = SKY_MONTH;
    g_applied_local.day = SKY_DAY;
    g_applied_local.hour = SKY_HOUR;
    g_applied_local.minute = SKY_MINUTE;
    g_applied_local.second = SKY_SECOND;
    g_applied_dst = (sky_us_eastern_offset_hours(&g_applied_local) == SKY_DST_OFFSET_HOURS);
    g_applied_offset_hours = 0.0f;

    if (hardware && source != RTC_SOURCE_NONE) {
        time_t now = time(NULL);
        const struct tm *reading = gmtime(&now);

        if (reading == NULL) {
            /* The clock answered with a source but no representable time:
             * rtc.h's RTC_EBADTIME, "clock time is not representable". */
            error = RTC_EBADTIME;
        } else {
            struct sky_local_time local;

            local.year = reading->tm_year + 1900;
            local.month = reading->tm_mon + 1;
            local.day = reading->tm_mday;
            local.hour = reading->tm_hour;
            local.minute = reading->tm_min;
            local.second = reading->tm_sec;

            if (local.year >= SKY_RTC_YEAR_MIN && local.year <= SKY_RTC_YEAR_MAX) {
                float rule_offset = sky_us_eastern_offset_hours(&local);
                double jd = skytime_jd_from_local(&local, g_session_offset_hours); /* double: JD spacing at 2.4e6 */
                double gmst = skytime_gmst_hours(jd); /* double: wrap before the GMST/LST downcast */

                /* The builder contract of sky_time_build, run on the JD this
                 * resolution holds: the four fields of struct sky_time, the
                 * centuries against the J2000 epoch sky.h documents, and the
                 * two sidereal angles downcast to float where the per-body
                 * layers read them. */
                g_time.jd = jd;
                g_time.t_centuries = skytime_julian_centuries(jd, SKYTIME_J2000_EPOCH_JD);
                g_time.gmst_hours = (float)gmst;
                g_time.lst_hours = (float)skytime_lst_hours(gmst,
                                  SKY_OBSERVER_BEACON.longitude_degrees);

                g_fixed_source = 0;
                g_time_source_name = time_source_name(source);
                g_applied_local = local;
                g_applied_dst = (rule_offset == SKY_DST_OFFSET_HOURS);
                g_applied_offset_hours = g_applied_dst ? SKY_DST_OFFSET_HOURS
                                                       : g_session_offset_hours;

                /* The stamp opens on the applied reading's own minute, so the
                 * first poll compares against the instant the night is built
                 * at and a run whose clock never crosses a whole minute never
                 * goes dirty. */
                g_sky_stamp = sky_jd_minute_key(jd);

                /* The readout's civil reading follows the applied instant:
                 * the JD this resolution converted the reading with, split
                 * back against the session offset -- the inverse of the
                 * conversion above, so the line names the reading the clock
                 * gave even where the rule's map folds or gaps an hour. */
                readout_local_refresh();

                error = RTC_ESUCCESS;
            } else {
                /* A year the library calendar cannot hold -- a cart clock left
                 * at its default epoch reports years past 2050 (rtc.h) -- is
                 * not clamped or wrapped: it is the fixed fallback, and
                 * RTC_EBADTIME says the clock time was not representable here. */
                error = RTC_EBADTIME;
            }
        }
    }

    g_time_source_error = error;
    debugf("%s: source=%s error=%s applied=%04d-%02d-%02d %02d:%02d:%02d "
           "offset=%+.1fh dst=%d\n",
           STAGE_LOG_TIME, g_time_source_name, rtc_error_str(g_time_source_error),
           g_applied_local.year, g_applied_local.month, g_applied_local.day,
           g_applied_local.hour, g_applied_local.minute, g_applied_local.second,
           g_applied_offset_hours, g_applied_dst);
}

/* The smoke scene the build selected, applied once at boot before the night is
 * computed (docs/specs/N64P-17-prd.yaml EPIC-1): the selected row of
 * g_smoke_scenes seeds the opening look direction, the label tier and the
 * applied instant, so `make smoke SMOKE_SCENE=<n>` -- or the knob on the rom
 * build -- boots the ROM straight into that scene's fixed picture with no
 * controller press mid-capture.  The zoom rung and the line state are not
 * rewritten here: every smoke row opens on rung 0 with the lines on, which
 * boot's ZOOM_STEP line and the LINES_DEFAULT initialiser already supply, and
 * both are pinned to exactly one boot write, so the row carries them as the
 * nominal values it matches rather than a second write of its own.
 *
 * The instant is rebuilt through the library's UTC entry points -- the same
 * downstream chain sky_time_build runs inside, skytime_jd_from_utc to the
 * centuries against the J2000 epoch sky.h documents and the two sidereal
 * angles downcast to float where the per-body layers read them -- so the scene
 * is built at exactly the instant the oracle validated, with no session offset
 * and no wall clock.  The readout follows it through readout_local_refresh,
 * the same refresh the RTC path runs above.
 *
 * The fixed-source flag goes to 0 and the scrub flag to 1: the scene is the
 * applied instant, not the RTC fallback, and the clock poll must not run -- a
 * run on the emulated console starts the software clock at its 1996 epoch, and
 * a poll reading it would replace the scene's instant with a year the library
 * calendar cannot hold.  The stamp opens on the scene's own minute, the same
 * contract time_source_boot keeps for the reading it applies. */
static void smoke_scene_apply(void)
{
    const struct smoke_scene *scene = &g_smoke_scenes[SMOKE_SCENE];
    double jd = skytime_jd_from_utc(scene->year, scene->month, scene->day,
                                    scene->hour, scene->minute, scene->second); /* double: JD spacing at 2.4e6 */
    double gmst = skytime_gmst_hours(jd); /* double: wrap before the GMST/LST downcast */

    /* The opening look direction is reached through the stick's own helper -- the
     * one aim path the look-direction gate allows at boot -- from the pinned
     * g_view initialiser (azimuth 180, altitude 30): a delta of zero for the
     * scenes that open there, and scene 3's altitude-2 view is the -28 delta that
     * helper clamps into [0, 90] like every other aim.  The field of view and the
     * line state are not the scene's to write: boot's ZOOM_STEP line and the
     * LINES_DEFAULT initialiser already supply the rung 0 and lines-on every smoke
     * row uses, and both are pinned to exactly one boot write, so the scene meets
     * them by matching them and never by rewriting them. */
    starfield_apply_view(scene->azimuth_degrees - g_view.azimuth_degrees,
                         scene->altitude_degrees - g_view.altitude_degrees,
                         &g_view);

    /* The label tier the frame opens on -- the one piece of draw state the scene
     * does write, because no boot knob carries it and no gate counts its writes
     * outside the frame loop. */
    g_label_tier = scene->label_tier;

    /* The applied instant: the scene's calendar fields, the DST state the
     * library's own rule answers for that date, and the zero offset that
     * instant is built with -- the same shape time_source_boot's fixed
     * fallback holds, so the readout line names the scene's own date, time and
     * offset. */
    g_applied_local.year = scene->year;
    g_applied_local.month = scene->month;
    g_applied_local.day = scene->day;
    g_applied_local.hour = scene->hour;
    g_applied_local.minute = scene->minute;
    g_applied_local.second = scene->second;
    g_applied_dst = (sky_us_eastern_offset_hours(&g_applied_local) == SKY_DST_OFFSET_HOURS);
    g_applied_offset_hours = 0.0f;

    /* The night is built at the scene's instant through the chain above. */
    g_time.jd = jd;
    g_time.t_centuries = skytime_julian_centuries(jd, SKYTIME_J2000_EPOCH_JD);
    g_time.gmst_hours = (float)gmst;
    g_time.lst_hours = (float)skytime_lst_hours(gmst,
                                      SKY_OBSERVER_BEACON.longitude_degrees);

    /* The scene is the applied instant, not the RTC fallback, and the clock
     * poll must not replace it. */
    g_fixed_source = 0;
    g_scrubbed = 1;
    g_sky_stamp = sky_jd_minute_key(jd);

    /* The readout's civil reading follows the applied instant. */
    readout_local_refresh();

    /* The line names the scene, the instant and the view it opens at, and the
     * rung and the line state the row states -- the nominal values every row
     * matches the boot ZOOM_STEP line and the LINES_DEFAULT initialiser with,
     * and the only ones this function may name: tests/test_rom_source.py caps
     * g_lines_on's names and tests/test_zoom_knob.py caps ZOOM_STEP's, so a
     * live read of either would widen another ticket's gate. */
    debugf("%s: scene=%d instant=%04d-%02d-%02d %02d:%02d:%02d "
           "view=az%.0f/alt%.0f rung=%d lines=%d tier=%d\n",
           STAGE_LOG_SCENE, SMOKE_SCENE,
           scene->year, scene->month, scene->day, scene->hour, scene->minute,
           scene->second, scene->azimuth_degrees, scene->altitude_degrees,
           scene->zoom_rung, scene->lines_on, scene->label_tier);
}

/* ---------------------------------------------------------------------------
 * The live-time reset docs/specs/N64P-8-prd.yaml US-1 names: the L+R both-bits
 * press of the shoulder-button ladder.  The press resets the ladder to the
 * live-time rung and snaps the session back to the live source -- the boot
 * source re-read, never a clock write (the PRD's security constraint: "the
 * live re-anchor only re-reads the boot source") -- and asks the frame loop's
 * recompute gate to rebuild the night at the re-anchored instant in this same
 * frame.
 * ------------------------------------------------------------------------- */

/* The reset the both-bits press runs, in the order the PRD's US-1 names it.
 *
 * The ladder goes back to rung 0, the live-time rung, and time_source_boot
 * runs again: the boot resolution re-read the boot source it resolved at boot
 * -- the cartridge RTC when a hardware source answers and the reading is
 * inside the library calendar's range, the fixed 2026-11-29T03:00:00Z
 * fallback otherwise -- which is the re-anchor the PRD asks for, a re-read of
 * the same source the session booted on and not a write to any clock.  On the
 * RTC path that resolution refills g_time through the library's JD entry
 * points and pins the sky stamp to the reading's minute key itself; on the
 * fixed path g_time is rebuilt by the one sky_time_build call of
 * sky_precompute's fixed-source branch, which the dirty flag below runs in
 * this same frame, and the stamp is pinned here to the fixed instant's own
 * minute key so the stamp names the instant the session re-anchored on
 * whichever path ran.
 *
 * The dirty flag is set once, so the recompute gate rebuilds the whole night
 * -- stars, stick figures, bodies, labels, draw table -- at the re-anchored
 * instant in this same frame, and the tonight list with it if the panel is
 * open.  The scrubbed flag is cleared -- the instant the sky is built at is
 * the live source's again, so the poll's suspension (docs/specs/N64P-8-prd.yaml's
 * Decision: the poll never fights a scrubbed instant) has nothing to suspend
 * for -- and the poll's frame counter restarts, so the counter-gated clock
 * poll resumes from a fresh window against the re-anchored stamp, and the
 * running clock's EPIC-2 throttle counter restarts with it, so a re-run marks
 * the sky dirty on a full 15-frame window instead of a remainder of the run
 * that just ended. */
static void live_time_reset(void)
{
    g_time_speed_index = 0;
    time_source_boot();

    if (g_fixed_source) {
        /* The fixed fallback's reading is the SKY_* defines above; its minute
         * key comes from the same skytime_jd_from_utc the builder runs inside,
         * so the stamp names the instant the session re-anchored on. */
        g_sky_stamp = sky_jd_minute_key(skytime_jd_from_utc( /* double: JD spacing at 2.4e6 */
            SKY_YEAR, SKY_MONTH, SKY_DAY, SKY_HOUR, SKY_MINUTE, SKY_SECOND));
    }

    g_sky_dirty = 1;
    g_scrubbed = 0;
    g_sky_poll_frames = 0;
    g_run_recompute_frames = 0;
}

/* ---------------------------------------------------------------------------
 * The running clock docs/specs/N64P-8-prd.yaml's EPIC-1 / US-1 names: the
 * per-frame advance of the applied instant while the speed ladder is above
 * the live-time rung, and the EPIC-2 throttle that marks the sky dirty for
 * it.  The ladder itself is the frame loop's R/L branch above; this is what
 * every frame of a run does with the rung it left there.
 * ------------------------------------------------------------------------- */

/* One frame of the running clock.  While the ladder is above the live-time
 * rung, the applied instant advances by the rung's speed times the frame's
 * delta_time through skytime_advance_jd, clamped into the DE421 bounds
 * computed once at boot: the clock sticks at a bound instead of wrapping past
 * it, the stuck instant stays the displayed one and the ladder stays
 * selectable (docs/specs/N64P-8-prd.yaml's reliability constraint, interview
 * Q02), and no out-of-range ephemeris call is ever made -- the rebuild below
 * runs only on a jd the clamp actually moved, so a stuck instant reaches no
 * entry point at all.  On a changed jd the rest of struct sky_time is rebuilt
 * through the same downstream chain the boot resolution, the clock poll and
 * the set-time apply run -- the Julian centuries against the J2000 epoch
 * sky.h documents, the GMST and the site's LST downcast to float where the
 * per-body layers read them -- and the sky is asked to follow through the
 * EPIC-2 throttle: the 15-frame counter above sets the dirty flag while the
 * clock moves, so the one recompute chain runs at 4 Hz instead of per frame.
 * The minute stamp is left untouched: the sky stamp is the N64P-7 live-time
 * key the clock poll compares readings against, and the running clock never
 * writes it -- the poll's suspension (below) is what keeps the two paths from
 * fighting over the instant. */
static void sky_time_run_advance(float delta_time)
{
    if (g_time_speed_index <= 0) {
        return;
    }

    double advanced = skytime_advance_jd(g_time.jd, /* double: JD spacing at 2.4e6 */
                                         skytime_speed_steps[g_time_speed_index],
                                         delta_time, g_de421_min_jd, g_de421_max_jd);
    if (advanced == g_time.jd) {
        /* The clamp returned the instant unchanged -- the clock is stuck at a
         * DE421 bound: nothing moved, nothing is rebuilt and nothing is marked
         * dirty, and the rung stays exactly as selectable as it was. */
        return;
    }

    g_time.jd = advanced;
    g_time.t_centuries = skytime_julian_centuries(advanced, SKYTIME_J2000_EPOCH_JD);
    double gmst = skytime_gmst_hours(advanced); /* double: wrap before the GMST/LST downcast */
    g_time.gmst_hours = (float)gmst;
    g_time.lst_hours = (float)skytime_lst_hours(gmst,
                                          SKY_OBSERVER_BEACON.longitude_degrees);

    /* The readout follows the instant every frame the ladder moves it: the
     * civil reading of the advanced jd, refreshed here and nowhere per frame
     * -- the stuck instant returned above keeps the fields of the bound it
     * stuck at, and an idle frame at the live rung reaches no refresh at
     * all.  The sky itself follows at the 4 Hz cadence the throttle below
     * sets; the readout's digits turn with every frame the clock moves. */
    readout_local_refresh();

    g_run_recompute_frames++;
    if (g_run_recompute_frames >= SKY_RUN_RECOMPUTE_FRAMES) {
        g_run_recompute_frames = 0;
        g_sky_dirty = 1;
    }
}

/* ---------------------------------------------------------------------------
 * The night, computed at the applied instant.
 * ------------------------------------------------------------------------- */

/* The fixed-source branch of the boot resolution: the one call to
 * sky_time_build in this program -- the instant docs/specs/N64P-3-prd.yaml
 * fixes, over Beacon, exactly as N64P-3 recorded it -- and then one precession
 * and one horizon conversion per packed record.  When time_source_boot applied
 * an RTC reading, g_time already holds that reading's instant and this build
 * is skipped; the night is computed from one instant or the other, never from
 * both.  Only stars above the geometric horizon (altitude > 0) are kept: a star
 * below the horizon is never drawable through a look direction that
 * starfield_apply_view clamps to altitude [0, 90]. */
static void sky_precompute(void)
{
    if (g_fixed_source) {
        sky_time_build(SKY_YEAR, SKY_MONTH, SKY_DAY, SKY_HOUR, SKY_MINUTE,
                       SKY_SECOND, &SKY_OBSERVER_BEACON, &g_time);
        /* The fixed instant's civil reading for the readout, refreshed here
         * because this branch is where the fixed path's g_time.jd is written
         * -- at boot and again on the live-time reset's recompute -- and the
         * readout must name the instant the night was just built at. */
        readout_local_refresh();
    }

    /* The freeze anchor of the per-frame rotation, recorded with the table it
     * anchors: the kept vectors below are built at the instant g_time carries,
     * whose sidereal angle -- the site's local sidereal time, in hours -- is
     * what the frame loop accrues the rotation angle from while the speed
     * ladder runs (docs/specs/N64P-8-prd.yaml's Decision).  The chain runs
     * this stage every time the night is rebuilt -- at startup, at the 4 Hz
     * throttle of a run and at every applied time change -- so the anchor is
     * always the sidereal angle of the newest table, and the angle a frame
     * accrues is always the one since that table was frozen.  The frozen
     * vectors themselves are never rewritten: this is the one write the
     * rotation's state ever takes. */
    g_frozen_sidereal_angle = g_time.lst_hours;

    for (int i = 0; i < g_star_count; i++) {
        struct sky_radec of_date;
        struct sky_altaz horizon;

        sky_precess(g_stars[i].ra_hours, g_stars[i].dec_degrees, &g_time,
                    &of_date);
        horizon = sky_altaz_from_equatorial(of_date.ra_hours,
                                            of_date.dec_degrees, &g_time,
                                            &SKY_OBSERVER_BEACON);
        if (horizon.altitude_degrees <= 0.0f) {
            continue;
        }

        g_sky_stars[g_sky_star_count].altaz = horizon;
        g_sky_stars[g_sky_star_count].vmag = g_stars[i].vmag;
        g_sky_stars[g_sky_star_count].bv = g_stars[i].bv;
        g_sky_star_count++;
    }
}

/* One packed endpoint of a stick figure, into the site frame at the fixed
 * instant: the degrees-to-hours conversion the packed RA needs before
 * sky_precess (which takes hours, and docs/specs/N64P-5-prd.yaml's data model
 * keeps degrees on disk), the one sky_precess call from J2000 to the equator and
 * equinox of the date, the one horizon conversion, and the unit vector the frame
 * loop projects through -- starfield_unit_vector, the same star render path
 * draw_precompute builds a star's vector with, so a segment endpoint and a star
 * land in one and the same frame.
 *
 * The classification is kept rather than used to drop the endpoint, which is
 * where a stick figure differs from a star: sky_precompute can throw a below-
 * horizon star away because nothing about it is ever drawn, while the segment it
 * belongs to still has its other endpoint, and src/render/starfield.h's
 * whole-segment rule is what skips the segment on the strength of this flag. */
static void endpoint_precompute(float ra_degrees, float dec_degrees,
                                struct constellation_endpoint *out)
{
    struct sky_radec of_date;
    struct sky_altaz horizon;

    sky_precess(ra_degrees / 15.0f, dec_degrees, &g_time, &of_date);
    horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                        &g_time, &SKY_OBSERVER_BEACON);
    starfield_unit_vector(horizon.altitude_degrees, horizon.azimuth_degrees,
                          &out->vector);
    out->above_horizon = horizon.altitude_degrees > 0.0f;
}

/* The stick figures of the night, computed once, in exactly the shape
 * sky_precompute gives the stars: the one fixed instant is already in g_time, and
 * every packed endpoint is precessed here -- one sky_precess per endpoint, twice
 * per segment -- and never again.  A frame of a run that re-precessed them would
 * pay the same precession and the same horizon conversion 60 times a second for
 * coordinates the night never moves, which is the cost this whole startup stage
 * exists to take out of the frame loop. */
static void constellation_precompute(void)
{
    for (int i = 0; i < g_segment_count; i++) {
        endpoint_precompute(g_segments[i].ra1_degrees, g_segments[i].dec1_degrees,
                            &g_segment_endpoints[2 * i]);
        endpoint_precompute(g_segments[i].ra2_degrees, g_segments[i].dec2_degrees,
                            &g_segment_endpoints[2 * i + 1]);
    }
}

/* ---------------------------------------------------------------------------
 * The seven bodies, placed once.
 * ------------------------------------------------------------------------- */

/* The number of solar-system bodies this ROM places: the Sun, the Moon and the
 * five visible planets -- no Uranus, Neptune or Pluto
 * (docs/specs/N64P-6-prd.yaml US-1's out-of-scope list). */
#define BODY_COUNT 7

/* One body of the fixed night, in the shape the catalog tables gave the stars:
 * the committed half -- the name the body is known by in src/sky/sky.h ("sun"
 * and "moon" for the two entry points that take no name, and the planet list
 * for sky_planet_altaz), the label text a later stage will draw, the marker
 * size in pixels and the RGBA colour draw_bodies fills -- and the startup
 * half, filled once by bodies_precompute and read-only from then on: the unit
 * vector the frame loop projects through the cached basis, and the flag that
 * says whether the body stood above the horizon at the instant.  The marker
 * follows docs/specs/N64P-6-prd.yaml's draw order -- the Sun the largest and
 * yellow, the Moon next and pale grey, Jupiter and Saturn medium in orange and
 * pale gold, Mercury, Venus and Mars the smaller three in grey, cream and
 * red-orange -- seven distinct sizes and seven distinct colours, every marker
 * at least 1 x 1 pixel. */
struct body_start {
    const char *catalog_name;
    const char *label_text;
    float marker_size_px;
    uint8_t color_rgba[4];
    struct star_unit_vector vector;
    int above_horizon;
};

/* The marker size and colour each body is drawn with, named as the float and int
 * constants docs/specs/N64P-6-prd.yaml US-2's criteria ask for -- "marker sizes and
 * colours are named as float/int constants readable by the source-level gate" -- and
 * read out of this file by that gate rather than restated in it: the Sun the largest
 * and yellow, the Moon second and pale grey, Jupiter and Saturn medium in orange and
 * pale gold, Mercury, Venus and Mars the smaller three in grey, cream and
 * red-orange -- seven distinct sizes and seven distinct colours, every size at least
 * the one pixel rdpq_fill_rectangle draws at all.  The table below draws its rows
 * from these macros, so what the gate reads and what the frame draws are one and the
 * same numbers. */
#define BODY_SUN_MARKER_SIZE 7.0f
#define BODY_SUN_MARKER_COLOR { 255, 255, 0, 255 }
#define BODY_MOON_MARKER_SIZE 6.0f
#define BODY_MOON_MARKER_COLOR { 221, 221, 221, 255 }

/* The dark side of the Moon's disc (docs/specs/N64P-8-prd.yaml EPIC-4): the
 * unlit part of the phase-shaded disc is filled with this dark neutral grey
 * before the lit strips overdraw it in BODY_MOON_MARKER_COLOR above.  Its Rec.
 * 601 luma is 48 -- above BLACK_LUMINANCE_MAX (32 in
 * tools/check_screenshot.py), so the night side reads as the Moon's own dark
 * disc against the black sky, and below LIT_LUMINANCE_MIN (64 there), so no
 * disc pixel is ever counted as a lit star pixel by the smoke checker. */
#define BODY_MOON_DISC_COLOR_R 48
#define BODY_MOON_DISC_COLOR_G 48
#define BODY_MOON_DISC_COLOR_B 48
#define BODY_MERCURY_MARKER_SIZE 1.0f
#define BODY_MERCURY_MARKER_COLOR { 150, 150, 150, 255 }
#define BODY_VENUS_MARKER_SIZE 3.0f
#define BODY_VENUS_MARKER_COLOR { 255, 236, 205, 255 }
#define BODY_MARS_MARKER_SIZE 2.0f
#define BODY_MARS_MARKER_COLOR { 235, 105, 60, 255 }
#define BODY_JUPITER_MARKER_SIZE 5.0f
#define BODY_JUPITER_MARKER_COLOR { 255, 160, 70, 255 }
#define BODY_SATURN_MARKER_SIZE 4.0f
#define BODY_SATURN_MARKER_COLOR { 240, 220, 120, 255 }

/* The seven bodies in draw order.  Static and aligned like the tables above;
 * the vector and the flag of every row are written once, by
 * bodies_precompute, and read-only from then on. */
static struct body_start g_bodies[BODY_COUNT] __attribute__((aligned(8))) = {
    { "sun",     "Sun",     BODY_SUN_MARKER_SIZE,     BODY_SUN_MARKER_COLOR },
    { "moon",    "Moon",    BODY_MOON_MARKER_SIZE,    BODY_MOON_MARKER_COLOR },
    { "mercury", "Mercury", BODY_MERCURY_MARKER_SIZE, BODY_MERCURY_MARKER_COLOR },
    { "venus",   "Venus",   BODY_VENUS_MARKER_SIZE,   BODY_VENUS_MARKER_COLOR },
    { "mars",    "Mars",    BODY_MARS_MARKER_SIZE,    BODY_MARS_MARKER_COLOR },
    { "jupiter", "Jupiter", BODY_JUPITER_MARKER_SIZE, BODY_JUPITER_MARKER_COLOR },
    { "saturn",  "Saturn",  BODY_SATURN_MARKER_SIZE,  BODY_SATURN_MARKER_COLOR },
};

/* The bodies' half of the idle-view redraw cache the star and segment tables above
 * share: where body i of g_bodies lands on the screen for the look direction in
 * g_view_stamp, i.e. one struct star_screen per body, in the body table's own order,
 * sized BODY_COUNT so the seven bodies always have a slot each.  A body is neither a
 * star nor a segment -- its marker is the table's own size and colour rather than a
 * magnitude-scaled dot or a thin quad -- but its screen place depends on nothing but
 * the look direction it was seen through, so it is cached for exactly the same
 * reason, rebuilt by the same single cache decision and with no second stamp and no
 * second validity flag.  The visible flag the cached star_screen carries is what
 * draw_bodies skips a culled or off-screen body on, the same flag the star stage
 * reads, and x and y are the coordinates its marker is drawn at. */
static struct star_screen g_body_screen[BODY_COUNT] __attribute__((aligned(8)));

/* The startup counts the bodies stage line reports: how many rows
 * bodies_precompute placed, and how many of those stood above the horizon at
 * the fixed instant. */
static int g_body_placed;
static int g_body_above_horizon;

/* The seven bodies, placed once, at the one instant the stars were placed at:
 * the Sun through sky_sun_apparent_position and the one
 * sky_altaz_from_equatorial every horizon place goes through, the Moon through
 * sky_moon_altaz -- the geocentric place; the parallax a Beacon observer sees
 * is up to a degree away and no body of this table applies it -- and the five
 * planets through sky_planet_altaz by the names sky.h accepts.  Each place
 * becomes the unit vector the frame loop projects through the cached basis,
 * with starfield_unit_vector, the same star render path endpoint_precompute
 * builds a segment endpoint with, so a body and a star land in one and the
 * same frame.
 *
 * No body is dropped for standing below the horizon the way sky_precompute
 * drops a below-horizon star: the table keeps all seven in draw order and the
 * above_horizon flag says which of them the night had up -- the count the
 * stage line reports -- and the same flag is what culls the body from the frame:
 * the cached projection folds it into the body's screen record, so a body the
 * night had down is culled from the picture however the view is panned
 * (docs/specs/N64P-6-prd.yaml's reliability constraint: below the horizon or
 * more than 90 degrees from the look direction, culled, never clamped onto the
 * screen), while a body the night had up is what the frame loop's projection,
 * made per frame through the cached basis, decides. */
static void bodies_precompute(void)
{
    for (int i = 0; i < BODY_COUNT; i++) {
        struct sky_altaz horizon;

        if (strcmp(g_bodies[i].catalog_name, "sun") == 0) {
            struct sky_radec apparent = sky_sun_apparent_position(&g_time);

            horizon = sky_altaz_from_equatorial(apparent.ra_hours,
                                                apparent.dec_degrees, &g_time,
                                                &SKY_OBSERVER_BEACON);
        } else if (strcmp(g_bodies[i].catalog_name, "moon") == 0) {
            horizon = sky_moon_altaz(&g_time, &SKY_OBSERVER_BEACON);
        } else {
            horizon = sky_planet_altaz(g_bodies[i].catalog_name, &g_time,
                                       &SKY_OBSERVER_BEACON);
        }

        starfield_unit_vector(horizon.altitude_degrees, horizon.azimuth_degrees,
                              &g_bodies[i].vector);
        g_bodies[i].above_horizon = horizon.altitude_degrees > 0.0f;
        g_body_placed++;
        g_body_above_horizon += g_bodies[i].above_horizon;
    }
}

/* The phase state the recompute chain records for the draw stages, at every
 * run of the chain: the latest sun altitude, and the Moon's illuminated
 * fraction plus bright-limb side -- the three values
 * docs/specs/N64P-8-prd.yaml's data_model names as what the 4 Hz recompute
 * carries ("the latest recomputed sun altitude, and the moon's illuminated
 * fraction plus bright-limb side from the 4 Hz recompute").  The twilight
 * background ramp and the per-star fade read the altitude (EPIC-3) and the
 * phase-shaded moon disc reads the pair (EPIC-4), all from these statics
 * rather than per frame: no star, sun or moon position entry point runs per
 * frame while time runs (the PRD's performance constraint), so the state is
 * refreshed exactly when the night is -- at startup, at every dirty-flag run
 * of the 1x poll and the set-time apply, and at every 15-frame-throttled run
 * of the speed ladder's running clock -- and always names the instant the
 * tables were just built at.
 *
 * The sun altitude and the illuminated fraction come from the library entry
 * points that already place the Sun and the Moon, no new astronomy:
 * sky_sun_altitude the geometric Sun altitude the twilight ladder reads, at
 * the site and instant every other stage built at, and
 * sky_moon_illuminated_fraction the lit area the disc's lit extent matches.
 *
 * The bright-limb side follows the PRD's Decision -- the bright limb is the
 * limb facing the Sun -- from the Sun-Moon position angle: the direction of
 * the Sun as seen from the Moon in the Moon's own local north/east frame,
 * the tangent plane at the Moon's equatorial place of date with north toward
 * increasing declination and east toward increasing right ascension, built
 * from the same two entry points that place the Sun and the Moon for the
 * body table, sky_sun_apparent_position and
 * sky_moon_geocentric_position.  The east component of that direction splits
 * the position angle into its two halves: a Sun in the western half
 * (position angle between 90 and 270 degrees, the east component negative)
 * puts the bright limb on the west limb -- the right limb for the northern
 * observer the 1 names, because a waxing Moon stands east of the Sun and
 * so sees the Sun to its west -- and a Sun in the eastern half puts it on
 * the east limb, the 0 the waning Moon lights, starfield's only left-limb
 * value.  A waxing and a waning
 * quarter therefore light opposite sides as the PRD's Decision asks, and the
 * side is the computed geometry's answer, never a hard-coded constant.  The
 * Moon-to-Sun direction enters as the Sun's own geocentric direction, which
 * carries the same side as the true Moon-to-Sun vector: the Moon's unit
 * vector is perpendicular to the frame's east direction by construction, so
 * the Sun-minus-Moon vector has exactly the same east component as the Sun's
 * direction alone, and the geocentric Moon the body table places -- no
 * parallax, up to a degree, applied -- can move the side only within about a
 * degree of the 0 and 180 degree position angles, the Sun due north or south
 * of the Moon, which for bodies on the ecliptic is new or full Moon, where
 * the fraction is 0 or 1 and the side shows on no limb -- the eastern half's
 * 0 is the deterministic answer there. */
static void sky_phase_state_refresh(void)
{
    struct sky_radec sun_place;
    struct sky_radec moon_place;
    struct sky_vector sun_vector;
    struct sky_vector moon_vector;
    float position_angle_east;

    g_sun_altitude_degrees = sky_sun_altitude(&g_time, &SKY_OBSERVER_BEACON);
    g_moon_illuminated_fraction = sky_moon_illuminated_fraction(&g_time);

    sun_place = sky_sun_apparent_position(&g_time);
    moon_place = sky_moon_geocentric_position(&g_time);
    sky_unit_vector(sun_place.ra_hours, sun_place.dec_degrees, &sun_vector);
    sky_unit_vector(moon_place.ra_hours, moon_place.dec_degrees, &moon_vector);

    /* The east component of the unit Sun direction in the Moon's local
     * north/east frame: the Moon's equatorial components crossed with the
     * Sun's, over the Moon's cosine of declination that turns the Moon's
     * (x, y) into the unit east direction of the frame. */
    position_angle_east =
        (moon_vector.x * sun_vector.y - moon_vector.y * sun_vector.x)
        / sky_cosf(sky_deg_to_rad(moon_place.dec_degrees));

    /* Sun west of the Moon: the bright limb is the west limb, the right one,
     * 1.  Sun east of it: the east limb, the left one, 0 -- starfield's side
     * convention (src/render/starfield.h), in which 0 is the only left-limb
     * value and every other int is the right limb, so the waning half must
     * store 0 and never a negative int the helper reads as right. */
    g_moon_bright_side = position_angle_east < 0.0f ? 1 : 0;
}

/* ---------------------------------------------------------------------------
 * The label anchors: the startup directions the text labels hang off.
 * ------------------------------------------------------------------------- */

/* The three startup anchor tables docs/specs/N64P-6-prd.yaml EPIC-3 names, one
 * per label table, each a struct star_unit_vector the same way the star and
 * segment tables hold one: the site-frame direction of the label's anchor at
 * the fixed instant, so a label is anchored in one and the same frame as the
 * star or figure it names.  They are filled once by label_precompute and read
 * unchanged by every frame, and static and aligned like every other table here
 * because the frame loop allocates nothing.
 *
 * The star and constellation anchors come from the committed name tables --
 * starfield_star_names and starfield_constellation_names, each row's J2000
 * RA/Dec precessed to the instant through starfield_label_anchor -- and the
 * body anchors are the unit vectors bodies_precompute already stored in
 * g_bodies, copied so the label pass reads one table of anchors rather than
 * reaching into the body table for them.  The tables are compile-time statics
 * and every row is anchored unconditionally, so a missing name has no runtime
 * path (the host gates catch a bad row instead). */
static struct star_unit_vector g_star_label_anchor[STARFIELD_STAR_NAME_COUNT]
    __attribute__((aligned(8)));
static struct star_unit_vector g_constellation_label_anchor[STARFIELD_CONSTELLATION_NAME_COUNT]
    __attribute__((aligned(8)));
static struct star_unit_vector g_body_label_anchor[BODY_COUNT]
    __attribute__((aligned(8)));

/* The per-frame projected placements of those anchors: one struct star_screen
 * per anchor, in the same order as the anchor table it projects, so the label
 * draw stage reads the cached position and visible flag of an anchor the way
 * draw_stars reads g_star_screen and draw_bodies reads g_body_screen.  They are
 * rebuilt by the same single cached-view decision as the stars, the bodies and
 * the segments -- view_cache_refresh, behind its early exit -- so a frame whose
 * look direction did not move projects no anchor either, and a stale view is
 * the only frame that does the maths. */
static struct star_screen g_star_label_screen[STARFIELD_STAR_NAME_COUNT]
    __attribute__((aligned(8)));
static struct star_screen g_constellation_label_screen[STARFIELD_CONSTELLATION_NAME_COUNT]
    __attribute__((aligned(8)));
static struct star_screen g_body_label_screen[BODY_COUNT]
    __attribute__((aligned(8)));

/* The startup half of the label pass, run once after sky_precompute built the
 * instant and after bodies_precompute stored the body vectors it copies: every
 * star-name row and every constellation row turned into its anchor direction
 * through starfield_label_anchor -- the same precess, horizon-convert and
 * unit-vector chain rom/main.c's endpoint_precompute runs for a segment
 * endpoint, one call per row -- and the seven body anchors taken from the
 * vectors bodies_precompute stored.  No frame runs any of it: the frame loop
 * projects these anchors through the cached basis with starfield_label_place,
 * and does no precession, no horizon conversion and no trig of its own for a
 * label (docs/specs/N64P-6-prd.yaml's performance constraint: no trig in the
 * frame loop for labels). */
static void label_precompute(void)
{
    for (int i = 0; i < STARFIELD_STAR_NAME_COUNT; i++) {
        starfield_label_anchor(starfield_star_names[i].ra_hours,
                               starfield_star_names[i].dec_degrees, &g_time,
                               &g_star_label_anchor[i]);
    }

    for (int i = 0; i < STARFIELD_CONSTELLATION_NAME_COUNT; i++) {
        starfield_label_anchor(starfield_constellation_names[i].ra_hours,
                               starfield_constellation_names[i].dec_degrees, &g_time,
                               &g_constellation_label_anchor[i]);
    }

    for (int i = 0; i < BODY_COUNT; i++) {
        g_body_label_anchor[i] = g_bodies[i].vector;
    }
}

/* ---------------------------------------------------------------------------
 * The frame.
 * ------------------------------------------------------------------------- */

/* The degrees the look direction moves this frame from one stick axis: the
 * deflection as a fraction of a full push, times the pan rate scaled to the
 * field of view the view is at -- starfield_pan_scale(g_view.fov_degrees), the
 * rung's fraction of the 90-degree opening field, read once per call, one
 * division and no trig -- for the time this frame is worth.  The scale is
 * exactly 1.0 at rung 0, so the pinned 60 deg/s opening rate is bit-identical
 * there and is about 6.7 deg/s at rung 4: a full-deflection pan crosses the
 * same fraction of the visible field at every rung.  An axis inside the
 * deadzone contributes nothing.  With SIMULATED_PAN_FRAMES > 0 the first N
 * frames take the fixed simulated step, carrying the same scale, instead,
 * which is the only way this function returns something the stick did not ask
 * for. */
static float stick_delta_degrees(int8_t stick, float delta_time)
{
    /* The rung's pan-rate factor, read from the render layer's accessor off the
     * view's own field: the one source of the rung, and the fov/90 ratio no
     * caller restates. */
    float pan_scale = starfield_pan_scale(g_view.fov_degrees);

#if SIMULATED_PAN_FRAMES > 0
    /* The simulated pan, and the only place it exists: for the first
     * SIMULATED_PAN_FRAMES frames the axis gets its fixed step instead of anything the
     * stick says, which is what makes ares pan the same sequence in every run without a
     * runtime control.  main calls this once per axis per frame in sequenced statements,
     * stick_x as azimuth first and stick_y as altitude second, so the parity of the call
     * count names the axis, and 2 * SIMULATED_PAN_FRAMES calls is SIMULATED_PAN_FRAMES
     * frames.  The step carries the rung's factor as the stick-scaled rate below does,
     * so a measurement run pans at the rate of the rung under test and the logged
     * deltas are the degrees the view actually moved; at rung 0 the scale is exactly
     * 1.0 and the step is bit-identical to the unscaled one.  The deadzone and the
     * stick-scaled rate below are what every frame outside that window gets, and what
     * every frame of a SIMULATED_PAN_FRAMES=0 build gets. */
    if (g_sim_pan_calls < 2 * SIMULATED_PAN_FRAMES) {
        int azimuth_axis = (g_sim_pan_calls % 2) == 0;
        float step = azimuth_axis ? SIMULATED_PAN_AZIMUTH_DEGREES
                                  : SIMULATED_PAN_ALTITUDE_DEGREES;

        g_sim_pan_calls++;
        step *= pan_scale;
        if (azimuth_axis) {
            g_sim_pan_frames++;
            g_sim_pan_azimuth_delta += step;
        } else {
            g_sim_pan_altitude_delta += step;
        }

        return step;
    }
#endif

    if (stick >= -STARS_STICK_DEADZONE && stick <= STARS_STICK_DEADZONE) {
        return 0.0f;
    }

    return (float)stick * (STARS_PAN_DEGREES_PER_SECOND
                           / (float)STARS_STICK_MAX) * pan_scale * delta_time;
}

#if SIMULATED_PAN_FRAMES > 0
/* The pan line, printed on the same once-per-second measurement frame the stage timing
 * line uses -- one per measurement window rather than one per simulated frame, because
 * debugf writes over the emulator channel and a line per frame would put its own cost
 * inside the very stage ticks the pan is being measured with.  It reports only once the
 * window contains simulated frames the previous line did not, so the run that finished
 * its N frames gets a final line naming all of them, and a SIMULATED_PAN_FRAMES=0 build
 * has no such function to call. */
static void sim_pan_log(void)
{
    if (g_sim_pan_frames == g_sim_pan_reported) {
        return;
    }

    debugf(SIM_PAN_LOG_FORMAT, SIM_PAN_LOG_NAME, g_sim_pan_frames,
           g_sim_pan_azimuth_delta, g_sim_pan_altitude_delta,
           g_view.azimuth_degrees, g_view.altitude_degrees);
    g_sim_pan_reported = g_sim_pan_frames;
}
#endif

/* The grey level of a drawn star from the size starfield_magnitude_scale gave it:
 * the size is already the magnitude mapped onto [1, 3] and clamped at both ends
 * of the packed magnitude range, so the fraction of that range the size sits at
 * is the fraction of the grey ramp to take.  The clamp is for the same reason the
 * ramp exists at all: the ends of the packed range must draw the same grey. */
static int grey_level(float size)
{
    float fraction = (size - 1.0f) * 0.5f;

    if (fraction < 0.0f) {
        fraction = 0.0f;
    }
    if (fraction > 1.0f) {
        fraction = 1.0f;
    }

    return (int)((float)STARS_GREY_MIN
                 + fraction * (float)(STARS_GREY_MAX - STARS_GREY_MIN));
}

/* The scratch the startup colour ordering is done in.
 *
 * starfield_luma_order_pass walks the records it repairs from the brightest to the
 * faintest, but g_star_draw is filled in catalog order, so the tinted triples have to
 * be lined up by grey before the pass and put back into their own records afterwards.
 * These three arrays are that lining-up: g_colour_order is the ordered array the pass
 * walks, g_colour_order_index says which draw record each of its slots came from, and
 * g_colour_bucket_cursor counts the stars of every grey level and then says where each
 * of them goes -- a counting sort, linear in the star count, which the grey of
 * grey_level makes possible because that grey is an integer inside
 * [STARS_GREY_MIN, STARS_GREY_MAX] and so has only STARS_GREY_BUCKETS values.
 *
 * Static and aligned like the tables above rather than locals of the startup pass:
 * 9096 records and 9096 indices are far more than the frame loop's stack should be
 * asked to hold for a job that happens once, and, like the tables, they are read by
 * startup only and never by a frame. */
#define STARS_GREY_BUCKETS (STARS_GREY_MAX - STARS_GREY_MIN + 1)

static struct star_colour_record g_colour_order[STARS_MAX_RECORDS] __attribute__((aligned(8)));
static int g_colour_order_index[STARS_MAX_RECORDS];
static int g_colour_bucket_cursor[STARS_GREY_BUCKETS + 1];

/* The bucket a grey level counts into and lands in: the two clamps are the ones
 * grey_level already applies to the fraction of the ramp, repeated here so that a
 * grey outside the ramp counts in the bucket of the end it is past rather than
 * walking off the end of the cursor array. */
static int grey_bucket(int grey)
{
    if (grey < STARS_GREY_MIN) {
        return 0;
    }
    if (grey > STARS_GREY_MAX) {
        return STARS_GREY_BUCKETS - 1;
    }

    return grey - STARS_GREY_MIN;
}

/* The startup half of the brightness ordering docs/specs/N64P-10-prd.yaml EPIC-3
 * states, run over the draw table once every star of it has its tint: the pass
 * src/render/starfield.h names.
 *
 * starfield_bv_to_rgb keeps a tinted star's Rec. 601 luma at its own grey while its
 * channels fit that grey, but a channel pushed past 255 is clamped and stops paying
 * its share of the luma -- and how much it loses is a property of the star's colour,
 * not of its grey.  That is the inversion the grey ramp alone cannot see: a blue-white
 * star at the top of the ramp can end up dimmer on luma than the near-neutral star one
 * step fainter.  The render layer's pass repairs that inversion however far apart the two
 * records end up in the ordered array -- a run of dips each inside
 * STARFIELD_LUMA_ORDER_TOLERANCE adds up into a pair that is not -- so what the ROM has to
 * contribute is the array it walks in the order the pass expects: ordered by grey, brightest
 * first, which the counting sort below builds and the last loop hands back.
 *
 * The pass touches the channels and nothing else (src/render/starfield.h: it reads no
 * point size and never raises a record above its own grey), so the size ordering the
 * magnitude layer produced, the vectors and the greys of g_star_draw are untouched by
 * it -- only the rgb triples of the records clamping forced it to repair change.
 *
 * count is the number of records of g_star_draw to order, i.e. the night's kept stars;
 * 0 or 1 is nothing to do, which the pass itself says. */
static void draw_luma_order(int count)
{
    for (int bucket = 0; bucket < STARS_GREY_BUCKETS; bucket++) {
        g_colour_bucket_cursor[bucket] = 0;
    }

    for (int i = 0; i < count; i++) {
        g_colour_bucket_cursor[grey_bucket(g_star_draw[i].grey)]++;
    }

    /* The counts become the offsets of their buckets, walked from the brightest bucket
     * to the faintest so that slot 0 holds the brightest record and the last slot the
     * faintest -- the order starfield_luma_order_pass is documented for.  The last
     * element of the cursor array is the end of the placed range, which no star can
     * reach: it is the sentinel that keeps a bucket placement inside the arrays. */
    int running = 0;
    for (int bucket = STARS_GREY_BUCKETS - 1; bucket >= 0; bucket--) {
        int stars = g_colour_bucket_cursor[bucket];
        g_colour_bucket_cursor[bucket] = running;
        running += stars;
    }
    g_colour_bucket_cursor[STARS_GREY_BUCKETS] = running;

    for (int i = 0; i < count; i++) {
        int bucket = grey_bucket(g_star_draw[i].grey);
        int slot = g_colour_bucket_cursor[bucket]++;

        g_colour_order_index[slot] = i;
        g_colour_order[slot].grey = (float)g_star_draw[i].grey;
        g_colour_order[slot].rgb[0] = g_star_draw[i].rgb[0];
        g_colour_order[slot].rgb[1] = g_star_draw[i].rgb[1];
        g_colour_order[slot].rgb[2] = g_star_draw[i].rgb[2];
    }

    starfield_luma_order_pass((size_t)count, g_colour_order);

    for (int slot = 0; slot < count; slot++) {
        int i = g_colour_order_index[slot];

        g_star_draw[i].rgb[0] = g_colour_order[slot].rgb[0];
        g_star_draw[i].rgb[1] = g_colour_order[slot].rgb[1];
        g_star_draw[i].rgb[2] = g_colour_order[slot].rgb[2];
    }
}

/* The draw table's own pairing check, run once on the finished table and reported on
 * the stage's log line: how many records carry channels whose luma sits more than
 * STARFIELD_LUMA_ORDER_TOLERANCE above the grey of the same record.
 *
 * That pairing is the acceptance criterion of docs/specs/N64P-10-prd.yaml stated as a
 * property of the table -- the triple in g_star_draw[i] is the tint of *that* star's
 * colour index at *that* star's grey -- and it is the property the luma order pass can
 * break in the one place no host gate reaches: the write-back that hands each repaired
 * record of g_colour_order back to the draw record g_colour_order_index names.  A
 * repaired triple handed to the wrong draw record lands on a grey it was not tinted
 * for, and the luma of a star tinted for a bright grey sits tens of units above a faint
 * one, which is far outside the rounding band this counts against.  The host gates
 * (tests/test_render_starfield_c.py, tests/c/render_main.c) hold the pass and the
 * mapping themselves; this is the ROM holding them over its own table, on the night it
 * actually drew.
 *
 * starfield_luma is the render layer's own Rec. 601 weighting, so the check cannot
 * drift from the tint it checks (src/render/starfield.h). */
static int draw_tint_pairing_violations(void)
{
    int violations = 0;

    for (int i = 0; i < g_sky_star_count; i++) {
        float luma = starfield_luma(g_star_draw[i].rgb[0], g_star_draw[i].rgb[1],
                                    g_star_draw[i].rgb[2]);

        if (luma - (float)g_star_draw[i].grey > STARFIELD_LUMA_ORDER_TOLERANCE) {
            violations++;
        }
    }

    return violations;
}

/* The per-size round-disc geometry docs/specs/N64P-10-prd.yaml EPIC-2's Decision names:
 * a star whose size is over about 2 px is a small filled disc stacked out of
 * rdpq_fill_rectangle strips -- one strip per row, each STARS_DISC_ROW_HEIGHT tall, each
 * as wide as its row_width -- and not the single axis-aligned square draw_stars handed
 * every star before this ticket.  A star of STARS_DISC_MIN_SIZE or smaller keeps the
 * single-rectangle path and gets no entry here (that spec's architecture constraint),
 * which is why the table starts at the diameter ceil(size) first reaches past 2 px.
 *
 * The widths are the chords of the circle of that diameter, measured at each row's
 * centre, which is the scanline raster a circle of that radius produces: 2,4,4,2 at 4 px
 * and 3,5,5,5,3 at 5 px, 12 and 21 lit px against the 12.6 and 19.6 of the true circle.
 * At 3 px that raster is the plain 3x3 square the ticket is replacing, so the 3 px row is
 * the chamfer the same chord rule gives one diameter up -- 2,3,2, 7 lit px -- which is the
 * shape that reads as a dot at the size the brightest stars of the packed catalog get.
 * Every entry is symmetric about its centre row and every width is between 1 and the
 * diameter, so each strip is a whole pixel wide and tall: the rectangle rdpq_rect.h drops
 * (x0+3 >= x1 || y0+3 >= y1, i.e. under four subpixels) is never the shape of a strip, and
 * the widths peak at the centre row, which is what makes the stack read round rather than
 * as a stepped square.
 *
 * STARFIELD_SIZE_MAX (src/render/starfield.c) is 3 px, so the night this ROM packs only
 * ever asks for the 3 px entry; the 4 and 5 px entries are the ceiling disc_geometry_for_size
 * clamps onto, so a sizing change inside the range the render header states stays inside
 * the table instead of walking off it -- and STARS_DISC_DIAMETER_MAX is at the same time
 * the bound on strips per star that docs/specs/N64P-10-prd.yaml's performance constraint
 * asks a round shape to hold to. */
#define STARS_DISC_MIN_SIZE 2.0f
#define STARS_DISC_DIAMETER_MIN 3
#define STARS_DISC_DIAMETER_MAX 5
#define STARS_DISC_ROW_HEIGHT 1
#define STARS_DISC_MAX_ROWS 5
#define STARS_DISC_DIAMETERS (STARS_DISC_DIAMETER_MAX - STARS_DISC_DIAMETER_MIN + 1)

/* One supported disc: its diameter, how many strips stack to that height, and the width
 * of each strip from the top row down.  Only the first row_count entries of row_width are
 * geometry; the tail slots are 0 so a row_count that names more rows than the struct has
 * slots is a table the check can see (it counts row_count past STARS_DISC_MAX_ROWS as a
 * violation) rather than a row_count the draw stage would silently queue past the array. */
struct star_disc_geometry {
    int diameter;
    int row_count;
    int row_width[STARS_DISC_MAX_ROWS];
};

static const struct star_disc_geometry g_star_disc_geometry[STARS_DISC_DIAMETERS] = {
    { 3, 3, { 2, 3, 2, 0, 0 } },
    { 4, 4, { 2, 4, 4, 2, 0 } },
    { 5, 5, { 3, 5, 5, 5, 3 } },
};

/* The disc a star of this point size is drawn as, or NULL when the star stays the single
 * rectangle it has always been.  size is the cached g_star_draw size, i.e.
 * starfield_magnitude_scale's float, so the diameter asked for is that size rounded up to
 * whole pixels: the disc's width and height then meet the size the magnitude layer gave
 * the star, and the two clamps keep the lookup inside g_star_disc_geometry for any size the
 * render header can legally report.  A star exactly at STARS_DISC_MIN_SIZE is a 2 px square
 * and stays one, which is the "about 2 px" line the spec draws. */
static const struct star_disc_geometry *disc_geometry_for_size(float size)
{
    int diameter;

    if (size <= STARS_DISC_MIN_SIZE) {
        return NULL;
    }

    diameter = (int)size;
    if ((float)diameter < size) {
        diameter++;
    }
    if (diameter < STARS_DISC_DIAMETER_MIN) {
        diameter = STARS_DISC_DIAMETER_MIN;
    }
    if (diameter > STARS_DISC_DIAMETER_MAX) {
        diameter = STARS_DISC_DIAMETER_MAX;
    }

    return &g_star_disc_geometry[diameter - STARS_DISC_DIAMETER_MIN];
}

/* The startup look over that geometry, run once over the finished draw table and reported
 * on its own stage line: how many of the night's stars get a disc at all, how many of the
 * table's diameters that is, and how many rules the table or the lookup broke.
 *
 * The rules counted are the ones the drawing depends on and no host gate can see once the
 * strips are queued: a strip thinner than 1 px (the RDP drops it and the star loses a row),
 * a strip wider than its own disc, a stack whose rows do not add up to the disc's height at
 * STARS_DISC_ROW_HEIGHT each, widths that do not peak at the centre row (a disc that leans)
 * or whose widest row is also an end row (a plateau, i.e. the stepped square rather than the
 * round shape the table is named for), a row_count past the row_width slots the struct has,
 * and a star over STARS_DISC_MIN_SIZE that the lookup hands no disc -- that last one is the
 * case the clamps are there to make impossible, so counting it over the night the ROM
 * actually drew is what says they hold. */
static void draw_disc_geometry_check(int *disc_stars, int *disc_diameters, int *violations)
{
    int reached[STARS_DISC_DIAMETERS];

    *disc_stars = 0;
    *disc_diameters = 0;
    *violations = 0;

    for (int entry = 0; entry < STARS_DISC_DIAMETERS; entry++) {
        const struct star_disc_geometry *disc = &g_star_disc_geometry[entry];
        int centre;

        reached[entry] = 0;

        if (disc->diameter < STARS_DISC_DIAMETER_MIN
            || disc->diameter > STARS_DISC_DIAMETER_MAX) {
            (*violations)++;
        }
        if (disc->row_count < 1 || disc->row_count > STARS_DISC_MAX_ROWS) {
            (*violations)++;
            continue;
        }
        if (disc->row_count * STARS_DISC_ROW_HEIGHT != disc->diameter) {
            (*violations)++;
        }

        centre = disc->row_count / 2;
        for (int row = 0; row < disc->row_count; row++) {
            if (disc->row_width[row] < 1 || disc->row_width[row] > disc->diameter) {
                (*violations)++;
            }
            if (row == 0) {
                continue;
            }
            if (row <= centre && disc->row_width[row] < disc->row_width[row - 1]) {
                (*violations)++;
            }
            if (row > centre && disc->row_width[row] > disc->row_width[row - 1]) {
                (*violations)++;
            }
        }

        if (disc->row_count > 1
            && (disc->row_width[0] >= disc->row_width[centre]
                || disc->row_width[disc->row_count - 1] >= disc->row_width[centre])) {
            (*violations)++;
        }
    }

    for (int i = 0; i < g_sky_star_count; i++) {
        const struct star_disc_geometry *disc = disc_geometry_for_size(g_star_draw[i].size);

        if (disc == NULL) {
            if (g_star_draw[i].size > STARS_DISC_MIN_SIZE) {
                (*violations)++;
            }
            continue;
        }

        (*disc_stars)++;
        reached[disc - g_star_disc_geometry] = 1;
    }

    for (int entry = 0; entry < STARS_DISC_DIAMETERS; entry++) {
        if (reached[entry]) {
            (*disc_diameters)++;
        }
    }
}

/* The startup half of the frame loop's per-star maths, run once after
 * sky_precompute has filled g_sky_stars: the direction, the point size, the grey and
 * the tinted colour of every kept star.  Nothing here depends on the look direction,
 * which is exactly why it can be done once for the whole night instead of once per
 * star per frame: the night never moves while you pan, so a star's own direction,
 * size, grey and colour are the same in every frame of the run.
 *
 * The colour comes last and from two things startup already has -- the packed B-V
 * index that travelled with the star and the grey the magnitude layer just gave it --
 * and the luma order pass then walks the whole table.  No frame does either: the
 * frame loop reads g_star_draw's cached channels, and the one starfield entry point
 * it reaches per star is the EPIC-3 fade factor (starfield_star_fade, called by
 * draw_stars), which scales the cached channels and calls neither the tint nor the
 * ordering (docs/specs/N64P-10-prd.yaml's architecture constraint, as extended by
 * docs/specs/N64P-8-prd.yaml's EPIC-3).
 *
 * The disc line after the tint line is the round geometry's own report: the sizes this
 * table just wrote are what the disc lookup is run over, so the count it prints is the
 * count of stars draw_stars will stack strips for. */
static void draw_precompute(void)
{
    int disc_stars;
    int disc_diameters;
    int disc_violations;

    for (int i = 0; i < g_sky_star_count; i++) {
        float size = starfield_magnitude_scale(g_sky_stars[i].vmag);
        int grey = grey_level(size);

        starfield_unit_vector(g_sky_stars[i].altaz.altitude_degrees,
                              g_sky_stars[i].altaz.azimuth_degrees,
                              &g_star_draw[i].vector);
        g_star_draw[i].size = size;
        g_star_draw[i].grey = grey;
        starfield_bv_to_rgb(g_sky_stars[i].bv, (float)grey, g_star_draw[i].rgb);
    }

    draw_luma_order(g_sky_star_count);

    debugf("%s: records=%d pairing_violations=%d\n", STAGE_LOG_TINT, g_sky_star_count,
           draw_tint_pairing_violations());

    draw_disc_geometry_check(&disc_stars, &disc_diameters, &disc_violations);

    debugf("%s: disc_stars=%d disc_diameters=%d disc_violations=%d\n", STAGE_LOG_DISC,
           disc_stars, disc_diameters, disc_violations);
}

/* ---------------------------------------------------------------------------
 * The recompute chain and the clock poll docs/specs/N64P-7-prd.yaml EPIC-4
 * names: the five precompute stages and the phase-state step behind one
 * function, run once at startup and once per applied time change -- and, from
 * docs/specs/N64P-8-prd.yaml's EPIC-2, once per 15-frame throttle marking of
 * the speed ladder's run -- with the counter-gated poll deciding when.
 * ------------------------------------------------------------------------- */

/* The whole night, recomputed: the five precompute stages in their startup
 * order -- the stars at the applied instant, the stick-figure endpoints, the
 * seven bodies, the label anchors and the draw table -- each stage's log line
 * riding on the stage it reports, so a run says every time the chain runs
 * which night it now holds -- and the phase-state step that records the
 * latest sun altitude and the Moon's illuminated fraction and bright-limb
 * side for the draw stages to read (docs/specs/N64P-8-prd.yaml's data_model).
 *
 * The chain runs more than once -- once at startup and once per dirty flag,
 * the running clock's throttle marking the same flag at 4 Hz -- and the two
 * tables the stages fill by appending or counting are reset here, at the one
 * place that knows the chain reruns: g_sky_star_count before sky_precompute,
 * which keeps stars by appending to it, and the body counts
 * bodies_precompute, which adds to them as it places.  The other three stages
 * write their tables by index and rerun as they stand, and the phase-state
 * step re-records its three statics the same way.  The recompute counter
 * rides at the end because the stage log's line for it reports the count and
 * the applied instant: at most one run a minute plus one per user edit is
 * what US-6 asks a run to be able to confirm. */
static void sky_recompute_chain(void)
{
    g_sky_star_count = 0;

    sky_precompute();
    debugf("%s: above_horizon=%d of %d\n", STAGE_LOG_SKY, g_sky_star_count,
           g_star_count);

    constellation_precompute();

    g_body_placed = 0;
    g_body_above_horizon = 0;

    bodies_precompute();
    debugf("%s: placed=%d above_horizon=%d\n", STAGE_LOG_BODIES,
           g_body_placed, g_body_above_horizon);

    /* The phase state the draw stages read, recorded at every run of the
     * chain -- startup, the 1x poll and set-time apply, and the running
     * clock's 4 Hz throttle alike -- so it always names the instant the
     * tables were just built at (docs/specs/N64P-8-prd.yaml's data_model). */
    sky_phase_state_refresh();

    label_precompute();
    debugf("%s: stars=%d constellations=%d bodies=%d\n", STAGE_LOG_LABELS,
           STARFIELD_STAR_NAME_COUNT, STARFIELD_CONSTELLATION_NAME_COUNT,
           BODY_COUNT);

    draw_precompute();

    g_sky_recompute_count++;
    debugf("%s: recompute=%d applied=%04d-%02d-%02d %02d:%02d:%02d\n",
           STAGE_LOG_RECOMPUTE, g_sky_recompute_count,
           g_applied_local.year, g_applied_local.month, g_applied_local.day,
           g_applied_local.hour, g_applied_local.minute,
           g_applied_local.second);
}

/* The clock poll, run from the top of the frame loop every frame and gated
 * here to read the clock at most once per SKY_CLOCK_POLL_FRAMES frames: the
 * counter test is the first thing the function does, so an idle frame reaches
 * no rtc reading, no gmtime and no conversion at all (the PRD's Decision: the
 * poll runs once per second of the frame counter, never per frame).
 *
 * A poll applies its reading only when it is a new whole minute -- the stamp
 * comparison below -- and only when it is a reading this ROM may hold at all:
 * the same gmtime-NULL and 1900-2050 bounds time_source_boot applies, because
 * bad clock data never halts the ROM and never replaces an applied instant
 * (the PRD's error_handling_rules).  A run that booted on the fixed fallback
 * has no hardware clock to poll and returns before any read, so the fixed
 * night stays fixed for the whole run.  And the poll's application is
 * suspended entirely while the speed ladder is above the live-time rung or
 * the scrubbed flag is set (docs/specs/N64P-8-prd.yaml's Decision: the poll
 * never fights a scrubbed instant), so the RTC reading cannot yank a session
 * back to live time mid-scrub; the counter gate above still cycles while the
 * suspension holds, and at 1x on the live source the N64P-7 counter-gated
 * poll and minute-stamp behaviour below is untouched.  The reading is
 * applied through the same downstream path the boot resolution runs --
 * skytime_jd_from_local under the session offset, the centuries against the
 * J2000 epoch, the GMST and the site's LST downcast to float where the
 * per-body layers read them -- and the applied-state fields the readout
 * prints move with it, so the screen and the stage log name the instant the
 * recomputed tables were built at.  Setting g_sky_dirty is the flag's write
 * on the live path: the set-time screen and the offset edit set the same
 * flag when they apply an edited instant (EPIC-2), the running clock's
 * EPIC-2 throttle sets it while the ladder drives the instant, and no
 * view-only action ever does. */
static void sky_clock_poll(void)
{
    g_sky_poll_frames++;
    if (g_sky_poll_frames < SKY_CLOCK_POLL_FRAMES) {
        return;
    }
    g_sky_poll_frames = 0;

    if (g_fixed_source) {
        return;
    }

    /* The suspension docs/specs/N64P-8-prd.yaml's Decision names: the poll's
     * RTC application is skipped while the speed ladder is above the live-time
     * rung or the scrubbed flag is set, so the poll never fights a scrubbed
     * instant -- the running clock has carried the instant past the live
     * source, and an RTC reading applied over it would yank the session back
     * to live time mid-scrub.  The gate sits ahead of the clock read, so a
     * suspended poll reaches no time(NULL), no gmtime and no conversion, and
     * the counter above still cycles while the suspension holds: at 1x on the
     * live source -- the L+R reset's landing -- the N64P-7 poll below is the
     * poll this ticket left untouched. */
    if (g_time_speed_index > 0 || g_scrubbed) {
        return;
    }

    time_t now = time(NULL);
    const struct tm *reading = gmtime(&now);
    if (reading == NULL) {
        return;
    }

    struct sky_local_time local;
    local.year = reading->tm_year + 1900;
    local.month = reading->tm_mon + 1;
    local.day = reading->tm_mday;
    local.hour = reading->tm_hour;
    local.minute = reading->tm_min;
    local.second = reading->tm_sec;

    if (local.year < SKY_RTC_YEAR_MIN || local.year > SKY_RTC_YEAR_MAX) {
        return;
    }

    float rule_offset = sky_us_eastern_offset_hours(&local);
    double jd = skytime_jd_from_local(&local, g_session_offset_hours); /* double: JD spacing at 2.4e6 */
    int64_t minute = sky_jd_minute_key(jd);

    if (minute == g_sky_stamp) {
        return;
    }

    double gmst = skytime_gmst_hours(jd); /* double: wrap before the GMST/LST downcast */
    g_time.jd = jd;
    g_time.t_centuries = skytime_julian_centuries(jd, SKYTIME_J2000_EPOCH_JD);
    g_time.gmst_hours = (float)gmst;
    g_time.lst_hours = (float)skytime_lst_hours(gmst,
                                          SKY_OBSERVER_BEACON.longitude_degrees);

    /* The readout's civil reading follows the applied reading: the same
     * refresh the boot resolution and the running clock run, so the line
     * names the instant the poll just applied and not the one before it. */
    readout_local_refresh();

    g_applied_local = local;
    g_applied_dst = (rule_offset == SKY_DST_OFFSET_HOURS);
    g_applied_offset_hours = g_applied_dst ? SKY_DST_OFFSET_HOURS
                                           : g_session_offset_hours;
    g_sky_stamp = minute;
    g_sky_dirty = 1;
}

/* ---------------------------------------------------------------------------
 * The set-time screen (docs/specs/N64P-7-prd.yaml EPIC-2 / US-3): Start opens
 * it, the D-pad edits the applied reading and the session offset in it, and
 * Start closes it by applying the edit.  The calendar arithmetic of the edit
 * lives in src/sky/localtime.c -- the sky_local_step_* family the host harness
 * proves, not the emulator -- so what is here is only the wiring: the state
 * the D-pad moves, the apply that marks the sky dirty, and the text the
 * screen shows.  No RTC write API is reached on any of these paths: the
 * edited instant lives in RAM only and is lost on reset.
 * ------------------------------------------------------------------------- */

/* One D-pad up/down press: the field under the cursor moves by one whole
 * step, through the library's wrap helpers, which carry the minute into the
 * hour, the hour into the day, the day into the month and the month into the
 * year, wrap the year inside the 2000-2040 edit range and clamp the offset to
 * the civil offset range.  The cursor names the field; the direction is the
 * press's. */
static void set_time_step_field(int direction)
{
    switch (g_set_time_cursor) {
    case SET_TIME_FIELD_YEAR:
        sky_local_step_year(&g_set_time_local, direction);
        break;
    case SET_TIME_FIELD_MONTH:
        sky_local_step_month(&g_set_time_local, direction);
        break;
    case SET_TIME_FIELD_DAY:
        sky_local_step_day(&g_set_time_local, direction);
        break;
    case SET_TIME_FIELD_HOUR:
        sky_local_step_hour(&g_set_time_local, direction);
        break;
    case SET_TIME_FIELD_MINUTE:
        sky_local_step_minute(&g_set_time_local, direction);
        break;
    case SET_TIME_FIELD_OFFSET:
        g_set_time_offset_hours =
            sky_local_step_offset_hours(g_set_time_offset_hours, direction);
        break;
    default:
        break;
    }
}

/* Start opens the screen: the editor is seeded from the applied reading and
 * the session offset -- the edit starts from what is applied, not from a
 * reset default -- the cursor opens on the year, the field the readout leads
 * with, and the mode moves to UI_MODE_SET_TIME, which pauses the clock poll
 * and freezes the stick pan so the drawn sky is unchanged while the screen is
 * open (the PRD's US-3).  Nothing is applied here: opening the screen does
 * not touch the sky stamp or the dirty flag, so no recompute runs while it
 * is open. */
static void set_time_open(void)
{
    g_set_time_local = g_applied_local;
    g_set_time_offset_hours = g_session_offset_hours;
    g_set_time_cursor = SET_TIME_FIELD_YEAR;
    g_ui_mode = UI_MODE_SET_TIME;

    debugf("%s: open applied=%04d-%02d-%02d %02d:%02d offset=%+.0fh\n",
           STAGE_LOG_SET_TIME, g_applied_local.year, g_applied_local.month,
           g_applied_local.day, g_applied_local.hour, g_applied_local.minute,
           g_set_time_offset_hours);
}

/* Start closes the screen and applies the edit (the PRD's EPIC-2): the edited
 * reading and offset move to the applied statics, the instant is built
 * through the library's JD entry points exactly as the boot resolution and
 * the clock poll build theirs -- the rule's -4 inside the DST window, the
 * session offset everywhere else -- the applied-state fields the readout
 * prints move with it, the sky stamp moves to the edited instant's minute so
 * the poll compares against what was applied, and the dirty flag asks the
 * frame loop's recompute gate to run the chain exactly once, in this same
 * frame.  The screen never writes the clock: the edited instant is lost on
 * reset (the PRD's US-3). */
static void set_time_close(void)
{
    g_applied_local = g_set_time_local;
    g_session_offset_hours = g_set_time_offset_hours;

    float rule_offset = sky_us_eastern_offset_hours(&g_applied_local);
    double jd = skytime_jd_from_local(&g_applied_local, /* double: JD spacing at 2.4e6 */
                                      g_session_offset_hours);
    double gmst = skytime_gmst_hours(jd); /* double: wrap before the GMST/LST downcast */

    g_time.jd = jd;
    g_time.t_centuries = skytime_julian_centuries(jd, SKYTIME_J2000_EPOCH_JD);
    g_time.gmst_hours = (float)gmst;
    g_time.lst_hours = (float)skytime_lst_hours(gmst,
                                          SKY_OBSERVER_BEACON.longitude_degrees);

    /* The readout's civil reading follows the edited instant and the session
     * offset the edit may have moved: the refresh splits the new jd against
     * the new offset, both already written above, so the line names the
     * instant the screen just applied. */
    readout_local_refresh();

    g_applied_dst = (rule_offset == SKY_DST_OFFSET_HOURS);
    g_applied_offset_hours = g_applied_dst ? SKY_DST_OFFSET_HOURS
                                           : g_session_offset_hours;
    g_sky_stamp = sky_jd_minute_key(jd);
    g_sky_dirty = 1;
    g_ui_mode = UI_MODE_SKY;

    debugf("%s: applied=%04d-%02d-%02d %02d:%02d offset=%+.0fh dst=%d\n",
           STAGE_LOG_SET_TIME, g_applied_local.year, g_applied_local.month,
           g_applied_local.day, g_applied_local.hour, g_applied_local.minute,
           g_applied_offset_hours, g_applied_dst);
}

/* The set-time screen's text (docs/specs/N64P-7-prd.yaml EPIC-2 / US-3): the
 * edited local fields, the field under the cursor by name and value, the
 * session offset with its provenance -- build default or session override --
 * and the DST state and applied offset the edited reading will get, over one
 * opaque black panel so the stars behind it do not bleed through the digits.
 * The screen prints in the text stage, after the labels and before the
 * readouts, so the readouts stay the last text written and the applied
 * instant stays readable beside the edit; every line starts below the
 * reserved readout rectangle's bottom bound (STARFIELD_LABEL_RESERVED_MAX_Y
 * in src/render/starfield.h), so the screen and the two readouts never share
 * a pixel.  No allocation: the panel is one filled rectangle and every line
 * is a literal format at a fixed position, the field names printed as literals
 * the cursor selects between. */
static void draw_set_time_screen(void)
{
    rdpq_set_fill_color(RGBA32(0, 0, 0, 255));
    rdpq_fill_rectangle(4.0f, 54.0f, 224.0f, 118.0f);

    rdpq_text_printf(NULL, STARS_FONT_ID, 8, 64, "SET TIME - D-PAD EDIT, START APPLY");
    rdpq_text_printf(NULL, STARS_FONT_ID, 8, 76, "%04d-%02d-%02d %02d:%02d",
                     g_set_time_local.year, g_set_time_local.month,
                     g_set_time_local.day, g_set_time_local.hour,
                     g_set_time_local.minute);

    /* The field under the cursor, by name and value: one literal line per
     * field, selected by the cursor, so no label is built or allocated. */
    switch (g_set_time_cursor) {
    case SET_TIME_FIELD_YEAR:
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 88, "> YEAR %04d",
                         g_set_time_local.year);
        break;
    case SET_TIME_FIELD_MONTH:
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 88, "> MONTH %02d",
                         g_set_time_local.month);
        break;
    case SET_TIME_FIELD_DAY:
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 88, "> DAY %02d",
                         g_set_time_local.day);
        break;
    case SET_TIME_FIELD_HOUR:
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 88, "> HOUR %02d",
                         g_set_time_local.hour);
        break;
    case SET_TIME_FIELD_MINUTE:
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 88, "> MINUTE %02d",
                         g_set_time_local.minute);
        break;
    case SET_TIME_FIELD_OFFSET:
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 88, "> OFFSET %+.0fh",
                         g_set_time_offset_hours);
        break;
    default:
        break;
    }

    /* The session offset and its provenance: the edited value is the build
     * knob's default until the editor moves it, and a session override once it
     * has (the PRD's EPIC-1 Decision: the screen overrides the offset in RAM
     * only, never the define). */
    const int override = (g_set_time_offset_hours != SKY_UTC_OFFSET_DEFAULT);
    rdpq_text_printf(NULL, STARS_FONT_ID, 8, 100, "OFFSET %+.0fh (%s)",
                     g_set_time_offset_hours,
                     override ? "SESSION OVERRIDE" : "BUILD DEFAULT");

    /* The DST state and the offset the edited reading will get: the rule's
     * -4 inside the DST window whatever the session offset says, the session
     * offset everywhere else -- the same answer skytime_jd_from_local will
     * apply when the screen closes. */
    float rule_offset = sky_us_eastern_offset_hours(&g_set_time_local);
    const int dst = (rule_offset == SKY_DST_OFFSET_HOURS);
    const float applied = dst ? SKY_DST_OFFSET_HOURS : g_set_time_offset_hours;
    rdpq_text_printf(NULL, STARS_FONT_ID, 8, 112, "DST %s - APPLIES %+.0fh",
                     dst ? "ON" : "OFF", applied);
}

/* ---------------------------------------------------------------------------
 * The tonight panel (docs/specs/N64P-7-prd.yaml EPIC-3 / US-5): Z opens the
 * gathered list, the D-pad moves its cursor and pages it, and A aims the view
 * at the selection.  The gathering itself is not here -- the altitude gate,
 * the ordering, the cap and the compass names all belong to
 * starfield_tonight_build in src/render/starfield.c, which the host harness
 * proves -- so what this section holds is only the wiring: the cursor and
 * page a rebuild can shrink the list under, the open/close pair the Z branch
 * drives, and the panel's text.  The list is built exactly twice per visit of
 * the panel: once by tonight_open and once by the recompute gate's rebuild
 * while the panel is open; no frame reaches starfield_tonight_build, and the
 * panel draws the cached rows without computing a place of its own.
 * ------------------------------------------------------------------------- */

/* Keep the cursor and the page inside the list.  A D-pad move clamps the
 * cursor at the list's ends and lets the page follow it -- the cursor never
 * leaves the page's window while the list runs longer than the visible rows,
 * which is the paging the PRD names -- and a rebuild that shrank the count
 * pulls both back inside whatever the list holds now, so a cursor that stood
 * near the old end lands on the new one instead of past it.  An empty list
 * parks both at zero: there is no row to select and no page to keep in
 * view. */
static void tonight_fit_cursor(void)
{
    const int count = g_tonight_list.count;

    if (count <= 0) {
        g_tonight_cursor = 0;
        g_tonight_page = 0;
        return;
    }

    if (g_tonight_cursor > count - 1) {
        g_tonight_cursor = count - 1;
    }
    if (g_tonight_cursor < 0) {
        g_tonight_cursor = 0;
    }

    /* The page follows the cursor in both directions: up past the page's top
     * pulls the page to the cursor, down past the page's bottom pushes it far
     * enough that the cursor is the page's last visible row. */
    if (g_tonight_cursor < g_tonight_page) {
        g_tonight_page = g_tonight_cursor;
    }
    if (g_tonight_cursor >= g_tonight_page + TONIGHT_PANEL_VISIBLE_ROWS) {
        g_tonight_page = g_tonight_cursor - TONIGHT_PANEL_VISIBLE_ROWS + 1;
    }

    /* The page never runs past the last window the list can show, so a list
     * shorter than the one its page was fitted to leaves the panel on rows
     * that exist; a list that fits the window altogether pages to zero, which
     * shows all of it and keeps the cursor inside the window with it. */
    int last_page = count - TONIGHT_PANEL_VISIBLE_ROWS;
    if (last_page < 0) {
        last_page = 0;
    }
    if (g_tonight_page > last_page) {
        g_tonight_page = last_page;
    }
}

/* Z opens the panel: the list is gathered once here -- the one build on the
 * open path, the recompute gate's rebuild while the panel is open being the
 * other -- and the cursor and page open on the list's first row, so the
 * selection starts at the highest-altitude entry the builder ordered it in.
 * Nothing about the drawn sky moves: the panel is an overlay on the field,
 * g_view, the sky stamp and the dirty flag are not touched, and the star
 * field keeps drawing behind it (the PRD's US-5: Z toggles the panel
 * "without disturbing the drawn star field behind it"). */
static void tonight_open(void)
{
    starfield_tonight_build(&g_time, &SKY_OBSERVER_BEACON, &g_tonight_list);
    g_tonight_cursor = 0;
    g_tonight_page = 0;
    g_tonight_panel_open = 1;
    g_ui_mode = UI_MODE_TONIGHT;

    debugf("%s: open count=%d\n", STAGE_LOG_TONIGHT, g_tonight_list.count);
}

/* Z closes the panel: the mode goes back to the pannable night and the flag
 * the recompute gate reads goes with it, so no rebuild runs while the panel
 * is shut.  The gathered list, the cursor and the page stay as they are --
 * the next open gathers a new list at the instant then applied and resets
 * both -- and no sky state is touched on the way out either. */
static void tonight_close(void)
{
    g_tonight_panel_open = 0;
    g_ui_mode = UI_MODE_SKY;

    debugf("%s: close count=%d\n", STAGE_LOG_TONIGHT, g_tonight_list.count);
}

/* The tonight panel's text (docs/specs/N64P-7-prd.yaml EPIC-3 / US-5): the
 * gathered list one row per entry -- the cursor marker on the selected row,
 * the entry's name, its compass point and its altitude in whole degrees --
 * over one opaque black panel, in the same text stage and the same font the
 * set-time screen prints in.  Every line sits inside the reserved rectangle
 * the constants above name, wholly below the reserved readout rectangle's
 * bottom bound (STARFIELD_LABEL_RESERVED_MAX_Y in src/render/starfield.h),
 * so the panel and the two readouts never share a pixel and the readouts --
 * printed after this stage -- win any residual collision.
 *
 * An empty list is the reason's line, never a blank panel: the builder's
 * contract (struct star_tonight_list in src/render/starfield.h) is that a
 * count of 0 always carries the reason -- "Sun is up" or "nothing above 10
 * deg" -- and the panel prints that instead of rows.  The rows walk the
 * page's window and stop at the list's end, so a short list shows only its
 * rows and a long one shows the page's TONIGHT_PANEL_VISIBLE_ROWS with the
 * cursor marker on the row the cursor names.  No allocation and no maths of
 * its own: every field printed is the entry's own, the altitude truncated to
 * whole degrees for the print, and the page and the cursor are read as
 * tonight_fit_cursor left them. */
static void draw_tonight_panel(void)
{
    rdpq_set_fill_color(RGBA32(0, 0, 0, 255));
    rdpq_fill_rectangle(TONIGHT_PANEL_X0, TONIGHT_PANEL_Y0,
                        TONIGHT_PANEL_X1, TONIGHT_PANEL_Y1);

    rdpq_text_printf(NULL, STARS_FONT_ID, 8, TONIGHT_PANEL_HEADER_Y,
                     "TONIGHT - D-PAD MOVE, A AIM");

    /* The empty list's reason in place of rows: the builder always sets it
     * when the count is 0, so this is the deterministic line the PRD's
     * "never a blank panel" rule asks for. */
    if (g_tonight_list.count <= 0) {
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, TONIGHT_PANEL_ROW_Y0,
                         "%s", g_tonight_list.reason);
        return;
    }

    for (int row = 0; row < TONIGHT_PANEL_VISIBLE_ROWS; row++) {
        const int index = g_tonight_page + row;

        if (index >= g_tonight_list.count) {
            break;
        }

        const struct star_tonight_entry *entry = &g_tonight_list.entries[index];

        rdpq_text_printf(NULL, STARS_FONT_ID, 8,
                         TONIGHT_PANEL_ROW_Y0
                             + (float)row * TONIGHT_PANEL_ROW_PITCH,
                         "%s%-15s %s %3d deg",
                         index == g_tonight_cursor ? "> " : "  ",
                         entry->name, entry->direction,
                         (int)entry->altitude_degrees);
    }
}

/* The frame's projection step: rebuild the screen cache only when this frame looks
 * somewhere the cache was not built for.
 *
 * The comparison is against the stamp, not against a stick reading, because a view
 * can move without a stick pushing it: the wrap at 360 degrees and the clamps at 0
 * and 90 that starfield_apply_view applies rewrite a number even when the delta that
 * reached them is the biggest legal one, and a view that came back to a look
 * direction it already visited (a pan left and then right) has the stamp the cache
 * was built for.  Comparing the view itself is what makes every one of those cases
 * land on the right answer: same stamp means the same field, any other stamp means
 * the field is re-projected this frame.
 *
 * The stamp carries the field of view beside the look direction
 * (docs/specs/N64P-12-prd.yaml EPIC-2): the C-left/C-right branches step
 * g_view.fov_degrees through the render layer's ladder, so a real rung step fails
 * this comparison and the one rebuild below re-projects every cached table --
 * stars, bodies, segments, horizon and compass -- through the single basis the
 * frame builds, with no second cache and no second stamp.  The equality stays
 * exact: a rung's field always comes from the ladder table, so the stepped value
 * is bit-identical to the rung it steps to, and a press at either end of the
 * ladder leaves the rung, the view and the cache untouched.
 *
 * A rebuild is the cached path of the previous bead -- one starfield_build_basis for
 * the frame and starfield_project_vector per kept star, no trig -- and it writes the
 * same star_screen values the uncached starfield_project would (the parity of the two
 * paths over the packed catalog is what tests/c/pipeline_main.c compares).  A reused
 * cache leaves g_basis and g_star_screen exactly as the frame that built them left
 * them, which is the whole point of the cache and the reason a frame with the stick
 * at rest projects nothing at all.
 *
 * The one addition docs/specs/N64P-8-prd.yaml EPIC-2 makes to that path is the
 * sidereal rotation of the kept star vectors while the speed ladder runs: the
 * frame invalidates the cache ahead of the stamp check -- the instant, and with
 * it the accrued rotation angle, moves every frame the clock moves it -- and
 * the star pass rotates each frozen vector around the pole axis by that angle
 * before projecting it, the frozen table never rewritten and no star position
 * entry point run.  With time and view both static -- the live rung and the
 * stick at rest -- neither addition is reached and the early return below is
 * the whole pass.
 *
 * The rebuild is every table at once: after the stars and the seven bodies, one
 * starfield_project_segment_vector per loaded segment through the same g_basis, from
 * the two precessed endpoint vectors constellation_precompute built at startup, into
 * the slot of the same index in g_segment_screen.  One basis for the frame is what
 * makes that free -- the bodies and the segments need no trig of their own, no second
 * basis and no second look direction, and the whole-segment rule the render layer
 * applies there (src/render/starfield.h) is decided from the endpoint vectors, not
 * from anything this function recomputes.  It is inside the same early exit for the
 * same reason: a frame whose look direction did not move re-projects no segments or
 * bodies either, so the steady-state cost of the stick figures is the drawing of
 * cached coordinates and nothing else (docs/specs/N64P-5-prd.yaml: "the segment
 * screen table is rebuilt only when the cached view is stale, never per frame while
 * idle"). */
static void view_cache_refresh(void)
{
    /* The rotation docs/specs/N64P-8-prd.yaml EPIC-2 fuses into this pass:
     * while the speed ladder runs, the running clock moves the instant every
     * frame it moves it, and with it the sidereal angle the frozen vectors are
     * rotated by, so no two running frames draw the same field and the cache
     * can never be reused: the frame invalidates it here, ahead of the stamp
     * check, and the rebuild below runs every running frame.  At the live-time
     * rung nothing here runs and the stamp check below is the whole pass --
     * the N64P-9 early return, untouched, with zero per-star work. */
    if (g_time_speed_index > 0) {
        g_view_cache_valid = 0;
    }

    if (g_view_cache_valid && g_view.azimuth_degrees == g_view_stamp.azimuth_degrees &&
        g_view.altitude_degrees == g_view_stamp.altitude_degrees &&
        g_view.fov_degrees == g_view_stamp.fov_degrees) {
        return;
    }

    starfield_build_basis(&g_view, &g_basis);

    /* The horizon line joins the same rebuild: the altitude-0 great circle of
     * this frame's basis through starfield_horizon_line into g_horizon -- the
     * clipped endpoints and the visible flag the drawing stage reads -- from
     * the basis alone, with no star table and no trig of its own here, and
     * only while the cached view is stale, so an idle frame rebuilds no
     * horizon either (docs/specs/N64P-11-prd.yaml EPIC-1: "rebuilt only when
     * the view stamp changes in view_cache_refresh").  The call sits behind
     * the early exit above for the same reason the tables below it do: a
     * frame whose look direction did not move keeps the line its last rebuild
     * computed, bit for bit. */
    starfield_horizon_line(&g_basis, &g_horizon);

    if (g_time_speed_index > 0) {
        /* The running pass: the sidereal angle accrued since the freeze --
         * the LST delta between the instant sky_precompute froze the kept
         * vectors at and the instant the running clock carries now, wrapped
         * into [-12, 12) hours, which a rotation periodic in 360 degrees
         * makes the same vector for any accrued angle, and turned into
         * degrees at the 15 degrees an hour of sidereal time names -- is
         * fed straight into starfield_rotate_around_axis, the positive angle
         * being the sense the sky turns (src/render/starfield.h's rotation
         * contract).  Each frozen vector is rotated into a local and the
         * rotated vector projected through this frame's basis with the same
         * starfield_project_vector the static pass uses, so the cull and the
         * visible rule are the two paths' shared ones: the frozen g_star_draw
         * table is never rewritten, no star position entry point -- no
         * precession, no horizon conversion, no unit vector -- runs here, and
         * the frame's per-star work while time runs is the rotation and the
         * projection and nothing else. */
        uint32_t added_tick;
        float delta_hours = g_time.lst_hours - g_frozen_sidereal_angle;

        /* g_time.lst_hours and the freeze anchor are both normalized local
         * sidereal times in [0, 24) hours, so their difference lies in
         * (-24, 24) and this single +-24 adjustment always lands it in
         * [-12, 12); no delta two normalized LSTs can produce ever needs a
         * second wrap. */
        if (delta_hours >= 12.0f) {
            delta_hours -= 24.0f;
        } else if (delta_hours < -12.0f) {
            delta_hours += 24.0f;
        }

        /* The added-work window around the rotation and projection pass
         * (docs/specs/N64P-8-prd.yaml EPIC-2 / US-2): the rotate-and-project
         * loop below is the work this ticket adds over the static pass, so the
         * window opens before the first star and closes after the last, summed
         * into the frame's accumulator.  The loop strides the kept stars at the
         * rotation cadence STARS_ROTATE_CADENCE names -- one cadence-th of them
         * per running frame, round-robin from g_rotate_phase -- because the
         * budget the added_ticks field is judged on does not fit a pass that
         * turns every kept star every frame; the cadence's cost in drawn-place
         * staleness is written down at the define.  The live rung never enters
         * this branch, so an idle frame adds nothing here and the N64P-9 early
         * return above stays the whole pass. */
        added_tick = TICKS_READ();

        for (int i = g_rotate_phase; i < g_sky_star_count; i += STARS_ROTATE_CADENCE) {
            struct star_unit_vector rotated;

            starfield_rotate_around_axis(&g_star_draw[i].vector, &g_pole_axis,
                                         delta_hours * 15.0f, &rotated);
            starfield_project_vector(&rotated, &g_basis, &g_star_screen[i]);
        }

        g_rotate_phase = (g_rotate_phase + 1) & (STARS_ROTATE_CADENCE - 1);
        g_ticks_added += TICKS_SINCE(added_tick);
    } else {
        for (int i = 0; i < g_sky_star_count; i++) {
            starfield_project_vector(&g_star_draw[i].vector, &g_basis, &g_star_screen[i]);
        }
    }

    /* The bodies join the same rebuild: each body's startup unit vector -- the
     * direction bodies_precompute stored beside its marker size and colour --
     * through this frame's basis into the cache slot of the same index.  Like the
     * stars and the segments they need no basis, no trig and no precession of their
     * own, and like them they are re-projected only while the cached view is stale,
     * so an idle frame projects no body either and draw_bodies reads the cached
     * position and visible flag the same way it reads the stars'.
     *
     * The horizon rule docs/specs/N64P-6-prd.yaml's reliability constraint puts on
     * bodies -- below the horizon or more than 90 degrees from the look direction,
     * culled, never clamped onto the screen -- is folded into the record here.  The
     * projection alone culls only the behind-view and off-screen cases, and the
     * horizon is a property of the body's startup place, not of the vector the
     * basis projects, so the flag bodies_precompute stored is what says it: a body
     * below the horizon at the fixed instant keeps the not-visible, x-and-y-at-0
     * record every other cull leaves, however the view is panned toward its
     * azimuth, and draw_bodies' visible-flag skip culls it like any other. */
    for (int i = 0; i < BODY_COUNT; i++) {
        starfield_project_vector(&g_bodies[i].vector, &g_basis, &g_body_screen[i]);
        if (!g_bodies[i].above_horizon) {
            g_body_screen[i].x = 0.0f;
            g_body_screen[i].y = 0.0f;
            g_body_screen[i].visible = 0;
        }
    }

    /* The segments are projected only while the stick figures are on: with the lines
     * hidden -- by C-down or by the LINES=0 build the measurements are taken with --
     * nothing reads g_segment_screen this frame, so projecting it would make the
     * lines-off frame pay for line maths the frame does not draw.  A toggle invalidates
     * the cache, so the frame that turns the lines back on re-projects them. */
    if (g_lines_on) {
        for (int i = 0; i < g_segment_count; i++) {
            starfield_project_segment_vector(&g_segment_endpoints[2 * i].vector,
                                             &g_segment_endpoints[2 * i + 1].vector,
                                             &g_basis, &g_segment_screen[i]);
        }
    }

    /* The label anchors join the same rebuild: each anchor's startup direction
     * through this frame's basis into the screen slot of the same index, with
     * starfield_label_place -- the projection plus the one rule the labels add,
     * the reserved readout rectangle, folded to visible 0 with x and y at 0 --
     * so a label is never drawn over the frame-time readout.  Like the stars,
     * the bodies and the segments they need no basis, no trig and no
     * precession of their own, and like them they are re-projected only while
     * the cached view is stale, so an idle frame projects no anchor either and
     * the label draw stage reads the cached position and visible flag the same
     * way the star and body stages read theirs. */
    for (int i = 0; i < STARFIELD_STAR_NAME_COUNT; i++) {
        starfield_label_place(&g_star_label_anchor[i], &g_basis, &g_star_label_screen[i]);
    }

    for (int i = 0; i < STARFIELD_CONSTELLATION_NAME_COUNT; i++) {
        starfield_label_place(&g_constellation_label_anchor[i], &g_basis,
                              &g_constellation_label_screen[i]);
    }

    for (int i = 0; i < BODY_COUNT; i++) {
        starfield_label_place(&g_body_label_anchor[i], &g_basis, &g_body_label_screen[i]);
    }

    /* The compass labels join the same rebuild: one starfield_compass_place
     * per 45-degree azimuth through this frame's basis into the cached slot
     * of the same index -- the placement draw_compass_labels reads, with the
     * projection cull, the anchor offset, the reserved readout rectangle and
     * the title-safe bounds the entry point folds into its visible flag.
     * Like the stars, the bodies and the segments they need no basis, no
     * trig and no precession of their own -- the azimuth is the slot's own
     * index times the 45 degrees one bucket is wide, and the character count
     * the placement's title-safe rule needs is the length of the point's
     * name, read from starfield_compass_direction's existing buckets rather
     * than a second table (docs/specs/N64P-11-prd.yaml US-3) -- and like
     * them they are re-projected only while the cached view is stale.
     *
     * The pass is skipped entirely while the cached horizon reports not
     * visible: a compass point stands on the horizon, so a view that hides
     * the horizon hides every label with it, and the slots the skip leaves
     * stale are never drawn because the draw stage gates on the same flag.
     * The horizon call above has already recomputed g_horizon for this
     * frame's basis, so the gate reads the fresh record, and a view that
     * brings the horizon back changes the stamp -- the early exit above is
     * what a same-view frame takes -- so the rebuild that follows runs the
     * pass again in the very frame the labels come back. */
    if (g_horizon.visible) {
        for (int i = 0; i < 8; i++) {
            const float azimuth = 45.0f * (float)i;

            starfield_compass_place(azimuth,
                                    (int)strlen(starfield_compass_direction(azimuth)),
                                    &g_basis, &g_compass_screen[i]);
        }
    }

    g_view_stamp = g_view;
    g_view_cache_valid = 1;
}

/* Every drawable stick-figure segment of the frame, as one thin quad.
 *
 * rdpq has no line primitive (docs/specs/N64P-5-prd.yaml's constraint), so a segment is
 * drawn as a quad made of two rdpq_triangle calls in the TRIFMT_FILL format that
 * rdpq_tri.h documents as the solid-filled triangle taking a (float){X, Y} pair per
 * vertex: the quad's two long edges are the segment itself moved STARS_LINE_HALF_WIDTH
 * to either side of itself, which is the 1 px wide line the US-4 criteria ask for.
 * The quad is not axis-aligned -- a stick figure runs in any direction -- so the
 * perpendicular offset is the segment's unit normal times that half width, and the two
 * triangles tile the quad from its four corners rather than overlapping on a diagonal.
 *
 * The mode is the standard one with the flat combiner and one primitive colour, set once
 * for the whole stage rather than per segment: every line of the frame is the same
 * colour, so the primitive colour is a per-frame state here.  rdpq_set_mode_fill is
 * restored by the frame loop right after this returns, before draw_stars, so the star
 * rectangles and the frame-time text still run in the fill mode they were written for.
 *
 * Like draw_stars, this stage projects nothing: it reads the cached screen pair
 * view_cache_refresh wrote for this look direction, and it queues nothing for a segment
 * the render layer did not mark drawable -- the culled (behind the view), below-horizon
 * and out-of-band ends are all already decided there (src/render/starfield.h), and the
 * guard-band check is re-applied here because starfield_segment_in_guard_band documents
 * itself as what the draw stage consults "on the coordinates it is about to convert to
 * fixed point".  Coordinates outside the 320x240 screen are left alone on purpose: the
 * RDP scissor clips them, so a line runs off the edge instead of vanishing when a star
 * nears it (the same spec Decision). */
static void draw_constellations(void)
{
    rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
    rdpq_set_prim_color(RGBA32(STARS_LINE_R, STARS_LINE_G, STARS_LINE_B, 255));

    for (int i = 0; i < g_segment_count; i++) {
        const struct star_segment_screen segment = g_segment_screen[i];
        float dx;
        float dy;
        float length;
        float offset_x;
        float offset_y;
        float start_left[2];
        float start_right[2];
        float end_left[2];
        float end_right[2];

        if (!segment.drawable) {
            continue;
        }
        if (!starfield_segment_in_guard_band(&segment)) {
            continue;
        }

        dx = segment.end_x - segment.start_x;
        dy = segment.end_y - segment.start_y;
        length = sky_sqrtf(dx * dx + dy * dy);

        /* A segment whose two endpoints project onto the same point has no direction to
         * take a normal from, and a quad of zero width would draw nothing anyway; it is
         * skipped rather than divided by. */
        if (length <= 0.0f) {
            continue;
        }

        offset_x = (dy / length) * STARS_LINE_HALF_WIDTH;
        offset_y = (-dx / length) * STARS_LINE_HALF_WIDTH;

        start_left[0] = segment.start_x + offset_x;
        start_left[1] = segment.start_y + offset_y;
        start_right[0] = segment.start_x - offset_x;
        start_right[1] = segment.start_y - offset_y;
        end_left[0] = segment.end_x + offset_x;
        end_left[1] = segment.end_y + offset_y;
        end_right[0] = segment.end_x - offset_x;
        end_right[1] = segment.end_y - offset_y;

        rdpq_triangle(&TRIFMT_FILL, start_left, end_left, end_right);
        rdpq_triangle(&TRIFMT_FILL, start_right, end_right, start_left);
    }
}

/* The altitude-0 horizon and the dark ground below it
 * (docs/specs/N64P-11-prd.yaml EPIC-1 / US-2): the one draw stage that reads the
 * cached g_horizon record -- the clipped endpoints and the visible flag
 * starfield_horizon_line computed from this frame's basis in view_cache_refresh --
 * and it queues nothing at all when that record reports the horizon not visible, so
 * a straight-up or straight-down view, or any view that leaves the horizon wholly
 * off the screen, queues no line and no fill and the frame is the pre-horizon frame.
 *
 * The ground is filled first: the frame area below the line as axis-aligned
 * rdpq_fill_rectangle scanline quads, one per scanline band, each band's x span the
 * part of the band that is below the line, between 0 and 320.  The line is the
 * gnomonic image of the altitude-0 great circle, and for every view
 * starfield_horizon_line reports visible the ground side is the one below it on the
 * screen -- the site-up direction's component on the basis' up is cos(altitude),
 * never negative for the [0, 90] altitudes starfield_apply_view clamps into, so the
 * line's half-plane equation keeps the ground at the larger screen rows -- and per
 * band the below-line span is read off the line's own slope: the column the line
 * crosses the band's top edge at, and which side of that crossing the below-line
 * half lies on, clamped into the frame's 0..320.  On either slope sign the
 * below-line span widens monotonically down the band, so the span read at the top
 * edge is the narrowest the band holds and the quad queued for it lies wholly below
 * the line: no sky pixel is ever painted over and the stars drawn after this stage
 * in fill mode are never covered by the ground.  A band the line passes through
 * gets only that conservative part, the sliver below the line and outside the span
 * staying sky-black -- the colour the sky already is -- while the horizon's own line
 * quad, queued next, is 1 px wide across the boundary.
 *
 * The mode is the standard one with the flat combiner and primitive colours, set
 * here for the whole stage rather than inherited from the constellation stage: the
 * C-down toggle can leave the frame in the standard mode's default texture
 * combiner, and both the fill rectangles and the line quad
 * need RDPQ_COMBINER_FLAT to come out as their primitive colour.  The ground takes
 * its own near-black triple first, then the line takes the existing
 * STARS_LINE_R/G/B dim band -- dimmer than the faintest star, as N64P-5's US-4
 * Decision names it -- at the same 1 px width, as the two-triangle thin quad
 * N64P-5 builds: the line pushed STARS_LINE_HALF_WIDTH to either side of itself
 * along its own normal, tiled from its four corners.  Fill mode is restored
 * by the frame loop right after this returns, before draw_stars.
 *
 * Like every other draw stage here this stage projects nothing and does no trig of
 * its own beyond the one sky_sqrtf the quad's normal needs: it reads the cached line
 * view_cache_refresh wrote for this look direction, and its endpoints need no
 * guard-band re-check because starfield_horizon_line's contract is that a visible
 * record's endpoints lie inside STARFIELD_GUARD_BAND's bounds -- wider than the
 * 320x240 frame -- so the record can never carry a coordinate this stage must not
 * convert to fixed point. */
static void draw_horizon(void)
{
    float dx;
    float dy;
    float slope;
    float edge_x;
    float x_lo;
    float x_hi;
    float length;
    float offset_x;
    float offset_y;
    float start_left[2];
    float start_right[2];
    float end_left[2];
    float end_right[2];

    if (!g_horizon.visible) {
        return;
    }

    dx = g_horizon.x1 - g_horizon.x0;
    dy = g_horizon.y1 - g_horizon.y0;

    /* The ground fill, in the ground's own primitive colour. */
    rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
    rdpq_set_prim_color(RGBA32(HORIZON_GROUND_R, HORIZON_GROUND_G,
                               HORIZON_GROUND_B, 255));

    /* A visible record's endpoints always differ in x -- the line's y coefficient
     * is never zero for a view the entry point reports visible, so no two kept
     * endpoints share a column -- but a record that somehow did would have no
     * below-line x span to read, and the fill stands down rather than divide by
     * the zero span. */
    if (dx != 0.0f) {
        slope = dy / dx;
        for (int row = 0; row < STARS_SCREEN_HEIGHT; row++) {
            if (slope == 0.0f) {
                /* A level line: the bands above the line's row stay sky -- the
                 * band the line lands in keeps its thin below-line sliver, as in
                 * the sloped case -- and the bands at or below it take the full
                 * width. */
                if ((float)row < g_horizon.y0) {
                    continue;
                }
                x_lo = 0.0f;
                x_hi = (float)STARS_SCREEN_WIDTH;
            } else {
                /* The column the line crosses the band's top edge at, and the
                 * side of that crossing the band's below-line half lies on:
                 * the row is below the line at a column exactly when it is
                 * below the line's y at that column, which on this slope reads
                 * x below the crossing for one sign and x above it for the
                 * other. */
                edge_x = g_horizon.x0 + ((float)row - g_horizon.y0) / slope;
                if (slope > 0.0f) {
                    x_lo = 0.0f;
                    x_hi = edge_x;
                } else {
                    x_lo = edge_x;
                    x_hi = (float)STARS_SCREEN_WIDTH;
                }
            }
            /* Clamp the span into the frame, then queue it only when it holds
             * a column: the clamps also fold the huge or infinite crossings a
             * near-level slope produces onto the frame's edges. */
            if (x_lo < 0.0f) {
                x_lo = 0.0f;
            }
            if (x_lo > (float)STARS_SCREEN_WIDTH) {
                x_lo = (float)STARS_SCREEN_WIDTH;
            }
            if (x_hi < 0.0f) {
                x_hi = 0.0f;
            }
            if (x_hi > (float)STARS_SCREEN_WIDTH) {
                x_hi = (float)STARS_SCREEN_WIDTH;
            }
            if (x_hi > x_lo) {
                rdpq_fill_rectangle(x_lo, (float)row, x_hi, (float)row + 1.0f);
            }
        }
    }

    /* The horizon line itself: the same two-triangle thin quad N64P-5 builds for a
     * segment, at the same 1 px width and the same dim band, queued over the fill
     * so the line reads on top of the ground it bounds. */
    length = sky_sqrtf(dx * dx + dy * dy);
    if (length <= 0.0f) {
        return;
    }

    rdpq_set_prim_color(RGBA32(STARS_LINE_R, STARS_LINE_G, STARS_LINE_B, 255));

    offset_x = (dy / length) * STARS_LINE_HALF_WIDTH;
    offset_y = (-dx / length) * STARS_LINE_HALF_WIDTH;

    start_left[0] = g_horizon.x0 + offset_x;
    start_left[1] = g_horizon.y0 + offset_y;
    start_right[0] = g_horizon.x0 - offset_x;
    start_right[1] = g_horizon.y0 - offset_y;
    end_left[0] = g_horizon.x1 + offset_x;
    end_left[1] = g_horizon.y1 + offset_y;
    end_right[0] = g_horizon.x1 - offset_x;
    end_right[1] = g_horizon.y1 - offset_y;

    rdpq_triangle(&TRIFMT_FILL, start_left, end_left, end_right);
    rdpq_triangle(&TRIFMT_FILL, start_right, end_right, start_left);
}

/* Every visible star of the night, as a tinted dot: one filled rectangle for a star of
 * STARS_DISC_MIN_SIZE or under, a stack of filled strips for a bigger one.
 *
 * The positions are read from g_star_screen, the cache view_cache_refresh keeps for
 * the look direction of g_view: this loop projects nothing and does no trig -- it
 * walks the cached star_screen of each star in the same index order as g_star_draw,
 * skips the ones the projection reported visible 0, and queues the rest.  The values
 * it reads are the ones starfield_project_vector wrote for this view, and
 * starfield_project_vector reports the same star_screen starfield_project would
 * (src/render/starfield.h's contract for the cached path, paired case by case in
 * tests/c/starfield_main.c and over the packed catalog in tests/c/pipeline_main.c),
 * so the cull and the visible rule below are the same ones the uncached drawing used.
 *
 * The size comes from g_star_draw, i.e. from starfield_magnitude_scale evaluated at
 * startup: star_screen.size is left at the minimum the projection reports it at, in
 * both paths, because sizing is this layer's step and a magnitude-scaled dot must be
 * the same dot in every frame of a fixed night.
 *
 * The colour is the EPIC-3 fade of docs/specs/N64P-8-prd.yaml, and it rides in this
 * loop and nowhere else.  Each visible star's factor is starfield_star_fade of the
 * latest *recomputed* sun altitude -- the g_sun_altitude_degrees static
 * sky_phase_state_refresh records at every recompute, never a per-frame sun call --
 * and that star's own vmag, the pair the render layer's fade contract names; the
 * factor is computed once per star per frame, after the visibility skip, so a culled
 * star pays nothing for it.  A star the factor reports as 0 is skipped whole and
 * queues no primitive at all, so a vanished star costs the loop one comparison and
 * no draw queue entry.  The rest are filled with the draw table's tinted triple
 * scaled by that same factor: each channel rounded to the nearest whole channel and
 * kept inside [0, 255], the bound starfield_bv_to_rgb's own channels live in, so no
 * faded channel can leave the byte range.  The triple's Rec. 601 luma is the grey
 * draw_precompute tinted from, so scaling its channels dims the star's grey and its
 * tint together and proportionally -- a grey-only star and a coloured one dim the
 * same way -- while the size and the size ramp stay untouched: the fade scales
 * colour only.  The fill colour is still set once per star, from that star's own
 * faded channels and before any primitive of it is queued, so the star next to a red
 * one is still blue.  The constellation lines and the labels keep their current
 * brightness: no fade reaches them.
 *
 * Which of the two shapes a star gets is decided by disc_geometry_for_size alone: a star
 * that gets no disc is the single rectangle it has always been, drawn at x..x+size with
 * the far edge capped at the surface; a star that gets one has the row widths of its
 * g_star_disc_geometry entry queued as strips, each STARS_DISC_ROW_HEIGHT tall and each
 * centred on the cached x, with the rows stacked from the top of a diameter-tall box
 * centred on the cached y -- so the stack is symmetric about the star's position and its
 * bounding box is the diameter wide and tall, which meets the size the magnitude layer
 * gave the star.
 *
 * A star is reported visible when its own position is on the screen, which for a dot of
 * up to 3 pixels means its far edge can pass the last column or row; the RDP treats
 * coordinates outside the screen as wrapped, so a dot at the right edge would also appear
 * at the left one.  The clamp draw_stars has always had is applied to that bounding box
 * now: the box's far edge is capped at STARS_SCREEN_WIDTH and STARS_SCREEN_HEIGHT and its
 * near edge at 0 (a centred box starts left of and above the cached position), and the
 * box is moved inside the surface rather than cut, because a cut strip is the sub-1 px
 * rectangle rdpq_rect.h drops without a word and would take a whole row away from a star
 * that is only partly on screen.  Moving the box keeps every strip exactly its table width
 * and height, which is what holds the no-thin-dot rule over the clamped cases too: the
 * widest disc is STARS_DISC_DIAMETER_MAX px, far smaller than the surface it is moved
 * inside. */
static void draw_stars(void)
{
    for (int i = 0; i < g_sky_star_count; i++) {
        const struct star_screen screen = g_star_screen[i];
        const struct star_disc_geometry *disc;
        float factor;
        uint8_t faded[3];
        float x0;
        float y0;
        float x1;
        float y1;
        float disc_x;
        float disc_y;
        float size;
        uint32_t fade_tick;

        if (!screen.visible) {
            continue;
        }

        /* The added-work window around this star's fade scaling (docs/specs/
         * N64P-8-prd.yaml EPIC-2 / US-2): the factor call and the channel
         * scaling below are the fade's whole per-star cost, so the window opens
         * after the visibility skip -- a culled star pays nothing for it, as
         * before -- and closes on either path out of the fade: the vanished skip
         * and the drawn star alike, each summed into the frame's accumulator. */
        fade_tick = TICKS_READ();

        /* The star's own fade window at the latest recomputed sun altitude: 1 below
         * the window (undimmed), 0 above it (vanished), linear between.  The factor
         * is clamped into [0, 1] by starfield_star_fade itself and a NaN altitude
         * takes the undimmed side there, so the skip below and the multiplication
         * below that can never see a NaN or an out-of-band factor. */
        factor = starfield_star_fade(g_sun_altitude_degrees, g_sky_stars[i].vmag);
        if (factor <= 0.0f) {
            g_ticks_added += TICKS_SINCE(fade_tick);
            continue;
        }

        /* The draw table's tinted triple scaled by the factor: rounded to the
         * nearest whole channel and clamped into the [0, 255] byte range the triple
         * lives in, so a faded channel is a whole channel inside the range.  The
         * triple's luma is the grey draw_precompute tinted from, so this dims the
         * star's grey and its tint together; the size above is untouched. */
        for (int channel = 0; channel < 3; channel++) {
            int scaled = (int)((float)g_star_draw[i].rgb[channel] * factor + 0.5f);

            if (scaled > 255) {
                scaled = 255;
            }
            if (scaled < 0) {
                scaled = 0;
            }
            faded[channel] = (uint8_t)scaled;
        }

        g_ticks_added += TICKS_SINCE(fade_tick);

        size = g_star_draw[i].size;
        x0 = screen.x;
        y0 = screen.y;

        rdpq_set_fill_color(RGBA32(faded[0], faded[1], faded[2], 255));

        disc = disc_geometry_for_size(size);
        if (disc == NULL) {
            x1 = x0 + size;
            y1 = y0 + size;
            if (x1 > (float)STARS_SCREEN_WIDTH) {
                x1 = (float)STARS_SCREEN_WIDTH;
            }
            if (y1 > (float)STARS_SCREEN_HEIGHT) {
                y1 = (float)STARS_SCREEN_HEIGHT;
            }
            rdpq_fill_rectangle(x0, y0, x1, y1);
            continue;
        }

        disc_x = screen.x - (float)disc->diameter * 0.5f;
        disc_y = screen.y - (float)disc->diameter * 0.5f;
        if (disc_x + (float)disc->diameter > (float)STARS_SCREEN_WIDTH) {
            disc_x = (float)STARS_SCREEN_WIDTH - (float)disc->diameter;
        }
        if (disc_x < 0.0f) {
            disc_x = 0.0f;
        }
        if (disc_y + (float)disc->diameter > (float)STARS_SCREEN_HEIGHT) {
            disc_y = (float)STARS_SCREEN_HEIGHT - (float)disc->diameter;
        }
        if (disc_y < 0.0f) {
            disc_y = 0.0f;
        }

        for (int row = 0; row < disc->row_count; row++) {
            float inset = ((float)disc->diameter - (float)disc->row_width[row]) * 0.5f;

            x0 = disc_x + inset;
            x1 = x0 + (float)disc->row_width[row];
            y0 = disc_y + (float)row * (float)STARS_DISC_ROW_HEIGHT;
            y1 = y0 + (float)STARS_DISC_ROW_HEIGHT;

            rdpq_fill_rectangle(x0, y0, x1, y1);
        }
    }
}

/* Queue one rectangle of the Moon's disc, clipped to the 320x240 surface: the
 * far edges are pulled back onto it, and a piece whose clipped extent holds less
 * than one pixel in either axis is skipped rather than queued.  A rectangle under
 * a pixel is the shape rdpq_fill_rectangle drops by its own subpixel rule -- the
 * rule the star discs are built never to hit -- and every row and span the Moon
 * is drawn from is at least one pixel before any clipping, so the only pieces
 * this can skip are the slivers a row or a span loses to the screen edge: the
 * disc's rows and spans are clipped onto the surface (docs/specs/N64P-8-prd.yaml
 * EPIC-4 / US-4), never queued off it and never dropped as subpixel rectangles. */
static void queue_moon_rectangle(float x0, float y0, float x1, float y1)
{
    if (x0 < 0.0f) {
        x0 = 0.0f;
    }
    if (y0 < 0.0f) {
        y0 = 0.0f;
    }
    if (x1 > (float)STARS_SCREEN_WIDTH) {
        x1 = (float)STARS_SCREEN_WIDTH;
    }
    if (y1 > (float)STARS_SCREEN_HEIGHT) {
        y1 = (float)STARS_SCREEN_HEIGHT;
    }
    if (x1 - x0 < 1.0f || y1 - y0 < 1.0f) {
        return;
    }
    rdpq_fill_rectangle(x0, y0, x1, y1);
}

/* The Moon's marker, as the phase-shaded disc of docs/specs/N64P-8-prd.yaml
 * EPIC-4 / US-4: the dark disc first, then the lit strips overdrawn on it.
 *
 * The lit rows come from starfield_moon_lit_rows -- the render layer's helper,
 * no astronomy here -- fed the Moon's phase state the recompute chain records
 * (g_moon_illuminated_fraction and g_moon_bright_side above) and the marker's
 * own table size as the disc's radius, exactly the radius the harness's rows
 * hold the strips at.  The helper's clamps keep the radius inside
 * [1, STARFIELD_MOON_MAX_RADIUS_PX] and a NaN or out-of-band fraction on the
 * dark end, so the disc it cuts is always on-screen-sized and no NaN reaches a
 * span.
 *
 * The dark disc is every row of the disc's box filled to the disc's own chord,
 * sampled at pixel centres the way the helper samples them -- the row at offset
 * row covers [row, row + 1) with its centre line at row + 0.5, the chord
 * half-width is sqrt(r^2 - (row + 0.5)^2) and the chord's columns run over
 * [-last - 1, last] for last the floor of (half-width - 0.5), the disc's centre
 * sitting on the grid corner above the rows -- so the lit strips below overdraw
 * dark-disc pixels exactly and no strip ever hangs past the limb the dark side
 * closes.  It is queued in BODY_MOON_DISC_COLOR_* first, then the lit strips in
 * the Moon's own table fill colour (BODY_MOON_MARKER_COLOR through the body
 * row), on the side g_moon_bright_side names: the limb facing the Sun, so a
 * waxing and a waning quarter light opposite sides.  Near f = 0 the helper
 * emits no spans and the Moon is the dark disc alone; near f = 1 the strips are
 * the full chord and the Moon is the bright disc.
 *
 * Every rectangle of both passes goes through queue_moon_rectangle, so the rows
 * and spans are clipped onto the 320x240 surface where the marker runs off an
 * edge -- the one body whose disc is clipped rather than left to the RDP
 * scissor, because a 12 px disc hangs further past a visible placement's edge
 * than the marker rectangles do. */
static void draw_moon_disc(const struct star_screen screen,
                           const struct body_start *body)
{
    struct moon_lit_rows *rows = &g_moon_rows;
    uint32_t added_tick;
    int radius;
    int row;

    /* The added-work window around the moon phase strips (docs/specs/N64P-8-prd.yaml
     * EPIC-4): the whole disc -- the lit-rows helper call, the dark-disc rows and
     * the lit strips -- is the work this ticket added over the Moon's single
     * marker rectangle, so the window is the two ticks around all of it, summed
     * into the frame's accumulator at the end. */
    added_tick = TICKS_READ();

    starfield_moon_lit_rows(g_moon_illuminated_fraction, g_moon_bright_side,
                            (int)body->marker_size_px, rows);
    radius = rows->radius_px;

    rdpq_set_fill_color(RGBA32(BODY_MOON_DISC_COLOR_R, BODY_MOON_DISC_COLOR_G,
                               BODY_MOON_DISC_COLOR_B, 255));
    for (row = -radius; row < radius; ++row) {
        const float row_centre = (float)row + 0.5f;
        const float chord_square = (float)(radius * radius) - row_centre * row_centre;
        float chord_half_width;
        int last_column;

        /* Unreachable for a radius of at least one -- the helper's own bound --
         * but kept so the square root is never asked for a negative chord. */
        if (!(chord_square > 0.0f)) {
            continue;
        }
        chord_half_width = sky_sqrtf(chord_square);
        last_column = (int)floorf(chord_half_width - 0.5f);
        queue_moon_rectangle(screen.x + (float)(-last_column - 1),
                             screen.y + (float)row,
                             screen.x + (float)last_column + 1.0f,
                             screen.y + (float)row + 1.0f);
    }

    rdpq_set_fill_color(RGBA32(body->color_rgba[0], body->color_rgba[1],
                               body->color_rgba[2], body->color_rgba[3]));
    for (int j = 0; j < rows->count; ++j) {
        queue_moon_rectangle(screen.x + (float)rows->rows[j].x0,
                             screen.y + (float)rows->rows[j].row,
                             screen.x + (float)rows->rows[j].x1 + 1.0f,
                             screen.y + (float)rows->rows[j].row + 1.0f);
    }

    g_ticks_added += TICKS_SINCE(added_tick);
}

/* Every visible body of the fixed night: the Moon as its phase-shaded disc
 * (draw_moon_disc above), and the other six as their marker -- one filled
 * rectangle at the body's table size, in the body's table colour.
 *
 * The positions are read from g_body_screen, the cache view_cache_refresh keeps for
 * the look direction of g_view -- the same table and the same rule the star stage
 * reads g_star_screen from: this loop projects nothing, does no trig and calls no
 * starfield projection entry point.  A body the projection reported visible 0 --
 * culled behind the view or off the 320x240 screen, the two cases the star_screen's
 * visible flag covers -- is skipped and queues no primitive at all, and a body is
 * never clamped onto the screen the way a star's bounding box is: a marker pushed
 * back on-screen would mark a place the body is not in, so a body near an edge runs
 * off it and the RDP scissor clips what is outside -- the Moon's disc excepted,
 * whose rows and spans queue_moon_rectangle clips onto the surface instead.
 *
 * The size and the colour are the body table's own row -- the marker size and the
 * RGBA colour g_bodies carries beside the vector bodies_precompute projected -- and
 * the fill colour is set once per body, from that body's own row and before its
 * primitive is queued, exactly as the star stage sets one per star, so the body next
 * to a yellow Sun keeps its own colour.  Every row's size is at least one pixel,
 * and rdpq_fill_rectangle scales its coordinates by four into subpixels and drops a
 * rectangle under four subpixels (one pixel) wide or tall, so no visible marker is
 * dropped for being thin; the far edges are x + size and y + size, the shape the
 * small-star path draws.
 *
 * The stage sits between draw_stars and the text of docs/specs/N64P-6-prd.yaml
 * US-2's decision: its rectangles are queued before the frame-time readout, so the
 * text is written over the markers rather than the markers over the readout. */
static void draw_bodies(void)
{
    for (int i = 0; i < BODY_COUNT; i++) {
        const struct star_screen screen = g_body_screen[i];

        if (!screen.visible) {
            continue;
        }

        /* The one body whose marker is not the fill rectangle: the Moon, as the
         * phase-shaded disc of docs/specs/N64P-8-prd.yaml EPIC-4, dispatched by
         * the catalog name the same way bodies_precompute picks its entry point.
         * The other six keep the rectangle path below unchanged. */
        if (strcmp(g_bodies[i].catalog_name, "moon") == 0) {
            draw_moon_disc(screen, &g_bodies[i]);
            continue;
        }

        rdpq_set_fill_color(RGBA32(g_bodies[i].color_rgba[0], g_bodies[i].color_rgba[1],
                                   g_bodies[i].color_rgba[2], g_bodies[i].color_rgba[3]));
        rdpq_fill_rectangle(screen.x, screen.y,
                            screen.x + g_bodies[i].marker_size_px,
                            screen.y + g_bodies[i].marker_size_px);
    }
}

/* The label-rectangle collision rule of the text stage: does the rectangle a
 * label of ``chars`` characters printed at baseline (x, y) covers reach into the
 * reserved readout rectangle?  rdpq_text_printf takes (x, y) as the text's
 * baseline and the built-in font's glyphs carry negative yoff, so the glyph
 * rectangle is the band the named glyph height tall *above* the baseline --
 * y - STARFIELD_GLYPH_HEIGHT_PX to y -- and ``chars`` times the named glyph
 * advance wide: the two constants src/render/starfield.h declares for exactly
 * this check, so the arithmetic is the character-count multiplication
 * docs/specs/N64P-6-prd.yaml US-6's decision names and a host test can
 * reproduce it without libdragon.  The overlap test is the general rectangle
 * one -- each rectangle's near and far edges -- not the anchor rule
 * starfield_label_place folds into its visible flag: a label whose text would
 * reach into the readout is skipped here even where its anchor is allowed to
 * draw -- an anchor just past the reserved rectangle's bottom bound prints its
 * glyph tops into the readout's band -- so the frame-time readout keeps its
 * corner however the text is placed relative to its anchor. */
static int label_rectangle_over_readout(float x, float y, int chars)
{
    float width = (float)chars * STARFIELD_GLYPH_ADVANCE_PX;
    float top = y - STARFIELD_GLYPH_HEIGHT_PX;

    return x < STARFIELD_LABEL_RESERVED_MAX_X
           && x + width > 0.0f
           && top < STARFIELD_LABEL_RESERVED_MAX_Y
           && y > 0.0f;
}

/* The text labels of the fixed night, one line of text per visible anchor: the
 * 25 star proper names, the 88 constellation full names and the seven body
 * names, each drawn with the font STARS_FONT_ID main() registered -- no second
 * font registration -- at the placement view_cache_refresh put its anchor
 * through, and each table walked only as far as the C-up label tier above
 * allows: the none tier returns before any of them and skips the whole pass,
 * the all-labels tier walks all three, and the bodies-only tier walks the body
 * table alone, so the seven body names are printed in that tier and no star or
 * constellation name is (docs/specs/N64P-6-prd.yaml EPIC-4; the tier is the
 * label stage's own state and the only state it reads -- g_lines_on is not one
 * of them, so a constellation name drawn in the all-labels tier is drawn
 * whether or not the stick figures are toggled on).
 *
 * The positions and the visible flags are read from the three cached screen
 * tables, the same way draw_stars reads g_star_screen and draw_bodies reads
 * g_body_screen: this stage projects nothing, does no trig and calls no
 * starfield entry point.  A label whose anchor the placement reported not
 * visible -- behind the view, off the 320x240 screen or inside the reserved
 * readout rectangle, the three cases starfield_label_place folds into the flag
 * -- is skipped and prints nothing, and over that the label's own rectangle is
 * checked against the reserved readout rectangle
 * (label_rectangle_over_readout) and skipped when it reaches into it, so no
 * label text is ever drawn over the frame-time readout.
 *
 * The stage sits between draw_bodies() and the frame-time readout printf
 * (docs/specs/N64P-6-prd.yaml US-6's decision), inside the text stage's tick
 * window: its rdpq_text_printf calls are the frame's other text work, and the
 * readout is printed after them so the readout wins any residual collision. */
static void draw_labels(void)
{
    /* The none tier hides label text only: the whole label pass is skipped and
     * the frame is the pre-ticket one as far as text goes -- the markers, the
     * stick figures, the stars and the readout are drawn whatever the tier, and
     * nothing here changes g_lines_on or draw_constellations(). */
    if (g_label_tier == LABEL_TIER_NONE) {
        return;
    }

    /* The star and constellation names belong to the all-labels tier alone: the
     * bodies-only tier prints the seven body names and nothing else, which is
     * what makes that tier add text labels to the markers rather than being a
     * second markers-only view. */
    if (g_label_tier == LABEL_TIER_ALL) {
        for (int i = 0; i < STARFIELD_STAR_NAME_COUNT; i++) {
            const struct star_screen screen = g_star_label_screen[i];

            if (!screen.visible) {
                continue;
            }
            if (label_rectangle_over_readout(screen.x, screen.y,
                                             (int)strlen(starfield_star_names[i].name))) {
                continue;
            }

            rdpq_text_printf(NULL, STARS_FONT_ID, screen.x, screen.y, "%s",
                             starfield_star_names[i].name);
        }

        for (int i = 0; i < STARFIELD_CONSTELLATION_NAME_COUNT; i++) {
            const struct star_screen screen = g_constellation_label_screen[i];

            if (!screen.visible) {
                continue;
            }
            if (label_rectangle_over_readout(screen.x, screen.y,
                                             (int)strlen(starfield_constellation_names[i].name))) {
                continue;
            }

            rdpq_text_printf(NULL, STARS_FONT_ID, screen.x, screen.y, "%s",
                             starfield_constellation_names[i].name);
        }
    }

    /* The body labels print in both label tiers that print any text -- all and
     * bodies-only -- at the body anchors' own cached placements, the same pass
     * the all-labels tier walks them with. */
    for (int i = 0; i < BODY_COUNT; i++) {
        const struct star_screen screen = g_body_label_screen[i];

        if (!screen.visible) {
            continue;
        }
        if (label_rectangle_over_readout(screen.x, screen.y,
                                         (int)strlen(g_bodies[i].label_text))) {
            continue;
        }

        rdpq_text_printf(NULL, STARS_FONT_ID, screen.x, screen.y, "%s",
                         g_bodies[i].label_text);
    }
}

/* The compass labels of docs/specs/N64P-11-prd.yaml EPIC-2 / US-4: the eight
 * horizon points -- N, NE, E, SE, S, SW, W and NW -- each printed with the
 * font STARS_FONT_ID main() registered, the same 8x8 debug mono the star and
 * body labels draw with, so the placements and the clearance maths N64P-6
 * pinned stay untouched (the PRD's Decision: the larger font is reserved for
 * the readout and the panel).  The name printed for a slot is the point
 * starfield_compass_direction's existing 45-degree buckets name for the
 * slot's own azimuth -- the index times 45 degrees, the same azimuth the
 * cached placement was built at -- so no second name table exists anywhere.
 *
 * The whole pass is skipped when the cached horizon reports not visible:
 * every compass point stands on the horizon, so a view that hides the
 * horizon -- straight up, or any view that leaves the great circle wholly
 * off the screen -- hides all eight labels with it, and nothing of the pass
 * runs (docs/specs/N64P-11-prd.yaml EPIC-2: "skipped wholly when the
 * horizon is not visible").
 *
 * The positions and the visible flags are read from g_compass_screen, the
 * cache view_cache_refresh keeps for the look direction of g_view, the same
 * way draw_labels reads its three anchor tables: this stage projects
 * nothing, does no trig and calls no placement entry point.  A label whose
 * placement starfield_compass_place reported not visible -- behind the view,
 * off the 320x240 screen, inside the reserved readout rectangle or past the
 * title-safe bounds, the cases the entry point folds into the flag, with x
 * and y at 0 -- is skipped and prints nothing, and over that the label's own
 * rectangle is checked against the reserved readout rectangle
 * (label_rectangle_over_readout), the clearance rule the label stage above
 * applies, and skipped when it reaches into it, so no compass text is ever
 * drawn over the frame-time readout.
 *
 * The stage sits between draw_bodies() and the frame-time readout printfs
 * (docs/specs/N64P-11-prd.yaml US-4), beside the label stage above: its
 * rdpq_text_printf calls are the frame's text work, inside the text stage's
 * tick window, and the readout is printed after them so the readout wins
 * any residual collision. */
static void draw_compass_labels(void)
{
    if (!g_horizon.visible) {
        return;
    }

    for (int i = 0; i < 8; i++) {
        const struct star_screen screen = g_compass_screen[i];
        const char *name;

        if (!screen.visible) {
            continue;
        }

        name = starfield_compass_direction(45.0f * (float)i);

        if (label_rectangle_over_readout(screen.x, screen.y, (int)strlen(name))) {
            continue;
        }

        rdpq_text_printf(NULL, STARS_FONT_ID, screen.x, screen.y, "%s", name);
    }
}

int main(void)
{
    /* Both debug channels: debug_init_usblog needs a USB cable on a dev cart,
     * which ares does not emulate, so the emulator channel is the one that
     * reaches ares' stdout.  debug.h declares debug_init_emulog;
     * debug_init_isviewer is only its deprecated alias for the same function,
     * so the current name is called directly. */
    debug_init_emulog();
    debug_init_usblog();

    /* The screen, the RDP and the font come first: catalog_load reports its
     * failures by drawing them, and drawing needs all three. */
    display_init(RESOLUTION_320x240, DEPTH_16_BPP, 2, GAMMA_NONE,
                 FILTERS_RESAMPLE);
    rdpq_init();
    rdpq_text_register_font(STARS_FONT_ID,
                            rdpq_font_load_builtin(FONT_BUILTIN_DEBUG_MONO));
    joypad_init();

    /* The zoom ladder rung the session opens at, written once here at boot into
     * g_view.fov_degrees (docs/specs/N64P-12-prd.yaml EPIC-1's ladder): the build
     * knob rom/Makefile names ZOOM_STEP, carried by the fallback above, through
     * starfield_fov_degrees -- the ladder's own lookup, which clamps an
     * out-of-range step onto the rung it is past -- so no rung of the ladder is
     * restated here and the boot rung is never a raw literal.  The default build
     * sits at rung 0, the widest rung, which is the fixed 90 x 67.5 degree view
     * the projection path already fell back to, so `make rom` builds the ROM it
     * always built and `make smoke ZOOM_STEP=4` opens the 10-degree rung; the
     * azimuth and the altitude above are untouched. */
    g_view.fov_degrees = starfield_fov_degrees(ZOOM_STEP);

    /* dfs_init returns DFS_ESUCCESS (0) and a negative status on failure
     * (/opt/libdragon-src/include/dragonfs.h); a catalog that cannot be mounted
     * is an error the screen has to report, not an ignored return value. */
    if (dfs_init(DFS_DEFAULT_LOCATION) != DFS_ESUCCESS) {
        fail("DragonFS did not mount", "the star catalog cannot be read");
    }

    /* The panel font of docs/specs/N64P-11-prd.yaml EPIC-3's font loading
     * contract: rdpq_font_load off the rom:/ path rdpq_text.h documents, into
     * the STARS_PANEL_FONT_ID slot beside the debug font's.  The load sits here,
     * behind the mount above and not beside the debug registration ahead of it,
     * because dfs_init is what attaches the "rom:/" prefix the path resolves
     * through (/opt/libdragon-src/src/dragonfs.c): a load before the mount
     * cannot find the file at all.  A load that returns NULL stops the ROM here
     * through fail() -- the same named-message stop the stars.bin loader uses,
     * drawn with the debug font registered above -- rather than falling back to
     * it: the readout box and the title-safe bounds are derived from this font's
     * metrics, so text drawn with the debug font in its place would overflow a
     * box sized for a font that never loaded. */
    const rdpq_font_t *panel_font = rdpq_font_load("rom:/DejaVuSansMono.font64");
    if (panel_font == NULL) {
        fail("panel font did not load",
             "rom:/DejaVuSansMono.font64 could not be read from the ROM");
    }
    rdpq_text_register_font(STARS_PANEL_FONT_ID, panel_font);

    /* The panel font's glyph advance and height, read once here at boot into
     * the two statics above and never per frame: the readout box and the
     * title-safe bounds EPIC-3 / US-6 derive are the real font's, not the
     * 6 x 8 debug-font constants.  The reference glyph is the digit zero, the
     * glyph the readout prints most; a font that loaded but carries no metrics
     * for it is as broken for this purpose as one that did not load, and says
     * so through the same fail() stop. */
    rdpq_font_gmetrics_t panel_metrics;
    if (!rdpq_font_get_glyph_metrics(panel_font, '0', &panel_metrics)) {
        fail("panel font has no digit glyph",
             "the loaded font carries no metrics for the reference glyph '0'");
    }
    g_panel_glyph_advance_px = panel_metrics.xadvance;
    g_panel_glyph_height_px = (float)(panel_metrics.y1 - panel_metrics.y0);

    /* The two always-on readout positions of docs/specs/N64P-11-prd.yaml
     * US-6, derived and never laid out by hand: x is the title-safe margin the
     * header names, the first baseline is that margin plus one loaded glyph
     * height -- the glyph rectangle's top flush with the safe bound's top, rdpq
     * text printf taking y as the baseline -- and the second is one glyph height
     * below the first, the line pitch the bbox height states.  The pair is then
     * verified here, once at boot, through starfield_text_inside_bounds against
     * the widest line either format prints (READOUT_INSTANT_MAX_CHARS /
     * READOUT_FRAME_MAX_CHARS above): a font whose metrics would put a line out
     * of the title-safe area stops the ROM through fail() here rather than draw
     * the readout clipped or off the safe bound every frame. */
    const float readout_x = STARFIELD_TITLE_SAFE_MARGIN_X;
    const float readout_instant_y =
        STARFIELD_TITLE_SAFE_MARGIN_Y + g_panel_glyph_height_px;
    const float readout_frame_y = readout_instant_y + g_panel_glyph_height_px;
    if (!starfield_text_inside_bounds(readout_x, readout_instant_y,
                                      READOUT_INSTANT_MAX_CHARS,
                                      g_panel_glyph_advance_px,
                                      g_panel_glyph_height_px)
        || !starfield_text_inside_bounds(readout_x, readout_frame_y,
                                         READOUT_FRAME_MAX_CHARS,
                                         g_panel_glyph_advance_px,
                                         g_panel_glyph_height_px)) {
        fail("readout outside the title-safe bounds",
             "the derived readout baselines cannot hold the widest lines inside "
             "the title-safe area at the loaded font's metrics");
    }

    /* The info panel's two baseline positions (docs/specs/N64P-11-prd.yaml
     * EPIC-4 / US-8), derived the same way and never laid out by hand: the
     * column is the readout's, and the first baseline is the reserved readout
     * rectangle's bottom bound plus one loaded glyph height -- the glyph
     * rectangle's top flush with the bound the label clearance rule keeps
     * label text off, so the panel's rectangle starts at STARFIELD_LABEL_
     * RESERVED_MAX_Y and never reaches into the band the two readouts own --
     * and the second is one glyph height below the first, the same line pitch
     * the readout pair stacks at.  The band the panel then prints in is the
     * one below the readouts and above the compass label band: the view's
     * altitude is kept within [0, 90], so the horizon's image sits at or below
     * the screen's middle row and every compass label's rectangle starts a
     * debug glyph height above it, rows this panel never reaches.  The pair is
     * verified here, once at boot, through starfield_text_inside_bounds
     * against the widest line either format prints (PANEL_MS_MAX_CHARS /
     * PANEL_DIR_MAX_CHARS above): a font whose metrics would put a panel line
     * out of the title-safe area stops the ROM through fail() here rather than
     * draw the panel clipped or off the safe bound every frame it is shown. */
    const float panel_ms_y =
        STARFIELD_LABEL_RESERVED_MAX_Y + g_panel_glyph_height_px;
    const float panel_dir_y = panel_ms_y + g_panel_glyph_height_px;
    if (!starfield_text_inside_bounds(readout_x, panel_ms_y,
                                      PANEL_MS_MAX_CHARS,
                                      g_panel_glyph_advance_px,
                                      g_panel_glyph_height_px)
        || !starfield_text_inside_bounds(readout_x, panel_dir_y,
                                         PANEL_DIR_MAX_CHARS,
                                         g_panel_glyph_advance_px,
                                         g_panel_glyph_height_px)) {
        fail("panel outside the title-safe bounds",
             "the derived panel baselines cannot hold the widest lines inside "
             "the title-safe area at the loaded font's metrics");
    }

    catalog_load();
    debugf("%s: records=%d\n", STAGE_LOG_CATALOG, g_star_count);
    constellation_load();

    /* The time source, resolved once before the night is computed: rtc_init and
     * the clock reading decide whether g_time is built here from the RTC or,
     * in sky_precompute's fixed-source branch, from the SKY_* defines, and the
     * readout line the frame loop prints carries whatever this resolved. */
    time_source_boot();

    /* The smoke scene the build selected, applied once here -- after the time
     * source resolved and before the night is computed -- so the opening view,
     * label tier and applied instant are the scene's own before the first frame
     * (docs/specs/N64P-17-prd.yaml EPIC-1). */
    smoke_scene_apply();

    /* The DE421 JD bounds, computed once at boot from skytime_jd_from_utc
     * (docs/specs/N64P-8-prd.yaml's US-1: "the DE421 JD bounds come from
     * skytime_jd_from_utc once at boot"): the 1900-01-01 and 2050-01-01
     * midnights the library calendar's RANGE fixes -- the years
     * SKY_RTC_YEAR_MIN and SKY_RTC_YEAR_MAX name -- are the window
     * skytime_advance_jd clamps the speed ladder's per-frame advance into, so
     * the bounds are the calendar's own entry points' answer and never a pair
     * of literals restated here.  The advance that reads them lands with the
     * running clock. */
    g_de421_min_jd = skytime_jd_from_utc(SKY_RTC_YEAR_MIN, 1, 1, 0, 0, 0); /* double: JD spacing at 2.4e6 */
    g_de421_max_jd = skytime_jd_from_utc(SKY_RTC_YEAR_MAX, 1, 1, 0, 0, 0); /* double: JD spacing at 2.4e6 */

    /* The pole axis of the per-frame star rotation, built once here from the
     * observer latitude (docs/specs/N64P-8-prd.yaml EPIC-2's Decision: the
     * north celestial pole axis "fixed at altitude = observer latitude,
     * azimuth north"): starfield_unit_vector of (latitude, 0) writes exactly
     * that direction in the site frame -- the same star render path a star's
     * vector is built with -- and the frame loop reads it unchanged every
     * frame, so the axis is neither hand-computed from sin/cos components
     * nor rebuilt while the night runs. */
    starfield_unit_vector(SKY_OBSERVER_BEACON.latitude_degrees, 0.0f, &g_pole_axis);

    /* The night is computed by the one recompute chain: the five stages in
     * their order above, each stage's log line riding on the stage it
     * reports.  The frame loop runs the same chain again -- and only again --
     * behind the dirty flag the counter-gated clock poll sets, so the startup
     * path and the recompute path can never drift into two copies of the
     * stages (docs/specs/N64P-7-prd.yaml EPIC-4). */
    sky_recompute_chain();

    /* Only the first frame is logged: the counts above say what startup found,
     * and one delta time says whether the frame loop runs at all.  Logging every
     * frame would bury both in a stream of lines. */
    int first_frame = 1;

    /* The once-per-second window is anchored here, at the entry to the frame loop,
     * rather than left counting from boot.  Startup is where the catalog is read, the
     * sky is precessed, and docs/specs/N64P-5-prd.yaml puts the precession of every
     * constellation endpoint; a window that starts at boot lets that startup work make
     * the very first frame a measurement frame, and the log then puts the first frame's
     * own startup line between the stage timing lines -- and the pan lines printed on
     * them -- that the gates read as one consecutive run. */
    g_tick_last_timing_log = TICKS_READ();

    while (1) {
        surface_t *surface = display_get();
        joypad_inputs_t inputs;
        joypad_buttons_t pressed;
        float delta_time;
        float stick_azimuth;
        float stick_altitude;
        uint32_t frame_tick;
        uint32_t proj_tick;
        uint32_t cpu_end_tick;
        uint32_t text_tick;
        uint32_t twilight_tick;
        int measure;
        uint8_t background_rgb[3];

        joypad_poll();
        inputs = joypad_get_inputs(JOYPAD_PORT_1);

        /* C-down toggles the stick figures on and off.  The button reading is the
         * transition one -- joypad.h:563 declares joypad_get_buttons_pressed as the
         * buttons that went from released to pressed during this frame -- so one press
         * flips g_lines_on once and a button held through several frames flips it once,
         * because the later frames report the button as held rather than as pressed.
         * That is why no previous-button static is kept here: the transition API already
         * is the edge detector, and a hand-rolled copy of it would be a second state to
         * keep in step with joypad_poll (docs/specs/N64P-5-prd.yaml's Decision).
         *
         * The stick axes above stay untouched: panning the sky is not a way to hide the
         * lines, so the toggle lives in a button branch of its own.
         *
         * Both C branches below are inert while the set-time screen is open
         * (docs/specs/N64P-7-prd.yaml US-3: the drawn sky is unchanged while the
         * screen is open): these are the frame loop's only writers of the drawn
         * sky's toggles -- the lines flag and the view cache behind it, and the
         * label tier -- so a press over the edit must change nothing the visitor
         * can see of the sky still drawn behind the screen. */
        pressed = joypad_get_buttons_pressed(JOYPAD_PORT_1);
        if (pressed.c_down) {
            if (g_ui_mode != UI_MODE_SET_TIME) {
                g_lines_on = !g_lines_on;

                /* The line stage projects from the view cache only while the lines are on,
                 * so the frame that turns them on has to be allowed to rebuild it: the stamp
                 * may still name the look direction the cache holds, while the segment half of
                 * that cache has been left alone for every frame the lines were hidden. */
                g_view_cache_valid = 0;
            }
        }

        /* C-up cycles the label tier: all labels, the seven bodies with text
         * labels, none, then back to all.  The same pressed-edge reading as the
         * C-down branch above -- the same joypad_get_buttons_pressed snapshot,
         * so one press advances exactly one tier and a button held through
         * several frames advances once, because the later frames report the
         * button as held rather than as pressed -- and the three-state modulo
         * is what wraps the none tier back to all.  The branch writes this flag
         * alone: the tier never touches g_lines_on, the view cache or the stick
         * pan, which is what keeps the two toggles independent
         * (docs/specs/N64P-6-prd.yaml's Decision).  The same set-time guard as
         * the C-down branch above keeps the tier still while the set-time screen
         * is open (docs/specs/N64P-7-prd.yaml US-3). */
        if (pressed.c_up) {
            if (g_ui_mode != UI_MODE_SET_TIME) {
                g_label_tier = (g_label_tier + 1) % LABEL_TIER_COUNT;
            }
        }

        /* Start opens and closes the set-time screen (docs/specs/N64P-7-prd.yaml
         * EPIC-2 / US-3).  The same pressed-edge reading as the C-down and C-up
         * branches above -- the same joypad_get_buttons_pressed snapshot, so one
         * press opens or closes the screen exactly once and a button held
         * through several frames does it once, because the later frames report
         * the button as held rather than as pressed.  Opening seeds the editor
         * from the applied reading and the session offset; closing applies the
         * edit, builds the instant through the library's JD entry points, moves
         * the sky stamp and sets the dirty flag, and the recompute gate below
         * runs the chain exactly once in this same frame.  The tonight mode
         * belongs to the Z branch below, so Start in that mode does nothing
         * here. */
        if (pressed.start) {
            if (g_ui_mode == UI_MODE_SKY) {
                set_time_open();
            } else if (g_ui_mode == UI_MODE_SET_TIME) {
                set_time_close();
            }
        }

        /* Z opens and closes the tonight panel (docs/specs/N64P-7-prd.yaml
         * EPIC-3 / US-5).  The same pressed-edge reading as every branch
         * above -- the same joypad_get_buttons_pressed snapshot, so one press
         * opens or closes the panel exactly once and a button held through
         * several frames does it once, because the later frames report the
         * button as held rather than as pressed.  Opening gathers the list
         * once through tonight_open and moves no sky state: the star field
         * keeps drawing behind the panel, and the stamp, the dirty flag and
         * g_view are untouched, so the toggle disturbs nothing but the mode.
         * In the set-time mode Z does nothing: the two screens are exclusive,
         * as Start is in the tonight mode. */
        if (pressed.z) {
            if (g_ui_mode == UI_MODE_SKY) {
                tonight_open();
            } else if (g_ui_mode == UI_MODE_TONIGHT) {
                tonight_close();
            }
        }

        /* A aims the view at the panel's selection (the same spec's US-5):
         * the selected entry's altitude and azimuth go into g_view through
         * starfield_view_aim -- the render layer's aim helper, which keeps
         * the same view ranges the stick pan keeps -- and the view cache is
         * invalidated so this frame's view_cache_refresh re-projects the
         * field centred on the entry.  A view-only action like the stick pan:
         * it never writes the sky stamp or the dirty flag and never triggers
         * a recompute (the PRD's US-6), and it acts only while the panel is
         * open, the mode the selection lives in, on a list that holds a row
         * to aim at -- tonight_fit_cursor keeps the cursor inside that list,
         * so the entry read here is always one the builder gathered. */
        if (pressed.a) {
            if (g_ui_mode == UI_MODE_TONIGHT && g_tonight_list.count > 0) {
                const struct star_tonight_entry *entry =
                    &g_tonight_list.entries[g_tonight_cursor];

                starfield_view_aim(entry->altitude_degrees,
                                   entry->azimuth_degrees, &g_view);
                g_view_cache_valid = 0;
            }
        }

        /* C-left and C-right step the field of view one rung of the zoom ladder
         * (docs/specs/N64P-12-prd.yaml EPIC-2 / US-2): C-left zooms in one rung
         * (+1, toward the narrower rungs) and C-right zooms out one rung (-1),
         * on the same pressed-edge snapshot every branch above reads -- one press
         * is one rung and a button held through several frames steps once,
         * because the later frames report the button as held rather than as
         * pressed.  The step is the render layer's own starfield_zoom
         * (src/render/starfield.h): it moves g_view.fov_degrees one rung through
         * the ladder table, clamps silently at both ends and returns 1 only when
         * the rung actually changed -- so a press at rung 0 or rung 4 is a no-op
         * that leaves g_view_cache_valid alone and the cache keeps serving the
         * frame.  A real step invalidates the cache and nothing else: this
         * frame's view_cache_refresh sees the fov_degrees comparison against the
         * stamp fail and rebuilds every cached table -- stars, bodies, segments,
         * horizon and compass -- through the one basis, the single-stamp rule
         * docs/specs/N64P-12-prd.yaml EPIC-2 names.  The branches write no
         * toggle and no sky state: not g_lines_on, not the label tier, not the
         * sky stamp or the dirty flag -- zoom moves the view, never the sky --
         * and they wear the same UI_MODE_SKY guard as the L/R and D-down
         * branches below, so the set-time screen and the tonight panel are
         * unaffected by the C buttons. */
        if (pressed.c_left) {
            if (g_ui_mode == UI_MODE_SKY) {
                if (starfield_zoom(&g_view, +1)) {
                    g_view_cache_valid = 0;
                }
            }
        }

        if (pressed.c_right) {
            if (g_ui_mode == UI_MODE_SKY) {
                if (starfield_zoom(&g_view, -1)) {
                    g_view_cache_valid = 0;
                }
            }
        }

        /* The R/L shoulder-button time-speed ladder (docs/specs/N64P-8-prd.yaml
         * EPIC-1 / US-1), on the same pressed-edge snapshot as every branch
         * above -- the same joypad_get_buttons_pressed read, so one press is
         * one rung and a button held through several frames steps once,
         * because the later frames report the button as held rather than as
         * pressed.  The whole branch is inert outside the pannable night:
         * the set-time screen and the tonight panel ignore the controls
         * (the PRD's Q01c), the same guard the Start and Z branches wear.
         *
         * Both bits in the same snapshot are the reset and never also a step:
         * live_time_reset returns the ladder to the live-time rung, re-reads
         * the boot source and resumes the clock poll.  Exactly one bit is a
         * step on the ladder through the library's own clamped step -- R
         * steps up a rung (+1), L steps down (-1), and the step clamps into
         * [0, 3], so time never runs backward and L only ever lowers the
         * speed magnitude (the PRD's Q01a): no rung is negative and the
         * ladder's rungs are skytime_speed_steps in src/sky/time.c -- the
         * readout prints the rung's tag out of that table and the step
         * branches hold only its index.  Every single-bit
         * step -- any manual step, up or down -- also marks the scrubbed
         * flag, so the clock poll's suspension (docs/specs/N64P-8-prd.yaml's
         * Decision) holds from the first rung the session moves under manual
         * control and the poll can never fight a scrubbed instant, even after
         * L walks the ladder back to the live rung: only the L+R reset, which
         * clears the flag, hands the session back to the live source. */
        if (pressed.l || pressed.r) {
            if (g_ui_mode == UI_MODE_SKY) {
                if (pressed.l && pressed.r) {
                    live_time_reset();
                } else if (pressed.r) {
                    g_time_speed_index = skytime_speed_index_step(g_time_speed_index, 1);
                    g_scrubbed = 1;
                } else {
                    g_time_speed_index = skytime_speed_index_step(g_time_speed_index, -1);
                    g_scrubbed = 1;
                }
            }
        }

        /* D-down toggles the info panel over the pannable night (docs/specs/
         * N64P-11-prd.yaml EPIC-4 / US-7).  The same pressed-edge snapshot as
         * every branch above -- the same joypad_get_buttons_pressed read, so one
         * press is one toggle and a button held through several frames toggles
         * once, because the later frames report the button as held rather than as
         * pressed; reading the held variants instead would flicker the panel every
         * frame of the hold.  The branch acts only in UI_MODE_SKY: the set-time
         * screen and the tonight panel keep the D-pad for the field step and the
         * cursor walk in their own blocks below, and D-down is clash-free precisely
         * because it is free in UI_MODE_SKY -- C-down, C-up, Start, Z, A and L/R
         * are already assigned, so the panel took the one direction left rather
         * than stealing a control that had a job. */
        if (pressed.d_down) {
            if (g_ui_mode == UI_MODE_SKY) {
                g_panel_on = !g_panel_on;
            }
        }

        /* The D-pad edits the field under the cursor while the set-time screen
         * is open (docs/specs/N64P-7-prd.yaml EPIC-2): left and right move the
         * cursor across the six fields and wrap, up and down move the field by
         * one whole step through the library's wrap helpers.  The same
         * pressed-edge snapshot as every branch above, so one press is one step
         * and a held button does not run the editor away.  Nothing here edits
         * while the screen is closed: the D-pad belongs to the editor alone. */
        if (g_ui_mode == UI_MODE_SET_TIME) {
            if (pressed.d_left) {
                g_set_time_cursor =
                    (g_set_time_cursor + SET_TIME_FIELD_COUNT - 1)
                    % SET_TIME_FIELD_COUNT;
            }
            if (pressed.d_right) {
                g_set_time_cursor = (g_set_time_cursor + 1) % SET_TIME_FIELD_COUNT;
            }
            if (pressed.d_up) {
                set_time_step_field(1);
            }
            if (pressed.d_down) {
                set_time_step_field(-1);
            }
        }

        /* The D-pad moves the tonight list's cursor while the panel is open
         * (docs/specs/N64P-7-prd.yaml EPIC-3): up and down walk the list one
         * row per press on the same pressed-edge snapshot as every branch
         * above, so a held button does not run the cursor away, and
         * tonight_fit_cursor clamps the cursor at the list's ends and pages
         * the window when the list runs longer than the visible rows, so the
         * cursor is always a row the panel shows marked.  Nothing here edits
         * while the panel is shut: the D-pad belongs to the set-time editor
         * and the tonight cursor in their own modes, and never both. */
        if (g_ui_mode == UI_MODE_TONIGHT) {
            if (pressed.d_up) {
                g_tonight_cursor--;
                tonight_fit_cursor();
            }
            if (pressed.d_down) {
                g_tonight_cursor++;
                tonight_fit_cursor();
            }
        }

        /* The clock poll and the recompute gate (docs/specs/N64P-7-prd.yaml
         * EPIC-4 / US-6): sky_clock_poll reads the clock at most once every
         * SKY_CLOCK_POLL_FRAMES frames and sets the flag only when the
         * reading's whole minute differs from the sky stamp -- the set-time
         * screen's apply sets the same flag when it closes (EPIC-2).  The poll
         * is paused while the set-time screen is open, so no reading can apply
         * over the edit and the sky is not recomputed while the screen is open
         * (the PRD's US-3: the drawn sky is unchanged while it is open).
         * When the flag is set, the one chain runs exactly once (an idle frame
         * reaches no sky_time_build and no body entry point through it), the
         * tonight list is rebuilt while the panel is open and the panel's
         * cursor and page are fitted to the rebuilt count, the flag is
         * cleared, and the view cache is invalidated so the view_cache_refresh
         * below rebuilds the screen tables from the new vectors in this same
         * frame.
         * The stick pan and the toggles above are view-only actions: they
         * refresh the view cache and never write this flag. */
        if (g_ui_mode != UI_MODE_SET_TIME) {
            sky_clock_poll();
        }
        if (g_sky_dirty) {
            sky_recompute_chain();
            if (g_tonight_panel_open) {
                starfield_tonight_build(&g_time, &SKY_OBSERVER_BEACON,
                                        &g_tonight_list);
            }
            /* The rebuild can shrink the list under a cursor that stood near
             * its end, so the panel's cursor and page are pulled back inside
             * the new count here -- the one place the list changes while the
             * panel is open -- and an idle frame reaches neither the build
             * above nor this fit, both behind the flag. */
            tonight_fit_cursor();
            g_sky_dirty = 0;
            g_view_cache_valid = 0;
        }

        /* The frame's own time, for both the pan and the readout.  This is a
         * libdragon preview API: rom/Makefile gets it because n64.mk:8 defaults
         * LIBDRAGON_PREVIEW to 2, which is the value that declares it usable
         * rather than deprecated. */
        delta_time = display_get_delta_time();

        /* The running clock (docs/specs/N64P-8-prd.yaml's EPIC-1 / US-1):
         * while the speed ladder is above the live-time rung, advance the
         * applied instant by the rung's speed times this frame's delta_time
         * through sky_time_run_advance -- clamped at the DE421 bounds, so a
         * stuck instant advances nothing and the ladder stays selectable --
         * and mark the sky dirty through the EPIC-2 15-frame throttle every
         * time the instant moved, which the recompute gate above turns into
         * the chain at 4 Hz; the flag a later frame consumes costs one frame
         * of lag the cadence already accepts.  The advance is paused while
         * the set-time screen is open, the same pause the clock poll above
         * wears: the drawn sky is unchanged while the screen is open (the
         * PRD's US-3), and an advancing instant would recompute the sky
         * behind it.  In the tonight mode the advance keeps running, as the
         * poll does, so the panel's list rebuilds at the newer instant on
         * the recompute. */
        if (g_ui_mode != UI_MODE_SET_TIME) {
            sky_time_run_advance(delta_time);
        }

        /* The frame's start tick, and the once-per-second decision made from it
         * before any of the frame's own work: see the rate-limiting comment above
         * the statics. */
        frame_tick = TICKS_READ();
        measure = TICKS_SINCE(g_tick_last_timing_log) >= TICKS_PER_SECOND;

        /* This frame's added-work accumulator starts empty ahead of the first
         * window (docs/specs/N64P-8-prd.yaml EPIC-2 / US-2): the four windows
         * this ticket's addition pays for -- the running rotation and projection
         * pass, the per-star fade scaling, the twilight colour and the moon
         * phase strips -- sum their tick distances into g_ticks_added from
         * inside the stages that run them, and the measurement frame reports the
         * sum as the line's added_ticks field. */
        g_ticks_added = 0;

        /* One statement per axis, azimuth first: the simulated pan names its axis by the
         * parity of the calls stick_delta_degrees has already made, and two calls packed
         * into one call's argument list are unsequenced, so which of them was first -- and
         * therefore which axis it stepped -- would be up to the compiler.  The pan is
         * frozen while the set-time screen is open (docs/specs/N64P-7-prd.yaml US-3: the
         * drawn sky is unchanged while it is open, and a pan moves the drawn sky): the
         * axes still read -- they stay the frame's stick source -- but they move nothing,
         * and the view stays where the screen opened it on. */
        stick_azimuth = 0.0f;
        stick_altitude = 0.0f;
        if (g_ui_mode != UI_MODE_SET_TIME) {
            stick_azimuth = stick_delta_degrees(inputs.stick_x, delta_time);
            stick_altitude = stick_delta_degrees(inputs.stick_y, delta_time);
        }
        starfield_apply_view(stick_azimuth, stick_altitude, &g_view);

         /* The frame's projection stage: move the look direction, then let the view
          * cache decide whether this frame has to see the field through a new look
           * direction at all.  When it does, view_cache_refresh rebuilds g_basis from
           * g_view once and re-projects every kept star and every loaded segment through
           * it -- the frame's only view maths, and the reason the frame loop does no trig
           * per star or per segment (docs/specs/N64P-9-prd.yaml "Steady-state per-star
           * work", docs/specs/N64P-5-prd.yaml's rule that the segment table is rebuilt
           * only when the cached view is stale).  While the speed ladder runs the same
           * stage also invalidates the cache and turns the kept star vectors by the
           * sidereal angle accrued since the freeze before projecting them
           * (docs/specs/N64P-8-prd.yaml EPIC-2), still with no star position entry
           * point in the frame.  When the look
           * direction is the one the cache already holds and time is at the live rung,
           * it returns having read two
           * floats, and this frame projects nothing. */
        view_cache_refresh();

        /* The projection stage ends here: what precedes this read is the look
         * direction and the projection (or the reuse) of the field, and what follows
         * is the drawing of it. */
        proj_tick = TICKS_READ();
        g_ticks_proj = TICKS_DISTANCE(frame_tick, proj_tick);

        /* The pattern savedoodle.c draws, with the twilight background of
         * docs/specs/N64P-8-prd.yaml's EPIC-3 in place of the opaque-black clear:
         * attach the surface, clear it with the background colour the latest
         * recomputed sun altitude walks the five rungs of starfield_twilight_rgb
         * to -- the altitude sky_phase_state_refresh records at every recompute,
         * never a per-frame sun call, and pure black at the night rung, so the
         * fixed deep-night smoke frame's background is unchanged -- then the stick
         * figures as thin quads in the standard
         * mode with the flat combiner, the horizon's dark ground fill and its own
         * line quad in the same band, fill-mode rectangles for the stars and the
         * bodies, the label text, the compass labels, then hand the surface to
         * the VI.  The lines come
         * first so the stars overwrite the crossings (docs/specs/N64P-5-prd.yaml's
         * US-4 ordering), the horizon stage follows them and precedes fill mode --
         * its ground fill covers the frame area below the cached line before the
         * line quad is queued over it, so no star drawn after fill mode is ever
         * covered by the ground (docs/specs/N64P-11-prd.yaml EPIC-1) -- and fill
         * mode is re-entered before the stars rather than left
         * over from the previous frame's text pass.  The bodies are marked after the
         * stars and before the readout (docs/specs/N64P-6-prd.yaml US-2's decision),
         * so the text is never covered by a marker, and the labels are printed after
         * the bodies and before the readout (the same spec's US-6 decision), so the
         * readout is never covered by a label.  The constellation line stage is the
         * one the C-down toggle switches: with g_lines_on 0 the frame queues no
         * constellation triangle, so standard mode is still entered -- it is the mode
         * the frame is written for, and skipping it for one stage would make the draw
         * order depend on the toggle.  The horizon stage is not behind the toggle: it
         * gates on the cached horizon's own visible flag and draws in either toggle
         * state (docs/specs/N64P-11-prd.yaml EPIC-1). */
        /* The clear colour is recomputed from the recorded sun altitude every
         * frame -- starfield_twilight_rgb clamps the altitude into the rung band
         * and answers a NaN with the night colour, so no altitude the recompute
         * chain can record escapes into a fill channel -- and the fill itself is
         * rdpq's explicit clear to that colour, inside the draw stage's tick
         * window like the clear it replaces. */
        /* The added-work window around the twilight colour (docs/specs/
         * N64P-8-prd.yaml EPIC-3): the ramp call is the whole of the colour's
         * per-frame cost, so the window is the two ticks around it, summed into
         * the frame's accumulator. */
        twilight_tick = TICKS_READ();
        starfield_twilight_rgb(g_sun_altitude_degrees, background_rgb);
        g_ticks_added += TICKS_SINCE(twilight_tick);
        rdpq_attach(surface, NULL);
        rdpq_clear(RGBA32(background_rgb[0], background_rgb[1],
                          background_rgb[2], 255));
        rdpq_set_mode_standard();
        if (g_lines_on) {
            draw_constellations();
        }
        draw_horizon();
        rdpq_set_mode_fill(RGBA32(0, 0, 0, 255));
        draw_stars();
        draw_bodies();

        /* The CPU stage ends right here: what precedes this read is what the R4300
         * executed for this frame, while the display list the draw stages queued is
         * still running on the RSP and RDP behind it. */
        cpu_end_tick = TICKS_READ();
        g_ticks_cpu = TICKS_DISTANCE(frame_tick, cpu_end_tick);

        /* Only the measurement frame asks the RSP to drain its queue, so the rdp
         * stage can be timed at all; every other frame keeps queueing while the
         * RDP draws, which is what the frame loop is for. */
        if (measure) {
            rspq_wait();
            g_ticks_rdp = TICKS_SINCE(cpu_end_tick);
        }

        /* The text stage: the label printfs, the applied-instant readout and
         * the frame-time readout, in that order, so the readout is the last
         * text written and wins any residual collision with a label
         * (docs/specs/N64P-6-prd.yaml US-6's decision).  Both readout lines are
         * the panel font's, at the baselines main() derived from the title-safe
         * margins and the loaded glyph height and verified there through
         * starfield_text_inside_bounds (docs/specs/N64P-11-prd.yaml US-6): the
         * applied instant's date, time and offset on the first line, the
         * frame-time reading on the second, the date and time the applied
         * instant's civil reading, g_readout_local, which sky_local_time_from_jd
         * fills from g_time.jd and the session offset and readout_local_refresh
         * keeps current wherever the instant changes -- the boot resolution,
         * the fixed-source build, the running clock's advance (a clamped instant
         * keeping the fields of the bound it stuck at), the clock poll and the
         * set-time apply.  Decision (N64P-11-10): the title-safe area is
         * 288 - 32 = 256 px wide, 25 characters at the loaded font's 10 px
         * advance, and the one line docs/specs/N64P-7-prd.yaml US-1 and
         * docs/specs/N64P-8-prd.yaml EPIC-1 / US-1 named -- source, date, time,
         * offset, DST state and speed tag -- prints 33 characters and more, so
          * it cannot lie inside those bounds at any position: the screen line
          * keeps the applied instant's date, time and offset, and the source
          * name, the DST state, the speed tag and the units -- the offset's
          * hour mark and the frame line's ms -- stay where they were printed
          * before the move -- the boot's "stage: time source" line, the
          * set-time screen's own fields and README's frame-time section --
          * because the panel charset is uppercase-only
          * (data/fonts/panel-charset.txt, gated by tests/test_font_data.py)
          * and rdpq_text_printf skips a glyph the font does not carry, and
          * because the unit ink does not fit the smoke ceiling: with the units
          * on the line the simulated-pan gate's view measures 0.1009 against
          * the 0.10 one.  The date and time stay the one
         * line, with no second text block and no growth down into the band the
         * set-time screen and the tonight panel print in.  The reserved readout
         * rectangle src/render/starfield.h's STARFIELD_LABEL_RESERVED_MAX_X /
         * _MAX_Y bounds pin moved with the readouts (the PRD's data_model
         * Decision), the band the label stage's collision rule keeps label text
         * off.  The set-time screen prints between the labels and the readouts
         * while it is open (docs/specs/N64P-7-prd.yaml EPIC-2), below the
         * reserved rectangle's new band, so the readouts stay the last text
         * written and the applied instant stays readable beside the edit.  The
         * tonight panel prints in the same place while it is open (EPIC-3 /
         * US-5), in the same band below the readouts: the gathered list's rows,
         * the cursor marker on the selected row, or the empty list's reason in
         * its place, so the panel is never blank and the readouts still win any
         * residual collision.  The compass labels print beside the label stage
         * -- after it and before the screens and the readouts -- the same pass
         * the horizon's own labels are (docs/specs/N64P-11-prd.yaml EPIC-2 /
         * US-4), so the readout is still the last text written. */
        text_tick = TICKS_READ();
        draw_labels();
        draw_compass_labels();

        /* The info panel (docs/specs/N64P-11-prd.yaml EPIC-4 / US-8): the two
         * lines the D-down toggle reveals, printed with the panel font just
         * below the readouts and gated on g_panel_on alone -- the state the
         * toggle flips and nothing else -- so the default picture, which
         * presses no button, shows no panel text at all.  The frame-time line
         * carries the frame's total stage window through TICKS_TO_MS, the
         * tick-to-milliseconds the stage log's total_ms and README's
         * frame-time table use, cast to the float the existing "%.1f" format
         * takes: no new clock or timing API and no per-frame maths beyond that
         * cast, the stage windows being the panel's only timing source, and the
         * window the static holds is the most recent frame's -- the same value
         * the stage log prints.  The format carries no unit mark because the
         * panel charset is uppercase-only and rdpq_text_printf skips a glyph
         * the font does not carry, so the "ms" the old debug-font frame line
         * carried would print as a hole where the unit was (the N64P-11-10
         * Decision keeps the units off every panel-font line).  The direction
         * line is the render layer's formatter's -- starfield_view_readout of
         * g_view, the same struct the stick pan and the tonight aim write --
         * written into a stack buffer the formatter's own size contract guards
         * and printed as one string: the ticket's 'S 180 / 30' form, host-tested
         * at exact-string equality in the render harness rather than formatted
         * only here.  Both rectangles start at the reserved readout rectangle's
         * bottom bound and stay above the compass label band -- the placement
         * main() derived from the loaded metrics and verified at boot through
         * starfield_text_inside_bounds.  The block sits after the compass pass
         * and before the two screens and the readouts, so the screens' opaque
         * panels cover the panel's text while either is open instead of the two
         * texts fighting over the rows, and the readout stays the last text
         * written. */
        if (g_panel_on) {
            char direction[STARFIELD_READOUT_MAX_BYTES];

            starfield_view_readout(&g_view, direction, sizeof(direction));
            rdpq_text_printf(NULL, STARS_PANEL_FONT_ID, (int)readout_x,
                             (int)panel_ms_y, "%.1f",
                             (float)TICKS_TO_MS(g_ticks_total));
            rdpq_text_printf(NULL, STARS_PANEL_FONT_ID, (int)readout_x,
                             (int)panel_dir_y, "%s", direction);
        }

        if (g_ui_mode == UI_MODE_SET_TIME) {
            draw_set_time_screen();
        }
        if (g_ui_mode == UI_MODE_TONIGHT) {
            draw_tonight_panel();
        }
        rdpq_text_printf(NULL, STARS_PANEL_FONT_ID, (int)readout_x,
                         (int)readout_instant_y,
                         "%04d-%02d-%02d %02d:%02d %+.0f",
                         g_readout_local.year, g_readout_local.month,
                         g_readout_local.day, g_readout_local.hour,
                         g_readout_local.minute, g_applied_offset_hours);
        rdpq_text_printf(NULL, STARS_PANEL_FONT_ID, (int)readout_x,
                         (int)readout_frame_y, "%.1f",
                         delta_time * 1000.0f);
        g_ticks_text = TICKS_SINCE(text_tick);

        rdpq_detach_show();
        g_ticks_total = TICKS_SINCE(frame_tick);

        if (measure) {
            debugf(STAGE_LOG_TIMING_FORMAT, STAGE_LOG_TIMING, g_ticks_cpu,
                   TICKS_TO_MS(g_ticks_cpu), g_ticks_proj, TICKS_TO_MS(g_ticks_proj),
                   g_ticks_rdp, TICKS_TO_MS(g_ticks_rdp), g_ticks_text,
                   TICKS_TO_MS(g_ticks_text), g_ticks_total,
                   TICKS_TO_MS(g_ticks_total), delta_time * 1000.0f,
                   g_ticks_added, TICKS_TO_MS(g_ticks_added));
            g_tick_last_timing_log = frame_tick;
#if SIMULATED_PAN_FRAMES > 0
            sim_pan_log();
#endif
        }

        if (first_frame) {
            first_frame = 0;
            debugf("%s: delta_ms=%.3f stars=%d\n", STAGE_LOG_FIRST_FRAME,
                   delta_time * 1000.0f, g_sky_star_count);
        }
    }

    return 0;
}
