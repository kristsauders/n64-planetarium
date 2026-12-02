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
   No emulator, no libdragon and no display calls: only libc stdio and the host
   link of src/sky/ and src/render/.  Build and run it with tests/
   test_catalog_render_pipeline.py, or as part of `make test`. */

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

    if (g_failures == 0) {
        printf("result PASS\n");
        return 0;
    }
    printf("pipeline failures %d\n", g_failures);
    printf("result FAIL\n");
    return 1;
}
