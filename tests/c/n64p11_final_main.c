/* tests/c/n64p11_final_main.c -- the N64P-11 final acceptance harness.
 *
 * A data emitter, not a checker: it walks the render-layer chain the ticket
 * (docs/specs/N64P-11-prd.yaml) assembled -- one view basis feeding the
 * altitude-0 horizon line (starfield_horizon_line), the eight compass-point
 * placements (starfield_compass_place over the starfield_project_vector
 * anchor) and the panel's direction line (starfield_view_readout) -- over
 * workloads tests/test_n64p11_final_acceptance.py passes on the command
 * line, prints one deterministic row per input, and lets the pytest side
 * judge the rows against an independent double oracle and the cross-stage
 * invariants no per-bead gate holds.  The checker lives in pytest so the
 * expected values come from the documented conventions, never restated here.
 *
 * Modes (argv[1]):
 *
 *   sweep <n>     then n pairs of floats (azimuth altitude): per view, builds
 *                  the basis with starfield_build_basis, then prints
 *                  `fin view=.. az=.. alt=.. x0=.. y0=.. x1=.. y1=..
 *                  visible=..` for starfield_horizon_line, one
 *                  `cmp view=.. az=.. alt=.. b=.. chars=.. ax=.. ay=..
 *                  av=.. x=.. y=.. visible=..` row per compass bucket
 *                  b = 0..7 (the b'th 45-degree bucket starfield_compass_
 *                  direction names; ax/ay/av the raw projected anchor the
 *                  placement offsets, x/y the placement), and
 *                  `rdo view=.. az=.. alt=.. text=..` for
 *                  starfield_view_readout.
 *   guard <az> <alt>: starfield_view_readout into a buffer of
 *                  STARFIELD_READOUT_MAX_BYTES - 1 bytes pre-filled with 'x'
 *                  (which must be left untouched) and into a buffer of exactly
 *                  STARFIELD_READOUT_MAX_BYTES; prints
 *                  `guard small_untouched=.. exact=..`.
 *
 * Every row ends in the exact format above.  The program self-checks only
 * the two contract rules the rows must never break -- no printed coordinate
 * is a NaN or an infinity, and a not-visible horizon or placement leaves its
 * coordinates at 0 (the raw anchor keeps its projected coordinates when it
 * is off screen, the way starfield_project_vector leaves a culled star) --
 * prints `n64p11 final OK` and exits 0 after a full walk, exits 1 if a
 * row broke a contract rule, and exits 2 with a message on stderr for an
 * unknown mode or a malformed workload.  It links against the src/sky/ units
 * and src/render/starfield.c and calls no console API, so the same rows the
 * ROM's cached paths produce are what the pytest gate judges.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"

#define N64P11_COMPASS_BUCKET_COUNT 8

static int parse_int(const char *text, long *value)
{
    char *end = NULL;
    long parsed;

    if (text == NULL || *text == '\0') {
        return 0;
    }
    parsed = strtol(text, &end, 10);
    if (end == NULL || *end != '\0') {
        return 0;
    }
    *value = parsed;
    return 1;
}

static int parse_float(const char *text, float *value)
{
    char *end = NULL;
    float parsed;

    if (text == NULL || *text == '\0') {
        return 0;
    }
    parsed = strtof(text, &end);
    if (end == NULL || *end != '\0') {
        return 0;
    }
    *value = parsed;
    return 1;
}

/* 1 when every coordinate of the horizon record is finite, and a not-visible
 * record leaves all four at 0 -- the two rules the header states and the
 * sweep's rows must never break. */
static int horizon_record_holds(const struct star_horizon *horizon)
{
    if (!isfinite(horizon->x0) || !isfinite(horizon->y0)
        || !isfinite(horizon->x1) || !isfinite(horizon->y1)) {
        return 0;
    }
    return horizon->visible != 0
        || (horizon->x0 == 0.0f && horizon->y0 == 0.0f
            && horizon->x1 == 0.0f && horizon->y1 == 0.0f);
}

/* The finite rule every printed coordinate record must hold. */
static int screen_record_is_finite(const struct star_screen *screen)
{
    return isfinite(screen->x) && isfinite(screen->y);
}

/* The placement record's zeroed rule: a not-visible placement leaves x and y
 * at 0.  The raw anchor does not carry it -- starfield_project_vector keeps
 * an off-screen anchor's projected coordinates and marks it not visible --
 * so the rule is held on the placement alone. */
static int placement_record_is_zeroed_when_hidden(const struct star_screen *screen)
{
    return screen->visible != 0 || (screen->x == 0.0f && screen->y == 0.0f);
}

static int run_sweep(int argc, char **argv)
{
    long count;
    long view_index;
    int position;
    int broken = 0;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p11_final: sweep needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 2) {
        fprintf(stderr, "n64p11_final: sweep needs %ld floats, got %d\n",
                count * 2, argc - 3);
        return 2;
    }

    position = 3;
    for (view_index = 0; view_index < count; view_index++) {
        struct star_view view = {0};
        struct star_basis basis;
        struct star_horizon horizon;
        char text[STARFIELD_READOUT_MAX_BYTES];
        float azimuth;
        float altitude;
        int bucket;

        if (!parse_float(argv[position], &azimuth)
            || !parse_float(argv[position + 1], &altitude)) {
            fprintf(stderr, "n64p11_final: sweep row %ld is not two floats\n",
                    view_index);
            return 2;
        }
        position += 2;

        view.azimuth_degrees = azimuth;
        view.altitude_degrees = altitude;
        starfield_build_basis(&view, &basis);

        starfield_horizon_line(&basis, &horizon);
        printf("fin view=%ld az=%.6f alt=%.6f x0=%.6f y0=%.6f x1=%.6f y1=%.6f"
               " visible=%d\n",
               view_index, (double)azimuth, (double)altitude,
               (double)horizon.x0, (double)horizon.y0,
               (double)horizon.x1, (double)horizon.y1, horizon.visible);
        if (!horizon_record_holds(&horizon)) {
            broken++;
        }

        for (bucket = 0; bucket < N64P11_COMPASS_BUCKET_COUNT; bucket++) {
            struct star_unit_vector direction;
            struct star_screen anchor;
            struct star_screen place;
            const char *name;
            float point_azimuth = 45.0f * (float)bucket;
            int chars;

            /* The bucket's own name and character count, taken from the one
             * name function the render layer has -- no second table here. */
            name = starfield_compass_direction(point_azimuth);
            chars = (int)strlen(name);

            starfield_unit_vector(0.0f, point_azimuth, &direction);
            starfield_project_vector(&direction, &basis, &anchor);
            starfield_compass_place(point_azimuth, chars, &basis, &place);

            printf("cmp view=%ld az=%.6f alt=%.6f b=%d chars=%d"
                   " ax=%.6f ay=%.6f av=%d x=%.6f y=%.6f visible=%d\n",
                   view_index, (double)azimuth, (double)altitude, bucket,
                   chars,
                   (double)anchor.x, (double)anchor.y, anchor.visible,
                   (double)place.x, (double)place.y, place.visible);
            if (!screen_record_is_finite(&anchor)
                || !screen_record_is_finite(&place)
                || !placement_record_is_zeroed_when_hidden(&place)) {
                broken++;
            }
        }

        starfield_view_readout(&view, text, sizeof(text));
        printf("rdo view=%ld az=%.6f alt=%.6f text=%s\n",
               view_index, (double)azimuth, (double)altitude, text);
    }

    if (broken != 0) {
        fprintf(stderr, "n64p11_final: %d rows broke the finite/zeroed "
                        "contract\n", broken);
        return 1;
    }
    printf("n64p11 final OK\n");
    return 0;
}

static int run_guard(int argc, char **argv)
{
    char small[STARFIELD_READOUT_MAX_BYTES - 1];
    char exact[STARFIELD_READOUT_MAX_BYTES];
    struct star_view view = {0};
    float azimuth;
    float altitude;
    int index;
    int untouched = 1;

    if (argc < 4 || !parse_float(argv[2], &azimuth)
        || !parse_float(argv[3], &altitude)) {
        fprintf(stderr, "n64p11_final: guard needs an azimuth and an altitude\n");
        return 2;
    }

    view.azimuth_degrees = azimuth;
    view.altitude_degrees = altitude;

    /* The buffer one byte short of the maximum: the formatter must leave it
     * untouched, not one byte of it. */
    memset(small, 'x', sizeof(small));
    starfield_view_readout(&view, small, sizeof(small));
    for (index = 0; index < (int)sizeof(small); index++) {
        if (small[index] != 'x') {
            untouched = 0;
        }
    }

    memset(exact, 'y', sizeof(exact));
    starfield_view_readout(&view, exact, sizeof(exact));

    printf("guard small_untouched=%d exact=%s\n", untouched, exact);
    printf("n64p11 final OK\n");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "sweep") == 0) {
        return run_sweep(argc, argv);
    }
    if (argc >= 2 && strcmp(argv[1], "guard") == 0) {
        return run_guard(argc, argv);
    }
    fprintf(stderr, "n64p11_final: unknown mode '%s'\n",
            argc >= 2 ? argv[1] : "(none)");
    return 2;
}