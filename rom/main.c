/* rom/main.c -- the console program of "Star Field" (docs/PLAN.md step 4).
 *
 * One fixed night, one pannable window onto it:
 *
 *   1. Load the packed catalog that tools/pack_catalog.py stages into the ROM's
 *      DragonFS image (rom/Makefile's N64_MKDFS_ROOT), validating its header
 *      before a single record is trusted.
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
 * level come from magnitude (src/render/starfield.h, starfield_magnitude_scale). */
struct sky_star {
    struct sky_altaz altaz;
    float vmag;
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
 *   grey   -- grey_level of that size, i.e. the fill channel the dot gets.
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
 * them and see which of the three startup stages is missing. */
#define STAGE_LOG_CATALOG "stage: catalog loaded"
#define STAGE_LOG_SKY "stage: sky precomputed"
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
 *   cpu  -- starfield_apply_view, the fill-mode setup and draw_stars' drawing loop:
 *           everything the R4300 itself executes before handing the frame over,
 *           bounded by a TICKS_READ taken as soon as draw_stars returns.
 *   proj -- the projection stage on its own, the sub-stage of cpu that docs/specs/
 *           N64P-9-prd.yaml's stage list names "projection": starfield_apply_view and
 *           the view-cache decision of view_cache_refresh, i.e. re-projecting the
 *           whole field when the look direction changed, or nothing at all when the
 *           stick sat in its deadzone and the cache was reused.  It is bounded by the
 *           frame's own start tick and a TICKS_READ taken before the frame is drawn,
 *           so it holds no part of the fill-mode setup or of the rectangle queueing.
 *   rdp  -- the time the RDP is still busy with the display list draw_stars queued,
 *           measured by rspq_wait (rspq.h:713: it blocks until the RSP has executed
 *           every queued command, including the RDP drawing) followed by a second
 *           TICKS_READ.  rspq_wait serialises CPU and RDP, so this is a synchronised
 *           cost, not the overlapped one the frame really pays -- which is why it is
 *           asked for only on the once-per-second measurement frame and never in the
 *           steady-state path.
 *   text -- rdpq_text_printf's own cost: building that display list on the CPU.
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
 * outside the window it is gating. */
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
        g_sky_star_count++;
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

/* The startup half of the frame loop's per-star maths, run once after
 * sky_precompute has filled g_sky_stars: the direction, the point size and the
 * grey of every kept star.  Nothing here depends on the look direction, which is
 * exactly why it can be done once for the whole night instead of once per star
 * per frame: the night never moves while you pan, so a star's own direction,
 * size and grey are the same in every frame of the run. */
static void draw_precompute(void)
{
    for (int i = 0; i < g_sky_star_count; i++) {
        float size = starfield_magnitude_scale(g_sky_stars[i].vmag);

        starfield_unit_vector(g_sky_stars[i].altaz.altitude_degrees,
                              g_sky_stars[i].altaz.azimuth_degrees,
                              &g_star_draw[i].vector);
        g_star_draw[i].size = size;
        g_star_draw[i].grey = grey_level(size);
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
 * A rebuild is the cached path of the previous bead -- one starfield_build_basis for
 * the frame and starfield_project_vector per kept star, no trig -- and it writes the
 * same star_screen values the uncached starfield_project would (the parity of the two
 * paths over the packed catalog is what tests/c/pipeline_main.c compares).  A reused
 * cache leaves g_basis and g_star_screen exactly as the frame that built them left
 * them, which is the whole point of the cache and the reason a frame with the stick
 * at rest projects nothing at all. */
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

    g_view_stamp = g_view;
    g_view_cache_valid = 1;
}

/* Every visible star of the night, as a filled rectangle.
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
 * The size and the grey come from g_star_draw, i.e. from starfield_magnitude_scale
 * and grey_level evaluated at startup: star_screen.size is left at the minimum the
 * projection reports it at, in both paths, because sizing is this layer's step and a
 * magnitude-scaled dot must be the same dot in every frame of a fixed night.
 *
 * A star is reported visible when its own position is on the screen, which for a
 * dot of up to 3 pixels means its far edge can pass the last column or row; the RDP
 * treats coordinates outside the screen as wrapped, so a dot at the right edge would
 * also appear at the left one.  The corner clamp keeps the whole dot inside the
 * surface. */
static void draw_stars(void)
{
    for (int i = 0; i < g_sky_star_count; i++) {
        const struct star_screen screen = g_star_screen[i];
        float x0;
        float y0;
        float x1;
        float y1;
        float size;
        int grey;

        if (!screen.visible) {
            continue;
        }

        size = g_star_draw[i].size;
        x0 = screen.x;
        y0 = screen.y;
        x1 = x0 + size;
        y1 = y0 + size;
        if (x1 > (float)STARS_SCREEN_WIDTH) {
            x1 = (float)STARS_SCREEN_WIDTH;
        }
        if (y1 > (float)STARS_SCREEN_HEIGHT) {
            y1 = (float)STARS_SCREEN_HEIGHT;
        }

        grey = g_star_draw[i].grey;
        rdpq_set_fill_color(RGBA32(grey, grey, grey, 255));
        rdpq_fill_rectangle(x0, y0, x1, y1);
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
    sky_precompute();
    debugf("%s: above_horizon=%d of %d\n", STAGE_LOG_SKY, g_sky_star_count,
           g_star_count);

    /* The night's fixed half of the draw maths, once the night itself is known:
     * every kept star gets its direction, its point size and its grey here, so
     * the frame loop below only has to move the look direction. */
    draw_precompute();

    /* Only the first frame is logged: the counts above say what startup found,
     * and one delta time says whether the frame loop runs at all.  Logging every
     * frame would bury both in a stream of lines. */
    int first_frame = 1;

    while (1) {
        surface_t *surface = display_get();
        joypad_inputs_t inputs;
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
         * g_view once and re-projects every kept star through it -- the frame's only
         * view maths, and the reason the frame loop does no trig per star (docs/
         * specs/N64P-9-prd.yaml "Steady-state per-star work").  When the look
         * direction is the one the cache already holds, it returns having read two
         * floats, and this frame projects nothing. */
        view_cache_refresh();

        /* The projection stage ends here: what precedes this read is the look
         * direction and the projection (or the reuse) of the field, and what follows
         * is the drawing of it. */
        proj_tick = TICKS_READ();
        g_ticks_proj = TICKS_DISTANCE(frame_tick, proj_tick);

        /* The pattern savedoodle.c draws: attach and clear (which fills the
         * surface with opaque black), fill-mode rectangles for the stars, then
         * hand the surface to the VI. */
        rdpq_attach_clear(surface, NULL);
        rdpq_set_mode_fill(RGBA32(0, 0, 0, 255));
        draw_stars();

        /* The CPU stage ends right here: what precedes this read is what the R4300
         * executed for this frame, while the display list draw_stars queued is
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

        text_tick = TICKS_READ();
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
