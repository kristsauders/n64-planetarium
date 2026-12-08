/* tests/c/n64p12_final_main.c -- the N64P-12 final acceptance harness.
 *
 * A data emitter, not a checker: it walks the zoom ladder of
 * docs/specs/N64P-12-prd.yaml EPIC-1 through the whole portable chain the
 * ROM's cached frame path takes -- starfield_build_basis for the rung's
 * field, the star grid through starfield_project_vector, the horizon line
 * (starfield_horizon_line) and the eight compass placements
 * (starfield_compass_place over the starfield_project_vector anchor) --
 * over workloads tests/test_n64p12_final_acceptance.py passes on the
 * command line, prints one deterministic row per input, and lets the
 * pytest side judge the rows against an independent rung-aware double
 * oracle and the cross-stage invariants no per-bead gate holds.  The
 * checker lives in pytest so the expected values come from the documented
 * conventions and the ladder table itself, never restated here: every
 * rung's field is read through starfield_fov_degrees, so this file never
 * names a ladder value.
 *
 * Modes (argv[1]):
 *
 *   sweep <n>      then n pairs of floats (azimuth altitude): per view,
 *                  for every rung r = 0..STARFIELD_ZOOM_STEP_COUNT-1,
 *                  builds the view at the rung's field and prints
 *                  `basis view=.. rung=.. tanx=.. tany=..` for the two
 *                  half-field tangents, one
 *                  `star view=.. rung=.. daz=.. dalt=.. x=.. y=..
 *                  visible=..` row per cell of a fixed screen-plane grid
 *                  of directions around the look direction, one
 *                  `fin view=.. rung=.. az=.. alt=.. x0=.. y0=.. x1=..
 *                  y1=.. visible=..` row for starfield_horizon_line and
 *                  one `cmp view=.. rung=.. az=.. alt=.. b=.. chars=..
 *                  ax=.. ay=.. av=.. x=.. y=.. visible=..` row per
 *                  compass bucket b = 0..7.
 *   finsweep <n>   then n pairs of floats: the fin and cmp rows only, no
 *                  star grid -- for the near-zenith witness views whose
 *                  grid would leave the documented view altitude range.
 *   walk <n>       then n integers (press deltas): a zero-initialised
 *                  view -- the fov_degrees == 0 case the rung-0 fallback
 *                  exists for -- takes each delta through
 *                  starfield_zoom and prints `walk step=.. delta=..
 *                  ret=.. fov=..` per step.
 *   pan            no arguments: prints `pan rung=.. fov=.. scale=..`
 *                  for rung = -1..STARFIELD_ZOOM_STEP_COUNT, the field
 *                  and pan-rate factor of each lookup through
 *                  starfield_fov_degrees and starfield_pan_scale, the
 *                  two out-of-range rows showing the lookup clamp.
 *
 * Every row ends in the exact format above.  The program self-checks only
 * the contract rules the rows must never break -- no printed coordinate is
 * a NaN or an infinity, a not-visible horizon or placement leaves its
 * coordinates at 0 (the raw anchor keeps its projected coordinates when it
 * is off screen, the way starfield_project_vector leaves a culled star),
 * and a walk step reports 0 or 1 -- prints `n64p12 final OK` and exits 0
 * after a full walk, exits 1 if a row broke a contract rule, and exits 2
 * with a message on stderr for an unknown mode or a malformed workload.
 * It links against the src/sky/ units and src/render/starfield.c and
 * calls no console API, so the same rows the ROM's cached paths produce
 * are what the pytest gate judges.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"

#define N64P12_COMPASS_BUCKET_COUNT 8

/* The star grid the sweep projects around every look direction: fixed
 * screen-plane offsets in degrees, the same set at every rung so the
 * visible-set subset relation between rungs is a property of the field of
 * view alone.  The offsets stay far inside the 90-degree cull at every
 * cell, so every grid row is a screen-bounds decision, never an asymptote. */
static const float n64p12_daz_offsets[] = {
    -16.0f, -9.0f, -5.0f, -2.0f, 0.0f, 2.0f, 5.0f, 9.0f, 16.0f
};
static const float n64p12_dalt_offsets[] = {
    -12.0f, -6.0f, -3.0f, 0.0f, 3.0f, 6.0f, 12.0f
};

#define N64P12_DAZ_COUNT ((int)(sizeof(n64p12_daz_offsets) / sizeof(float)))
#define N64P12_DALT_COUNT ((int)(sizeof(n64p12_dalt_offsets) / sizeof(float)))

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

/* 1 when every coordinate of the horizon record is finite, and a
 * not-visible record leaves all four at 0 -- the two rules the header
 * states and the sweep's rows must never break. */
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

/* The placement record's zeroed rule: a not-visible placement leaves x and
 * y at 0.  The raw anchor does not carry it -- starfield_project_vector
 * keeps an off-screen anchor's projected coordinates and marks it not
 * visible -- so the rule is held on the placement alone. */
static int placement_record_is_zeroed_when_hidden(const struct star_screen *screen)
{
    return screen->visible != 0 || (screen->x == 0.0f && screen->y == 0.0f);
}

/* Prints the fin and cmp rows of one view at one rung, shared by sweep and
 * finsweep.  Returns the count of rows that broke a contract rule. */
static int print_view_stages(long view_index, int rung,
                             float azimuth, float altitude,
                             const struct star_basis *basis, int *broken)
{
    struct star_horizon horizon;
    int bucket;

    starfield_horizon_line(basis, &horizon);
    printf("fin view=%ld rung=%d az=%.6f alt=%.6f x0=%.6f y0=%.6f x1=%.6f"
           " y1=%.6f visible=%d\n",
           view_index, rung, (double)azimuth, (double)altitude,
           (double)horizon.x0, (double)horizon.y0,
           (double)horizon.x1, (double)horizon.y1, horizon.visible);
    if (!horizon_record_holds(&horizon)) {
        (*broken)++;
    }

    for (bucket = 0; bucket < N64P12_COMPASS_BUCKET_COUNT; bucket++) {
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
        starfield_project_vector(&direction, basis, &anchor);
        starfield_compass_place(point_azimuth, chars, basis, &place);

        printf("cmp view=%ld rung=%d az=%.6f alt=%.6f b=%d chars=%d"
               " ax=%.6f ay=%.6f av=%d x=%.6f y=%.6f visible=%d\n",
               view_index, rung, (double)azimuth, (double)altitude, bucket,
               chars,
               (double)anchor.x, (double)anchor.y, anchor.visible,
               (double)place.x, (double)place.y, place.visible);
        if (!screen_record_is_finite(&anchor)
            || !screen_record_is_finite(&place)
            || !placement_record_is_zeroed_when_hidden(&place)) {
            (*broken)++;
        }
    }

    return *broken;
}

static int run_sweep(int argc, char **argv)
{
    long count;
    long view_index;
    int position;
    int broken = 0;
    int rung;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p12_final: sweep needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 2) {
        fprintf(stderr, "n64p12_final: sweep needs %ld floats, got %d\n",
                count * 2, argc - 3);
        return 2;
    }

    position = 3;
    for (view_index = 0; view_index < count; view_index++) {
        float azimuth;
        float altitude;

        if (!parse_float(argv[position], &azimuth)
            || !parse_float(argv[position + 1], &altitude)) {
            fprintf(stderr, "n64p12_final: sweep row %ld is not two floats\n",
                    view_index);
            return 2;
        }
        position += 2;

        for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; rung++) {
            struct star_view view = {0};
            struct star_basis basis;
            int dalt_index;
            int daz_index;

            view.azimuth_degrees = azimuth;
            view.altitude_degrees = altitude;
            view.fov_degrees = starfield_fov_degrees(rung);
            starfield_build_basis(&view, &basis);

            printf("basis view=%ld rung=%d tanx=%.6f tany=%.6f\n",
                   view_index, rung,
                   (double)basis.tan_half_fov_x,
                   (double)basis.tan_half_fov_y);
            if (!isfinite(basis.tan_half_fov_x)
                || !isfinite(basis.tan_half_fov_y)) {
                broken++;
            }

            for (dalt_index = 0; dalt_index < N64P12_DALT_COUNT;
                 dalt_index++) {
                for (daz_index = 0; daz_index < N64P12_DAZ_COUNT;
                     daz_index++) {
                    struct star_unit_vector direction;
                    struct star_screen screen;
                    float daz = n64p12_daz_offsets[daz_index];
                    float dalt = n64p12_dalt_offsets[dalt_index];

                    starfield_unit_vector(altitude + dalt, azimuth + daz,
                                          &direction);
                    starfield_project_vector(&direction, &basis, &screen);
                    printf("star view=%ld rung=%d daz=%.6f dalt=%.6f"
                           " x=%.6f y=%.6f visible=%d\n",
                           view_index, rung, (double)daz, (double)dalt,
                           (double)screen.x, (double)screen.y,
                           screen.visible);
                    if (!screen_record_is_finite(&screen)) {
                        broken++;
                    }
                }
            }

            print_view_stages(view_index, rung, azimuth, altitude, &basis,
                              &broken);
        }
    }

    if (broken != 0) {
        fprintf(stderr, "n64p12_final: %d rows broke the finite/zeroed "
                        "contract\n", broken);
        return 1;
    }
    printf("n64p12 final OK\n");
    return 0;
}

static int run_finsweep(int argc, char **argv)
{
    long count;
    long view_index;
    int position;
    int broken = 0;
    int rung;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p12_final: finsweep needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 2) {
        fprintf(stderr, "n64p12_final: finsweep needs %ld floats, got %d\n",
                count * 2, argc - 3);
        return 2;
    }

    position = 3;
    for (view_index = 0; view_index < count; view_index++) {
        float azimuth;
        float altitude;

        if (!parse_float(argv[position], &azimuth)
            || !parse_float(argv[position + 1], &altitude)) {
            fprintf(stderr, "n64p12_final: finsweep row %ld is not two "
                            "floats\n", view_index);
            return 2;
        }
        position += 2;

        for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; rung++) {
            struct star_view view = {0};
            struct star_basis basis;

            view.azimuth_degrees = azimuth;
            view.altitude_degrees = altitude;
            view.fov_degrees = starfield_fov_degrees(rung);
            starfield_build_basis(&view, &basis);
            print_view_stages(view_index, rung, azimuth, altitude, &basis,
                              &broken);
        }
    }

    if (broken != 0) {
        fprintf(stderr, "n64p12_final: %d rows broke the finite/zeroed "
                        "contract\n", broken);
        return 1;
    }
    printf("n64p12 final OK\n");
    return 0;
}

static int run_walk(int argc, char **argv)
{
    long count;
    long step;
    int position;
    struct star_view view = {0};
    int broken = 0;

    if (argc < 3 || !parse_int(argv[2], &count) || count <= 0) {
        fprintf(stderr, "n64p12_final: walk needs a positive count\n");
        return 2;
    }
    if ((long)(argc - 3) != count) {
        fprintf(stderr, "n64p12_final: walk needs %ld deltas, got %d\n",
                count, argc - 3);
        return 2;
    }

    position = 3;
    for (step = 0; step < count; step++) {
        long delta;
        int ret;

        if (!parse_int(argv[position], &delta)) {
            fprintf(stderr, "n64p12_final: walk step %ld is not an integer\n",
                    step);
            return 2;
        }
        position++;

        ret = starfield_zoom(&view, (int)delta);
        printf("walk step=%ld delta=%ld ret=%d fov=%.6f\n",
               step, delta, ret, (double)view.fov_degrees);
        if ((ret != 0 && ret != 1) || !isfinite(view.fov_degrees)) {
            broken++;
        }
    }

    if (broken != 0) {
        fprintf(stderr, "n64p12_final: %d walk steps broke the contract\n",
                broken);
        return 1;
    }
    printf("n64p12 final OK\n");
    return 0;
}

static int run_pan(void)
{
    int rung;

    for (rung = -1; rung <= STARFIELD_ZOOM_STEP_COUNT; rung++) {
        float fov = starfield_fov_degrees(rung);
        float scale = starfield_pan_scale(fov);
        printf("pan rung=%d fov=%.6f scale=%.6f\n",
               rung, (double)fov, (double)scale);
        if (!isfinite(scale)) {
            fprintf(stderr, "n64p12_final: pan rung %d is not finite\n",
                    rung);
            return 1;
        }
    }
    printf("n64p12 final OK\n");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "sweep") == 0) {
        return run_sweep(argc, argv);
    }
    if (argc >= 2 && strcmp(argv[1], "finsweep") == 0) {
        return run_finsweep(argc, argv);
    }
    if (argc >= 2 && strcmp(argv[1], "walk") == 0) {
        return run_walk(argc, argv);
    }
    if (argc >= 2 && strcmp(argv[1], "pan") == 0) {
        if (argc != 2) {
            fprintf(stderr, "n64p12_final: pan takes no arguments\n");
            return 2;
        }
        return run_pan();
    }
    fprintf(stderr, "n64p12_final: unknown mode '%s'\n",
            argc >= 2 ? argv[1] : "(none)");
    return 2;
}