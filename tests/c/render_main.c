/* tests/c/render_main.c -- a standalone host check of src/render/starfield.c.
 *
 * Built and run standalone with the library's own host flags, compiling each unit
 * with `-std=c99 -Wall -Wextra -Werror -O2 -I .` and linking against src/render/
 * starfield.c, the src/sky/ units it reaches (coords.c for the trig wrappers,
 * time.c for the skytime_normalize_deg that starfield_apply_view wraps azimuth
 * through, and observer.c to resolve the link) and the three src/sky/ units the
 * body placement rows call (sun.c, moon.c and planets.c), then `-lm`.  It uses no
 * test framework, allocates nothing, and holds the projection to the geometry it
 * is documented to produce, printing a pass/fail line per assertion and exiting 0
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
 *   8. the B-V tint (starfield_bv_to_rgb): every channel of a printed case sits inside
 *      0..255, and the colours the layer is meant to produce hold at the cases it
 *      prints -- blue above red at B-V -0.4 and red above blue at B-V 2.0, a gap of at
 *      least 100 channels at both ends of the colour sweep (the saturation the boost is
 *      there for), red non-decreasing and blue non-increasing along each side of the
 *      fit's 6600 K branch join, every channel of a colour up to B-V 2.0 clear of the
 *      0 and 255 bounds, channels within 8 of each other at the near-neutral B-V 0.47,
 *      black at grey 0 for every colour, a Rec. 601 luma that never rises more than a
 *      unit above the grey it was given, stays within a unit of it whenever no channel
 *      of it was clamped at 255, and stays non-decreasing along the grey ramp at a fixed
 *      colour (the clamped-at-255 drops under it are the ones the mapping documents, and
 *      are held to 50), three channels equal
 *      to grey for the NaN colour index, the colour of the end it is past for a
 *      colour index outside the packed range, and black or grey 255 for a grey outside
 *      the 8-bit range.  Each case is also printed as a `tint
 *      case=... bv=... grey=... r=... g=... b=...` data row, which the render gate
 *      compares against the same mapping implemented in double.
 *   9. a fixed set of B-V colour cases -- a finite blue-white, a finite orange-red, both
 *      ends of the packed range where the boost saturates, both out-of-range clamped
 *      colour indices and the NaN sentinel -- printed as `bvcase name=... bv=... grey=...
 *      r=... g=... b=...` data rows for the host oracle gate
 *      (tests/test_render_starfield_c.py) to compare byte for byte against its reference.
 *      These rows carry no check() call, so they do not move the check counter above.
 *  10. the cross-colour luma order (starfield_luma_order_pass): a 27-record draw array
 *      built the way the draw table builds it -- magnitudes 0.0 .. 6.5 in 0.25 steps
 *      through starfield_magnitude_scale and rom/main.c's grey ramp, coloured by a cycle
 *      over the ends of the packed B-V range, the near-neutral point and both saturating
 *      warm colours -- has its luma measured before and after the pass, and the pass
 *      leaves no pair, adjacent or not, with the fainter record brighter than the brighter
 *      one; the point sizes along that array never rise either, so the size order the
 *      magnitude layer produced still matches the luma order the pass produced; a blue-white
 *      record at grey 255 next to a near-neutral record at grey 248 starts out dimmer than
 *      its fainter neighbour and ends up at or above it; three records of one grey whose
 *      every neighbour dip sits inside STARFIELD_LUMA_ORDER_TOLERANCE, while their outer
 *      pair does not, show that the guarantee is measured against every fainter record
 *      rather than against the neighbour alone; every record the pass did change kept its
 *      grey, moved each of its channels toward that grey without passing it, shrank its
 *      chroma and raised its luma; and an array that is already ordered (the sweep's
 *      faintest six magnitudes) and a one-record array come out byte for byte as
 *      starfield_bv_to_rgb wrote them.  Each case is also printed as a `lumaorder
 *      kind=... case=... vmag=... bv=... size=... grey=... before=... after=...
 *      luma_before=... luma_after=...` data row, which the render gate compares against
 *      the same pass implemented in double.
 *
 *  11. the seven body places at the fixed instant: the Sun, the Moon and the
 *      five visible planets are computed at 2026-11-29 03:00:00 UTC over
 *      Beacon -- the one instant rom/main.c fixes -- through the same three
 *      src/sky/sky.h entry points bodies_precompute uses, each place held to
 *      the [-90, 90] altitude and [0, 360) azimuth bands and printed as a
 *      `body name=... alt=... az=...` data row the render gate compares
 *      against its own Skyfield reference within the tolerance it states next
 *      to that test.
 *  12. label placement and culling (starfield_label_anchor and
 *      starfield_label_place): seven hand-picked anchor places -- at the look
 *      direction, 180 degrees behind it, past a screen edge, inside the
 *      reserved readout rectangle, clear of each of its two bounds, and below
 *      the horizon but in front of the view -- are placed through the opening
 *      view's basis at the fixed instant, each held to its rule and printed as
 *      a `label case=... alt=... az=... x=... y=... visible=...` data row; the
 *      anchors of all 25 committed name-table stars are held to be the unit
 *      vector of their precessed alt/az -- the frame rom/main.c's
 *      endpoint_precompute builds -- and are placed and printed as
 *      `labelstar index=... hr=... alt=... az=... x=... y=... visible=...`
 *      data rows the label oracle (tests/test_label_harness_c.py) recomputes
 *      from the committed table.
 *  13. the tonight list (starfield_tonight_build) at three committed instants
 *      over Beacon -- the fixed instant 2026-11-29 03:00 UTC, a 2026 DST-window
 *      night instant (2026-08-01 04:00 UTC) and a daytime instant (2026-11-29
 *      15:00 UTC, which also witnesses that no daytime filter drops the bodies
 *      above the gate): every listed entry clears the strict 10-degree gate,
 *      the altitudes are non-increasing, at most 10 entries carry a committed
 *      star name, no body is listed twice, every name is a committed body or
 *      star name, the count fits the fixed capacity, every entry's compass
 *      direction matches its azimuth, and the reason contract holds (NULL when
 *      the list is non-empty; the Sun-matching string when it is empty).  Each
 *      listed entry is also printed as a `tonight inst=... entry=...
 *      alt=... az=... dir=... name=...` data row.  With the committed
 *      sixteen-body set the list is never empty at any latitude or instant (a
 *      2026 scan over every whole-degree latitude and every ten-minute instant
 *      finds the highest body never below 24.09 degrees), so the empty-build
 *      reason rows are the defensive contract the PRD's "never a blank panel"
 *      rule asks for, held conditionally.
 *
 * Everything but the body, labelstar and tonight rows is pure geometry; the
 * body, labelstar and tonight rows are the places that call sky_time_build,
 * and they build committed instants rather than advancing a clock.
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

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

/* ---- tint (starfield_bv_to_rgb) ------------------------------------------------- */

/* Bands on the tint, all of them read off the reference the render gate implements in
 * double (tests/test_render_harness_c.py): the gap a colour must open between its two
 * end channels to survive a dot, the luma band a tint that fits its grey is held to,
 * the worst drop a clamped tint is allowed, and the channel spread of the near-neutral
 * colour. */
#define TINT_GREY_TOP 255.0f
#define TINT_GREY_MID 160.0f
#define TINT_GREY_BLACK 0.0f
#define TINT_BV_RANGE_MIN (-0.4f)
#define TINT_BV_RANGE_MAX 4.0f
#define TINT_NEUTRAL_BV 0.47f
#define TINT_COOL_EDGE 2.0f
#define TINT_CHROMA_GAP_MIN 100.0f
#define TINT_LUMA_EPS 1.0f
#define TINT_LUMA_DROP_MAX 50.0f
#define TINT_NEUTRAL_SPREAD_MAX 8.0f

/* The colour sweep at one grey.  It stops at B-V 0.4 and restarts at 0.5 because
 * Helland's fit joins its two branches at 6600 K (B-V of about 0.455), where its green
 * and blue formulas meet a few channels apart: monotonicity is what the fit does on
 * each side of that join, not across it. */
static const float TINT_COOL_SWEEP[] = {
    -0.4f, -0.3f, -0.2f, -0.1f, 0.0f, 0.1f, 0.2f, 0.3f, 0.4f,
};
static const float TINT_WARM_SWEEP[] = {
    0.5f, 0.65f, 0.8f, 1.0f, 1.25f, 1.5f, 1.75f, 2.0f, 2.5f, 3.0f, 3.86f, 4.0f,
};
/* The grey ramp of the magnitude layer (rom/main.c's STARS_GREY_MIN .. STARS_GREY_MAX)
 * with its endpoints and the black end added, at colours that exercise each corner of
 * the mapping: blue-white, near-neutral, mid-warm, cool, and the clamp edge. */
static const float TINT_GREY_RAMP[] = {
    0.0f, 96.0f, 112.0f, 128.0f, 144.0f, 160.0f, 176.0f, 192.0f, 208.0f, 224.0f, 240.0f, 255.0f,
};
static const float TINT_RAMP_COLOURS[] = { -0.4f, 0.47f, 1.5f, 2.0f, 4.0f };

static int tint_case_index;

/* Prints one tint case as a data row the render gate parses and compares with its own
 * double reference: a NaN colour index prints bv=nan because %.6f of a NaN is not a
 * number the gate could read back. */
static void print_tint_case(float bv, float grey, const uint8_t rgb[3])
{
    if (isnan(bv)) {
        printf("tint case=%d bv=nan grey=%.6f r=%u g=%u b=%u\n", tint_case_index,
               (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    } else {
        printf("tint case=%d bv=%.6f grey=%.6f r=%u g=%u b=%u\n", tint_case_index,
               (double)bv, (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    }
    ++tint_case_index;
}

/* Rec. 601 luma of a printed triple, in float32, with the weights the render layer
 * documents.  The render layer's own luma helper is internal to it, so the harness
 * measures the output the way tools/check_screenshot.py measures a screenshot. */
static float tint_luma(const uint8_t rgb[3])
{
    return 0.299f * (float)rgb[0] + 0.587f * (float)rgb[1] + 0.114f * (float)rgb[2];
}

static int tint_on_bound(const uint8_t rgb[3])
{
    return rgb[0] == 0u || rgb[1] == 0u || rgb[2] == 0u
        || rgb[0] == 255u || rgb[1] == 255u || rgb[2] == 255u;
}

static int tint_clamped_at_top(const uint8_t rgb[3])
{
    return rgb[0] == 255u || rgb[1] == 255u || rgb[2] == 255u;
}

static int tint_channels_equal(const uint8_t rgb[3])
{
    return rgb[0] == rgb[1] && rgb[1] == rgb[2];
}

static void test_tint(void)
{
    uint8_t rgb[3];
    char detail[256];
    size_t i;
    size_t j;
    int monotone = 1;
    int fits_bounds = 1;
    int black_ok = 1;
    int luma_band = 1;
    int fitted_band = 1;
    int drop_band = 1;
    int ramp_luma_monotone = 1;
    float previous_luma;
    float gap_cool;
    float gap_blue_white;
    float spread;
    float min_channel;
    float luma;
    uint8_t low_end[3];
    uint8_t high_end[3];
    uint8_t white_end[3];

    starfield_bv_to_rgb(TINT_NEUTRAL_BV, TINT_GREY_MID, rgb);
    print_tint_case(TINT_NEUTRAL_BV, TINT_GREY_MID, rgb);
    min_channel = (float)rgb[0];
    spread = (float)rgb[0];
    for (i = 1; i < 3; ++i) {
        if ((float)rgb[i] > spread) {
            spread = (float)rgb[i];
        }
    }
    for (i = 0; i < 3; ++i) {
        if ((float)rgb[i] < min_channel) {
            min_channel = (float)rgb[i];
        }
    }
    spread -= min_channel;
    snprintf(detail, sizeof(detail), "B-V 0.47 at grey 160: r=%u g=%u b=%u spread=%.1f",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2], (double)spread);
    check("tint: near-neutral colour B-V 0.47 keeps its channels within 8 of each other",
          spread <= TINT_NEUTRAL_SPREAD_MAX, detail);

    starfield_bv_to_rgb(-0.4f, TINT_GREY_MID, rgb);
    print_tint_case(-0.4f, TINT_GREY_MID, rgb);
    gap_blue_white = (float)rgb[2] - (float)rgb[0];
    snprintf(detail, sizeof(detail), "B-V -0.4 at grey 160: r=%u g=%u b=%u gap=%.1f",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2], (double)gap_blue_white);
    check("tint: blue-white colour has blue above red at grey 160",
          rgb[2] > rgb[0] && rgb[2] > rgb[1], detail);
    snprintf(detail, sizeof(detail), "gap=%.1f, want at least %.1f",
             (double)gap_blue_white, (double)TINT_CHROMA_GAP_MIN);
    check("tint: chroma gap at the blue-white end of the colour sweep is at least 100 channels",
          gap_blue_white >= TINT_CHROMA_GAP_MIN, detail);

    starfield_bv_to_rgb(TINT_COOL_EDGE, TINT_GREY_MID, rgb);
    print_tint_case(TINT_COOL_EDGE, TINT_GREY_MID, rgb);
    gap_cool = (float)rgb[0] - (float)rgb[2];
    snprintf(detail, sizeof(detail), "B-V 2.0 at grey 160: r=%u g=%u b=%u gap=%.1f",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2], (double)gap_cool);
    check("tint: cool colour has red above blue at grey 160",
          rgb[0] > rgb[2] && rgb[0] > rgb[1], detail);
    snprintf(detail, sizeof(detail), "B-V -0.4 gap=%.1f B-V 2.0 gap=%.1f",
             (double)gap_blue_white, (double)gap_cool);
    check("tint: chroma gap at the cool end of the colour sweep is at least 100 channels",
          gap_cool >= TINT_CHROMA_GAP_MIN, detail);

    /* The two sides of the fit's branch join, at one grey: red non-decreasing and blue
     * non-increasing as the colour index warms, and every channel of the colours up to
     * B-V 2.0 clear of the 0 and 255 bounds it has no reason to reach. */
    for (i = 0; i < 2; ++i) {
        const float *sweep = (i == 0) ? TINT_COOL_SWEEP : TINT_WARM_SWEEP;
        const size_t count = (i == 0) ? sizeof(TINT_COOL_SWEEP) / sizeof(TINT_COOL_SWEEP[0])
                                      : sizeof(TINT_WARM_SWEEP) / sizeof(TINT_WARM_SWEEP[0]);
        uint8_t previous[3];
        int have_previous = 0;

        for (j = 0; j < count; ++j) {
            starfield_bv_to_rgb(sweep[j], TINT_GREY_MID, rgb);
            print_tint_case(sweep[j], TINT_GREY_MID, rgb);
            if (have_previous && (rgb[0] < previous[0] || rgb[2] > previous[2])) {
                monotone = 0;
                snprintf(detail, sizeof(detail),
                         "B-V %.2f r=%u b=%u after B-V %.2f r=%u b=%u",
                         (double)sweep[j], (unsigned)rgb[0], (unsigned)rgb[2],
                         (double)sweep[j - 1], (unsigned)previous[0], (unsigned)previous[2]);
                check("tint: red is non-decreasing and blue non-increasing along each side of the colour sweep",
                      0, detail);
            }
            if (fabsf(sweep[j]) <= TINT_COOL_EDGE && tint_on_bound(rgb)) {
                fits_bounds = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f at grey 160 hits a bound: r=%u g=%u b=%u",
                         (double)sweep[j], (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
                check("tint: colours up to B-V 2.0 at grey 160 keep every channel off the 0 and 255 bounds",
                      0, detail);
            }
            previous[0] = rgb[0];
            previous[1] = rgb[1];
            previous[2] = rgb[2];
            have_previous = 1;
        }
    }
    if (monotone) {
        snprintf(detail, sizeof(detail), "%d samples on the cool side, %d on the warm side",
                 (int)(sizeof(TINT_COOL_SWEEP) / sizeof(TINT_COOL_SWEEP[0])),
                 (int)(sizeof(TINT_WARM_SWEEP) / sizeof(TINT_WARM_SWEEP[0])));
        check("tint: red is non-decreasing and blue non-increasing along each side of the colour sweep",
              1, detail);
    }
    if (fits_bounds) {
        snprintf(detail, sizeof(detail),
                 "every B-V from -2.0 to 2.0 of the sweep sits strictly inside 0..255 at grey 160");
        check("tint: colours up to B-V 2.0 at grey 160 keep every channel off the 0 and 255 bounds",
              1, detail);
    }

    /* The grey ramp at fixed colours: the luma never rises past the grey it was given,
     * stays within a unit of it whenever the tint fits, drops below it only where a
     * channel had to be clamped at 255, and never goes backwards along the ramp. */
    for (i = 0; i < sizeof(TINT_RAMP_COLOURS) / sizeof(TINT_RAMP_COLOURS[0]); ++i) {
        previous_luma = -1.0f;
        for (j = 0; j < sizeof(TINT_GREY_RAMP) / sizeof(TINT_GREY_RAMP[0]); ++j) {
            float grey = TINT_GREY_RAMP[j];

            starfield_bv_to_rgb(TINT_RAMP_COLOURS[i], grey, rgb);
            print_tint_case(TINT_RAMP_COLOURS[i], grey, rgb);
            luma = tint_luma(rgb);
            if (grey == TINT_GREY_BLACK && (rgb[0] != 0u || rgb[1] != 0u || rgb[2] != 0u)) {
                black_ok = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f at grey 0: r=%u g=%u b=%u",
                         (double)TINT_RAMP_COLOURS[i], (unsigned)rgb[0], (unsigned)rgb[1],
                         (unsigned)rgb[2]);
                check("tint: a star at grey 0 is black at every colour", 0, detail);
            }
            if (luma > grey + TINT_LUMA_EPS) {
                luma_band = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f grey=%.1f luma=%.3f",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma);
                check("tint: luma never rises more than 1 above the grey the star is drawn at",
                      0, detail);
            }
            if (!tint_clamped_at_top(rgb) && fabsf(luma - grey) > TINT_LUMA_EPS) {
                fitted_band = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f grey=%.1f luma=%.3f r=%u g=%u b=%u",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma,
                         (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
                check("tint: a tint that fits its grey keeps luma within 1 of grey", 0, detail);
            }
            if (tint_clamped_at_top(rgb) && (luma > grey + TINT_LUMA_EPS
                                             || grey - luma > TINT_LUMA_DROP_MAX)) {
                drop_band = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f grey=%.1f luma=%.3f r=%u g=%u b=%u",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma,
                         (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
                check("tint: a tint clamped at 255 stays at most 50 under its grey", 0, detail);
            }
            if (j > 0 && luma < previous_luma) {
                ramp_luma_monotone = 0;
                snprintf(detail, sizeof(detail),
                         "B-V %.2f grey=%.1f luma=%.3f below grey=%.1f luma=%.3f",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma,
                         (double)TINT_GREY_RAMP[j - 1], (double)previous_luma);
                check("tint: luma is non-decreasing along the grey ramp at a fixed colour", 0, detail);
            }
            previous_luma = luma;
        }
    }
    if (black_ok) {
        snprintf(detail, sizeof(detail), "all %d ramp colours print 0 0 0 at grey 0",
                 (int)(sizeof(TINT_RAMP_COLOURS) / sizeof(TINT_RAMP_COLOURS[0])));
        check("tint: a star at grey 0 is black at every colour", 1, detail);
    }
    if (luma_band) {
        check("tint: luma never rises more than 1 above the grey the star is drawn at", 1,
              "60 ramp samples measured against their grey");
    }
    if (fitted_band) {
        check("tint: a tint that fits its grey keeps luma within 1 of grey", 1,
              "every ramp sample with no channel at 255");
    }
    if (drop_band) {
        check("tint: a tint clamped at 255 stays at most 50 under its grey", 1,
              "every ramp sample with a channel at 255");
    }
    if (ramp_luma_monotone) {
        check("tint: luma is non-decreasing along the grey ramp at a fixed colour", 1,
              "11 steps per colour, 5 colours");
    }

    /* Out of the packed range: a colour index past either end takes the colour of that
     * end exactly -- the same rule the magnitude layer applies to magnitudes -- and the
     * colour it takes is still the colour of that end, not a grey or the other end's. */
    starfield_bv_to_rgb(TINT_BV_RANGE_MIN, TINT_GREY_TOP, low_end);
    starfield_bv_to_rgb(-5.0f, TINT_GREY_TOP, rgb);
    print_tint_case(-5.0f, TINT_GREY_TOP, rgb);
    snprintf(detail, sizeof(detail), "B-V -5: r=%u g=%u b=%u, B-V -0.4: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2],
             (unsigned)low_end[0], (unsigned)low_end[1], (unsigned)low_end[2]);
    check("tint: a colour index below the packed range gives the colour of the low end",
          rgb[0] == low_end[0] && rgb[1] == low_end[1] && rgb[2] == low_end[2]
              && low_end[2] > low_end[0], detail);

    starfield_bv_to_rgb(TINT_BV_RANGE_MAX, TINT_GREY_TOP, high_end);
    starfield_bv_to_rgb(9.0f, TINT_GREY_TOP, rgb);
    print_tint_case(9.0f, TINT_GREY_TOP, rgb);
    snprintf(detail, sizeof(detail), "B-V 9: r=%u g=%u b=%u, B-V 4: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2],
             (unsigned)high_end[0], (unsigned)high_end[1], (unsigned)high_end[2]);
    check("tint: a colour index above the packed range gives the colour of the high end",
          rgb[0] == high_end[0] && rgb[1] == high_end[1] && rgb[2] == high_end[2]
              && high_end[0] > high_end[2], detail);

    /* The NaN sentinel of a star BSC5 gives no colour index for. */
    starfield_bv_to_rgb(NAN, TINT_GREY_MID, rgb);
    print_tint_case(NAN, TINT_GREY_MID, rgb);
    snprintf(detail, sizeof(detail), "NaN at grey 160: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    check("tint: a NaN colour index gives three channels equal to grey",
          tint_channels_equal(rgb) && rgb[0] == (uint8_t)TINT_GREY_MID, detail);

    /* Out of the 8-bit range a grey has to be inside.  Both ends take the value of the
     * end they are past, as the two clamps above do: a grey below 0 has no brightness
     * for the black-floor cap to divide by, and a grey above 255 is not a star the
     * frame buffer can hold -- it gets the colour grey 255 gets, byte for byte. */
    starfield_bv_to_rgb(TINT_RAMP_COLOURS[2], -20.0f, rgb);
    print_tint_case(TINT_RAMP_COLOURS[2], -20.0f, rgb);
    snprintf(detail, sizeof(detail), "B-V 1.5 at grey -20: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    check("tint: a grey below the 8-bit range is clamped to black",
          rgb[0] == 0u && rgb[1] == 0u && rgb[2] == 0u, detail);

    starfield_bv_to_rgb(TINT_RAMP_COLOURS[2], 300.0f, rgb);
    print_tint_case(TINT_RAMP_COLOURS[2], 300.0f, rgb);
    starfield_bv_to_rgb(TINT_RAMP_COLOURS[2], TINT_GREY_TOP, white_end);
    snprintf(detail, sizeof(detail), "B-V 1.5 at grey 300: r=%u g=%u b=%u, at grey 255: "
             "r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2],
             (unsigned)white_end[0], (unsigned)white_end[1], (unsigned)white_end[2]);
    check("tint: a grey above the 8-bit range is clamped to the colour of grey 255",
          rgb[0] == white_end[0] && rgb[1] == white_end[1] && rgb[2] == white_end[2]
              && tint_clamped_at_top(white_end), detail);
}

/* Prints one fixed B-V colour case as a `bvcase` data row the host oracle gate parses: a
 * NaN colour index prints bv=nan because %.6f of a NaN is not a number a gate can read
 * back.  This row carries no check() call, so the render gate's check counter is unmoved. */
static void print_bv_case(const char *name, float bv, float grey, const uint8_t rgb[3])
{
    if (isnan(bv)) {
        printf("bvcase name=%s bv=nan grey=%.6f r=%u g=%u b=%u\n", name,
               (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    } else {
        printf("bvcase name=%s bv=%.6f grey=%.6f r=%u g=%u b=%u\n", name,
               (double)bv, (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    }
}

/* The fixed set the host oracle gate compares against its own double reference: a finite
 * blue-white and a finite orange-red at a mid grey, the two ends of the packed B-V range
 * at the top grey (where the fixed chroma boost saturates a channel), two colour indices
 * past either end of the range (which take the colour of the end they are past), and the
 * NaN sentinel at the top grey (which gives white). */
static void test_bv_oracle_rows(void)
{
    uint8_t rgb[3];

    starfield_bv_to_rgb(TINT_BV_RANGE_MIN, TINT_GREY_MID, rgb);
    print_bv_case("blue_white", TINT_BV_RANGE_MIN, TINT_GREY_MID, rgb);

    starfield_bv_to_rgb(TINT_COOL_EDGE, TINT_GREY_MID, rgb);
    print_bv_case("orange_red", TINT_COOL_EDGE, TINT_GREY_MID, rgb);

    starfield_bv_to_rgb(TINT_BV_RANGE_MIN, TINT_GREY_TOP, rgb);
    print_bv_case("bv_low", TINT_BV_RANGE_MIN, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(TINT_BV_RANGE_MAX, TINT_GREY_TOP, rgb);
    print_bv_case("bv_high", TINT_BV_RANGE_MAX, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(-5.0f, TINT_GREY_TOP, rgb);
    print_bv_case("clamp_low", -5.0f, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(9.0f, TINT_GREY_TOP, rgb);
    print_bv_case("clamp_high", 9.0f, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(NAN, TINT_GREY_TOP, rgb);
    print_bv_case("nan", NAN, TINT_GREY_TOP, rgb);
}

/* ---- luma order (starfield_luma_order_pass) ------------------------------------- */

/* The magnitude sweep the draw table would be built from, and the colours it is walked
 * with: the sweep steps over the whole packed magnitude range in 0.25 steps, and the
 * colours cycle through the ends of the packed B-V range, the near-neutral point, both
 * saturating warm colours and the clamp edge, so that a pair of adjacent records is a
 * pair of different colours at almost every step. */
#define LUMA_ORDER_SWEEP_COUNT 27
#define LUMA_ORDER_SWEEP_STEP 0.25f
static const float LUMA_ORDER_SWEEP_BVS[10] = {
    -0.4f, 0.47f, 1.5f, 2.0f, 4.0f, -0.2f, 0.1f, 1.0f, 2.5f, 3.86f,
};
/* The tail of the sweep -- the faintest six magnitudes at colours whose tint fits its
 * grey -- as a draw array of its own: its lumas are already in the order its greys give
 * it, so the pass has no reason to touch it. */
#define LUMA_ORDER_ORDERED_COUNT 6
static const int LUMA_ORDER_ORDERED_GREYS[LUMA_ORDER_ORDERED_COUNT] = {
    132, 126, 120, 114, 108, 102,
};
static const float LUMA_ORDER_ORDERED_BVS[LUMA_ORDER_ORDERED_COUNT] = {
    -0.4f, 0.47f, 1.5f, 2.0f, 4.0f, -0.2f,
};
/* The grey ramp of the magnitude layer, restated from rom/main.c's grey_level so the
 * harness can build the records that table builds. */
#define LUMA_ORDER_GREY_MIN 96
#define LUMA_ORDER_GREY_MAX 255
/* Three stars the magnitude layer sized alike -- one grey, as two stars of the same point
 * size share it in the draw table -- at B-V values a twentieth of a colour index apart, all
 * three clamped at 255.  Each sits under the one a step fainter by *less* than
 * STARFIELD_LUMA_ORDER_TOLERANCE, so a walk that compares a record only with its immediate
 * fainter neighbour has nothing to repair, while the brightest of the three sits more than one
 * LSB under the faintest: the pair docs/specs/N64P-10-prd.yaml "Brightness ordering" also
 * names, and the accumulation of neighbour-band dips that a neighbour-only repair misses. */
#define LUMA_ORDER_CHAIN_COUNT 3
#define LUMA_ORDER_CHAIN_GREY 250
static const float LUMA_ORDER_CHAIN_BVS[LUMA_ORDER_CHAIN_COUNT] = {1.65f, 1.6f, 1.55f};

static int luma_order_case_index;

/* Prints one luma-order case as a `lumaorder` data row the render gate parses and
 * compares with its own double pass over the same records.  The before channels are the
 * ones starfield_bv_to_rgb wrote, the after channels the ones the pass left. */
static void print_luma_order_case(const char *kind, float vmag, float bv, float size,
                                  const struct star_colour_record *before,
                                  const struct star_colour_record *after)
{
    printf("lumaorder kind=%s case=%d vmag=%.6f bv=%.6f size=%.6f grey=%d "
           "before=%u,%u,%u after=%u,%u,%u luma_before=%.6f luma_after=%.6f\n",
           kind, luma_order_case_index, (double)vmag, (double)bv, (double)size, after->grey,
           (unsigned)before->rgb[0], (unsigned)before->rgb[1], (unsigned)before->rgb[2],
           (unsigned)after->rgb[0], (unsigned)after->rgb[1], (unsigned)after->rgb[2],
           (double)tint_luma(before->rgb), (double)tint_luma(after->rgb));
    ++luma_order_case_index;
}

/* The grey rom/main.c's grey_level gives a drawn star, from the size
 * starfield_magnitude_scale gave it. */
static int luma_order_grey(float size)
{
    float fraction = (size - 1.0f) * 0.5f;

    if (fraction < 0.0f) {
        fraction = 0.0f;
    }
    if (fraction > 1.0f) {
        fraction = 1.0f;
    }
    return (int)((float)LUMA_ORDER_GREY_MIN
                 + fraction * (float)(LUMA_ORDER_GREY_MAX - LUMA_ORDER_GREY_MIN));
}

static int luma_order_channels_equal(const struct star_colour_record *a,
                                     const struct star_colour_record *b)
{
    return a->rgb[0] == b->rgb[0] && a->rgb[1] == b->rgb[1] && a->rgb[2] == b->rgb[2];
}

static int luma_order_channel_difference(int channel, int grey)
{
    int deviation = channel - grey;

    return deviation < 0 ? -deviation : deviation;
}

/* How far a record's furthest channel sits from its grey, in channels: the size of its
 * chroma, which a repair has to make strictly smaller. */
static int luma_order_chroma(const struct star_colour_record *record)
{
    int spread = luma_order_channel_difference((int)record->rgb[0], record->grey);
    int green = luma_order_channel_difference((int)record->rgb[1], record->grey);
    int blue = luma_order_channel_difference((int)record->rgb[2], record->grey);

    if (green > spread) {
        spread = green;
    }
    if (blue > spread) {
        spread = blue;
    }
    return spread;
}

/* Whether a repaired channel moved toward the record's grey and stopped there: it stays
 * between the colour it started at and the grey, which is the same as saying the repair
 * shrank that channel's deviation from grey and never carried it past the grey to the
 * other side. */
static int luma_order_channel_towards_grey(int before, int grey, int after)
{
    if (before > grey) {
        return after >= grey && after <= before;
    }
    if (before < grey) {
        return after <= grey && after >= before;
    }
    return after == grey;
}

static void test_luma_order(void)
{
    struct star_colour_record sweep[LUMA_ORDER_SWEEP_COUNT];
    struct star_colour_record started[LUMA_ORDER_SWEEP_COUNT];
    float sizes[LUMA_ORDER_SWEEP_COUNT];
    float bv[LUMA_ORDER_SWEEP_COUNT];
    struct star_colour_record ordered[LUMA_ORDER_ORDERED_COUNT];
    struct star_colour_record ordered_start[LUMA_ORDER_ORDERED_COUNT];
    struct star_colour_record pair[2];
    struct star_colour_record pair_start[2];
    struct star_colour_record single[1];
    struct star_colour_record single_start[1];
    struct star_colour_record chain[LUMA_ORDER_CHAIN_COUNT];
    struct star_colour_record chain_start[LUMA_ORDER_CHAIN_COUNT];
    char detail[400];
    char repair_detail[160];
    char rising_detail[160];
    char pair_detail[160];
    char unchanged_detail[160];
    char chain_detail[240];
    char chain_fix_detail[240];
    int changed = 0;
    int nudged = 0;
    int repair_local = 1;
    int rising = 0;
    int size_rising = 0;
    int pair_fixed = 1;
    int unchanged_local = 1;
    int chain_witness = 1;
    int chain_fixed = 1;
    int a;
    int b;
    int i;

    for (i = 0; i < LUMA_ORDER_SWEEP_COUNT; ++i) {
        float vmag = LUMA_ORDER_SWEEP_STEP * (float)i;
        int j = i % 10;

        bv[i] = LUMA_ORDER_SWEEP_BVS[j];
        sizes[i] = starfield_magnitude_scale(vmag);
        sweep[i].grey = luma_order_grey(sizes[i]);
        starfield_bv_to_rgb(bv[i], (float)sweep[i].grey, sweep[i].rgb);
        started[i] = sweep[i];
    }

    starfield_luma_order_pass(LUMA_ORDER_SWEEP_COUNT, sweep);

    for (i = 0; i < LUMA_ORDER_SWEEP_COUNT; ++i) {
        print_luma_order_case("sweep", LUMA_ORDER_SWEEP_STEP * (float)i, bv[i], sizes[i],
                              &started[i], &sweep[i]);

        if (!luma_order_channels_equal(&started[i], &sweep[i])) {
            float before_luma = tint_luma(started[i].rgb);
            float after_luma = tint_luma(sweep[i].rgb);

            ++changed;
            ++nudged;
            /* A repair may only move channels toward the grey the record keeps, and the
             * luma it raises has to stay at or under that grey. */
            if (sweep[i].grey != started[i].grey
                || !luma_order_channel_towards_grey(started[i].rgb[0], started[i].grey,
                                                    sweep[i].rgb[0])
                || !luma_order_channel_towards_grey(started[i].rgb[1], started[i].grey,
                                                    sweep[i].rgb[1])
                || !luma_order_channel_towards_grey(started[i].rgb[2], started[i].grey,
                                                    sweep[i].rgb[2])
                || luma_order_chroma(&sweep[i]) >= luma_order_chroma(&started[i])
                || after_luma <= before_luma
                || after_luma > (float)started[i].grey + STARFIELD_LUMA_ORDER_TOLERANCE) {
                repair_local = 0;
                snprintf(repair_detail, sizeof(repair_detail),
                         "case %d grey %d: %u,%u,%u -> %u,%u,%u luma %.6f -> %.6f chroma %d -> %d",
                         i, started[i].grey,
                         (unsigned)started[i].rgb[0], (unsigned)started[i].rgb[1],
                         (unsigned)started[i].rgb[2],
                         (unsigned)sweep[i].rgb[0], (unsigned)sweep[i].rgb[1],
                         (unsigned)sweep[i].rgb[2],
                         (double)before_luma, (double)after_luma,
                         luma_order_chroma(&started[i]), luma_order_chroma(&sweep[i]));
            }
        }
    }

    /* Held to no rise at all, which is stricter than the STARFIELD_LUMA_ORDER_TOLERANCE band
     * the pass is allowed to leave a pair inside: this sweep's pairs are nowhere near that
     * band, so a dip of even one luma here means the pass stopped repairing early. */
    for (i = 0; i + 1 < LUMA_ORDER_SWEEP_COUNT; ++i) {
        float brighter = tint_luma(sweep[i].rgb);
        float fainter = tint_luma(sweep[i + 1].rgb);

        if (fainter > brighter) {
            rising = 1;
            snprintf(rising_detail, sizeof(rising_detail),
                     "case %d (B-V %.6f, grey %d) luma %.6f under case %d (B-V %.6f, grey %d) "
                     "luma %.6f",
                     i, (double)bv[i], sweep[i].grey, (double)brighter, i + 1, (double)bv[i + 1],
                     sweep[i + 1].grey, (double)fainter);
        }
        if (sizes[i + 1] > sizes[i]) {
            size_rising = 1;
        }
    }

    /* A tail of the draw table that needs no repair at all: the faintest six magnitudes
     * of the sweep at colours whose tint fits its grey, whose lumas are already in the
     * order their greys give them.  The pass has to leave every one of them byte for
     * byte as starfield_bv_to_rgb wrote it, and a one-record array is nothing to walk. */
    for (i = 0; i < LUMA_ORDER_ORDERED_COUNT; ++i) {
        ordered[i].grey = LUMA_ORDER_ORDERED_GREYS[i];
        starfield_bv_to_rgb(LUMA_ORDER_ORDERED_BVS[i], (float)LUMA_ORDER_ORDERED_GREYS[i],
                            ordered[i].rgb);
        ordered_start[i] = ordered[i];
    }
    for (i = 0; i + 1 < LUMA_ORDER_ORDERED_COUNT; ++i) {
        if (tint_luma(ordered[i + 1].rgb) > tint_luma(ordered[i].rgb)
            + STARFIELD_LUMA_ORDER_TOLERANCE) {
            unchanged_local = 0;
            snprintf(unchanged_detail, sizeof(unchanged_detail),
                     "the test array was not already ordered at case %d", i);
        }
    }
    single[0].grey = 240;
    starfield_bv_to_rgb(2.5f, 240.0f, single[0].rgb);
    single_start[0] = single[0];

    starfield_luma_order_pass(LUMA_ORDER_ORDERED_COUNT, ordered);
    starfield_luma_order_pass(1, single);

    for (i = 0; i < LUMA_ORDER_ORDERED_COUNT; ++i) {
        print_luma_order_case("ordered", 0.0f, LUMA_ORDER_ORDERED_BVS[i], 0.0f,
                              &ordered_start[i], &ordered[i]);
        if (!luma_order_channels_equal(&ordered_start[i], &ordered[i])) {
            unchanged_local = 0;
            snprintf(unchanged_detail, sizeof(unchanged_detail),
                     "case %d grey %d: %u,%u,%u -> %u,%u,%u",
                     i, ordered[i].grey,
                     (unsigned)ordered_start[i].rgb[0], (unsigned)ordered_start[i].rgb[1],
                     (unsigned)ordered_start[i].rgb[2],
                     (unsigned)ordered[i].rgb[0], (unsigned)ordered[i].rgb[1],
                     (unsigned)ordered[i].rgb[2]);
        }
    }
    if (!luma_order_channels_equal(&single_start[0], &single[0])) {
        unchanged_local = 0;
        snprintf(unchanged_detail, sizeof(unchanged_detail), "a one-record array was rewritten");
    }
    print_luma_order_case("single", 0.0f, 2.5f, 0.0f, &single_start[0], &single[0]);

    /* The case the luma ordering exists for, taken on its own: a blue-white star at the
     * top of the grey ramp, whose blue channel cannot fit 255, next to the near-neutral
     * star one step fainter.  Before the pass the brighter of the two is the dimmer one;
     * after it the order holds and the blue-white star kept its grey. */
    pair[0].grey = LUMA_ORDER_GREY_MAX;
    starfield_bv_to_rgb(-0.4f, (float)LUMA_ORDER_GREY_MAX, pair[0].rgb);
    pair[1].grey = 248;
    starfield_bv_to_rgb(0.47f, 248.0f, pair[1].rgb);
    pair_start[0] = pair[0];
    pair_start[1] = pair[1];
    starfield_luma_order_pass(2, pair);
    print_luma_order_case("blue", 0.0f, -0.4f, 0.0f, &pair_start[0], &pair[0]);
    print_luma_order_case("neighbour", 0.0f, 0.47f, 0.0f, &pair_start[1], &pair[1]);
    {
        float before = tint_luma(pair_start[0].rgb);
        float neighbour = tint_luma(pair_start[1].rgb);
        float after = tint_luma(pair[0].rgb);

        snprintf(pair_detail, sizeof(pair_detail),
                 "blue-white %u,%u,%u luma %.6f -> %u,%u,%u luma %.6f against neighbour "
                 "%u,%u,%u luma %.6f",
                 (unsigned)pair_start[0].rgb[0], (unsigned)pair_start[0].rgb[1],
                 (unsigned)pair_start[0].rgb[2], (double)before,
                 (unsigned)pair[0].rgb[0], (unsigned)pair[0].rgb[1], (unsigned)pair[0].rgb[2],
                 (double)after,
                 (unsigned)pair[1].rgb[0], (unsigned)pair[1].rgb[1], (unsigned)pair[1].rgb[2],
                 (double)neighbour);
        if (!(before + STARFIELD_LUMA_ORDER_TOLERANCE < neighbour
              && after >= neighbour - STARFIELD_LUMA_ORDER_TOLERANCE
              && !luma_order_channels_equal(&pair_start[0], &pair[0])
              && luma_order_channel_towards_grey(pair_start[0].rgb[0], pair[0].grey,
                                                 pair[0].rgb[0])
              && luma_order_channel_towards_grey(pair_start[0].rgb[1], pair[0].grey,
                                                 pair[0].rgb[1])
              && luma_order_channel_towards_grey(pair_start[0].rgb[2], pair[0].grey,
                                                 pair[0].rgb[2])
              && luma_order_channels_equal(&pair_start[1], &pair[1]))) {
            pair_fixed = 0;
        }
    }

    /* The accumulation witness: the three records of one grey whose every neighbour pair sits
     * inside the rounding band -- so a repair that looks only at the immediate neighbour is
     * never asked to run on them -- and whose outer pair does not. */
    for (i = 0; i < LUMA_ORDER_CHAIN_COUNT; ++i) {
        chain[i].grey = LUMA_ORDER_CHAIN_GREY;
        starfield_bv_to_rgb(LUMA_ORDER_CHAIN_BVS[i], (float)LUMA_ORDER_CHAIN_GREY, chain[i].rgb);
        chain_start[i] = chain[i];
    }
    snprintf(chain_detail, sizeof(chain_detail), "%d records at grey %d, B-V 1.65 / 1.60 / 1.55",
             LUMA_ORDER_CHAIN_COUNT, LUMA_ORDER_CHAIN_GREY);
    snprintf(chain_fix_detail, sizeof(chain_fix_detail),
             "%d records at grey %d, B-V 1.65 / 1.60 / 1.55",
             LUMA_ORDER_CHAIN_COUNT, LUMA_ORDER_CHAIN_GREY);
    for (i = 0; i + 1 < LUMA_ORDER_CHAIN_COUNT; ++i) {
        float rise = tint_luma(chain_start[i + 1].rgb) - tint_luma(chain_start[i].rgb);

        if (!(rise > 0.0f && rise < STARFIELD_LUMA_ORDER_TOLERANCE)) {
            chain_witness = 0;
            snprintf(chain_detail, sizeof(chain_detail),
                     "chain case %d -> %d rises %.6f, which is not inside the neighbour band",
                     i, i + 1, (double)rise);
        }
    }
    {
        float outer = tint_luma(chain_start[LUMA_ORDER_CHAIN_COUNT - 1].rgb)
                    - tint_luma(chain_start[0].rgb);

        if (outer <= STARFIELD_LUMA_ORDER_TOLERANCE) {
            chain_witness = 0;
            snprintf(chain_detail, sizeof(chain_detail),
                     "chain outer pair rises %.6f, which is not past the neighbour band",
                     (double)outer);
        }
    }

    starfield_luma_order_pass(LUMA_ORDER_CHAIN_COUNT, chain);

    for (i = 0; i < LUMA_ORDER_CHAIN_COUNT; ++i) {
        print_luma_order_case("chain", 0.0f, LUMA_ORDER_CHAIN_BVS[i], 0.0f,
                              &chain_start[i], &chain[i]);
    }
    for (a = 0; a < LUMA_ORDER_CHAIN_COUNT; ++a) {
        for (b = a + 1; b < LUMA_ORDER_CHAIN_COUNT; ++b) {
            float brighter = tint_luma(chain[a].rgb);
            float fainter = tint_luma(chain[b].rgb);

            if (fainter > brighter + STARFIELD_LUMA_ORDER_TOLERANCE) {
                chain_fixed = 0;
                snprintf(chain_fix_detail, sizeof(chain_fix_detail),
                         "case %d (B-V %.2f) luma %.6f is under case %d (B-V %.2f) luma %.6f at"
                         " grey %d: the pair is %.6f apart, past the %.6f band",
                         a, (double)LUMA_ORDER_CHAIN_BVS[a], (double)brighter,
                         b, (double)LUMA_ORDER_CHAIN_BVS[b], (double)fainter,
                         LUMA_ORDER_CHAIN_GREY, (double)(fainter - brighter),
                         (double)STARFIELD_LUMA_ORDER_TOLERANCE);
            }
        }
    }

    check("luma order: luma never rises from a brighter record to its fainter neighbour",
          !rising, rising_detail);
    snprintf(detail, sizeof(detail), "27 sizes from starfield_magnitude_scale over 0.0 .. 6.5");
    check("luma order: the point sizes of the sweep never rise along it", !size_rising, detail);
    snprintf(detail, sizeof(detail), "%d of %d records nudged", nudged, LUMA_ORDER_SWEEP_COUNT);
    check("luma order: a clamped blue-white record is nudged up to its neighbour's luma",
          pair_fixed && nudged > 0, detail);
    check("luma order: a repaired record keeps its grey and only moves its channels toward it",
          repair_local, repair_detail);
    snprintf(detail, sizeof(detail), "%d of %d sweep records left byte for byte unchanged: %s",
             LUMA_ORDER_SWEEP_COUNT - changed, LUMA_ORDER_SWEEP_COUNT, unchanged_detail);
    check("luma order: records that need no repair come out byte for byte unchanged",
          unchanged_local, detail);
    check("luma order: a run of neighbour-band dips at one grey is a witness to accumulation",
          chain_witness, chain_detail);
    check("luma order: no brighter record is dimmer than any fainter record by a LSB or more",
          chain_fixed, chain_fix_detail);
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

/* ---- the seven bodies at the fixed instant --------------------------------- */

/* The seven bodies in the draw order rom/main.c's g_bodies table holds them:
 * the Sun and the Moon, which have entry points of their own, then the five
 * visible planets by the names src/sky/sky.h accepts.  The instant is the one
 * rom/main.c fixes -- 2026-11-29 03:00:00 UTC over Beacon -- and the rows this
 * prints are the places the render gate compares against its Skyfield
 * reference. */
static const char *const BODY_NAMES[7] = {
    "sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn",
};

static void test_body_placement(void)
{
    struct sky_time time;

    sky_time_build(2026, 11, 29, 3, 0, 0, &SKY_OBSERVER_BEACON, &time);

    for (int i = 0; i < 7; i++) {
        struct sky_altaz horizon;
        char name[64];
        char detail[128];

        if (i == 0) {
            /* The Sun: the apparent place through the one horizon conversion
             * every other body of the table goes through, exactly as
             * rom/main.c's bodies_precompute does it. */
            struct sky_radec apparent = sky_sun_apparent_position(&time);

            horizon = sky_altaz_from_equatorial(apparent.ra_hours,
                                                apparent.dec_degrees, &time,
                                                &SKY_OBSERVER_BEACON);
        } else if (i == 1) {
            /* The Moon: the geocentric place; the parallax a Beacon observer
             * sees is up to a degree away and no row here applies it. */
            horizon = sky_moon_altaz(&time, &SKY_OBSERVER_BEACON);
        } else {
            horizon = sky_planet_altaz(BODY_NAMES[i], &time,
                                       &SKY_OBSERVER_BEACON);
        }

        snprintf(name, sizeof(name), "bodies: %s alt/az in range", BODY_NAMES[i]);
        snprintf(detail, sizeof(detail), "got alt=%.6f az=%.6f",
                 (double)horizon.altitude_degrees,
                 (double)horizon.azimuth_degrees);
        check(name,
              float_band(horizon.altitude_degrees, -90.0f, 90.0f)
                  && float_band(horizon.azimuth_degrees, 0.0f, 360.0f),
              detail);

        printf("body name=%s alt=%.6f az=%.6f\n", BODY_NAMES[i],
               (double)horizon.altitude_degrees, (double)horizon.azimuth_degrees);
    }
}

/* ---- label placement and culling ------------------------------------------ */

/* The view the label rows are placed through: the opening view rom/main.c
 * fixes (azimuth 180, altitude 30), the same view the projection rows project
 * through and the one the label pass of a frame builds its basis from. */
#define LABEL_VIEW_AZIMUTH_DEGREES 180.0f
#define LABEL_VIEW_ALTITUDE_DEGREES 30.0f

/* The band the committed-star anchor frame check compares in: both sides of
 * the comparison run the same three calls in the same order, so the vectors
 * are bit for bit equal on the committed source, and the band is the float32
 * rounding of one component -- far below any wrong frame, a skipped
 * precession or a swapped axis. */
#define LABEL_FRAME_EPS 1e-6f

/* One hand-picked placement case: the anchor's alt/az place, turned into the
 * site-frame direction the label pass projects.  The seven cases are the
 * rules' witnesses -- at the look direction, 180 degrees from it (behind the
 * view), past a screen edge, inside the reserved readout rectangle, clear of
 * each of its two bounds, and below the horizon but in front of the view. */
struct label_case {
    float altitude_degrees;
    float azimuth_degrees;
};

static const struct label_case LABEL_CASES[7] = {
    { 30.0f, 180.0f },   /* 0: at the look direction -- the screen centre */
    { -30.0f, 0.0f },    /* 1: 180 degrees from it -- behind the view */
    { 30.0f, 234.0f },   /* 2: in front, but past column 319 -- off-screen */
    { 48.87f, 133.2f },  /* 3: upper left -- inside the reserved rectangle */
    { 57.3f, 158.5f },   /* 4: x clear of the reserved rectangle */
    { 40.1f, 138.2f },   /* 5: y clear of the reserved rectangle */
    { -3.0f, 180.0f },   /* 6: below the horizon, in front of the view */
};

/* Turns one case's anchor into its site-frame direction, places it through the
 * basis and prints its `label case=...` data row, returning the placement the
 * checks read. */
static struct star_screen place_label_case(int case_index,
                                           const struct label_case *case_,
                                           const struct star_basis *basis)
{
    struct star_unit_vector anchor;
    struct star_screen screen;

    starfield_unit_vector(case_->altitude_degrees, case_->azimuth_degrees,
                          &anchor);
    starfield_label_place(&anchor, basis, &screen);
    printf("label case=%d alt=%.6f az=%.6f x=%.6f y=%.6f visible=%d\n",
           case_index, (double)case_->altitude_degrees,
           (double)case_->azimuth_degrees, (double)screen.x, (double)screen.y,
           screen.visible);
    return screen;
}

static void test_label_placement(void)
{
    struct sky_time time;
    struct star_view view;
    struct star_basis basis;
    struct star_screen screens[7];
    char detail[192];
    char frame_detail[192];
    int frame_ok;
    int i;

    /* The one instant rom/main.c fixes -- the same one the body rows build --
     * and the opening view's basis: the label pass of a frame projects the
     * anchors through exactly this. */
    sky_time_build(2026, 11, 29, 3, 0, 0, &SKY_OBSERVER_BEACON, &time);
    view.azimuth_degrees = LABEL_VIEW_AZIMUTH_DEGREES;
    view.altitude_degrees = LABEL_VIEW_ALTITUDE_DEGREES;
    starfield_build_basis(&view, &basis);

    for (i = 0; i < 7; i++) {
        screens[i] = place_label_case(i, &LABEL_CASES[i], &basis);
    }

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[0].x, (double)screens[0].y, screens[0].visible);
    check("label: an anchor at the look direction is visible at the screen centre",
          screens[0].visible == 1
              && float_close(screens[0].x, 160.0f, CENTRE_EPS)
              && float_close(screens[0].y, 120.0f, CENTRE_EPS),
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[1].x, (double)screens[1].y, screens[1].visible);
    check("label: an anchor behind the view is culled (visible 0, x and y at 0)",
          screens[1].visible == 0 && screens[1].x == 0.0f
              && screens[1].y == 0.0f,
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[2].x, (double)screens[2].y, screens[2].visible);
    check("label: an anchor off the 320x240 screen is culled (visible 0, x and y at 0)",
          screens[2].visible == 0 && screens[2].x == 0.0f
              && screens[2].y == 0.0f,
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[3].x, (double)screens[3].y, screens[3].visible);
    check("label: an anchor in the reserved readout rectangle is culled"
          " (visible 0, x and y at 0)",
          screens[3].visible == 0 && screens[3].x == 0.0f
              && screens[3].y == 0.0f,
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[4].x, (double)screens[4].y, screens[4].visible);
    check("label: an anchor clear of the reserved rectangle in x is visible",
          screens[4].visible == 1
              && float_band(screens[4].x, 0.0f, 319.0f)
              && float_band(screens[4].y, 0.0f, 239.0f),
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[5].x, (double)screens[5].y, screens[5].visible);
    check("label: an anchor clear of the reserved rectangle in y is visible",
          screens[5].visible == 1
              && float_band(screens[5].x, 0.0f, 319.0f)
              && float_band(screens[5].y, 0.0f, 239.0f),
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[6].x, (double)screens[6].y, screens[6].visible);
    check("label: a below-horizon anchor in front of the view is visible",
          screens[6].visible == 1
              && float_band(screens[6].x, 0.0f, 319.0f)
              && float_band(screens[6].y, 0.0f, 239.0f),
          detail);

    /* The committed name table's own anchors: the helper under check against
     * the composition it must be -- the same three calls rom/main.c's
     * endpoint_precompute runs, in the same order -- and every anchor placed
     * and printed as a data row the label oracle recomputes from the committed
     * table. */
    frame_ok = 1;
    snprintf(frame_detail, sizeof(frame_detail),
             "all %d committed star anchors equal the precessed alt/az unit vector",
             STARFIELD_STAR_NAME_COUNT);
    for (i = 0; i < STARFIELD_STAR_NAME_COUNT; i++) {
        struct star_unit_vector anchor;
        struct star_unit_vector composition;
        struct sky_radec of_date;
        struct sky_altaz horizon;
        struct star_screen screen;
        float anchor_altitude;
        float anchor_azimuth;

        starfield_label_anchor(starfield_star_names[i].ra_hours,
                               starfield_star_names[i].dec_degrees,
                               &time, &anchor);
        sky_precess(starfield_star_names[i].ra_hours,
                    starfield_star_names[i].dec_degrees, &time, &of_date);
        horizon = sky_altaz_from_equatorial(of_date.ra_hours,
                                            of_date.dec_degrees, &time,
                                            &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon.altitude_degrees,
                              horizon.azimuth_degrees, &composition);

        if (!float_close(anchor.north, composition.north, LABEL_FRAME_EPS)
            || !float_close(anchor.east, composition.east, LABEL_FRAME_EPS)
            || !float_close(anchor.up, composition.up, LABEL_FRAME_EPS)) {
            frame_ok = 0;
            snprintf(frame_detail, sizeof(frame_detail),
                     "HR %d: anchor %.6f %.6f %.6f vs composition %.6f %.6f %.6f",
                     starfield_star_names[i].hr, (double)anchor.north,
                     (double)anchor.east, (double)anchor.up,
                     (double)composition.north, (double)composition.east,
                     (double)composition.up);
        }

        /* The anchor's own alt/az -- the site-frame vector's round trip back
         * through the horizon convention the anchor was built in -- printed
         * with the placement so the oracle can hold the anchor chain and the
         * pixels apart. */
        anchor_altitude = sky_rad_to_deg(sky_asinf(anchor.up));
        anchor_azimuth = skytime_normalize_deg(
            sky_rad_to_deg(sky_atan2f(anchor.east, anchor.north)));

        starfield_label_place(&anchor, &basis, &screen);
        printf("labelstar index=%d hr=%d alt=%.6f az=%.6f x=%.6f y=%.6f"
               " visible=%d\n",
               i, starfield_star_names[i].hr, (double)anchor_altitude,
               (double)anchor_azimuth, (double)screen.x, (double)screen.y,
               screen.visible);
    }

    check("label: every committed star anchor is the unit vector of its"
          " precessed alt/az",
          frame_ok, frame_detail);
}

/* ---- the tonight list ------------------------------------------------------ */

/* The committed body labels the tonight list may name outside the star table:
 * the Moon and the five committed planets, in the order rom/main.c's body
 * table draws them. */
static const char *const TONIGHT_BODY_LABELS[6] = {
    "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn",
};

/* 1 when name is one of the committed star table's proper names, 0 otherwise;
 * a NULL name is not one. */
static int tonight_name_is_star(const char *name)
{
    int i;

    if (name == NULL) {
        return 0;
    }
    for (i = 0; i < STARFIELD_STAR_NAME_COUNT; i++) {
        if (strcmp(name, starfield_star_names[i].name) == 0) {
            return 1;
        }
    }
    return 0;
}

/* 1 when name is one of the committed body labels or one of the committed
 * star names, 0 otherwise: the only names the builder may carry. */
static int tonight_name_committed(const char *name)
{
    int i;

    if (name == NULL) {
        return 0;
    }
    for (i = 0; i < 6; i++) {
        if (strcmp(name, TONIGHT_BODY_LABELS[i]) == 0) {
            return 1;
        }
    }
    return tonight_name_is_star(name);
}

/* Builds the tonight list at one instant over Beacon and holds it to the
 * properties the tonight rows claim, printing one `tonight inst=... entry=...`
 * data row per listed entry.  prefix names the check group ("tonight fixed",
 * "tonight dst" or "tonight day"), inst tags the data rows, and
 * sun_up_expected says which side of the horizon the Sun stands at that
 * instant: the scenario row holds the builder's instant to it, and the reason
 * rows read it -- an empty build over a Sun-up instant would report "Sun is
 * up", one over a Sun-down instant "nothing above 10 deg".
 *
 * The empty-build reason rows are conditional on purpose.  With the committed
 * sixteen-body set (the Moon, the five committed planets and the first ten
 * star rows) the list is never empty at any latitude or instant: a 2026 scan
 * over every whole-degree latitude (-90 through +90) and every ten-minute
 * instant finds the highest of the sixteen bodies never below 24.09 degrees
 * (Vega, at latitude -23), far above the 10-degree gate.  The reason path is
 * the defensive one docs/specs/N64P-7-prd.yaml's "never a blank panel" rule
 * asks for, so these rows hold the contract an empty build would have to
 * meet; the non-empty rows below are what the committed sky actually
 * exercises at every instant. */
static void tonight_check_build(const char *prefix, const char *inst,
                                int sun_up_expected, int year, int month,
                                int day, int hour, int minute)
{
    const struct sky_observer *observer = &SKY_OBSERVER_BEACON;
    struct sky_time time;
    struct star_tonight_list list;
    char name[192];
    char detail[256];
    char direction_pair[160];
    float sun_altitude;
    int i;
    int j;
    int star_entries;
    int gate_ok;
    int ordered_ok;
    int unique_ok;
    int names_ok;
    int directions_ok;
    int capacity_ok;
    int non_empty_ok;
    int no_reason_ok;
    int empty_reason_ok;
    int gate_bad_index;
    int ordered_bad_index;
    int unique_bad_index;
    int names_bad_index;
    int directions_bad_index;
    float gate_bad_altitude;

    sky_time_build(year, month, day, hour, minute, 0, observer, &time);
    starfield_tonight_build(&time, observer, &list);
    sun_altitude = sky_sun_altitude(&time, observer);

    /* The scenario row: the Sun's side of the horizon at this instant, the
     * input the reason contract reads. */
    snprintf(name, sizeof(name), "%s: the Sun is %s the horizon", prefix,
             sun_up_expected ? "above" : "below");
    snprintf(detail, sizeof(detail), "got sun altitude=%.6f",
             (double)sun_altitude);
    check(name, (sun_altitude > 0.0f) == (sun_up_expected != 0), detail);

    /* The capacity row: the count stays inside the fixed slots. */
    snprintf(name, sizeof(name), "%s: the count fits the fixed capacity",
             prefix);
    snprintf(detail, sizeof(detail), "got count=%d capacity=%d", list.count,
             STARFIELD_TONIGHT_CAPACITY);
    capacity_ok = (list.count >= 0)
                  && (list.count <= STARFIELD_TONIGHT_CAPACITY);
    check(name, capacity_ok, detail);

    /* The non-empty row: at these three committed instants the sky always
     * lists something, so the property rows below are not vacuous. */
    snprintf(name, sizeof(name), "%s: the list is non-empty", prefix);
    snprintf(detail, sizeof(detail), "got count=%d", list.count);
    non_empty_ok = list.count > 0;
    check(name, non_empty_ok, detail);

    gate_ok = 1;
    ordered_ok = 1;
    unique_ok = 1;
    names_ok = 1;
    directions_ok = 1;
    star_entries = 0;
    gate_bad_index = -1;
    ordered_bad_index = -1;
    unique_bad_index = -1;
    names_bad_index = -1;
    directions_bad_index = -1;
    gate_bad_altitude = 0.0f;

    for (i = 0; i < list.count; i++) {
        const struct star_tonight_entry *entry = &list.entries[i];

        /* The uniform gate: strictly above 10 degrees, restated here as the
         * rule the bead documents rather than read from the builder. */
        if (!(entry->altitude_degrees > 10.0f)) {
            gate_ok = 0;
            if (gate_bad_index < 0) {
                gate_bad_index = i;
                gate_bad_altitude = entry->altitude_degrees;
            }
        }

        /* The compass direction matches the entry's own azimuth. */
        if (entry->direction == NULL
            || strcmp(entry->direction,
                      starfield_compass_direction(
                          entry->azimuth_degrees)) != 0) {
            directions_ok = 0;
            if (directions_bad_index < 0) {
                directions_bad_index = i;
            }
        }

        /* The name is one the builder may carry. */
        if (!tonight_name_committed(entry->name)) {
            names_ok = 0;
            if (names_bad_index < 0) {
                names_bad_index = i;
            }
        }

        /* At most one entry per body: no name twice. */
        if (entry->name != NULL) {
            for (j = 0; j < i; j++) {
                if (list.entries[j].name != NULL
                    && strcmp(entry->name, list.entries[j].name) == 0) {
                    unique_ok = 0;
                    if (unique_bad_index < 0) {
                        unique_bad_index = i;
                    }
                }
            }
        }

        if (tonight_name_is_star(entry->name)) {
            star_entries++;
        }

        printf("tonight inst=%s entry=%d alt=%.6f az=%.6f dir=%s name=%s\n",
               inst, i, (double)entry->altitude_degrees,
               (double)entry->azimuth_degrees,
               entry->direction != NULL ? entry->direction : "(null)",
               entry->name != NULL ? entry->name : "(null)");
    }

    /* The order row: altitudes non-increasing along the list. */
    for (i = 1; i < list.count; i++) {
        if (list.entries[i].altitude_degrees
            > list.entries[i - 1].altitude_degrees) {
            ordered_ok = 0;
            if (ordered_bad_index < 0) {
                ordered_bad_index = i;
            }
        }
    }

    snprintf(name, sizeof(name), "%s: every entry clears the 10 degree gate",
             prefix);
    if (gate_bad_index >= 0) {
        snprintf(detail, sizeof(detail),
                 "entry %d has altitude=%.6f, not above 10.0", gate_bad_index,
                 (double)gate_bad_altitude);
    } else {
        snprintf(detail, sizeof(detail), "all %d entries above 10.0",
                 list.count);
    }
    check(name, gate_ok, detail);

    snprintf(name, sizeof(name), "%s: altitudes are non-increasing", prefix);
    if (ordered_bad_index >= 0) {
        snprintf(detail, sizeof(detail),
                 "entry %d rises above entry %d: %.6f > %.6f",
                 ordered_bad_index, ordered_bad_index - 1,
                 (double)list.entries[ordered_bad_index].altitude_degrees,
                 (double)list.entries[ordered_bad_index - 1]
                     .altitude_degrees);
    } else {
        snprintf(detail, sizeof(detail), "all %d entries non-increasing",
                 list.count);
    }
    check(name, ordered_ok, detail);

    snprintf(name, sizeof(name),
             "%s: at most 10 entries carry a committed star name", prefix);
    snprintf(detail, sizeof(detail), "got %d star entries", star_entries);
    check(name, star_entries <= 10, detail);

    snprintf(name, sizeof(name),
             "%s: every compass direction matches its azimuth", prefix);
    if (directions_bad_index >= 0) {
        snprintf(direction_pair, sizeof(direction_pair),
                 "entry %d has direction '%s', its azimuth names '%s'",
                 directions_bad_index,
                 list.entries[directions_bad_index].direction != NULL
                     ? list.entries[directions_bad_index].direction : "(null)",
                 starfield_compass_direction(
                     list.entries[directions_bad_index].azimuth_degrees));
        snprintf(detail, sizeof(detail), "%s", direction_pair);
    } else {
        snprintf(detail, sizeof(detail),
                 "all %d directions match their azimuths", list.count);
    }
    check(name, directions_ok, detail);

    snprintf(name, sizeof(name), "%s: no body is listed twice", prefix);
    if (unique_bad_index >= 0) {
        snprintf(detail, sizeof(detail),
                 "entry %d repeats the name of an earlier entry",
                 unique_bad_index);
    } else {
        snprintf(detail, sizeof(detail), "all %d names distinct", list.count);
    }
    check(name, unique_ok, detail);

    snprintf(name, sizeof(name),
             "%s: every name is a committed body or star name", prefix);
    if (names_bad_index >= 0) {
        snprintf(detail, sizeof(detail), "entry %d carries an uncommitted name",
                 names_bad_index);
    } else {
        snprintf(detail, sizeof(detail), "all %d names committed", list.count);
    }
    check(name, names_ok, detail);

    /* The reason contract: a non-empty build carries no reason. */
    snprintf(name, sizeof(name),
             "%s: a non-empty build carries no reason", prefix);
    no_reason_ok = (list.count == 0) || (list.reason == NULL);
    snprintf(detail, sizeof(detail), "got count=%d reason=%s", list.count,
             list.reason != NULL ? list.reason : "(null)");
    check(name, no_reason_ok, detail);

    /* The empty-build reason row: conditional, see the block comment above.
     * At these instants the list is non-empty, so the row passes on its
     * first clause; were the builder ever to come back empty, the reason it
     * carries would have to be the Sun-matching string. */
    snprintf(name, sizeof(name),
             "%s: an empty build would carry the %s reason", prefix,
             sun_up_expected ? "Sun-up" : "below-horizon");
    if (list.count == 0) {
        empty_reason_ok = (list.reason != NULL)
                          && ((sun_altitude > 0.0f
                               && strcmp(list.reason, "Sun is up") == 0)
                              || (sun_altitude <= 0.0f
                                  && strcmp(list.reason,
                                            "nothing above 10 deg") == 0));
    } else {
        empty_reason_ok = 1;
    }
    snprintf(detail, sizeof(detail), "got count=%d reason=%s sun=%.6f",
             list.count, list.reason != NULL ? list.reason : "(null)",
             (double)sun_altitude);
    check(name, empty_reason_ok, detail);
}

static void test_tonight_list(void)
{
    /* The fixed instant rom/main.c uses: 2026-11-29 03:00 UTC over Beacon,
     * a Sun-down night (the Sun sits 60 degrees below the horizon). */
    tonight_check_build("tonight fixed", "fixed", 0, 2026, 11, 29, 3, 0);

    /* A 2026 DST-window night instant: 2026-08-01 04:00 UTC is 00:00 EDT on
     * August 1, inside the 2026 window (02:00 local on the second Sunday of
     * March through 02:00 local on the first Sunday of November), and the Sun
     * is down there too. */
    tonight_check_build("tonight dst", "dst", 0, 2026, 8, 1, 4, 0);

    /* A daytime instant: 2026-11-29 15:00 UTC over Beacon, the Sun 22 degrees
     * above the horizon.  The list is still full there -- the gate is the only
     * filter (docs/specs/N64P-7-interview.yaml Q03b: no solar-elongation or
     * daytime filtering) -- which is what this instant witnesses. */
    tonight_check_build("tonight day", "day", 1, 2026, 11, 29, 15, 0);
}

int main(void)
{
    test_centre();
    test_fov_span();
    test_cull();
    test_off_screen();
    test_magnitude();
    test_tint();
    test_bv_oracle_rows();
    test_luma_order();
    test_apply_view();
    test_body_placement();
    test_label_placement();
    test_tonight_list();

    printf("render harness checks %d failures %d\n", checks, failures);
    printf("result %s\n", failures == 0 ? "PASS" : "FAIL");
    return failures == 0 ? 0 : 1;
}
