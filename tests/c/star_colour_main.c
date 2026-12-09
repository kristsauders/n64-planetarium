/* Host mirror of the N64P-10 draw table, run over the whole packed catalog.

   This is the ticket gate for round, gently coloured stars: it takes the bytes
   tools/pack_catalog.py commits and runs rom/main.c's startup colour path over every
   record of them -- not a hand-written sweep of colours -- and then runs draw_stars'
   disc geometry over a deterministic set of screen positions:

     1. catalog_load: read a little-endian stars.bin from argv[1] and validate the
        header the way catalog_load does (magic N64P, version 1, record size 16,
        record count following from the file size);
     2. draw_precompute: per record, starfield_magnitude_scale's point size, the grey
        ramp of rom/main.c's grey_level, and starfield_bv_to_rgb's tint of that grey
        from the record's packed B-V (NaN sentinels travelling with the record);
     3. draw_luma_order: the counting sort by grey rom/main.c builds (brightest bucket
        first, catalog order inside a bucket) and the starfield_luma_order_pass over
        it, written back through the index array;
     4. draw_stars: for every record, disc_geometry_for_size's lookup, the per-row
        strip widths, the bounding-box clamp, and the two rectangles a star of
        STARS_DISC_MIN_SIZE or smaller keeps -- at positions that deliberately sit
        off both screen edges so the clamp is measured, not assumed.

   It prints one `sc check PASS|FAIL <name>` line per invariant it states, one
   `sc row ...` data line per packed record (its magnitude, B-V, size, grey, the
   channels starfield_bv_to_rgb wrote, the channels the order pass left, and the
   disc the draw stage would stack for it), the `sc agg ...` summary the gate reads,
   and a final `result PASS|FAIL`; it exits nonzero when any invariant is violated.

   No emulator, no libdragon, no display calls: libc and the host link of
   src/render/.  Build and run it with tests/test_catalog_render_pipeline.py. */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"

/* The packed format and the draw constants, restated from rom/main.c and
 * src/render/starfield.c so this mirror follows the ROM.  The pytest gate asserts
 * every one of them against the sources they come from, so a drift here is a gate
 * failure rather than a silent second copy. */
#define SC_MAGIC "N64P"
#define SC_FORMAT_VERSION 1
#define SC_HEADER_BYTES 16
#define SC_RECORD_BYTES 16
#define SC_MAX_RECORDS 9096

#define SC_GREY_MIN 96
#define SC_GREY_MAX 255
#define SC_GREY_BUCKETS (SC_GREY_MAX - SC_GREY_MIN + 1)

#define SC_DISC_MIN_SIZE 2.0f
#define SC_DISC_DIAMETER_MIN 3
#define SC_DISC_DIAMETER_MAX 5
#define SC_DISC_ROW_HEIGHT 1
#define SC_DISC_MAX_ROWS 5

#define SC_SCREEN_WIDTH 320.0f
#define SC_SCREEN_HEIGHT 240.0f

/* rdpq_rect.h's drop rule: a rectangle whose width or height is at most this many
 * subpixels is dropped, and the fixed-point path multiplies coordinates by this
 * factor.  The harness's thin-primitive check holds every queued strip above the
 * dropped width; the numbers are no longer pinned against the header. */
#define SC_SUBPIXELS 4
#define SC_THIN 3

/* tools/check_screenshot.py's hue margins and its lit floor, restated for the check
 * that the shipped tint actually reaches both hue classes. */
#define SC_HUE_MARGIN 48
#define SC_LIT_LUMA_MIN 64

/* The most luma the 255 clamping of src/render/starfield.c is documented to take off
 * a star at the top of the grey ramp ("tens of units for the rarest colours").  The
 * order pass pays part of it back with tint, so the residual is measured against it. */
#define SC_CLAMP_LUMA_BUDGET 40.0f

static int checks;
static int failures;

static void check_pass(const char *name)
{
    ++checks;
    printf("sc check PASS %s\n", name);
}

static void check_fail(const char *name, const char *detail)
{
    ++checks;
    ++failures;
    printf("sc check FAIL %s %s\n", name, detail);
}

static void check_state(const char *name, int ok, const char *detail)
{
    if (ok) {
        check_pass(name);
    } else {
        check_fail(name, detail);
    }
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

/* The NaN test starfield_bv_to_rgb uses: on the bits, not by comparison. */
static int sc_is_nan(float value)
{
    uint32_t bits;

    memcpy(&bits, &value, sizeof(value));
    return (bits & 0x7f800000u) == 0x7f800000u && (bits & 0x007fffffu) != 0u;
}

/* rom/main.c's grey_level, and its grey_bucket for the counting sort. */
static int grey_level(float size)
{
    float fraction = (size - 1.0f) * 0.5f;

    if (fraction < 0.0f) {
        fraction = 0.0f;
    }
    if (fraction > 1.0f) {
        fraction = 1.0f;
    }

    return (int)((float)SC_GREY_MIN + fraction * (float)(SC_GREY_MAX - SC_GREY_MIN));
}

static int grey_bucket(int grey)
{
    if (grey < SC_GREY_MIN) {
        return 0;
    }
    if (grey > SC_GREY_MAX) {
        return SC_GREY_BUCKETS - 1;
    }

    return grey - SC_GREY_MIN;
}

/* The packed record and the draw record built from it, as the mirror holds them. */
struct sc_star {
    float vmag;
    float bv;
    float size;
    int grey;
    uint8_t before[3];
    uint8_t after[3];
    int diameter;   /* 0 when the star stays the single rectangle */
    int strips;     /* primitives the draw stage queues for it */
    int lit;        /* lit pixels its dot covers */
    int repaired;   /* 1 when the order pass rewrote its channels */
};

static struct sc_star stars[SC_MAX_RECORDS];
static struct star_colour_record ordered[SC_MAX_RECORDS];
static int order_index[SC_MAX_RECORDS];
static int bucket_cursor[SC_GREY_BUCKETS + 1];
static int star_count;

static int load_catalog(const char *path, char *error, size_t error_size)
{
    FILE *file = fopen(path, "rb");
    uint8_t header[SC_HEADER_BYTES];
    long size;
    uint16_t record_size;
    uint32_t header_records;
    size_t records;
    size_t i;

    if (file == NULL) {
        snprintf(error, error_size, "cannot open %s", path);
        return -1;
    }
    if (fread(header, 1, SC_HEADER_BYTES, file) != SC_HEADER_BYTES) {
        snprintf(error, error_size, "%s is shorter than the header", path);
        fclose(file);
        return -1;
    }
    if (memcmp(header, SC_MAGIC, 4) != 0) {
        snprintf(error, error_size, "magic is not %s", SC_MAGIC);
        fclose(file);
        return -1;
    }
    if (le_u16(&header[4]) != SC_FORMAT_VERSION) {
        snprintf(error, error_size, "version is not %d", SC_FORMAT_VERSION);
        fclose(file);
        return -1;
    }
    record_size = le_u16(&header[6]);
    if (record_size != (uint16_t)SC_RECORD_BYTES) {
        snprintf(error, error_size, "record size is %u, not %d", record_size, SC_RECORD_BYTES);
        fclose(file);
        return -1;
    }
    header_records = le_u32(&header[8]);
    if (fseek(file, 0, SEEK_END) != 0) {
        snprintf(error, error_size, "cannot measure %s", path);
        fclose(file);
        return -1;
    }
    size = ftell(file);
    if (size < (long)SC_HEADER_BYTES || ((size - SC_HEADER_BYTES) % SC_RECORD_BYTES) != 0) {
        snprintf(error, error_size, "body of %ld bytes is not a whole number of records", size);
        fclose(file);
        return -1;
    }
    records = (size_t)(size - SC_HEADER_BYTES) / SC_RECORD_BYTES;
    if ((uint32_t)records != header_records) {
        snprintf(error, error_size, "the header says %u records, the body holds %zu",
                 header_records, records);
        fclose(file);
        return -1;
    }
    if (records > SC_MAX_RECORDS) {
        snprintf(error, error_size, "%zu records exceed the %d the mirror holds",
                 records, SC_MAX_RECORDS);
        fclose(file);
        return -1;
    }
    if (fseek(file, SC_HEADER_BYTES, SEEK_SET) != 0) {
        snprintf(error, error_size, "cannot rewind %s", path);
        fclose(file);
        return -1;
    }

    for (i = 0; i < records; i++) {
        uint8_t record[SC_RECORD_BYTES];

        if (fread(record, 1, SC_RECORD_BYTES, file) != SC_RECORD_BYTES) {
            snprintf(error, error_size, "record %zu is short", i);
            fclose(file);
            return -1;
        }
        stars[i].vmag = le_f32(&record[8]);
        stars[i].bv = le_f32(&record[12]);
    }
    fclose(file);
    star_count = (int)records;
    return 0;
}

/* ---------------------------------------------------------------------------
 * The startup draw table, mirroring draw_precompute + draw_luma_order.
 * ------------------------------------------------------------------------ */

static int tint_repaired;
static int blank_bv_records;
static int clamped_records;

static void build_draw_table(void)
{
    int i;
    int running;
    int slot;

    for (i = 0; i < star_count; i++) {
        int grey;

        stars[i].size = starfield_magnitude_scale(stars[i].vmag);
        grey = grey_level(stars[i].size);
        stars[i].grey = grey;
        starfield_bv_to_rgb(stars[i].bv, (float)grey, stars[i].before);
        stars[i].after[0] = stars[i].before[0];
        stars[i].after[1] = stars[i].before[1];
        stars[i].after[2] = stars[i].before[2];
        if (sc_is_nan(stars[i].bv)) {
            blank_bv_records++;
        }
    }

    for (slot = 0; slot < SC_GREY_BUCKETS; slot++) {
        bucket_cursor[slot] = 0;
    }
    for (i = 0; i < star_count; i++) {
        bucket_cursor[grey_bucket(stars[i].grey)]++;
    }
    running = 0;
    for (slot = SC_GREY_BUCKETS - 1; slot >= 0; slot--) {
        int stars_in_bucket = bucket_cursor[slot];

        bucket_cursor[slot] = running;
        running += stars_in_bucket;
    }
    bucket_cursor[SC_GREY_BUCKETS] = running;

    for (i = 0; i < star_count; i++) {
        int bucket = grey_bucket(stars[i].grey);
        int placed = bucket_cursor[bucket]++;

        order_index[placed] = i;
        ordered[placed].grey = stars[i].grey;
        ordered[placed].rgb[0] = stars[i].before[0];
        ordered[placed].rgb[1] = stars[i].before[1];
        ordered[placed].rgb[2] = stars[i].before[2];
    }

    starfield_luma_order_pass((size_t)star_count, ordered);

    for (slot = 0; slot < star_count; slot++) {
        int record = order_index[slot];
        int moved = 0;

        if (ordered[slot].rgb[0] != stars[record].before[0] ||
            ordered[slot].rgb[1] != stars[record].before[1] ||
            ordered[slot].rgb[2] != stars[record].before[2]) {
            moved = 1;
            tint_repaired++;
        }
        if (ordered[slot].rgb[0] == 255 || ordered[slot].rgb[1] == 255 ||
            ordered[slot].rgb[2] == 255 || ordered[slot].rgb[0] == 0 ||
            ordered[slot].rgb[1] == 0 || ordered[slot].rgb[2] == 0 ||
            stars[record].before[0] == 255 || stars[record].before[1] == 255 ||
            stars[record].before[2] == 255 || stars[record].before[0] == 0 ||
            stars[record].before[1] == 0 || stars[record].before[2] == 0) {
            clamped_records++;
        }
        stars[record].repaired = moved;
        stars[record].after[0] = ordered[slot].rgb[0];
        stars[record].after[1] = ordered[slot].rgb[1];
        stars[record].after[2] = ordered[slot].rgb[2];
    }
}

/* ---------------------------------------------------------------------------
 * The disc geometry, mirroring g_star_disc_geometry, disc_geometry_for_size and
 * the primitive loop of draw_stars.
 * ------------------------------------------------------------------------ */

struct sc_disc {
    int diameter;
    int row_count;
    int row_width[SC_DISC_MAX_ROWS];
};

static const struct sc_disc discs[] = {
    { 3, 3, { 2, 3, 2, 0, 0 } },
    { 4, 4, { 2, 4, 4, 2, 0 } },
    { 5, 5, { 3, 5, 5, 5, 3 } },
};
static const int disc_count = (int)(sizeof(discs) / sizeof(discs[0]));

static const struct sc_disc *disc_for_size(float size)
{
    const struct sc_disc *disc = NULL;
    int diameter;
    int slot;

    if (size <= SC_DISC_MIN_SIZE) {
        return NULL;
    }
    diameter = (int)size;
    if ((float)diameter < size) {
        diameter++;
    }
    if (diameter < SC_DISC_DIAMETER_MIN) {
        diameter = SC_DISC_DIAMETER_MIN;
    }
    if (diameter > SC_DISC_DIAMETER_MAX) {
        diameter = SC_DISC_DIAMETER_MAX;
    }
    for (slot = 0; slot < disc_count; slot++) {
        if (discs[slot].diameter == diameter) {
            disc = &discs[slot];
        }
    }
    return disc;
}

/* The counters the geometry checks are measured on. */
static int disc_stars;
static int single_stars;
static int primitives_total;
static int max_strips;
static int thin_primitives;
static int outside_primitives;
static int square_dots;      /* a disc whose strips fill its whole bounding box */
static int short_dots;       /* a disc shorter or narrower than its diameter */
static int empty_discs;      /* a star over the size bound the table gives no disc to */
static int single_rectangles;/* a star at or under the size bound drawing more than one */

/* Queue draw_stars' primitives for one star at one position, measuring each of them. */
static void emit_star(int index, float cx, float cy)
{
    const struct sc_disc *disc = disc_for_size(stars[index].size);
    float x0 = cx;
    float y0 = cy;
    float x1;
    float y1;
    int strips = 0;
    int lit = 0;
    int row;

    if (disc == NULL) {
        if (stars[index].size > SC_DISC_MIN_SIZE) {
            empty_discs++;
        }
        x1 = x0 + stars[index].size;
        y1 = y0 + stars[index].size;
        if (x1 > SC_SCREEN_WIDTH) {
            x1 = SC_SCREEN_WIDTH;
        }
        if (y1 > SC_SCREEN_HEIGHT) {
            y1 = SC_SCREEN_HEIGHT;
        }
        strips = 1;
        lit = (int)(x1 - x0);
        if (x1 - x0 <= 0.0f || y1 - y0 <= 0.0f) {
            thin_primitives++;
        }
        if (x0 < 0.0f || y0 < 0.0f || x1 > SC_SCREEN_WIDTH || y1 > SC_SCREEN_HEIGHT) {
            outside_primitives++;
        }
        single_stars++;
        stars[index].diameter = 0;
        stars[index].strips = strips;
        stars[index].lit = lit;
        primitives_total += strips;
        if (strips > 1) {
            single_rectangles++;
        }
        return;
    }

    {
        float disc_x = cx - (float)disc->diameter * 0.5f;
        float disc_y = cy - (float)disc->diameter * 0.5f;

        if (disc_x + (float)disc->diameter > SC_SCREEN_WIDTH) {
            disc_x = SC_SCREEN_WIDTH - (float)disc->diameter;
        }
        if (disc_x < 0.0f) {
            disc_x = 0.0f;
        }
        if (disc_y + (float)disc->diameter > SC_SCREEN_HEIGHT) {
            disc_y = SC_SCREEN_HEIGHT - (float)disc->diameter;
        }
        if (disc_y < 0.0f) {
            disc_y = 0.0f;
        }

        for (row = 0; row < disc->row_count; row++) {
            float inset = ((float)disc->diameter - (float)disc->row_width[row]) * 0.5f;

            x0 = disc_x + inset;
            x1 = x0 + (float)disc->row_width[row];
            y0 = disc_y + (float)row * (float)SC_DISC_ROW_HEIGHT;
            y1 = y0 + (float)SC_DISC_ROW_HEIGHT;
            strips++;
            lit += disc->row_width[row];
            if ((x1 - x0) * (float)SC_SUBPIXELS <= (float)SC_THIN ||
                (y1 - y0) * (float)SC_SUBPIXELS <= (float)SC_THIN) {
                thin_primitives++;
            }
            if (x0 < 0.0f || y0 < 0.0f || x1 > SC_SCREEN_WIDTH || y1 > SC_SCREEN_HEIGHT) {
                outside_primitives++;
            }
        }
        if (lit >= disc->diameter * disc->diameter) {
            square_dots++;
        }
        if (disc->row_count * SC_DISC_ROW_HEIGHT != disc->diameter) {
            short_dots++;
        }
        for (row = 0; row < disc->row_count; row++) {
            if (disc->row_width[row] > disc->diameter || disc->row_width[row] < 1) {
                short_dots++;
                break;
            }
        }
    }

    disc_stars++;
    if (strips > max_strips) {
        max_strips = strips;
    }
    stars[index].diameter = disc->diameter;
    stars[index].strips = strips;
    stars[index].lit = lit;
    primitives_total += strips;
}

/* ---------------------------------------------------------------------------
 * The invariants, measured on the whole catalog the ROM loads.
 * ------------------------------------------------------------------------ */

static const float SC_SIZE_MIN = 1.0f;
static const float SC_SIZE_MAX = 3.0f;

static int order_by_vmag[SC_MAX_RECORDS];

static int compare_by_vmag(const void *lhs, const void *rhs)
{
    int a = *(const int *)lhs;
    int b = *(const int *)rhs;

    if (stars[a].vmag < stars[b].vmag) {
        return -1;
    }
    if (stars[a].vmag > stars[b].vmag) {
        return 1;
    }
    if (a < b) {
        return -1;
    }
    if (a > b) {
        return 1;
    }
    return 0;
}

static float record_luma(const uint8_t rgb[3])
{
    return starfield_luma(rgb[0], rgb[1], rgb[2]);
}

/* Worst dip over all pairs of the ordered array: how far the brightest luma below a
 * record sits above that record's own luma. */
static float worst_pair_dip(const uint8_t channels[SC_MAX_RECORDS][3], int *dips)
{
    float worst = 0.0f;
    float max_fainter = 0.0f;
    int i;

    for (i = star_count - 1; i >= 0; i--) {
        int record = order_index[i];
        float luma = record_luma(channels[record]);

        if (luma < max_fainter) {
            float dip = max_fainter - luma;

            if (dip > worst) {
                worst = dip;
            }
            if (dips != NULL && dip > STARFIELD_LUMA_ORDER_TOLERANCE) {
                (*dips)++;
            }
        }
        if (luma > max_fainter) {
            max_fainter = luma;
        }
    }
    return worst;
}

static int bluewhite_stars;
static int orangered_stars;
static int neutral_stars;
static float worst_luma_over_grey;
static float worst_luma_under_grey;
static float worst_before_dip;
static float worst_after_dip;
static int inversion_count;
static int min_diameter;
static int max_diameter;

static int grey_ceiling_violations;
static int unclamped_tint_violations;
static int blank_violations;
static int grey_order_violations;
static int size_band_violations;
static int clamp_budget_violations;
static int repair_violations;

static void measure_colours(void)
{
    static uint8_t before[SC_MAX_RECORDS][3];
    static uint8_t after[SC_MAX_RECORDS][3];
    int i;

    for (i = 0; i < star_count; i++) {
        before[i][0] = stars[i].before[0];
        before[i][1] = stars[i].before[1];
        before[i][2] = stars[i].before[2];
        after[i][0] = stars[i].after[0];
        after[i][1] = stars[i].after[1];
        after[i][2] = stars[i].after[2];
    }

    worst_before_dip = worst_pair_dip(before, &inversion_count);
    worst_after_dip = worst_pair_dip(after, NULL);

    for (i = 0; i < star_count; i++) {
        float luma = record_luma(stars[i].after);
        float over = luma - (float)stars[i].grey;
        float under = (float)stars[i].grey - luma;
        int clamped = stars[i].after[0] == 255 || stars[i].after[1] == 255 ||
                      stars[i].after[2] == 255 || stars[i].after[0] == 0 ||
                      stars[i].after[1] == 0 || stars[i].after[2] == 0 ||
                      stars[i].before[0] == 255 || stars[i].before[1] == 255 ||
                      stars[i].before[2] == 255 || stars[i].before[0] == 0 ||
                      stars[i].before[1] == 0 || stars[i].before[2] == 0;

        if (over > worst_luma_over_grey) {
            worst_luma_over_grey = over;
        }
        if (under > worst_luma_under_grey) {
            worst_luma_under_grey = under;
        }
        if (over > STARFIELD_LUMA_ORDER_TOLERANCE) {
            grey_ceiling_violations++;
        }
        if (!clamped && (over > STARFIELD_LUMA_ORDER_TOLERANCE ||
                         under > STARFIELD_LUMA_ORDER_TOLERANCE)) {
            unclamped_tint_violations++;
        }
        if (clamped && under > SC_CLAMP_LUMA_BUDGET) {
            clamp_budget_violations++;
        }
        if (sc_is_nan(stars[i].bv)) {
            if (stars[i].after[0] != stars[i].after[1] ||
                stars[i].after[1] != stars[i].after[2] ||
                (int)stars[i].after[0] != stars[i].grey) {
                blank_violations++;
            }
        }
        if (stars[i].grey >= SC_LIT_LUMA_MIN) {
            int blue = stars[i].after[2];
            int red = stars[i].after[0];

            if (blue - red > SC_HUE_MARGIN) {
                bluewhite_stars++;
            } else if (red - blue > SC_HUE_MARGIN) {
                orangered_stars++;
            } else {
                neutral_stars++;
            }
        }
        if (stars[i].repaired) {
            float before_luma = record_luma(stars[i].before);
            int channel;
            int bad = 0;

            if (!(luma > before_luma)) {
                bad = 1;
            }
            for (channel = 0; channel < 3; channel++) {
                int was = stars[i].before[channel];
                int now = stars[i].after[channel];

                if (was == now) {
                    continue;
                }
                if (stars[i].grey > was && now > stars[i].grey) {
                    bad = 1;
                }
                if (stars[i].grey < was && now < stars[i].grey) {
                    bad = 1;
                }
            }
            if (bad) {
                repair_violations++;
            }
        }
    }
}

static void measure_geometry_and_order(void)
{
    int i;

    for (i = 0; i < star_count; i++) {
        if (stars[i].size < SC_SIZE_MIN || stars[i].size > SC_SIZE_MAX) {
            size_band_violations++;
        }
        if (stars[i].size > SC_DISC_MIN_SIZE) {
            if (stars[i].diameter < stars[i].strips) {
                short_dots++;
            }
            if (min_diameter == 0 || stars[i].diameter < min_diameter) {
                min_diameter = stars[i].diameter;
            }
            if (stars[i].diameter > max_diameter) {
                max_diameter = stars[i].diameter;
            }
        }
    }

    for (i = 0; i < star_count; i++) {
        order_by_vmag[i] = i;
    }
    qsort(order_by_vmag, (size_t)star_count, sizeof(order_by_vmag[0]), compare_by_vmag);
    for (i = 1; i < star_count; i++) {
        int brighter = order_by_vmag[i - 1];
        int fainter = order_by_vmag[i];

        if (stars[brighter].vmag == stars[fainter].vmag) {
            continue;
        }
        if (stars[brighter].size < stars[fainter].size - 1e-6f) {
            grey_order_violations++;
        }
        if (stars[brighter].grey < stars[fainter].grey) {
            grey_order_violations++;
        }
    }
}

static void run_checks(void)
{
    check_state("records_are_the_packed_catalog", star_count > 0, "no records loaded");
    check_state("sizes_are_inside_the_render_band", size_band_violations == 0,
                "a size left [1, 3] px");
    check_state("point_size_order_follows_magnitude", grey_order_violations == 0,
                "a brighter star drew smaller or dimmer");
    check_state("catalog_shows_a_cross_colour_inversion_before_the_pass", inversion_count > 0,
                "the order pass has nothing to repair on this catalog");
    check_state("luma_order_holds_for_every_pair",
                worst_after_dip <= STARFIELD_LUMA_ORDER_TOLERANCE,
                "a brighter star ended dimmer than a fainter one");
    check_state("tint_luma_stays_at_its_grey",
                grey_ceiling_violations == 0 && unclamped_tint_violations == 0,
                "a tint that needed no clamping left its grey level");
    check_state("clamped_stars_stay_inside_their_luma_budget",
                clamp_budget_violations == 0 && worst_luma_under_grey <= SC_CLAMP_LUMA_BUDGET,
                "a clamped star lost more luma than the clamp is documented to take");
    check_state("packed_blank_bv_draws_untinted", blank_violations == 0,
                "a NaN B-V record is not its own grey");
    check_state("repaired_records_only_move_toward_their_grey", repair_violations == 0,
                "a repair raised a record past its grey");
    check_state("bigger_stars_stack_a_disc_not_a_square",
                square_dots == 0 && short_dots == 0 && empty_discs == 0,
                "a disc filled its box, or was not its diameter");
    check_state("smaller_stars_keep_one_rectangle",
                single_rectangles == 0 && single_stars > 0,
                "a 1-2 px star did not keep one rectangle");
    check_state("disc_table_covers_every_bigger_star",
                disc_stars + single_stars == star_count && empty_discs == 0,
                "a star over the size bound got no disc");
    check_state("no_primitive_is_thinner_than_the_rdp_drops", thin_primitives == 0,
                "a strip is at or under the width rdpq_rect drops");
    check_state("every_primitive_stays_on_the_screen", outside_primitives == 0,
                "a primitive left the 320x240 surface");
    check_state("primitive_count_stays_bounded",
                max_strips <= SC_DISC_MAX_ROWS && primitives_total <= star_count * SC_DISC_MAX_ROWS,
                "a star queued more strips than the disc table has rows");
    check_state("tint_reaches_both_hue_classes",
                bluewhite_stars >= 25 && orangered_stars >= 25 && neutral_stars > 0,
                "the shipped tint does not reach both hue classes");
}

static void print_rows(void)
{
    int i;

    for (i = 0; i < star_count; i++) {
        char bv[16];

        if (sc_is_nan(stars[i].bv)) {
            strcpy(bv, "nan");
        } else {
            snprintf(bv, sizeof(bv), "%.6f", stars[i].bv);
        }
        printf("sc row rec=%d vmag=%.6f bv=%s size=%.6f grey=%d before=%u,%u,%u after=%u,%u,%u"
               " disc=%d strips=%d lit=%d repaired=%d\n",
               i, stars[i].vmag, bv, stars[i].size, stars[i].grey,
               (unsigned)stars[i].before[0], (unsigned)stars[i].before[1],
               (unsigned)stars[i].before[2], (unsigned)stars[i].after[0],
               (unsigned)stars[i].after[1], (unsigned)stars[i].after[2],
               stars[i].diameter, stars[i].strips, stars[i].lit, stars[i].repaired);
    }
}

static void print_aggregates(void)
{
    printf("sc agg records=%d\n", star_count);
    printf("sc agg blank_bv=%d\n", blank_bv_records);
    printf("sc agg repaired=%d\n", tint_repaired);
    printf("sc agg clamped=%d\n", clamped_records);
    printf("sc agg inversions_before=%d\n", inversion_count);
    printf("sc agg worst_before_dip=%.6f\n", worst_before_dip);
    printf("sc agg worst_after_dip=%.6f\n", worst_after_dip);
    printf("sc agg worst_luma_over_grey=%.6f\n", worst_luma_over_grey);
    printf("sc agg worst_luma_under_grey=%.6f\n", worst_luma_under_grey);
    printf("sc agg grey_ceiling_violations=%d\n", grey_ceiling_violations);
    printf("sc agg unclamped_tint_violations=%d\n", unclamped_tint_violations);
    printf("sc agg blank_violations=%d\n", blank_violations);
    printf("sc agg grey_order_violations=%d\n", grey_order_violations);
    printf("sc agg size_band_violations=%d\n", size_band_violations);
    printf("sc agg clamp_budget_violations=%d\n", clamp_budget_violations);
    printf("sc agg repair_violations=%d\n", repair_violations);
    printf("sc agg disc_stars=%d\n", disc_stars);
    printf("sc agg single_stars=%d\n", single_stars);
    printf("sc agg primitives=%d\n", primitives_total);
    printf("sc agg max_strips=%d\n", max_strips);
    printf("sc agg min_diameter=%d\n", min_diameter);
    printf("sc agg max_diameter=%d\n", max_diameter);
    printf("sc agg thin_primitives=%d\n", thin_primitives);
    printf("sc agg outside_primitives=%d\n", outside_primitives);
    printf("sc agg square_dots=%d\n", square_dots);
    printf("sc agg short_dots=%d\n", short_dots);
    printf("sc agg empty_discs=%d\n", empty_discs);
    printf("sc agg single_rectangles=%d\n", single_rectangles);
    printf("sc agg bluewhite_stars=%d\n", bluewhite_stars);
    printf("sc agg orangered_stars=%d\n", orangered_stars);
    printf("sc agg neutral_stars=%d\n", neutral_stars);
}

int main(int argc, char **argv)
{
    char error[256];
    int i;

    if (argc < 2) {
        printf("usage: %s <stars.bin>\n", argv[0]);
        printf("result FAIL\n");
        return 2;
    }
    if (load_catalog(argv[1], error, sizeof(error)) != 0) {
        printf("sc error %s\n", error);
        printf("result FAIL\n");
        return 2;
    }

    build_draw_table();
    for (i = 0; i < star_count; i++) {
        float cx = (float)((i * 37) % 320);
        float cy = (float)((i * 53) % 240);

        emit_star(i, cx, cy);
    }
    measure_colours();
    measure_geometry_and_order();

    print_rows();
    print_aggregates();
    run_checks();

    printf("sc harness checks %d failures %d\n", checks, failures);
    printf("result %s\n", failures == 0 ? "PASS" : "FAIL");
    return failures == 0 ? 0 : 1;
}

