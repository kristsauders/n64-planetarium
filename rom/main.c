/* rom/main.c -- the console program of "Star Field" (docs/PLAN.md step 4).
 *
 * One fixed night, one pannable window onto it:
 *
 *   1. Load the packed catalog that tools/pack_catalog.py stages into the ROM's
 *      DragonFS image (rom/Makefile's N64_MKDFS_ROOT), validating its header
 *      before a single record is trusted, and the packed stick figures
 *      tools/pack_constellations.py stages into the same image the same way.
 *   2. Compute the sky once, at the instant docs/specs/N64P-3-prd.yaml fixes
 *      (2026-11-29T03:00:00Z) over SKY_OBSERVER_BEACON, and keep the stars above
 *      the horizon in a static table of alt/az places.  Nothing here calls
 *      sky_time_build again: the night never moves while you pan.
 *   3. Show that table through the fixed 90 x 67.5 degree gnomonic view of
 *      src/render/starfield.h, panned by the port-1 analog stick, as fill-mode
 *      rectangles sized and brightened by visual magnitude, with the frame time
 *      in the top-left corner.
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
 * All per-frame, per-star math is single precision (float).  double appears only
 * inside src/sky/time.c, reached once at startup through sky_time_build.
 */

#include <libdragon.h>
#include <string.h>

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
 * is loaded and the font every rdpq_text_printf call asks for are the same one. */
#define STARS_FONT_ID 1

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

/* The one instant, built once by sky_precompute and read by every star. */
static struct sky_time g_time;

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
 * it there as the stick pans. */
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
 * The stamp is the pair starfield_apply_view writes -- the azimuth it wrapped into
 * [0, 360) and the altitude it clamped into [0, 90] -- which is what makes the
 * comparison in view_cache_refresh exact float equality rather than a tolerance: for
 * a stick inside the deadzone both deltas are 0.0f, and adding 0.0f to a value that
 * is already inside those ranges leaves every bit of it alone through
 * skytime_normalize_deg and the two clamps.  A stick outside the deadzone, a wrap at
 * 360 or a clamp at 0 or 90 all change at least one of the two numbers, and that is
 * what invalidates the cache.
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
 * 25 name-table stars, the committed constellation rows and the seven bodies. */
#define STAGE_LOG_CATALOG "stage: catalog loaded"
#define STAGE_LOG_SKY "stage: sky precomputed"
#define STAGE_LOG_BODIES "stage: bodies placed"
#define STAGE_LOG_TINT "stage: draw table tinted"
#define STAGE_LOG_DISC "stage: disc geometry"
#define STAGE_LOG_LABELS "stage: labels anchored"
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
    "delta_ms=%.3f\n"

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
 * 42 and stay inside the [0, 90] altitude starfield_apply_view clamps to.
 * ------------------------------------------------------------------------- */

#ifndef SIMULATED_PAN_FRAMES
#define SIMULATED_PAN_FRAMES 0
#endif

/* The step the pan moves one axis by in one frame, and the stage name the pan line
 * carries, in the same "stage: ..." shape as the startup and timing names, with its
 * documented shape:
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
 * The night, computed once.
 * ------------------------------------------------------------------------- */

/* The one call to sky_time_build in this program, then one precession and one
 * horizon conversion per packed record.  Only stars above the geometric horizon
 * (altitude > 0) are kept: a star below the horizon is never drawable through a
 * look direction that starfield_apply_view clamps to altitude [0, 90]. */
static void sky_precompute(void)
{
    sky_time_build(SKY_YEAR, SKY_MONTH, SKY_DAY, SKY_HOUR, SKY_MINUTE,
                   SKY_SECOND, &SKY_OBSERVER_BEACON, &g_time);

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
 * deflection as a fraction of a full push, times the pan rate, for the time this
 * frame is worth.  An axis inside the deadzone contributes nothing.  With
 * SIMULATED_PAN_FRAMES > 0 the first N frames take the fixed simulated step instead,
 * which is the only way this function returns something the stick did not ask for. */
static float stick_delta_degrees(int8_t stick, float delta_time)
{
#if SIMULATED_PAN_FRAMES > 0
    /* The simulated pan, and the only place it exists: for the first
     * SIMULATED_PAN_FRAMES frames the axis gets its fixed step instead of anything the
     * stick says, which is what makes ares pan the same sequence in every run without a
     * runtime control.  main calls this once per axis per frame in sequenced statements,
     * stick_x as azimuth first and stick_y as altitude second, so the parity of the call
     * count names the axis, and 2 * SIMULATED_PAN_FRAMES calls is SIMULATED_PAN_FRAMES
     * frames.  The deadzone and the stick-scaled rate below are what every frame outside
     * that window gets, and what every frame of a SIMULATED_PAN_FRAMES=0 build gets. */
    if (g_sim_pan_calls < 2 * SIMULATED_PAN_FRAMES) {
        int azimuth_axis = (g_sim_pan_calls % 2) == 0;
        float step = azimuth_axis ? SIMULATED_PAN_AZIMUTH_DEGREES
                                  : SIMULATED_PAN_ALTITUDE_DEGREES;

        g_sim_pan_calls++;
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
                           / (float)STARS_STICK_MAX) * delta_time;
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
 * frame loop reads g_star_draw's cached channels and calls no starfield entry point
 * for a star at all (docs/specs/N64P-10-prd.yaml's architecture constraint).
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
 * A rebuild is the cached path of the previous bead -- one starfield_build_basis for
 * the frame and starfield_project_vector per kept star, no trig -- and it writes the
 * same star_screen values the uncached starfield_project would (the parity of the two
 * paths over the packed catalog is what tests/c/pipeline_main.c compares).  A reused
 * cache leaves g_basis and g_star_screen exactly as the frame that built them left
 * them, which is the whole point of the cache and the reason a frame with the stick
 * at rest projects nothing at all.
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
    if (g_view_cache_valid && g_view.azimuth_degrees == g_view_stamp.azimuth_degrees &&
        g_view.altitude_degrees == g_view_stamp.altitude_degrees) {
        return;
    }

    starfield_build_basis(&g_view, &g_basis);

    for (int i = 0; i < g_sky_star_count; i++) {
        starfield_project_vector(&g_star_draw[i].vector, &g_basis, &g_star_screen[i]);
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

/* Every visible star of the night, as a tinted dot: one filled rectangle for a star of
 * STARS_DISC_MIN_SIZE or under, a stack of filled strips for a bigger one.
 *
 * The positions are read from g_star_screen, the cache view_cache_refresh keeps for
 * the look direction of g_view: this loop projects nothing, does no trig and calls no
 * starfield entry point -- it walks the cached star_screen of each star in the same
 * index order as g_star_draw, skips the ones the projection reported visible 0, and
 * queues the rest.  The values it reads are the ones starfield_project_vector wrote
 * for this view, and starfield_project_vector reports the same star_screen
 * starfield_project would (src/render/starfield.h's contract for the cached path,
 * paired case by case in tests/c/starfield_main.c and over the packed catalog in
 * tests/c/pipeline_main.c), so the cull and the visible rule below are the same ones
 * the uncached drawing used.
 *
 * The size and the tinted channels come from g_star_draw, i.e. from
 * starfield_magnitude_scale and starfield_bv_to_rgb evaluated at startup: star_screen.size
 * is left at the minimum the projection reports it at, in both paths, because sizing is
 * this layer's step and a magnitude-scaled dot must be the same dot in every frame of a
 * fixed night.  The fill colour is set once per star, from that star's own rgb triple and
 * before any primitive of it is queued, so the star next to a red one is still blue.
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
        float x0;
        float y0;
        float x1;
        float y1;
        float disc_x;
        float disc_y;
        float size;

        if (!screen.visible) {
            continue;
        }

        size = g_star_draw[i].size;
        x0 = screen.x;
        y0 = screen.y;

        rdpq_set_fill_color(RGBA32(g_star_draw[i].rgb[0], g_star_draw[i].rgb[1],
                                   g_star_draw[i].rgb[2], 255));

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

/* Every visible body of the fixed night, as its marker: one filled rectangle at the
 * body's table size, in the body's table colour.
 *
 * The positions are read from g_body_screen, the cache view_cache_refresh keeps for
 * the look direction of g_view -- the same table and the same rule the star stage
 * reads g_star_screen from: this loop projects nothing, does no trig and calls no
 * starfield entry point.  A body the projection reported visible 0 -- culled behind
 * the view or off the 320x240 screen, the two cases the star_screen's visible flag
 * covers -- is skipped and queues no primitive at all, and a body is never clamped
 * onto the screen the way a star's bounding box is: a marker pushed back on-screen
 * would mark a place the body is not in, so a body near an edge runs off it and the
 * RDP scissor clips what is outside.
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

    /* dfs_init returns DFS_ESUCCESS (0) and a negative status on failure
     * (/opt/libdragon-src/include/dragonfs.h); a catalog that cannot be mounted
     * is an error the screen has to report, not an ignored return value. */
    if (dfs_init(DFS_DEFAULT_LOCATION) != DFS_ESUCCESS) {
        fail("DragonFS did not mount", "the star catalog cannot be read");
    }
    catalog_load();
    debugf("%s: records=%d\n", STAGE_LOG_CATALOG, g_star_count);
    constellation_load();
    sky_precompute();
    debugf("%s: above_horizon=%d of %d\n", STAGE_LOG_SKY, g_sky_star_count,
           g_star_count);

    /* The stick figures get the same startup treatment the stars got above: the
     * instant sky_precompute built is the one their endpoints are precessed to,
     * so this runs after it and before any frame is drawn. */
    constellation_precompute();

    /* The seven bodies get the same treatment again: their places at the one
     * fixed instant are computed here, once, into the table above, and the
     * frame loop below only projects the unit vectors this stage stored. */
    bodies_precompute();
    debugf("%s: placed=%d above_horizon=%d\n", STAGE_LOG_BODIES,
           g_body_placed, g_body_above_horizon);

    /* The label anchors get the same startup treatment: the instant and the
     * body vectors are both in place above, so every name-table star, every
     * constellation row and every body has its anchor direction here, and the
     * frame loop below only projects the anchors this stage stored. */
    label_precompute();
    debugf("%s: stars=%d constellations=%d bodies=%d\n", STAGE_LOG_LABELS,
           STARFIELD_STAR_NAME_COUNT, STARFIELD_CONSTELLATION_NAME_COUNT,
           BODY_COUNT);

    /* The night's fixed half of the draw maths, once the night itself is known:
     * every kept star gets its direction, its point size and its grey here, so
     * the frame loop below only has to move the look direction. */
    draw_precompute();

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
        int measure;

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
         * lines, so the toggle lives in a button branch of its own. */
        pressed = joypad_get_buttons_pressed(JOYPAD_PORT_1);
        if (pressed.c_down) {
            g_lines_on = !g_lines_on;

            /* The line stage projects from the view cache only while the lines are on,
             * so the frame that turns them on has to be allowed to rebuild it: the stamp
             * may still name the look direction the cache holds, while the segment half of
             * that cache has been left alone for every frame the lines were hidden. */
            g_view_cache_valid = 0;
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
         * (docs/specs/N64P-6-prd.yaml's Decision). */
        if (pressed.c_up) {
            g_label_tier = (g_label_tier + 1) % LABEL_TIER_COUNT;
        }

        /* The frame's own time, for both the pan and the readout.  This is a
         * libdragon preview API: rom/Makefile gets it because n64.mk:8 defaults
         * LIBDRAGON_PREVIEW to 2, which is the value that declares it usable
         * rather than deprecated. */
        delta_time = display_get_delta_time();

        /* The frame's start tick, and the once-per-second decision made from it
         * before any of the frame's own work: see the rate-limiting comment above
         * the statics. */
        frame_tick = TICKS_READ();
        measure = TICKS_SINCE(g_tick_last_timing_log) >= TICKS_PER_SECOND;

        /* One statement per axis, azimuth first: the simulated pan names its axis by the
         * parity of the calls stick_delta_degrees has already made, and two calls packed
         * into one call's argument list are unsequenced, so which of them was first -- and
         * therefore which axis it stepped -- would be up to the compiler. */
        stick_azimuth = stick_delta_degrees(inputs.stick_x, delta_time);
        stick_altitude = stick_delta_degrees(inputs.stick_y, delta_time);
        starfield_apply_view(stick_azimuth, stick_altitude, &g_view);

        /* The frame's projection stage: move the look direction, then let the view
         * cache decide whether this frame has to see the field through a new look
          * direction at all.  When it does, view_cache_refresh rebuilds g_basis from
          * g_view once and re-projects every kept star and every loaded segment through
          * it -- the frame's only view maths, and the reason the frame loop does no trig
          * per star or per segment (docs/specs/N64P-9-prd.yaml "Steady-state per-star
          * work", docs/specs/N64P-5-prd.yaml's rule that the segment table is rebuilt
          * only when the cached view is stale).  When the look
          * direction is the one the cache already holds, it returns having read two
          * floats, and this frame projects nothing. */
        view_cache_refresh();

        /* The projection stage ends here: what precedes this read is the look
         * direction and the projection (or the reuse) of the field, and what follows
         * is the drawing of it. */
        proj_tick = TICKS_READ();
        g_ticks_proj = TICKS_DISTANCE(frame_tick, proj_tick);

        /* The pattern savedoodle.c draws: attach and clear (which fills the
         * surface with opaque black), the stick figures as thin quads in the standard
         * mode with the flat combiner, fill-mode rectangles for the stars and the
         * bodies, the label text, then hand the surface to the VI.  The lines come
         * first so the stars overwrite the crossings (docs/specs/N64P-5-prd.yaml's
         * US-4 ordering), and fill mode is re-entered before them rather than left
         * over from the previous frame's text pass.  The bodies are marked after the
         * stars and before the readout (docs/specs/N64P-6-prd.yaml US-2's decision),
         * so the text is never covered by a marker, and the labels are printed after
         * the bodies and before the readout (the same spec's US-6 decision), so the
         * readout is never covered by a label.  The line stage is the one the C-down
         * toggle switches: with g_lines_on 0 the frame queues no triangle at all and
         * is the pre-ticket frame, so standard mode is still entered -- it is the mode
         * the frame is written for, and skipping it for one stage would make the draw
         * order depend on the toggle. */
        rdpq_attach_clear(surface, NULL);
        rdpq_set_mode_standard();
        if (g_lines_on) {
            draw_constellations();
        }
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

        /* The text stage: the label printfs and the frame-time readout, in that
         * order, so the readout is the last text written and wins any residual
         * collision with a label (docs/specs/N64P-6-prd.yaml US-6's decision). */
        text_tick = TICKS_READ();
        draw_labels();
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 12, "%.1f ms",
                         delta_time * 1000.0f);
        g_ticks_text = TICKS_SINCE(text_tick);

        rdpq_detach_show();
        g_ticks_total = TICKS_SINCE(frame_tick);

        if (measure) {
            debugf(STAGE_LOG_TIMING_FORMAT, STAGE_LOG_TIMING, g_ticks_cpu,
                   TICKS_TO_MS(g_ticks_cpu), g_ticks_proj, TICKS_TO_MS(g_ticks_proj),
                   g_ticks_rdp, TICKS_TO_MS(g_ticks_rdp), g_ticks_text,
                   TICKS_TO_MS(g_ticks_text), g_ticks_total,
                   TICKS_TO_MS(g_ticks_total), delta_time * 1000.0f);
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
