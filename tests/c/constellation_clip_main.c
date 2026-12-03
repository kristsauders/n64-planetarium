/* Host mirror of the constellation clip: the packed stick figures through the
 * real C sky core and the whole-segment rule of src/render/starfield.c.

   This is not the projection unit harness (tests/c/starfield_main.c) and not the
   packer's byte-level test (tools/pack_constellations.py).  It walks the bytes
   tools/pack_constellations.py stages, in the order a ROM frame would:

     1. constellations_load: read a little-endian constellations.bin from argv[1]
        and validate its header the way a ROM loader must (magic N64C, version 1,
        record size 16, reserved flags 0, record_count following from the file
        size);
     2. precess: turn each packed endpoint (RA degrees, Dec degrees, J2000) into
        hours, precess it to the equator and equinox of the one fixed instant
        (2026-11-29T03:00:00Z over SKY_OBSERVER_BEACON) with sky_precess, and put
        it in the site's horizon frame with sky_altaz_from_equatorial;
     3. horizon reject: a segment with an endpoint at or below the horizon is
        skipped whole, before any projection, because the PRD's whole-segment rule
        asks for both ends above the horizon;
     4. cached projection: one starfield_build_basis for the opening view (azimuth
        180, altitude 30) and one starfield_unit_vector per endpoint, so every
        candidate segment is projected with
        starfield_project_segment_vector -- the dot-product and division pass --
        and compared endpoint by endpoint with the uncached starfield_project at
        the same look direction;
     5. clip counts: every segment lands in exactly one bucket -- drawn, or skipped
        below the horizon, skipped culled on the 90 degree asymptote, skipped
        outside the guard band -- and drawn plus skipped is the record count.

   It prints one `clip <key> <value>` line per measured fact, one
   `clip segment <index>,<start_x>,<start_y>,<end_x>,<end_y>` line per drawn
   segment, then a final `result PASS|FAIL` and exits nonzero if any invariant it
   states is violated -- including the one the ticket states hardest: no drawn
   segment may have a culled or below-horizon endpoint, and a skipped segment must
   carry four zero coordinates so no caller can hand an asymptote-sized coordinate
   to the rasteriser.

   No emulator, no libdragon and no display calls: only libc stdio and the host
   link of src/sky/ and src/render/.  Build and run it with
   tests/test_constellation_clip.py, which compares its counts and its per-segment
   endpoints with a Python reference computed from the same committed data. */

#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"
#include "src/sky/sky.h"

/* The format tools/pack_constellations.py writes, restated so this harness can
 * check the header the way a ROM loader has to. */
#define CLIP_MAGIC "N64C"
#define CLIP_FORMAT_VERSION 1
#define CLIP_HEADER_BYTES 16
#define CLIP_RECORD_BYTES 16
#define CLIP_RESERVED_FLAGS 0

/* The capacity the harness holds records in: a static buffer, as the ROM's loader
 * is, and larger than the 743 segments the committed GeoJSON packs. */
#define CLIP_MAX_RECORDS 1024

/* The fixed night rom/main.c runs, restated here so the mirror precesses the same
 * instant the console would. */
#define CLIP_YEAR 2026
#define CLIP_MONTH 11
#define CLIP_DAY 29
#define CLIP_HOUR 3
#define CLIP_MINUTE 0
#define CLIP_SECOND 0

/* The opening view rom/main.c initialises g_view with, which the segments are
 * clipped against. */
static const struct star_view k_view = {
    .azimuth_degrees = 180.0f,
    .altitude_degrees = 30.0f,
};

/* The screen the projection runs on: the fixed 90 x 67.5 degree view over 320x240. */
#define CLIP_SCREEN_HALF_WIDTH 160.0f
#define CLIP_SCREEN_HALF_HEIGHT 120.0f

/* docs/specs/N64P-5-prd.yaml allows a projection path newly added to this pipeline
 * 0.05 px per coordinate against the one it was measured against. */
#define CLIP_TOLERANCE 0.05f

/* The forward-component band starfield_project_vector culls inside
 * (STARFIELD_CULL_FORWARD_EPSILON), restated so this harness can name the segments
 * it counted as culled on that band rather than on a division. */
#define CLIP_CULL_FORWARD_EPSILON 1e-6f

/* How far the committed endpoints must sit from each clip boundary for the C and
 * the Python count of a bucket to be the same number rather than a lucky one: an
 * endpoint within this many degrees of the horizon, or of the 90 degree asymptote,
 * could land on either side of its test under float32 rounding. */
#define CLIP_BOUNDARY_MARGIN_DEGREES 1e-3f

static int g_failures;

static void report(const char *key, const char *format, ...)
{
    va_list args;

    va_start(args, format);
    printf("clip ");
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
    printf("clip check FAIL %s\n", detail);
    g_failures++;
}

static void pass(const char *detail)
{
    printf("clip check PASS %s\n", detail);
}

/* The startup tables the ROM's frame loop would build once: the of-date horizon
 * place and the site-frame unit vector of every packed endpoint, in record order
 * and with the two ends of one record adjacent. */
static struct sky_altaz clip_horizon[2 * CLIP_MAX_RECORDS];
static struct star_unit_vector clip_vectors[2 * CLIP_MAX_RECORDS];

/* The forward component of one endpoint against the look direction: the number
 * starfield_project_vector stops on, computed here so the harness can state which
 * bucket a segment landed in instead of reading it back out of a flag. */
static float forward_of(const struct star_basis *basis,
                        const struct star_unit_vector *vec)
{
    return basis->forward.north * vec->north + basis->forward.east * vec->east
           + basis->forward.up * vec->up;
}

/* The band test of PRD N64P-5 "Whole-segment skipping", stated on one endpoint so
 * the harness can say which endpoint put a segment outside the band. */
static int coordinate_in_band(float x, float y)
{
    return x >= STARFIELD_GUARD_BAND_MIN_X && x <= STARFIELD_GUARD_BAND_MAX_X
           && y >= STARFIELD_GUARD_BAND_MIN_Y && y <= STARFIELD_GUARD_BAND_MAX_Y;
}

/* Read the whole file, mirroring the header validation of a ROM constellation
 * loader: magic, version, record size, reserved flags, and a record_count that
 * follows from the file size rather than being believed. */
static int read_constellations(const char *path, uint8_t *body, int capacity)
{
    FILE *file = fopen(path, "rb");
    uint8_t header[CLIP_HEADER_BYTES];
    long size;
    long body_bytes;
    int record_count;

    if (file == NULL) {
        fail("constellations.bin could not be opened");
        return -1;
    }
    if (fseek(file, 0, SEEK_END) != 0) {
        fail("constellations.bin could not be seeked");
        fclose(file);
        return -1;
    }
    size = ftell(file);
    rewind(file);

    if (size < CLIP_HEADER_BYTES) {
        fail("constellations.bin is shorter than its 16-byte header");
        fclose(file);
        return -1;
    }
    if (fread(header, 1, CLIP_HEADER_BYTES, file) != CLIP_HEADER_BYTES) {
        fail("constellations.bin header could not be read");
        fclose(file);
        return -1;
    }
    if (memcmp(header, CLIP_MAGIC, sizeof(CLIP_MAGIC) - 1) != 0) {
        fail("the magic is not N64C");
        fclose(file);
        return -1;
    }
    if (le_u16(header + 4) != CLIP_FORMAT_VERSION) {
        fail("the format version is not 1");
        fclose(file);
        return -1;
    }
    if (le_u16(header + 6) != CLIP_RECORD_BYTES) {
        fail("the record size is not 16");
        fclose(file);
        return -1;
    }
    if (le_u32(header + 12) != CLIP_RESERVED_FLAGS) {
        fail("the reserved flags are not 0");
        fclose(file);
        return -1;
    }

    body_bytes = size - CLIP_HEADER_BYTES;
    if (body_bytes % CLIP_RECORD_BYTES != 0) {
        fail("the records do not fill a whole record");
        fclose(file);
        return -1;
    }
    record_count = (int)le_u32(header + 8);
    if (record_count != (int)(body_bytes / CLIP_RECORD_BYTES)) {
        fail("record_count does not follow from the file size");
        fclose(file);
        return -1;
    }
    if (record_count <= 0) {
        fail("constellations.bin has no records");
        fclose(file);
        return -1;
    }
    if (record_count > capacity) {
        fail("constellations.bin has more records than the harness holds");
        fclose(file);
        return -1;
    }
    if (fread(body, CLIP_RECORD_BYTES, (size_t)record_count, file) !=
        (size_t)record_count) {
        fail("fewer record bytes than the header says");
        fclose(file);
        return -1;
    }
    fclose(file);

    report("magic", "N64C");
    report("version", "%u", (unsigned)le_u16(header + 4));
    report("record_size", "%u", (unsigned)le_u16(header + 6));
    report("reserved", "%u", (unsigned)le_u32(header + 12));
    return record_count;
}

static float right_of(const struct star_basis *basis,
                      const struct star_unit_vector *vec)
{
    return basis->right.north * vec->north + basis->right.east * vec->east
           + basis->right.up * vec->up;
}

static float up_of(const struct star_basis *basis,
                   const struct star_unit_vector *vec)
{
    return basis->up.north * vec->north + basis->up.east * vec->east
           + basis->up.up * vec->up;
}

/* The angular distance of one endpoint from the look direction, the same
 * atan2-of-the-transverse-magnitude construction starfield_project uses.  The
 * harness needs the number itself to state how far the committed endpoints sit
 * from the 90 degree asymptote it culls on. */
static float separation_of(const struct star_basis *basis,
                           const struct star_unit_vector *vec)
{
    float forward = forward_of(basis, vec);
    float right = right_of(basis, vec);
    float up = up_of(basis, vec);
    float transverse = sky_sqrtf(right * right + up * up);

    return sky_rad_to_deg(atan2f(transverse, forward));
}

/* One endpoint's whole eligibility against the look direction: above the horizon,
 * in front of the asymptote, and inside the guard band at its projected place. */
static int endpoint_is_eligible(const struct star_basis *basis, int index,
                                const struct star_screen *screen)
{
    return clip_horizon[index].altitude_degrees > 0.0f
           && forward_of(basis, &clip_vectors[index]) > CLIP_CULL_FORWARD_EPSILON
           && coordinate_in_band(screen->x, screen->y);
}

int main(int argc, char **argv)
{
    static uint8_t body[CLIP_MAX_RECORDS * CLIP_RECORD_BYTES];
    struct sky_time time;
    struct star_basis basis;
    struct sky_radec of_date;
    int total;
    int above_horizon = 0;
    int skipped_below = 0;
    int skipped_culled = 0;
    int skipped_band = 0;
    int skipped = 0;
    int drawn = 0;
    int segment_lines = 0;
    int cached_mismatches = 0;
    int drawn_violations = 0;
    int skipped_not_zeroed = 0;
    int band_disagreements = 0;
    float max_dx = 0.0f;
    float max_dy = 0.0f;
    float margin_altitude = 1e9f;
    float margin_asymptote = 1e9f;
    float x_min = 1e9f, x_max = -1e9f, y_min = 1e9f, y_max = -1e9f;

    if (argc < 2) {
        printf("usage: constellation_clip_harness <path-to-constellations.bin>\n");
        return 2;
    }

    total = read_constellations(argv[1], body, CLIP_MAX_RECORDS);
    if (total < 0) {
        printf("result FAIL\n");
        return 1;
    }
    report("total", "%d", total);

    sky_time_build(CLIP_YEAR, CLIP_MONTH, CLIP_DAY, CLIP_HOUR, CLIP_MINUTE,
                   CLIP_SECOND, &SKY_OBSERVER_BEACON, &time);

    /* Pass 1: the startup precompute the ROM's frame loop does once -- the of-date
     * horizon place and the site-frame unit vector of every packed endpoint.  The
     * packed RA is degrees, so it is normalised into [0, 360) and divided by 15 to
     * the hours sky_precess wants, exactly as the console would. */
    for (int i = 0; i < total; i++) {
        const uint8_t *record = body + (size_t)i * CLIP_RECORD_BYTES;
        const float ends[4] = {le_f32(record), le_f32(record + 4),
                               le_f32(record + 8), le_f32(record + 12)};

        for (int end = 0; end < 2; end++) {
            float ra_hours = skytime_normalize_deg(ends[2 * end]) / 15.0f;
            float dec_degrees = ends[2 * end + 1];
            struct sky_altaz *horizon = &clip_horizon[2 * i + end];

            sky_precess(ra_hours, dec_degrees, &time, &of_date);
            *horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                                 &time, &SKY_OBSERVER_BEACON);
            starfield_unit_vector(horizon->altitude_degrees, horizon->azimuth_degrees,
                                  &clip_vectors[2 * i + end]);
        }
    }
    report("endpoints", "%d", 2 * total);

    starfield_build_basis(&k_view, &basis);
    report("view_az", "%.6f", k_view.azimuth_degrees);
    report("view_alt", "%.6f", k_view.altitude_degrees);

    /* How far the committed endpoints sit from the two boundaries the clip tests,
     * so the bucket counts below are counts of the data and not of rounding. */
    for (int i = 0; i < 2 * total; i++) {
        float altitude_margin = abs_f(clip_horizon[i].altitude_degrees);
        float asymptote_margin = abs_f(separation_of(&basis, &clip_vectors[i]) - 90.0f);

        if (altitude_margin < margin_altitude) {
            margin_altitude = altitude_margin;
        }
        if (asymptote_margin < margin_asymptote) {
            margin_asymptote = asymptote_margin;
        }
    }
    report("margin_altitude_deg", "%.6f", margin_altitude);
    report("margin_asymptote_deg", "%.6f", margin_asymptote);

    /* Pass 2: the clip itself.  Each segment is projected with the cached basis
     * over the startup endpoint vectors, checked against the uncached per-endpoint
     * projection at the same look direction, and put in exactly one bucket. */
    for (int i = 0; i < total; i++) {
        const int first = 2 * i;
        const int second = 2 * i + 1;
        struct star_screen start_screen;
        struct star_screen end_screen;
        struct star_screen start_ref;
        struct star_screen end_ref;
        struct star_segment_screen raw;
        struct star_segment_screen segment;
        int both_above;
        int in_front;
        int band;
        float dx;
        float dy;

        both_above = clip_horizon[first].altitude_degrees > 0.0f
                     && clip_horizon[second].altitude_degrees > 0.0f;
        if (!both_above) {
            skipped_below++;
            starfield_project_segment_vector(&clip_vectors[first], &clip_vectors[second],
                                             &basis, &segment);
            if (segment.drawable != 0 || segment.start_x != 0.0f || segment.start_y != 0.0f
                || segment.end_x != 0.0f || segment.end_y != 0.0f) {
                skipped_not_zeroed++;
            }
            continue;
        }
        above_horizon++;

        starfield_project_vector(&clip_vectors[first], &basis, &start_screen);
        starfield_project_vector(&clip_vectors[second], &basis, &end_screen);
        starfield_project(&clip_horizon[first], &k_view, &start_ref);
        starfield_project(&clip_horizon[second], &k_view, &end_ref);

        dx = abs_f(start_screen.x - start_ref.x);
        dy = abs_f(start_screen.y - start_ref.y);
        if (abs_f(end_screen.x - end_ref.x) > dx) {
            dx = abs_f(end_screen.x - end_ref.x);
        }
        if (abs_f(end_screen.y - end_ref.y) > dy) {
            dy = abs_f(end_screen.y - end_ref.y);
        }
        if (!isfinite(dx) || !isfinite(dy) || !isfinite(start_screen.x)
            || !isfinite(start_screen.y) || !isfinite(end_screen.x)
            || !isfinite(end_screen.y)) {
            cached_mismatches++;
        } else {
            if (dx > max_dx) {
                max_dx = dx;
            }
            if (dy > max_dy) {
                max_dy = dy;
            }
            if (dx > CLIP_TOLERANCE || dy > CLIP_TOLERANCE) {
                cached_mismatches++;
            }
        }

        in_front = forward_of(&basis, &clip_vectors[first]) > CLIP_CULL_FORWARD_EPSILON
                   && forward_of(&basis, &clip_vectors[second]) > CLIP_CULL_FORWARD_EPSILON;
        if (!in_front) {
            skipped_culled++;
            starfield_project_segment_vector(&clip_vectors[first], &clip_vectors[second],
                                             &basis, &segment);
            if (segment.drawable != 0 || segment.start_x != 0.0f || segment.start_y != 0.0f
                || segment.end_x != 0.0f || segment.end_y != 0.0f) {
                skipped_not_zeroed++;
            }
            continue;
        }

        raw.start_x = start_screen.x;
        raw.start_y = start_screen.y;
        raw.end_x = end_screen.x;
        raw.end_y = end_screen.y;
        raw.drawable = 0;
        band = starfield_segment_in_guard_band(&raw);
        if (band != (coordinate_in_band(raw.start_x, raw.start_y)
                     && coordinate_in_band(raw.end_x, raw.end_y))) {
            band_disagreements++;
        }
        if (!band) {
            skipped_band++;
            starfield_project_segment_vector(&clip_vectors[first], &clip_vectors[second],
                                             &basis, &segment);
            if (segment.drawable != 0 || segment.start_x != 0.0f || segment.start_y != 0.0f
                || segment.end_x != 0.0f || segment.end_y != 0.0f) {
                skipped_not_zeroed++;
            }
            continue;
        }

        starfield_project_segment_vector(&clip_vectors[first], &clip_vectors[second],
                                         &basis, &segment);
        if (segment.drawable != 1 || segment.start_x != start_screen.x
            || segment.start_y != start_screen.y || segment.end_x != end_screen.x
            || segment.end_y != end_screen.y) {
            cached_mismatches++;
        }
        if (!endpoint_is_eligible(&basis, first, &start_screen)
            || !endpoint_is_eligible(&basis, second, &end_screen)) {
            drawn_violations++;
        }

        drawn++;
        segment_lines++;
        if (segment.start_x < x_min) {
            x_min = segment.start_x;
        }
        if (segment.start_x > x_max) {
            x_max = segment.start_x;
        }
        if (segment.end_x > x_max) {
            x_max = segment.end_x;
        }
        if (segment.end_x < x_min) {
            x_min = segment.end_x;
        }
        if (segment.start_y < y_min) {
            y_min = segment.start_y;
        }
        if (segment.start_y > y_max) {
            y_max = segment.start_y;
        }
        if (segment.end_y > y_max) {
            y_max = segment.end_y;
        }
        if (segment.end_y < y_min) {
            y_min = segment.end_y;
        }
        report("segment", "%d,%.6f,%.6f,%.6f,%.6f", i, segment.start_x, segment.start_y,
               segment.end_x, segment.end_y);
    }

    skipped = skipped_below + skipped_culled + skipped_band;

    report("above_horizon", "%d", above_horizon);
    report("drawn", "%d", drawn);
    report("skipped", "%d", skipped);
    report("skipped_below_horizon", "%d", skipped_below);
    report("skipped_culled", "%d", skipped_culled);
    report("skipped_band", "%d", skipped_band);
    report("segment_lines", "%d", segment_lines);
    report("cached_mismatches", "%d", cached_mismatches);
    report("band_disagreements", "%d", band_disagreements);
    report("drawn_endpoint_violations", "%d", drawn_violations);
    report("skipped_not_zeroed", "%d", skipped_not_zeroed);
    report("max_dx", "%.6f", max_dx);
    report("max_dy", "%.6f", max_dy);
    report("x_min", "%.6f", x_min);
    report("x_max", "%.6f", x_max);
    report("y_min", "%.6f", y_min);
    report("y_max", "%.6f", y_max);

    if (drawn + skipped != total) {
        fail("drawn plus skipped is not the record count");
    } else {
        pass("drawn plus skipped is the total number of packed segments");
    }
    if (skipped != skipped_below + skipped_culled + skipped_band) {
        fail("the skipped total is not the sum of its three reasons");
    } else {
        pass("every skipped segment names one of the three skip reasons");
    }
    if (drawn <= 0 || skipped <= 0) {
        fail("the clip drew nothing or skipped nothing over the packed stick figures");
    } else {
        pass("the clip draws some packed segments and skips others");
    }
    if (above_horizon <= 0 || drawn > above_horizon || above_horizon > total) {
        fail("drawn/above_horizon/total are not nested");
    } else {
        pass("drawn <= above-horizon segments <= total segments");
    }
    if (skipped_below <= 0 || skipped_culled <= 0) {
        fail("no packed segment was skipped below the horizon or on the asymptote");
    } else {
        pass("the horizon and the asymptote each skip packed segments");
    }
    if (segment_lines != drawn) {
        fail("the number of clip segment lines is not the drawn count");
    } else {
        pass("one clip segment line per drawn segment");
    }
    if (cached_mismatches != 0) {
        fail("the cached segment projection disagrees with starfield_project");
    } else {
        pass("the cached segment projection reproduces starfield_project per endpoint");
    }
    if (max_dx > CLIP_TOLERANCE || max_dy > CLIP_TOLERANCE) {
        fail("a projected segment endpoint is more than 0.05 px from starfield_project");
    } else {
        pass("every projected segment endpoint is within 0.05 px of starfield_project");
    }
    if (band_disagreements != 0) {
        fail("starfield_segment_in_guard_band disagrees with the guard band constants");
    } else {
        pass("starfield_segment_in_guard_band answers what the band constants say");
    }
    if (drawn_violations != 0) {
        fail("a drawn segment has a culled or below-horizon or out-of-band endpoint");
    } else {
        pass("no drawn segment has a culled or below-horizon endpoint");
    }
    if (skipped_not_zeroed != 0) {
        fail("a skipped segment carries coordinates other than four zeros");
    } else {
        pass("every skipped segment is reported with four zero coordinates");
    }
    if (x_min > x_max || y_min > y_max) {
        fail("the drawn endpoint bounds are inverted");
    } else if (x_min < STARFIELD_GUARD_BAND_MIN_X || x_max > STARFIELD_GUARD_BAND_MAX_X
               || y_min < STARFIELD_GUARD_BAND_MIN_Y || y_max > STARFIELD_GUARD_BAND_MAX_Y) {
        fail("a drawn segment endpoint lies outside the guard band");
    } else {
        pass("every drawn segment endpoint lies inside the guard band");
    }
    if (margin_altitude < CLIP_BOUNDARY_MARGIN_DEGREES
        || margin_asymptote < CLIP_BOUNDARY_MARGIN_DEGREES) {
        fail("a packed endpoint sits on a clip boundary rather than clear of it");
    } else {
        pass("every packed endpoint sits clear of the horizon and the asymptote");
    }

    if (g_failures == 0) {
        printf("result PASS\n");
        return 0;
    }
    printf("clip failures %d\n", g_failures);
    printf("result FAIL\n");
    return 1;
}
