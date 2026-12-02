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

/* The look direction at the centre of the gnomonic view.  Started looking south
 * and 30 degrees up (azimuth 180, altitude 30), the opening view docs/specs/
 * N64P-3-prd.yaml names for this ROM, which is inside the ranges
 * src/render/starfield.h states for struct star_view; starfield_apply_view keeps
 * it there as the stick pans. */
static struct star_view g_view = {
    .azimuth_degrees = 180.0f,
    .altitude_degrees = 30.0f,
};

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
 * frame is worth.  An axis inside the deadzone contributes nothing. */
static float stick_delta_degrees(int8_t stick, float delta_time)
{
    if (stick >= -STARS_STICK_DEADZONE && stick <= STARS_STICK_DEADZONE) {
        return 0.0f;
    }

    return (float)stick * (STARS_PAN_DEGREES_PER_SECOND
                           / (float)STARS_STICK_MAX) * delta_time;
}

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

/* Every visible star of the night, as a filled rectangle.
 *
 * The size is this layer's own step, not the projection's: starfield_project
 * reports a position and leaves star_screen.size at its minimum, and
 * starfield_magnitude_scale is what maps the record's magnitude onto the 1..3 px
 * the header promises (it also clamps at both ends of the packed magnitude
 * range, so a star packed at the 6.5 cutoff or brighter than 0 draws the same dot
 * every frame).
 *
 * starfield_project reports a star visible when its own position is on the
 * screen, which for a dot of up to 3 pixels means its far edge can pass the last
 * column or row; the RDP treats coordinates outside the screen as wrapped, so a
 * dot at the right edge would also appear at the left one.  The corner clamp
 * keeps the whole dot inside the surface. */
static void draw_stars(void)
{
    struct star_screen screen;

    for (int i = 0; i < g_sky_star_count; i++) {
        float x0;
        float y0;
        float x1;
        float y1;
        float size;
        int grey;

        starfield_project(&g_sky_stars[i].altaz, &g_view, &screen);
        if (!screen.visible) {
            continue;
        }

        size = starfield_magnitude_scale(g_sky_stars[i].vmag);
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

        grey = grey_level(size);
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

    /* Only the first frame is logged: the counts above say what startup found,
     * and one delta time says whether the frame loop runs at all.  Logging every
     * frame would bury both in a stream of lines. */
    int first_frame = 1;

    while (1) {
        surface_t *surface = display_get();
        joypad_inputs_t inputs;
        float delta_time;

        joypad_poll();
        inputs = joypad_get_inputs(JOYPAD_PORT_1);
        /* The frame's own time, for both the pan and the readout.  This is a
         * libdragon preview API: rom/Makefile gets it because n64.mk:8 defaults
         * LIBDRAGON_PREVIEW to 2, which is the value that declares it usable
         * rather than deprecated. */
        delta_time = display_get_delta_time();

        starfield_apply_view(stick_delta_degrees(inputs.stick_x, delta_time),
                             stick_delta_degrees(inputs.stick_y, delta_time),
                             &g_view);

        /* The pattern savedoodle.c draws: attach and clear (which fills the
         * surface with opaque black), fill-mode rectangles for the stars, then
         * hand the surface to the VI. */
        rdpq_attach_clear(surface, NULL);
        rdpq_set_mode_fill(RGBA32(0, 0, 0, 255));
        draw_stars();
        rdpq_text_printf(NULL, STARS_FONT_ID, 8, 12, "%.1f ms",
                         delta_time * 1000.0f);
        rdpq_detach_show();

        if (first_frame) {
            first_frame = 0;
            debugf("%s: delta_ms=%.3f stars=%d\n", STAGE_LOG_FIRST_FRAME,
                   delta_time * 1000.0f, g_sky_star_count);
        }
    }

    return 0;
}
