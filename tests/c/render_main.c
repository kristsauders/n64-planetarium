/* tests/c/render_main.c -- a standalone host check of src/render/starfield.c.
 *
 * Built and run standalone with the library's own host flags, compiling each unit
 * with `-std=c99 -Wall -Wextra -Werror -O2 -I .` and linking against src/render/
 * starfield.c and the src/sky/ units it reaches (coords.c for the trig wrappers,
 * time.c for the skytime_normalize_deg that starfield_apply_view wraps azimuth
 * through, and observer.c to resolve the link), then `-lm`.  It uses no test
 * framework, allocates nothing, and holds the projection to the geometry it is
 * documented to produce, printing a pass/fail line per assertion and exiting 0
 * only when every one holds (exit 1 on any failure).
 *
 * What it checks, matching the build-order step 3 part 1 spec:
 *
 *   1. the view centre: a star at exactly the look direction (az 180, alt 30)
 *      lands at (160, 120) within half a pixel and is visible;
 *   2. the fixed 90 x 67.5 degree FOV span: a star at the tangent-plane edge of
 *      the 90 degree horizontal field lands at the x edge (column 320, just past
 *      the last drawn column 319, reported invisible) and its mirror at the left
 *      edge (column 0), the horizon staying level at row 120; the pure 33.75
 *      degree vertical edges land at row 0 (the high edge, visible) and at row
 *      240 (just past 239, invisible).  The bead's literal 45 degree *azimuth*
 *      offsets at altitude 30 are also checked: at constant altitude a 45 degree
 *      azimuth offset is only a ~38.7 degree tangent-plane offset, so it lands
 *      inside the field (near columns 285 and 34), which is the geometry the
 *      gnomonic projection actually defines; the true tangent-plane edge is the
 *      pure case.
 *   3. the vertical direction: screen rows grow downward from row 0 at the top,
 *      so a star at altitude 45 (15 degrees above the look direction) is drawn
 *      above the centre row and one at altitude 15 below it, mirrored about
 *      row 120 -- a sky flipped upside down fails here and not only at the
 *      clipped edges.
 *   4. the > 90 degree cull: a star 91 degrees from the look direction is
 *      invisible with finite, small coordinates.
 *   5. the off-screen rule: a star that projects outside the screen is invisible.
 *   6. the magnitude map: a 0.0 .. 6.5 sweep in 0.1 steps is non-increasing and
 *      stays in [1, 3] px, and the packed breakpoints and everything past them
 *      clamp to the size bound of that end.
 *   7. the look-direction delta: azimuth wraps into [0, 360) and altitude clamps
 *      into [0, 90] for wraps past 360 and below 0 and for altitude past the bounds.
 *
 * The comparison is pure geometry: nothing here calls sky_time_build or any
 * time-dependent function.
 */

#include <math.h>
#include <stdio.h>

#include "src/render/starfield.h"
#include "src/sky/sky.h"

/* Float32 comparison helpers with explicit epsilon bands. */
static int float_close(float got, float want, float epsilon)
{
    return isfinite(got) && fabsf(got - want) <= epsilon;
}

static int float_band(float got, float low, float high)
{
    return isfinite(got) && got >= low && got <= high;
}

static int failures;
static int checks;

static void check(const char *name, int ok, const char *detail)
{
    ++checks;
    if (ok) {
        printf("PASS %s\n", name);
    } else {
        ++failures;
        printf("FAIL %s %s\n", name, detail);
    }
}

/* Projects one star (star_az, star_alt) against the view (view_az, view_alt). */
static void project(float view_az, float view_alt, float star_az, float star_alt,
                    struct star_screen *out)
{
    struct sky_altaz star;
    struct star_view view;

    star.altitude_degrees = star_alt;
    star.azimuth_degrees = star_az;
    view.altitude_degrees = view_alt;
    view.azimuth_degrees = view_az;
    starfield_project(&star, &view, out);
}

/* Centre tolerance: half a pixel, well above the float32 rounding of the basis
 * dot products (~1e-7 of a unit vector scaled by 160 px) and well below a wrong
 * centre. */
#define CENTRE_EPS 0.5f
/* Edge tolerance: how close a FOV-edge star must land to the bound it is meant
 * to reach, in pixels.  The tangent-plane edge lands at 320 / 240, one past the
 * last drawn column and row, so the band spans that landing. */
#define FOV_EDGE_EPS 1.0f
/* Span tolerance for the mid-field azimuth-offset landing points. */
#define SPAN_EPS 0.5f
/* Symmetry band on the left/right mirror of a horizontal span. */
#define SYM_EPS 0.05f
/* Tolerance on a wrapped azimuth and a clamped altitude, in degrees. */
#define WRAP_EPS 1e-3f
/* Size tolerance on a magnitude clamp landing, in pixels. */
#define MAG_CLAMP_EPS 1e-5f

static void test_centre(void)
{
    struct star_screen screen;
    char detail[192];

    project(180.0f, 30.0f, 180.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("centre: look direction projects to (160, 120)",
          screen.visible == 1 && float_close(screen.x, 160.0f, CENTRE_EPS)
              && float_close(screen.y, 120.0f, CENTRE_EPS),
          detail);
}

static void test_fov_span(void)
{
    struct star_screen screen;
    char detail[256];
    float right_mid_x;
    float left_mid_x;
    float high_alt_y;
    float low_alt_y;

    /* Mid-field horizontal span at the bead's literal 45 degree azimuth offsets
     * (altitude 30).  At constant altitude this is only a ~38.7 degree tangent
     * plane offset, so both stars land inside the field, mirrored about column
     * 160. */
    project(180.0f, 30.0f, 225.0f, 30.0f, &screen);
    right_mid_x = screen.x;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov span: az +45 at alt 30 lands on the right half, visible",
          screen.visible == 1 && float_close(screen.x, 285.5617f, SPAN_EPS)
              && screen.x > 200.0f,
          detail);

    project(180.0f, 30.0f, 135.0f, 30.0f, &screen);
    left_mid_x = screen.x;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov span: az -45 at alt 30 lands on the left half, visible",
          screen.visible == 1 && float_close(screen.x, 34.4383f, SPAN_EPS)
              && screen.x < 120.0f,
          detail);

    snprintf(detail, sizeof(detail), "right offset=%.6f left offset=%.6f",
             (double)(right_mid_x - 160.0f), (double)(160.0f - left_mid_x));
    check("fov span: horizontal span is symmetric about column 160",
          float_close(right_mid_x - 160.0f, 160.0f - left_mid_x, SYM_EPS),
          detail);

    /* The true tangent-plane horizontal FOV edge: the star 45 degrees from the
     * look direction in the screen x plane (up component zero).  It lands at
     * column 320, just past the last drawn column 319, reported invisible, and
     * its mirror at column 0, with the horizon level at row 120. */
    project(180.0f, 30.0f, 229.1066f, 20.7048f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: +45 deg tangent-plane horizontal edge lands near x=319/320",
          screen.visible == 0 && float_close(screen.x, 320.0f, FOV_EDGE_EPS)
              && float_close(screen.y, 120.0f, FOV_EDGE_EPS),
          detail);

    project(180.0f, 30.0f, 130.8934f, 20.7048f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: -45 deg tangent-plane horizontal edge lands near x=0",
          screen.visible == 0 && float_close(screen.x, 0.0f, FOV_EDGE_EPS)
              && float_close(screen.y, 120.0f, FOV_EDGE_EPS),
          detail);

    /* Crossing at the bead's altitude 30: the last visible column just inside
     * 319, and the next azimuth past it reported invisible. */
    project(180.0f, 30.0f, 233.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f visible=%d",
             (double)screen.x, screen.visible);
    check("fov edge: az 233 at alt 30 is the last visible column (x <= 319)",
          screen.visible == 1 && float_band(screen.x, 300.0f, 319.0f),
          detail);

    project(180.0f, 30.0f, 234.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f visible=%d",
             (double)screen.x, screen.visible);
    check("fov edge: az 234 at alt 30 projects past column 319, invisible",
          screen.visible == 0 && screen.x > 319.0f,
          detail);

    project(180.0f, 30.0f, 126.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f visible=%d",
             (double)screen.x, screen.visible);
    check("fov edge: az 126 at alt 30 projects past column 0, invisible",
          screen.visible == 0 && screen.x < 0.0f,
          detail);

    /* Vertical FOV edges at the bead's pure 33.75 degree offsets (azimuth 180).
     * Rows grow downward, so the +33.75 offset (the high edge) is the *top* of
     * the screen and the -33.75 offset (the low edge) is the bottom: the high
     * edge lands on row 0, i.e. the first drawn row, and the low edge at row
     * 240, one past the last drawn row 239, reported invisible. */
    project(180.0f, 30.0f, 180.0f, 63.75f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: alt +33.75 vertical edge lands near y=0, visible",
          screen.visible == 1 && float_close(screen.y, 0.0f, FOV_EDGE_EPS)
              && float_close(screen.x, 160.0f, FOV_EDGE_EPS),
          detail);

    project(180.0f, 30.0f, 180.0f, -3.75f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: alt -33.75 vertical edge lands near y=239/240",
          screen.visible == 0 && float_close(screen.y, 240.0f, FOV_EDGE_EPS)
              && float_close(screen.x, 160.0f, FOV_EDGE_EPS),
          detail);

    /* The vertical direction itself: a star higher in the sky than the look
     * direction is drawn at a *smaller* row, because row 0 is the top of the
     * screen.  Mid-field so the landing is well clear of the row bounds and
     * cannot be satisfied by a mirrored sky that happens to clip an edge. */
    project(180.0f, 30.0f, 180.0f, 45.0f, &screen);
    high_alt_y = screen.y;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov direction: alt 45 at az 180 is drawn above the centre row",
          screen.visible == 1 && float_close(screen.y, 71.8517f, SPAN_EPS)
              && screen.y < 120.0f,
          detail);

    project(180.0f, 30.0f, 180.0f, 15.0f, &screen);
    low_alt_y = screen.y;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov direction: alt 15 at az 180 is drawn below the centre row",
          screen.visible == 1 && float_close(screen.y, 168.1483f, SPAN_EPS)
              && screen.y > 120.0f,
          detail);

    snprintf(detail, sizeof(detail), "alt 45 y=%.6f alt 15 y=%.6f",
             (double)high_alt_y, (double)low_alt_y);
    check("fov direction: higher altitude means a smaller screen row",
          high_alt_y < low_alt_y
              && float_close(high_alt_y - 120.0f, 120.0f - low_alt_y, SYM_EPS),
          detail);
}

static void test_cull(void)
{
    struct star_screen screen;
    char detail[192];

    /* A star 91 degrees from the look direction, straight below it. */
    project(180.0f, 30.0f, 180.0f, -61.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("cull: 91 deg from look direction is culled (visible 0)",
          screen.visible == 0 && float_close(screen.x, 0.0f, FOV_EDGE_EPS)
              && float_close(screen.y, 0.0f, FOV_EDGE_EPS),
          detail);

    /* Cull is by angular separation, not by screen position: the same 91 degrees
     * off the look direction along the horizon is culled too. */
    project(0.0f, 30.0f, 91.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("cull: 91 deg across the horizon is culled (visible 0)",
          screen.visible == 0,
          detail);
}

static void test_off_screen(void)
{
    struct star_screen screen;
    char detail[192];

    project(180.0f, 30.0f, 0.0f, 0.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("off-screen: az 0 alt 0 against look az 180 alt 30 is invisible",
          screen.visible == 0,
          detail);
}

static void test_magnitude(void)
{
    char detail[192];
    int step;
    int monotone = 1;
    int in_band = 1;
    int have_previous = 0;
    float previous_size = 0.0f;
    float previous_vmag = 0.0f;

    /* The 0.0 .. 6.5 sweep in 0.1 steps: non-increasing size, always in [1, 3]. */
    for (step = 0; step <= 65; ++step) {
        float vmag = (float)step * 0.1f;
        float size = starfield_magnitude_scale(vmag);

        if (!float_band(size, 1.0f, 3.0f)) {
            in_band = 0;
            snprintf(detail, sizeof(detail), "vmag=%.1f size=%.6f out of [1,3]",
                     vmag, (double)size);
            check("magnitude: sweep stays within [1, 3] px", 0, detail);
        }
        if (have_previous && size > previous_size) {
            monotone = 0;
            snprintf(detail, sizeof(detail), "vmag=%.1f size=%.6f > prev vmag=%.1f size=%.6f",
                     vmag, (double)size, previous_vmag, (double)previous_size);
            check("magnitude: sweep is non-increasing in vmag", 0, detail);
        }
        previous_vmag = vmag;
        previous_size = size;
        have_previous = 1;
    }
    if (in_band) {
        check("magnitude: sweep stays within [1, 3] px", 1, "66 samples in band");
    }
    if (monotone) {
        check("magnitude: sweep is non-increasing in vmag", 1, "65 steps non-increasing");
    }

    /* Endpoint clamps: the packed breakpoints land exactly on the size bounds, and
     * magnitudes past them clamp to the bound of that end. */
    snprintf(detail, sizeof(detail), "vmag=0.0 size=%.6f", (double)starfield_magnitude_scale(0.0f));
    check("magnitude: vmag 0.0 clamps to 3 px",
          float_close(starfield_magnitude_scale(0.0f), 3.0f, 1e-6f), detail);

    snprintf(detail, sizeof(detail), "vmag=6.5 size=%.6f", (double)starfield_magnitude_scale(6.5f));
    check("magnitude: vmag 6.5 clamps to 1 px",
          float_close(starfield_magnitude_scale(6.5f), 1.0f, 1e-6f), detail);

    snprintf(detail, sizeof(detail), "vmag=-1.46 size=%.6f", (double)starfield_magnitude_scale(-1.46f));
    check("magnitude: vmag below 0 clamps to 3 px",
          float_close(starfield_magnitude_scale(-1.46f), 3.0f, MAG_CLAMP_EPS), detail);

    snprintf(detail, sizeof(detail), "vmag=9.9 size=%.6f", (double)starfield_magnitude_scale(9.9f));
    check("magnitude: vmag above 6.5 clamps to 1 px",
          float_close(starfield_magnitude_scale(9.9f), 1.0f, MAG_CLAMP_EPS), detail);
}

static void test_apply_view(void)
{
    struct star_view view;
    char detail[192];

    /* Wrapping azimuth past 360: 350 + 20 = 370 -> 10, altitude untouched. */
    view.azimuth_degrees = 350.0f;
    view.altitude_degrees = 45.0f;
    starfield_apply_view(20.0f, 0.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: azimuth wraps past 360",
          float_close(view.azimuth_degrees, 10.0f, WRAP_EPS)
              && float_close(view.altitude_degrees, 45.0f, WRAP_EPS),
          detail);

    /* Wrapping azimuth below 0: 10 - 20 = -10 -> 350. */
    view.azimuth_degrees = 10.0f;
    view.altitude_degrees = 45.0f;
    starfield_apply_view(-20.0f, 0.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: azimuth wraps below 0",
          float_close(view.azimuth_degrees, 350.0f, WRAP_EPS)
              && float_close(view.altitude_degrees, 45.0f, WRAP_EPS),
          detail);

    /* A whole turn leaves the azimuth where it was. */
    view.azimuth_degrees = 180.0f;
    view.altitude_degrees = 30.0f;
    starfield_apply_view(360.0f, 0.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f", (double)view.azimuth_degrees);
    check("apply_view: a whole turn wraps back to the same azimuth",
          float_close(view.azimuth_degrees, 180.0f, WRAP_EPS),
          detail);

    /* Clamping altitude above 90: 80 + 20 = 100 -> 90. */
    view.azimuth_degrees = 180.0f;
    view.altitude_degrees = 80.0f;
    starfield_apply_view(0.0f, 20.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: altitude clamps above 90",
          float_close(view.altitude_degrees, 90.0f, WRAP_EPS),
          detail);

    /* Clamping altitude below 0: 10 - 20 = -10 -> 0. */
    view.azimuth_degrees = 180.0f;
    view.altitude_degrees = 10.0f;
    starfield_apply_view(0.0f, -20.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: altitude clamps below 0",
          float_close(view.altitude_degrees, 0.0f, WRAP_EPS),
          detail);

    /* Both at once: azimuth wraps and altitude clamps. */
    view.azimuth_degrees = 350.0f;
    view.altitude_degrees = 85.0f;
    starfield_apply_view(20.0f, 10.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: wraps azimuth and clamps altitude together",
          float_close(view.azimuth_degrees, 10.0f, WRAP_EPS)
              && float_close(view.altitude_degrees, 90.0f, WRAP_EPS),
          detail);

    /* The resulting view always sits inside the documented ranges. */
    view.azimuth_degrees = 355.0f;
    view.altitude_degrees = 88.0f;
    starfield_apply_view(10.0f, 10.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: result azimuth in [0, 360) and altitude in [0, 90]",
          float_band(view.azimuth_degrees, 0.0f, 359.999f)
              && float_band(view.altitude_degrees, 0.0f, 90.0f),
          detail);
}

int main(void)
{
    test_centre();
    test_fov_span();
    test_cull();
    test_off_screen();
    test_magnitude();
    test_apply_view();

    printf("render harness checks %d failures %d\n", checks, failures);
    printf("result %s\n", failures == 0 ? "PASS" : "FAIL");
    return failures == 0 ? 0 : 1;
}
