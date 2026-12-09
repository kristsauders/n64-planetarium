/* Host mirror of the rom/main.c frame pipeline, on the real packed catalog.

   This is not the projection unit harness (tests/c/render_main.c) and not the
   packer's byte-level test (tools/pack_catalog.py).  It runs the same three
   steps rom/main.c runs, in the same order, on the bytes the packer commits:

     1. catalog_load: read a little-endian stars.bin from argv[1] and validate the
        header the same way catalog_load does (magic N64P, version 1, record size
        16, record_count following from the file size);
     2. sky_precompute: build the one fixed instant (2026-11-29T03:00:00Z over
        SKY_OBSERVER_BEACON), precess each J2000 record and convert to altitude
        and azimuth, keeping only altitude > 0;
     3. draw_stars: project each kept star through the opening view (azimuth 180,
        altitude 30) with starfield_project, and read its point size from
        starfield_magnitude_scale.

   It prints one `pipeline <key> <value>` line per measured fact plus a final
   `result PASS|FAIL` and exits nonzero if any invariant it states is violated.
   Beyond the aggregates it prints one `pipeline star <x>,<y>,<size>` line per
   drawn star: the screen position starfield_project gave it and the point size
   starfield_magnitude_scale gave its packed magnitude, all three printed with
   `%.6f` and comma-joined so the value stays a single token.  Those lines are
   the byte-reproducible star list a known-good fixture is built from and the
    drawn count MIN_LIT_PIXELS is calibrated against.
    Beyond those three steps it also runs the two projection paths side by side over the
    same kept stars (pair_pass): starfield_project against the startup unit vector
    through the frame basis, per star, at the opening view and at the pushed, wrapped and
    clamped look directions, held to |dx| <= 0.05 px and |dy| <= 0.05 px with identical
    visible flags and identical point sizes, and counted where the forward component is
    not positive -- the stars both paths cull without a division.  Each phase's witness
    rows then name the culled star deepest behind that plane, the forward-cull witness,
    or -1 where the look direction culls nothing.
    No emulator, no libdragon and no display calls: only libc stdio and the host

   link of src/sky/ and src/render/.  Build and run it with tests/
   test_catalog_render_pipeline.py, or as part of `make test`. */

#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"
#include "src/sky/sky.h"

/* The format and the fixed night, copied from rom/main.c so this mirror follows
 * the ROM rather than a second copy of the numbers. */
#define PIPE_MAGIC "N64P"
#define PIPE_FORMAT_VERSION 1
#define PIPE_HEADER_BYTES 16
#define PIPE_RECORD_BYTES 16
#define PIPE_MAX_RECORDS 9096

#define PIPE_YEAR 2026
#define PIPE_MONTH 11
#define PIPE_DAY 29
#define PIPE_HOUR 3
#define PIPE_MINUTE 0
#define PIPE_SECOND 0

/* The opening view rom/main.c initialises g_view with. */
static const struct star_view k_view = {
    .azimuth_degrees = 180.0f,
    .altitude_degrees = 30.0f,
};

/* The screen starfield_project projects onto, restated so the mirror can check
 * drawn stars against it. */
#define PIPE_SCREEN_WIDTH 320.0f
#define PIPE_SCREEN_HEIGHT 240.0f
#define PIPE_CUTOFF_MAG 6.5f

static int g_failures;

static void report(const char *key, const char *format, ...)
{
    va_list args;

    va_start(args, format);
    printf("pipeline ");
    printf("%s ", key);
    vprintf(format, args);
    printf("\n");
    va_end(args);
}

static uint16_t le_u16(const uint8_t *b)
{
    return (uint16_t)((uint32_t)b[0] | ((uint32_t)b[1] << 8));
}

static uint32_t le_u32(const uint8_t *b)
{
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) |
           ((uint32_t)b[3] << 24);
}

static float le_f32(const uint8_t *b)
{
    uint32_t bits = le_u32(b);
    float value;

    memcpy(&value, &bits, sizeof(value));
    return value;
}

static float abs_f(float value)
{
    return value < 0.0f ? -value : value;
}

static void fail(const char *detail)
{
    printf("pipeline check FAIL %s\n", detail);
    g_failures++;
}

static void pass(const char *detail)
{
    printf("pipeline check PASS %s\n", detail);
}

/* ---------------------------------------------------------------------------
 * The idle-view cached redraw, mirroring rom/main.c's view cache.
 *
 * rom/main.c keeps a static screen-position cache (g_star_screen) for the look
 * direction it last projected (g_view_stamp) and re-projects only when the view it
 * ended up looking at is not the cached one (view_cache_refresh).  This mirror runs
 * the same three steps over the same packed stars:
 *
 *   1. draw_precompute: a startup table of the unit vector, point size and grey of
 *      every kept star (starfield_unit_vector, starfield_magnitude_scale and the
 *      grey ramp of rom/main.c's grey_level), keyed on the same kept order;
  *   2. six frames of it: a rebuild at the opening view, a reuse after a zero delta
  *      (the stick sitting in its deadzone), a rebuild after a stick push, a rebuild
  *      after a push that wraps azimuth past 360, a rebuild after a push that clamps
  *      altitude at 90, and a reuse for one more frame pushing against that clamp --
  *      each compared against the uncached reference pass below;
 *   3. the uncached reference: starfield_project per kept star at that same look
 *      direction, sized and greyed the way the draw loop did before the cache existed.
 *
 * The comparison is the drawn rectangle, not just the projected centre: x0..y1 with
 * the corner clamp of rom/main.c's draw_stars applied on both sides, so a cache that
 * got the visible flags, the point size or the clamp wrong fails here even if the
 * centres agree.  The tolerance is the one docs/specs/N64P-9-prd.yaml states for
 * new-vs-existing projection: |dx| <= 0.05 px and |dy| <= 0.05 px on 320x240, with
 * identical visible flags and identical size and grey per star.
 * ------------------------------------------------------------------------- */

/* The grey ramp rom/main.c's grey_level builds out of STARS_GREY_MIN/STARS_GREY_MAX;
 * restated here because this mirror draws the same dots the ROM draws. */
#define PIPE_GREY_MIN 96
#define PIPE_GREY_MAX 255

/* The deviation docs/specs/N64P-9-prd.yaml allows a projection path newly added to
 * this pipeline from the one it was measured against, per coordinate. */
#define PIPE_CACHE_TOLERANCE 0.05f

/* One star as the draw layer hands it to the RDP: the clamped rectangle and whether
 * the star was drawn at all. */
struct mirror_rect {
    float x0;
    float y0;
    float x1;
    float y1;
    int visible;
};

/* The cached pass's startup tables, in the kept-star order the ROM's g_sky_stars /
 * g_star_draw use: static arrays, because the mirror follows the ROM's allocation
 * rule as well as its maths. */
static struct sky_altaz kept_stars[PIPE_MAX_RECORDS];
static float kept_vmag[PIPE_MAX_RECORDS];
static struct star_unit_vector kept_vectors[PIPE_MAX_RECORDS];
static float kept_size[PIPE_MAX_RECORDS];
static int kept_grey[PIPE_MAX_RECORDS];

/* The cache itself, the stamp it was built for, and the counters the report names. */
static struct star_screen kept_cache[PIPE_MAX_RECORDS];
static struct mirror_rect cached_rects[PIPE_MAX_RECORDS];
static struct mirror_rect reference_rects[PIPE_MAX_RECORDS];
static struct mirror_rect reuse_snapshot[PIPE_MAX_RECORDS];
static struct star_view kept_cache_stamp;
static int kept_cache_valid;
static int kept_count;
static int cache_rebuilds;
static int cache_reuses;

/* The grey each pass fills a star's rectangle with: the cached pass's from the
 * startup table, the reference pass's from the size it computes per frame. */
static int cache_greys[PIPE_MAX_RECORDS];
static int reference_greys[PIPE_MAX_RECORDS];

/* The drawn rectangle of one star: the projected centre, its far corner, and whether
 * the star was drawn at all. */
static void clamp_rect(struct mirror_rect *rect, float x0, float y0, float size,
                       int visible)
{
    float x1 = x0 + size;
    float y1 = y0 + size;

    if (x1 > PIPE_SCREEN_WIDTH) {
        x1 = PIPE_SCREEN_WIDTH;
    }
    if (y1 > PIPE_SCREEN_HEIGHT) {
        y1 = PIPE_SCREEN_HEIGHT;
    }

    rect->x0 = x0;
    rect->y0 = y0;
    rect->x1 = x1;
    rect->y1 = y1;
    rect->visible = visible;
}

/* The grey rom/main.c gives a dot of this size. */
static int pipe_grey_level(float size)
{
    float fraction = (size - 1.0f) * 0.5f;

    if (fraction < 0.0f) {
        fraction = 0.0f;
    }
    if (fraction > 1.0f) {
        fraction = 1.0f;
    }

    return (int)((float)PIPE_GREY_MIN
                 + fraction * (float)(PIPE_GREY_MAX - PIPE_GREY_MIN));
}

/* The uncached reference at one look direction: starfield_project per kept star,
 * sized and greyed per star the way the frame loop did before any cache existed. */
static void uncached_pass(const struct star_view *view, int *drawn, int *greys)
{
    for (int i = 0; i < kept_count; i++) {
        struct star_screen screen;
        float size = starfield_magnitude_scale(kept_vmag[i]);

        starfield_project(&kept_stars[i], view, &screen);
        if (screen.visible) {
            clamp_rect(&reference_rects[i], screen.x, screen.y, size, 1);
            (*drawn)++;
        } else {
            clamp_rect(&reference_rects[i], 0.0f, 0.0f, 0.0f, 0);
        }
        greys[i] = pipe_grey_level(size);
    }
}

/* The cached pass: read the cache the way draw_stars does -- no projection here, the
 * rectangle comes out of the cached star_screen and the startup size. */
static void cached_pass(int *drawn, int *greys)
{
    for (int i = 0; i < kept_count; i++) {
        if (kept_cache[i].visible) {
            clamp_rect(&cached_rects[i], kept_cache[i].x, kept_cache[i].y,
                       kept_size[i], 1);
            (*drawn)++;
        } else {
            clamp_rect(&cached_rects[i], 0.0f, 0.0f, 0.0f, 0);
        }
        greys[i] = kept_grey[i];
    }
}

/* The cached pass's startup tables, mirroring rom/main.c's draw_precompute. */
static void cached_precompute(void)
{
    for (int i = 0; i < kept_count; i++) {
        float size = starfield_magnitude_scale(kept_vmag[i]);

        starfield_unit_vector(kept_stars[i].altitude_degrees,
                              kept_stars[i].azimuth_degrees, &kept_vectors[i]);
        kept_size[i] = size;
        kept_grey[i] = pipe_grey_level(size);
    }
}

/* rom/main.c's view_cache_refresh: rebuild only when the look direction is not the
 * one the cache was built for.  The stamp comparison is exact float equality for the
 * same reason the ROM's is: a zero delta leaves both fields bit-identical. */
static void cache_refresh(const struct star_view *view)
{
    struct star_basis basis;

    if (kept_cache_valid &&
        view->azimuth_degrees == kept_cache_stamp.azimuth_degrees &&
        view->altitude_degrees == kept_cache_stamp.altitude_degrees) {
        cache_reuses++;
        return;
    }

    starfield_build_basis(view, &basis);
    for (int i = 0; i < kept_count; i++) {
        starfield_project_vector(&kept_vectors[i], &basis, &kept_cache[i]);
    }

    kept_cache_stamp = *view;
    kept_cache_valid = 1;
    cache_rebuilds++;
}

/* How far the cached rectangles of one look direction are from the uncached ones.
 *
 * The visible flags and the greys must match exactly; the drawn counts must be equal;
 * every edge of every rectangle must land within PIPE_CACHE_TOLERANCE of the uncached
 * one.  Each of those three is a check of its own, so a cache that is merely close is
 * still a failure here. */
static void compare_pass(const char *phase, int cache_drawn, int reference_drawn)
{
    char key[64];
    int mismatches = 0;
    float max_dx = 0.0f;
    float max_dy = 0.0f;

    for (int i = 0; i < kept_count; i++) {
        const struct mirror_rect *cached = &cached_rects[i];
        const struct mirror_rect *reference = &reference_rects[i];
        float dx, dy;

        if (!isfinite(cached->x0) || !isfinite(cached->x1) || !isfinite(cached->y0)
            || !isfinite(cached->y1) || !isfinite(reference->x0)
            || !isfinite(reference->x1) || !isfinite(reference->y0)
            || !isfinite(reference->y1)) {
            /* A non-finite edge is a mismatch of its own: an abs_f of a NaN is a NaN,
             * no comparison of a NaN is ever true, and a NaN would leave both max
             * trackers at 0 and this compare green on a rectangle that is no rectangle
             * at all. */
            mismatches++;
            continue;
        }
        if (cached->visible != reference->visible) {
            mismatches++;
            continue;
        }
        if (cache_greys[i] != reference_greys[i]) {
            mismatches++;
        }

        dx = abs_f(cached->x0 - reference->x0);
        if (abs_f(cached->x1 - reference->x1) > dx) {
            dx = abs_f(cached->x1 - reference->x1);
        }
        dy = abs_f(cached->y0 - reference->y0);
        if (abs_f(cached->y1 - reference->y1) > dy) {
            dy = abs_f(cached->y1 - reference->y1);
        }
        if (dx > max_dx) {
            max_dx = dx;
        }
        if (dy > max_dy) {
            max_dy = dy;
        }
    }

    snprintf(key, sizeof key, "%.31s_cached_drawn", phase);
    report(key, "%d", cache_drawn);
    snprintf(key, sizeof key, "%.31s_uncached_drawn", phase);
    report(key, "%d", reference_drawn);
    snprintf(key, sizeof key, "%.31s_mismatches", phase);
    report(key, "%d", mismatches);
    snprintf(key, sizeof key, "%.31s_max_dx", phase);
    report(key, "%.6f", max_dx);
    snprintf(key, sizeof key, "%.31s_max_dy", phase);
    report(key, "%.6f", max_dy);

    if (mismatches != 0) {
        fail("the cached pass disagrees with the uncached one on visible flags or greys");
    } else {
        pass("the cached pass has the same visible flags and greys as the uncached one");
    }
    if (cache_drawn != reference_drawn) {
        fail("the cached pass draws a different number of stars than the uncached one");
    } else {
        pass("the cached pass draws the same number of stars as the uncached one");
    }
    if (max_dx > PIPE_CACHE_TOLERANCE || max_dy > PIPE_CACHE_TOLERANCE) {
        fail("a cached star's rectangle is more than 0.05 px from the uncached one");
    } else {
        pass("every cached star's rectangle is within 0.05 px of the uncached one");
    }
}

/* ---------------------------------------------------------------------------
 * The paired projection pass over the packed catalog.
 *
 * compare the two projection paths on the catalog bytes themselves, at the look
 * directions of the frames above: per kept star, starfield_project against
 * starfield_unit_vector + starfield_build_basis + starfield_project_vector, with the
 * startup vectors cached_precompute built.  The measure here is the projected
 * star_screen the two paths return -- not the drawn rectangle compare_pass measures --
 * so a projection path that gets the visible flag, the point size or the tangent-plane
 * division wrong shows up even before the draw layer touches it.  The band is the same
 * PIPE_CACHE_TOLERANCE the PRD states for new-vs-existing projection.
 *
 * A star whose forward component against the view is not positive is reported with x
 * and y exactly 0 by both paths: starfield_project_vector culls on the sign of that dot
 * product and never divides by it, which is the case a tangent plane cannot answer.  The
 * count of those stars per view is reported too, so the pass says how much of the
 * catalog each look direction culled that way: none of it at a look direction clamped at
 * the zenith, where every above-horizon star is within 90 degrees of straight up, and
 * hundreds at each of the others.
 *
 * Each phase also names its forward-cull witness: the culled star with the lowest
 * forward component, the one deepest behind the tangent plane and so the one a cull
 * that never ran could least afford to leave zeroed -- dividing by its negative forward
 * component moves it the furthest of all.  The witness rows are the phase's witness
 * index and that star's forward component; a phase that culls nothing reports index -1,
 * which is what the zenith look direction does.
 * ------------------------------------------------------------------------- */

/* The forward-component band starfield_project_vector culls inside
 * (STARFIELD_CULL_FORWARD_EPSILON), restated so this mirror can name the stars it
 * counted as culled on the dot product rather than on a division. */
#define PIPE_PAIR_CULL_FORWARD_EPSILON 1e-6f

static int pair_total_cases;
static int pair_total_culled;
static int pair_total_mismatches;
static float pair_max_dx;
static float pair_max_dy;

static void pair_pass(const char *phase, const struct star_view *view)
{
    char key[64];
    struct star_basis basis;
    int cases = 0;
    int old_drawn = 0;
    int new_drawn = 0;
    int culled = 0;
    int mismatches = 0;
    int witness_index = -1;
    float witness_forward = 0.0f;
    float max_dx = 0.0f;
    float max_dy = 0.0f;

    starfield_build_basis(view, &basis);

    for (int i = 0; i < kept_count; i++) {
        struct star_screen old_screen;
        struct star_screen new_screen;
        float forward;
        float dx;
        float dy;
        int bad;

        starfield_project(&kept_stars[i], view, &old_screen);
        starfield_project_vector(&kept_vectors[i], &basis, &new_screen);

        forward = basis.forward.north * kept_vectors[i].north
                  + basis.forward.east * kept_vectors[i].east
                  + basis.forward.up * kept_vectors[i].up;
        dx = abs_f(new_screen.x - old_screen.x);
        dy = abs_f(new_screen.y - old_screen.y);

        bad = !isfinite(forward) || !isfinite(new_screen.x) || !isfinite(new_screen.y)
              || !isfinite(old_screen.x) || !isfinite(old_screen.y)
              || !isfinite(new_screen.size) || !isfinite(old_screen.size)
              || new_screen.visible != old_screen.visible
              || new_screen.size != old_screen.size
              || dx > PIPE_CACHE_TOLERANCE || dy > PIPE_CACHE_TOLERANCE;

        if (forward <= PIPE_PAIR_CULL_FORWARD_EPSILON) {
            culled++;
            if (witness_index < 0 || forward < witness_forward) {
                witness_index = i;
                witness_forward = forward;
            }
            bad = bad || new_screen.visible != 0 || old_screen.visible != 0
                  || new_screen.x != 0.0f || new_screen.y != 0.0f
                  || old_screen.x != 0.0f || old_screen.y != 0.0f;
        }

        if (old_screen.visible) {
            old_drawn++;
        }
        if (new_screen.visible) {
            new_drawn++;
        }
        if (isfinite(dx) && dx > max_dx) {
            max_dx = dx;
        }
        if (isfinite(dy) && dy > max_dy) {
            max_dy = dy;
        }

        cases++;
        if (bad) {
            mismatches++;
        }
    }

    snprintf(key, sizeof key, "%.31s_cases", phase);
    report(key, "%d", cases);
    snprintf(key, sizeof key, "%.31s_old_drawn", phase);
    report(key, "%d", old_drawn);
    snprintf(key, sizeof key, "%.31s_new_drawn", phase);
    report(key, "%d", new_drawn);
    snprintf(key, sizeof key, "%.31s_culled", phase);
    report(key, "%d", culled);
    snprintf(key, sizeof key, "%.31s_witness_index", phase);
    report(key, "%d", witness_index);
    snprintf(key, sizeof key, "%.31s_witness_forward", phase);
    report(key, "%.6f", witness_forward);
    snprintf(key, sizeof key, "%.31s_mismatches", phase);
    report(key, "%d", mismatches);
    snprintf(key, sizeof key, "%.31s_max_dx", phase);
    report(key, "%.6f", max_dx);
    snprintf(key, sizeof key, "%.31s_max_dy", phase);
    report(key, "%.6f", max_dy);

    pair_total_cases += cases;
    pair_total_culled += culled;
    pair_total_mismatches += mismatches;
    if (max_dx > pair_max_dx) {
        pair_max_dx = max_dx;
    }
    if (max_dy > pair_max_dy) {
        pair_max_dy = max_dy;
    }

    if (mismatches != 0) {
        fail("the paired projection pass disagrees with starfield_project on a catalog star");
    } else {
        pass("the paired projection pass returns starfield_project's star_screen per star");
    }
    if (old_drawn != new_drawn) {
        fail("the two projection paths draw different numbers of catalog stars");
    } else {
        pass("the two projection paths draw the same number of catalog stars");
    }
    if (max_dx > PIPE_CACHE_TOLERANCE || max_dy > PIPE_CACHE_TOLERANCE) {
        fail("a catalog star's cached projection is more than 0.05 px from starfield_project");
    } else {
        pass("every catalog star's cached projection is within 0.05 px of starfield_project");
    }
    if ((culled > 0) != (witness_index >= 0)) {
        fail("the witness row of a paired phase disagrees with the phase's culled count");
    } else {
        pass("a paired phase's witness row names a star it culled, or none where it culled none");
    }
}

/* Read the whole file, mirroring the header validation of catalog_load. */
static int read_catalog(const char *path, uint8_t *body, int capacity)
{
    FILE *file = fopen(path, "rb");
    uint8_t header[PIPE_HEADER_BYTES];
    long size;
    long body_bytes;
    int record_count;

    if (file == NULL) {
        fail("stars.bin could not be opened");
        return -1;
    }
    if (fseek(file, 0, SEEK_END) != 0) {
        fail("stars.bin could not be seeked");
        fclose(file);
        return -1;
    }
    size = ftell(file);
    rewind(file);

    if (size < PIPE_HEADER_BYTES) {
        fail("stars.bin is shorter than its 16-byte header");
        fclose(file);
        return -1;
    }
    if (fread(header, 1, PIPE_HEADER_BYTES, file) != PIPE_HEADER_BYTES) {
        fail("stars.bin header could not be read");
        fclose(file);
        return -1;
    }
    if (memcmp(header, PIPE_MAGIC, sizeof(PIPE_MAGIC) - 1) != 0) {
        fail("the magic is not N64P");
        fclose(file);
        return -1;
    }
    if (le_u16(header + 4) != PIPE_FORMAT_VERSION) {
        fail("the format version is not 1");
        fclose(file);
        return -1;
    }
    if (le_u16(header + 6) != PIPE_RECORD_BYTES) {
        fail("the record size is not 16");
        fclose(file);
        return -1;
    }

    body_bytes = size - PIPE_HEADER_BYTES;
    if (body_bytes % PIPE_RECORD_BYTES != 0) {
        fail("the records do not fill a whole record");
        fclose(file);
        return -1;
    }
    record_count = (int)le_u32(header + 8);
    if (record_count != (int)(body_bytes / PIPE_RECORD_BYTES)) {
        fail("record_count does not follow from the file size");
        fclose(file);
        return -1;
    }
    if (record_count <= 0) {
        fail("stars.bin has no records");
        fclose(file);
        return -1;
    }
    if (record_count > capacity) {
        fail("stars.bin has more records than the mirror holds");
        fclose(file);
        return -1;
    }
    if (fread(body, PIPE_RECORD_BYTES, (size_t)record_count, file) !=
        (size_t)record_count) {
        fail("fewer record bytes than the header says");
        fclose(file);
        return -1;
    }
    fclose(file);

    report("magic", "N64P");
    report("version", "%u", (unsigned)le_u16(header + 4));
    report("record_size", "%u", (unsigned)le_u16(header + 6));
    report("cutoff_mag", "%.6f", le_f32(header + 12));
    return record_count;
}

int main(int argc, char **argv)
{
    static uint8_t body[PIPE_MAX_RECORDS * PIPE_RECORD_BYTES];
    struct sky_time time;
    int packed;
    int visible = 0;
    int drawn = 0;
    int star_lines = 0;
    int near_centre = 0;
    float x_min = PIPE_SCREEN_WIDTH, x_max = 0.0f;
    float y_min = PIPE_SCREEN_HEIGHT, y_max = 0.0f;
    float size_min = 1e9f, size_max = -1e9f;
    float vmag_bright = 1e9f, vmag_dim = -1e9f;
    float centre_min_dist = 1e9f;

    /* The cached-redraw mirror's frame state and its per-phase counters. */
    struct star_view view;
    struct star_view pair_view;
    int cache_drawn = 0;
    int idle_drawn = 0;
    int push_drawn = 0;
    int wrap_drawn = 0;
    int clamp_drawn = 0;
    int pin_drawn = 0;
    int reference_drawn = 0;
    int push_reference_drawn = 0;
    int wrap_reference_drawn = 0;
    int clamp_reference_drawn = 0;
    int pin_reference_drawn = 0;
    int rebuilds_before = 0;
    int reuses_before = 0;
    int idle_rebuilds = 0;
    int idle_reuses = 0;
    int push_rebuilds = 0;
    int wrap_rebuilds = 0;
    int clamp_rebuilds = 0;
    int pin_reuses = 0;
    int reuse_identical = 0;

    (void)argc;
    if (argc < 2) {
        printf("usage: pipeline_harness <path-to-stars.bin>\n");
        return 2;
    }

    packed = read_catalog(argv[1], body, PIPE_MAX_RECORDS);
    if (packed < 0) {
        printf("result FAIL\n");
        return 1;
    }
    report("packed", "%d", packed);

    sky_time_build(PIPE_YEAR, PIPE_MONTH, PIPE_DAY, PIPE_HOUR, PIPE_MINUTE,
                   PIPE_SECOND, &SKY_OBSERVER_BEACON, &time);

    for (int i = 0; i < packed; i++) {
        const uint8_t *record = body + (size_t)i * PIPE_RECORD_BYTES;
        struct sky_radec of_date;
        struct sky_altaz horizon;
        struct star_screen screen;
        float ra_hours = le_f32(record);
        float dec_degrees = le_f32(record + 4);
        float vmag = le_f32(record + 8);
        float dx, dy, dist;

        sky_precess(ra_hours, dec_degrees, &time, &of_date);
        horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                            &time, &SKY_OBSERVER_BEACON);
        if (horizon.altitude_degrees <= 0.0f) {
            continue;
        }
        visible++;

        /* The kept star, in the order the ROM's g_sky_stars / g_star_draw /
         * g_star_screen hold it: above the horizon, before the screen cull. */
        kept_stars[visible - 1] = horizon;
        kept_vmag[visible - 1] = vmag;

        starfield_project(&horizon, &k_view, &screen);
        if (!screen.visible) {
            continue;
        }
        drawn++;

        if (screen.x < x_min) {
            x_min = screen.x;
        }
        if (screen.x > x_max) {
            x_max = screen.x;
        }
        if (screen.y < y_min) {
            y_min = screen.y;
        }
        if (screen.y > y_max) {
            y_max = screen.y;
        }

        {
            float size = starfield_magnitude_scale(vmag);
            if (size < size_min) {
                size_min = size;
            }
            if (size > size_max) {
                size_max = size;
            }
            report("star", "%.6f,%.6f,%.6f", screen.x, screen.y, size);
            star_lines++;
        }
        if (vmag < vmag_bright) {
            vmag_bright = vmag;
        }
        if (vmag > vmag_dim) {
            vmag_dim = vmag;
        }

        dx = screen.x - (PIPE_SCREEN_WIDTH - 1.0f) / 2.0f;
        dy = screen.y - (PIPE_SCREEN_HEIGHT - 1.0f) / 2.0f;
        dist = sky_sqrtf(dx * dx + dy * dy);
        if (dist < centre_min_dist) {
            centre_min_dist = dist;
        }
        if (abs_f(dx) <= 20.0f && abs_f(dy) <= 20.0f) {
            near_centre++;
        }
    }

    report("visible", "%d", visible);
    report("drawn", "%d", drawn);
    report("star_lines", "%d", star_lines);
    report("near_centre", "%d", near_centre);
    report("centre_min_dist", "%.6f", centre_min_dist);
    report("x_min", "%.6f", x_min);
    report("x_max", "%.6f", x_max);
    report("y_min", "%.6f", y_min);
    report("y_max", "%.6f", y_max);
    report("size_min", "%.6f", size_min);
    report("size_max", "%.6f", size_max);
    report("vmag_bright", "%.6f", vmag_bright);
    report("vmag_dim", "%.6f", vmag_dim);

    /* ---- the idle-view cached redraw, over the kept stars the loop collected ----
     *
     * Six frames of one night, in the order a player would live through them: the
     * opening view (the cache has nothing to compare against, so it builds), a frame
     * with the stick in its deadzone (the view is bit-identical, so the cache is
     * reused and nothing is projected), a stick push, a push that carries azimuth past
     * 360 and wraps it, and a push that carries altitude past 90 and clamps it --
     * followed by one more frame pushing the same way against the clamp, where the view
     * stops moving and the cache is reused again.  Each frame is compared with the
     * uncached reference pass at the same look direction. */
    kept_count = visible;
    cached_precompute();

    /* The paired projection pass at the same four look directions: the two paths
     * measured on the star_screen they return, before the draw layer's clamping. */
    pair_view = k_view;
    pair_pass("pair_open", &pair_view);
    starfield_apply_view(3.0f, 2.0f, &pair_view);
    pair_pass("pair_push", &pair_view);
    starfield_apply_view(356.0f, 0.0f, &pair_view);
    pair_pass("pair_wrap", &pair_view);
    starfield_apply_view(0.0f, 60.0f, &pair_view);
    pair_pass("pair_clamp", &pair_view);

    report("pair_cases", "%d", pair_total_cases);
    report("pair_culled", "%d", pair_total_culled);
    report("pair_mismatches", "%d", pair_total_mismatches);
    report("pair_max_dx", "%.6f", pair_max_dx);
    report("pair_max_dy", "%.6f", pair_max_dy);

    if (pair_total_cases != 4 * kept_count) {
        fail("the paired projection pass did not walk every kept star at every look direction");
    } else {
        pass("the paired projection pass walks every kept star at four look directions");
    }
    /* A look direction at the zenith has no catalog star past its 90 degree asymptote --
     * every kept star is above the horizon, so every one of them is within 90 degrees of
     * straight up -- which is why the cull is measured on the total rather than per phase. */
    if (pair_total_culled <= 0) {
        fail("no catalog star of any look direction was culled on its forward component");
    } else {
        pass("the forward-component cull covers catalog stars of the panned look directions");
    }

    view = k_view;
    uncached_pass(&view, &reference_drawn, reference_greys);
    cache_refresh(&view);
    cached_pass(&cache_drawn, cache_greys);
    compare_pass("cache_open", cache_drawn, reference_drawn);

    rebuilds_before = cache_rebuilds;
    reuses_before = cache_reuses;
    memcpy(reuse_snapshot, cached_rects, sizeof reuse_snapshot);
    starfield_apply_view(0.0f, 0.0f, &view);
    cache_refresh(&view);
    cached_pass(&idle_drawn, cache_greys);
    compare_pass("cache_idle", idle_drawn, reference_drawn);
    idle_rebuilds = cache_rebuilds - rebuilds_before;
    idle_reuses = cache_reuses - reuses_before;
    reuse_identical = memcmp(reuse_snapshot, cached_rects, sizeof reuse_snapshot) == 0 ? 1 : 0;

    rebuilds_before = cache_rebuilds;
    starfield_apply_view(3.0f, 2.0f, &view);
    uncached_pass(&view, &push_reference_drawn, reference_greys);
    cache_refresh(&view);
    cached_pass(&push_drawn, cache_greys);
    compare_pass("cache_push", push_drawn, push_reference_drawn);
    push_rebuilds = cache_rebuilds - rebuilds_before;

    rebuilds_before = cache_rebuilds;
    starfield_apply_view(356.0f, 0.0f, &view);
    uncached_pass(&view, &wrap_reference_drawn, reference_greys);
    cache_refresh(&view);
    cached_pass(&wrap_drawn, cache_greys);
    compare_pass("cache_wrap", wrap_drawn, wrap_reference_drawn);
    wrap_rebuilds = cache_rebuilds - rebuilds_before;

    rebuilds_before = cache_rebuilds;
    reuses_before = cache_reuses;
    starfield_apply_view(0.0f, 60.0f, &view);
    uncached_pass(&view, &clamp_reference_drawn, reference_greys);
    cache_refresh(&view);
    cached_pass(&clamp_drawn, cache_greys);
    compare_pass("cache_clamp", clamp_drawn, clamp_reference_drawn);
    clamp_rebuilds = cache_rebuilds - rebuilds_before;

    reuses_before = cache_reuses;
    starfield_apply_view(0.0f, 60.0f, &view);
    uncached_pass(&view, &pin_reference_drawn, reference_greys);
    cache_refresh(&view);
    cached_pass(&pin_drawn, cache_greys);
    compare_pass("cache_pin", pin_drawn, pin_reference_drawn);
    pin_reuses = cache_reuses - reuses_before;

    report("cache_kept", "%d", kept_count);
    report("cache_rebuilds", "%d", cache_rebuilds);
    report("cache_reuses", "%d", cache_reuses);
    report("cache_idle_rebuilds", "%d", idle_rebuilds);
    report("cache_idle_reuses", "%d", idle_reuses);
    report("cache_push_rebuilds", "%d", push_rebuilds);
    report("cache_wrap_rebuilds", "%d", wrap_rebuilds);
    report("cache_clamp_rebuilds", "%d", clamp_rebuilds);
    report("cache_pin_reuses", "%d", pin_reuses);
    report("cache_reuse_identical", "%d", reuse_identical);
    report("cache_az_deg", "%.6f", view.azimuth_degrees);
    report("cache_alt_deg", "%.6f", view.altitude_degrees);

    if (visible <= 0) {
        fail("no packed star is above the horizon at the fixed instant");
    } else {
        pass("at least one packed star is above the horizon");
    }
    if (drawn <= 0) {
        fail("no above-horizon star projects into the opening view");
    } else {
        pass("at least one above-horizon star is drawn on screen");
    }
    if (drawn > visible || visible > packed) {
        fail("drawn/visible/packed counts are not nested");
    } else {
        pass("drawn <= visible <= packed");
    }
    if (star_lines != drawn) {
        fail("the number of pipeline star lines is not the drawn count");
    } else {
        pass("one pipeline star line per drawn star");
    }
    if (x_min < 0.0f || x_max > PIPE_SCREEN_WIDTH - 1.0f ||
        y_min < 0.0f || y_max > PIPE_SCREEN_HEIGHT - 1.0f) {
        fail("a drawn star lands off the 320x240 screen");
    } else {
        pass("every drawn star lands on the 320x240 screen");
    }
    if (size_min < 1.0f || size_max > 3.0f) {
        fail("a drawn star's point size leaves the [1, 3] px band");
    } else {
        pass("every drawn star's point size is within [1, 3] px");
    }
    if (near_centre <= 0) {
        fail("no packed star lands within 20 px of the view centre");
    } else {
        pass("packed stars fill the region around the view centre");
    }
    if (vmag_dim >= PIPE_CUTOFF_MAG) {
        fail("a drawn star is fainter than the packed 6.5 cutoff");
    } else {
        pass("every drawn star is brighter than the 6.5 magnitude cutoff");
    }
    if (kept_count != visible) {
        fail("the view cache does not hold a screen slot for every kept star");
    } else {
        pass("the view cache holds a screen slot for every kept star");
    }
    if (idle_rebuilds != 0 || idle_reuses != 1) {
        fail("a frame with the stick in its deadzone rebuilt the view cache");
    } else {
        pass("a frame with the stick in its deadzone reuses the view cache");
    }
    if (reuse_identical != 1) {
        fail("a reused cache draws rectangles other than the ones the frame that built it drew");
    } else {
        pass("a reused cache draws exactly the rectangles the frame that built it drew");
    }
    if (push_rebuilds != 1) {
        fail("a stick push did not rebuild the view cache in the same frame");
    } else {
        pass("a stick push rebuilds the view cache in the same frame");
    }
    if (wrap_rebuilds != 1) {
        fail("a look direction wrapped past 360 degrees did not rebuild the view cache");
    } else {
        pass("a look direction wrapped past 360 degrees rebuilds the view cache");
    }
    if (clamp_rebuilds != 1) {
        fail("a look direction clamped at 90 degrees did not rebuild the view cache");
    } else {
        pass("a look direction clamped at 90 degrees rebuilds the view cache");
    }
    if (pin_reuses != 1) {
        fail("a frame still pushing against the 90 degree clamp rebuilt the view cache");
    } else {
        pass("a frame still pushing against the 90 degree clamp reuses the view cache");
    }
    if (view.altitude_degrees != 90.0f) {
        fail("the pinned look direction is not at the 90 degree altitude clamp");
    } else {
        pass("the pinned look direction sits at the 90 degree altitude clamp");
    }
    if (cache_rebuilds != 4 || cache_reuses != 2) {
        fail("the six frames rebuilt or reused the view cache a different number of times");
    } else {
        pass("the six frames rebuild the cache four times and reuse it twice");
    }

    if (g_failures == 0) {
        printf("result PASS\n");
        return 0;
    }
    printf("pipeline failures %d\n", g_failures);
    printf("result FAIL\n");
    return 1;
}
