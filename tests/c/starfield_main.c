/* tests/c/starfield_main.c -- the C-side check of src/render/starfield.c.
 *
 * Compiled and run by tests/test_render_starfield_c.py with the library's own
 * flags (-std=c99 -Wall -Wextra -Werror -O2 -I .) alongside src/render/starfield.c
 * and src/sky/time.c (the skytime_normalize_deg that starfield_apply_view wraps
 * azimuth through).  It needs no vector file: the projection has no committed
 * reference column yet, so this harness prints every case it runs -- the look
 * alt/az, the star alt/az, and the x, y and visible the projection returned --
 * and the Python gate re-derives each one from an independent double-precision
 * gnomonic oracle rather than from a literal this file restates.
 *
 * What the harness itself holds starfield.c to, out loud and with its own exit
 * status:
 *
 *   1. the view centre: a star at exactly the look direction (az 180, alt 30)
 *      lands at (160, 120) within a thousandth of a pixel and is visible;
 *   2. the > 90 degree cull: every case clearly past 90 degrees of separation is
 *      invisible with finite, small coordinates -- no NaN, no infinity, no huge
 *      number left in the record the caller iterates -- and the two cases exactly
 *      at 90 degrees are invisible with finite coordinates, whichever side of the
 *      asymptote their float32 separation lands on;
 *   3. the off-screen rule: the cases that project past column 319 or past a row
 *      bound (row 0 above or row 239 below), including the one 0.5 degrees short
 *      of the asymptote, are invisible;
 *   4. the on-screen rule: the cases that land inside the screen -- the centre,
 *      30 degrees up and down, 30 degrees of azimuth, a 1 degree offset, the
 *      zenith view and the horizon view -- are visible.  Rows grow downward from
 *      row 0 at the top of the screen, so the up cases land at small rows and the
 *      down cases at large ones;
 *   5. the look-direction delta: azimuth stays in [0, 360) after wrapping and
 *      altitude stays in [0, 90] after clamping, for every delta case run;
 *   6. the magnitude map: every size is finite and inside [1, 3] px, the two
 *      packed breakpoints and everything past them come back as the size bound of
 *      that end (3 px at vmag 0.0 and below, 1 px at vmag 6.5 and above), and the
 *      0.0 .. 6.5 sweep is non-increasing in vmag and strictly decreasing over
 *      every gap of 0.005 magnitudes or more;
 *   7. the cached path agrees with the reference one: every projection case is
 *      run twice, once through starfield_project and once through
 *      starfield_unit_vector + starfield_build_basis + starfield_project_vector,
 *      and the two must agree within 0.05 px on both coordinates (PAIR_TOLERANCE_PX),
 *      with the same visible flag and the same size;
 *   7b. the same pairing over the views a pan walks the opening view through
 *      (PAN_DELTAS: the simulated-pan steps of rom/Makefile, and one push that wraps
 *      azimuth and clamps altitude), over the star places of the projection cases
 *      above -- including the far-hemisphere ones, whose forward component is not
 *      positive: those must come back invisible on both paths with x and y exactly 0,
 *      which is the signature of the cached path's cull on the dot product alone, done
 *      before and instead of any division (PAIR_CULL_FORWARD_EPSILON);
 *   8. starfield_unit_vector returns a unit-length vector, and
 *      starfield_build_basis returns a mutually perpendicular set of unit
 *      vectors whose forward is that same unit vector of the look alt/az, plus
 *      two positive, finite half-field tangents;
 *   9. the cached path over a real catalog: the packed stars.bin the ROM ships is
 *      read the way rom/main.c reads it, kept stars are the ones above the horizon
 *      at the fixed instant, and every one of them is projected at the opening
 *      view both ways -- the old starfield_project way and the
 *      starfield_unit_vector + starfield_build_basis + starfield_project_vector way
 *      rom/main.c now runs once per frame -- with the same visible flag, the same
 *      magnitude-scaled size and coordinates agreeing within PAIR_TOLERANCE_PX.
 *      argv[1] is the path to that stars.bin, and a missing or malformed one is a
 *      failure rather than a skipped section.
 *  10. the whole-segment rule of PRD N64P-5 "Whole-segment skipping", over eight
 *      endpoint pairs at the opening view: want=%d is the harness's own answer -- a
 *      forward component clearly positive at both endpoints, a positive site-frame up
 *      component at both endpoints, and both projected pairs inside the guard band the
 *      header names -- and got=%d is what starfield_project_segment_vector answered.
 *      The two must agree with each other and with the answer the case states; a
 *      drawable segment must carry the coordinates starfield_project_vector gave the
 *      two endpoints bit for bit; a skipped one must carry 0 in all four; the band
 *      predicate must agree with the harness's own reading of the header's bounds; and
 *      the rule each case is built to trip really is tripped by the endpoint it names
 *      -- including the edge case, which is off the 320x240 rectangle, inside the
 *      guard band, and drawable;
 *  11. the compass points of PRD N64P-7 EPIC-3: every azimuth 0/45/90/135/180/225/
 *      270/315 names N/NE/E/SE/S/SW/W/NW, the 22.4 and 22.6 straddle of the 22.5
 *      degree N / NE boundary names N and NE, the 337.4 and 337.6 straddle of the
 *      NW / N boundary names NW and N, and negative and over-360 azimuths name the
 *      same point as the value they wrap to;
 *  12. the aim-to-view helper: the aimed view's altitude stays inside [0, 90] and
 *      its azimuth inside [0, 360) for every case -- the documented view limits --
 *      and carries the clamped and wrapped values the limits state for places past
 *      them;
 *  13. the field-of-view field of docs/specs/N64P-12-prd.yaml EPIC-1: the basis
 *      tangents derive from struct star_view's fov_degrees -- the horizontal field
 *      and 0.75x it vertically -- at every rung of the ladder, and a zero,
 *      negative or non-finite field falls back to the rung-0 default, the fixed
 *      90 x 67.5 degree view.  The rows print the stored tangents; the Python gate
 *      compares them against the double oracle, and the harness itself holds every
 *      row to positive, finite tangents, the invariant the basis section states for
 *      the fixed view and the field extends to every rung.  Each rung's view also
 *      projects one star 20 degrees off the look direction through both paths --
 *      starfield_project and the cached basis path -- which must agree within
 *      PAIR_TOLERANCE_PX with the same visible flag, tying the reference path's own
 *      derivation of the tangents to the basis' stored ones.
 *
 * Exit status 0 means every one of those held.  The lines are also the data the
 * Python gate compares against its oracle.
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "src/render/starfield.h"
#include "src/sky/sky.h"

/* What a case is expected to come back as, so a projection that changed its
 * cull or its bounds shows up as a printed mismatch count here as well as in the
 * Python comparison. */
struct ProjCase {
    int kind;         /* KIND_* below */
    float view_azimuth;
    float view_altitude;
    float star_azimuth;
    float star_altitude;
};

#define KIND_CENTRE 0     /* must land at (160, 120), visible */
#define KIND_ON_SCREEN 1  /* must land inside the screen, visible */
#define KIND_OFF_SCREEN 2 /* must project past a bound, invisible */
#define KIND_CULLED 3     /* separation past 90: invisible with finite, small x, y */
#define KIND_EDGE 4       /* separation exactly 90: invisible, x and y finite */

static const struct ProjCase PROJ_CASES[] = {
    /* The view the ticket starts the pan at: azimuth 180, altitude 30. */
    {KIND_CENTRE, 180.0f, 30.0f, 180.0f, 30.0f},
    {KIND_ON_SCREEN, 180.0f, 30.0f, 180.0f, 60.0f},   /* 30 deg up: row near the top */
    {KIND_ON_SCREEN, 180.0f, 30.0f, 180.0f, 0.0f},    /* 30 deg down: row near the bottom */
    {KIND_ON_SCREEN, 180.0f, 30.0f, 210.0f, 30.0f},   /* 30 deg of azimuth east */
    {KIND_ON_SCREEN, 180.0f, 30.0f, 150.0f, 30.0f},   /* 30 deg of azimuth west */
    {KIND_ON_SCREEN, 180.0f, 30.0f, 181.0f, 30.0f},   /* 1 deg: a few pixels right */
    {KIND_ON_SCREEN, 180.0f, 30.0f, 180.0f, 5.0f},    /* 25 deg down: a large row number */
    {KIND_OFF_SCREEN, 180.0f, 30.0f, 270.0f, 30.0f},  /* 75.5 deg: far past column 319 */
    {KIND_OFF_SCREEN, 180.0f, 30.0f, 90.0f, 30.0f},   /* the mirrored side */
    {KIND_OFF_SCREEN, 180.0f, 30.0f, 180.0f, 90.0f},  /* 60 deg up: past row 0 */
    {KIND_OFF_SCREEN, 180.0f, 30.0f, 180.0f, -30.0f}, /* 60 deg down: past row 239 */
    {KIND_OFF_SCREEN, 180.0f, 30.0f, 180.0f, -59.5f}, /* 89.5 deg: just under the asymptote */
    {KIND_CULLED, 180.0f, 30.0f, 0.0f, 30.0f},        /* 150 deg apart */
    {KIND_CULLED, 180.0f, 30.0f, 180.0f, -61.0f},     /* 91 deg apart */
    {KIND_CULLED, 180.0f, 30.0f, 180.0f, -70.0f},     /* 100 deg apart */
    {KIND_EDGE, 180.0f, 30.0f, 180.0f, -60.0f},       /* exactly 90 deg apart */
    {KIND_ON_SCREEN, 0.0f, 90.0f, 90.0f, 60.0f},      /* zenith view, 30 deg off */
    {KIND_EDGE, 0.0f, 90.0f, 90.0f, 0.0f},            /* zenith view, 90 deg off */
    {KIND_ON_SCREEN, 90.0f, 0.0f, 90.0f, 30.0f},      /* horizon view, 30 deg up */
    {KIND_ON_SCREEN, 90.0f, 0.0f, 90.0f, -30.0f},     /* horizon view, 30 deg down */
    {KIND_EDGE, 90.0f, 0.0f, 180.0f, 0.0f},           /* horizon view, 90 deg across */
};

#define PROJ_CASE_COUNT ((int)(sizeof(PROJ_CASES) / sizeof((PROJ_CASES)[0])))

/* The look-direction deltas: wraps, clamps, and the two bounds approached from
 * inside. */
struct ViewCase {
    float azimuth;
    float altitude;
    float delta_azimuth;
    float delta_altitude;
};

static const struct ViewCase VIEW_CASES[] = {
    {180.0f, 30.0f, 200.0f, 0.0f},    /* 380 -> 20 */
    {180.0f, 30.0f, -200.0f, 0.0f},   /* -20 -> 340 */
    {10.0f, 45.0f, -20.0f, 0.0f},     /* -10 -> 350 */
    {350.0f, 45.0f, 20.0f, 0.0f},     /* 370 -> 10 */
    {180.0f, 30.0f, 360.0f, 0.0f},    /* a whole turn leaves it where it was */
    {180.0f, 30.0f, 720.0f, 0.0f},    /* two whole turns too */
    {0.0f, 0.0f, 0.0f, 0.0f},         /* the lower corner of both ranges */
    {180.0f, 90.0f, 0.0f, 0.5f},      /* the upper bound is not exceeded */
    {180.0f, 30.0f, 0.0f, 70.0f},     /* 100 -> 90 */
    {180.0f, 30.0f, 0.0f, -40.0f},    /* -10 -> 0 */
    {180.0f, 0.0f, 0.0f, -0.5f},      /* below the lower bound clamps to 0 */
    {180.0f, 30.0f, 0.0f, 59.9999f},  /* 89.9999 stays inside, unclamped */
};

#define VIEW_CASE_COUNT ((int)(sizeof(VIEW_CASES) / sizeof((VIEW_CASES)[0])))

/* The centre tolerance: 1e-3 px is far above the float32 rounding of the basis
 * dot products (~1e-7 of a unit vector, scaled by 160 px) and far below a wrong
 * centre, which is off by tens of pixels. */
#define CENTRE_TOLERANCE_PX 1e-3f

static int failures;

static const char *kind_name(int kind)
{
    switch (kind) {
    case KIND_CENTRE:
        return "centre";
    case KIND_ON_SCREEN:
        return "on-screen";
    case KIND_OFF_SCREEN:
        return "off-screen";
    case KIND_CULLED:
        return "culled";
    default:
        return "edge";
    }
}

static void run_projection_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < PROJ_CASE_COUNT; ++index) {
        const struct ProjCase *case_data = &PROJ_CASES[index];
        struct sky_altaz star;
        struct star_view view = {0};
        struct star_screen screen;
        int bad = 0;

        star.altitude_degrees = case_data->star_altitude;
        star.azimuth_degrees = case_data->star_azimuth;
        view.altitude_degrees = case_data->view_altitude;
        view.azimuth_degrees = case_data->view_azimuth;

        starfield_project(&star, &view, &screen);

        printf("proj index=%d kind=%s view_az=%.6f view_alt=%.6f star_az=%.6f"
               " star_alt=%.6f x=%.6f y=%.6f visible=%d\n",
               index, kind_name(case_data->kind), case_data->view_azimuth,
               case_data->view_altitude, case_data->star_azimuth,
               case_data->star_altitude, (double)screen.x, (double)screen.y,
               screen.visible);

        if (!isfinite(screen.x) || !isfinite(screen.y)) {
            bad = 1;
        } else if (case_data->kind == KIND_CENTRE) {
            bad = screen.visible != 1 || fabsf(screen.x - 160.0f) > CENTRE_TOLERANCE_PX
                  || fabsf(screen.y - 120.0f) > CENTRE_TOLERANCE_PX;
        } else if (case_data->kind == KIND_ON_SCREEN) {
            bad = screen.visible != 1 || screen.x < 0.0f || screen.x > 319.0f
                  || screen.y < 0.0f || screen.y > 239.0f;
        } else if (case_data->kind == KIND_OFF_SCREEN) {
            bad = screen.visible != 0 || (screen.x >= 0.0f && screen.x <= 319.0f
                  && screen.y >= 0.0f && screen.y <= 239.0f);
        } else if (case_data->kind == KIND_CULLED) {
            bad = screen.visible != 0 || fabsf(screen.x) > 320.0f
                  || fabsf(screen.y) > 240.0f;
        } else {
            bad = screen.visible != 0;
        }

        if (bad) {
            ++mismatches;
            ++failures;
            printf("proj mismatch index=%d kind=%s want visible=%d got x=%.6f"
                   " y=%.6f visible=%d\n",
                   index, kind_name(case_data->kind),
                   case_data->kind == KIND_ON_SCREEN || case_data->kind == KIND_CENTRE,
                   (double)screen.x, (double)screen.y, screen.visible);
        }
    }

    printf("projection mismatches %d of %d\n", mismatches, PROJ_CASE_COUNT);
}

/* The cached path put through the same cases as starfield_project: the star's
 * unit vector from starfield_unit_vector, the view basis from
 * starfield_build_basis, and the screen position from starfield_project_vector.
 * Every case is printed with both results side by side so the Python gate can
 * compare them too. */
#define PAIR_TOLERANCE_PX 0.05f

static void run_projection_pair_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < PROJ_CASE_COUNT; ++index) {
        const struct ProjCase *case_data = &PROJ_CASES[index];
        struct sky_altaz star;
        struct star_view view = {0};
        struct star_screen old_screen;
        struct star_screen new_screen;
        struct star_unit_vector vec;
        struct star_basis basis;
        float dx;
        float dy;
        int bad;

        star.altitude_degrees = case_data->star_altitude;
        star.azimuth_degrees = case_data->star_azimuth;
        view.altitude_degrees = case_data->view_altitude;
        view.azimuth_degrees = case_data->view_azimuth;

        starfield_project(&star, &view, &old_screen);
        starfield_unit_vector(case_data->star_altitude, case_data->star_azimuth, &vec);
        starfield_build_basis(&view, &basis);
        starfield_project_vector(&vec, &basis, &new_screen);

        dx = new_screen.x - old_screen.x;
        dy = new_screen.y - old_screen.y;

        printf("pair index=%d kind=%s view_az=%.6f view_alt=%.6f star_az=%.6f"
               " star_alt=%.6f old_x=%.6f old_y=%.6f new_x=%.6f new_y=%.6f"
               " dx=%.6f dy=%.6f old_visible=%d new_visible=%d old_size=%.6f"
               " new_size=%.6f\n",
               index, kind_name(case_data->kind), case_data->view_azimuth,
               case_data->view_altitude, case_data->star_azimuth,
               case_data->star_altitude, (double)old_screen.x, (double)old_screen.y,
               (double)new_screen.x, (double)new_screen.y, (double)dx, (double)dy,
               old_screen.visible, new_screen.visible, (double)old_screen.size,
               (double)new_screen.size);

        bad = !isfinite(new_screen.x) || !isfinite(new_screen.y)
              || new_screen.visible != old_screen.visible
              || new_screen.size != old_screen.size
              || fabsf(dx) > PAIR_TOLERANCE_PX || fabsf(dy) > PAIR_TOLERANCE_PX;
        if (bad) {
            ++mismatches;
            ++failures;
            printf("pair mismatch index=%d dx=%.6f dy=%.6f old_visible=%d"
                   " new_visible=%d old_size=%.6f new_size=%.6f\n",
                   index, (double)dx, (double)dy, old_screen.visible,
                   new_screen.visible, (double)old_screen.size,
                   (double)new_screen.size);
        }
    }

    printf("pair mismatches %d of %d\n", mismatches, PROJ_CASE_COUNT);
}

/* ---------------------------------------------------------------------------
 * The same pairing over the views a pan walks the opening view through.
 *
 * PAIR_CASES above pairs one look direction at a time.  What a frame loop does is
 * one look direction per frame, and the look direction moves: this section replays
 * the opening view and the views the pan of rom/main.c reaches, one star set
 * against six of them, and holds the two paths to PAIR_TOLERANCE_PX on every one.
 * ------------------------------------------------------------------------- */

/* The look directions, reached one delta at a time through starfield_apply_view as
 * the frame loop reaches them from the stick.  The first delta is zero, which leaves
 * the opening view bit-identical -- the same thing that makes the ROM's view cache
 * reusable.  The next four are the views the simulated pan of rom/Makefile
 * (SIMULATED_PAN_AZIMUTH_DEGREES 0.5 of azimuth, SIMULATED_PAN_ALTITUDE_DEGREES 0.1
 * of altitude per frame) reaches after one, two, four and eight frames.  The last is
 * one long push that carries azimuth past 360 and altitude past 90, so the wrapped
 * and the clamped look direction a player can pan into are paired too. */
static const float PAN_DELTAS[][2] = {
    {0.0f, 0.0f},    {0.5f, 0.1f},   {0.5f, 0.1f},
    {1.0f, 0.2f},    {2.0f, 0.4f},   {176.0f, 59.2f},
};

#define PAN_VIEW_COUNT ((int)(sizeof(PAN_DELTAS) / sizeof((PAN_DELTAS)[0])))

/* The look direction the pan starts from: rom/main.c's opening view, the same one
 * PROJ_CASES and the catalog section project at. */
static const struct star_view k_pan_opening_view = {
    .azimuth_degrees = 180.0f,
    .altitude_degrees = 30.0f,
};

/* The star places paired at every one of those views: the alt/az places of the
 * projection cases above, less the three that sit exactly on the 90 degree asymptote
 * of the view they were written for (the single-view pairing already runs those, and a
 * star exactly on the asymptote is decided by the float32 rounding of the component
 * that decides it, so it belongs in a case that names that and not in six views).
 * The rest of the set spans the field: on-screen, off-screen past each bound, and the
 * far hemisphere -- azimuth 0 against a look azimuth near 180, and the altitudes
 * -61, -70 and -75 -- which is 91 to 180 degrees away from every view the pan walks
 * through and is therefore the set the forward-component cull is measured on. */
static const float PAN_STARS[][2] = { /* {azimuth, altitude} */
    {180.0f, 30.0f},  {180.0f, 60.0f},  {210.0f, 30.0f},  {150.0f, 30.0f},
    {181.0f, 30.0f},  {180.0f, 5.0f},   {270.0f, 30.0f},  {90.0f, 30.0f},
    {180.0f, 90.0f},  {180.0f, -30.0f}, {180.0f, -59.5f}, {0.0f, 30.0f},
    {180.0f, -61.0f}, {180.0f, -70.0f}, {90.0f, 60.0f},   {90.0f, -30.0f},
    {270.0f, -30.0f}, {180.0f, -75.0f},
};

#define PAN_STAR_COUNT ((int)(sizeof(PAN_STARS) / sizeof((PAN_STARS)[0])))

/* The band on the forward component src/render/starfield.c culls inside
 * (STARFIELD_CULL_FORWARD_EPSILON), restated here so this harness can say which of
 * its cases the cull on the dot product, rather than the tangent, decided. */
#define PAIR_CULL_FORWARD_EPSILON 1e-6f

/* The alt/az pairs starfield_unit_vector is asked for: the projection cases'
 * stars, the four bounds of the alt/az range, and a wrap of azimuth. */
static const float UNIT_ALTS[] = {
    30.0f, 60.0f, 0.0f, 90.0f, -30.0f, -60.0f, -59.5f, -61.0f, 45.0f, 5.0f,
};
static const float UNIT_AZS[] = {
    180.0f, 30.0f, 0.0f, 90.0f, 270.0f, 90.0f, 180.0f, 150.0f, 359.9f, 0.0f,
};

#define UNIT_CASE_COUNT ((int)(sizeof(UNIT_ALTS) / sizeof((UNIT_ALTS)[0])))

/* A unit vector is unit length to within the float32 rounding of three squared
 * components near 1 (a few ulp of 1, i.e. ~2e-7), so 1e-6 is a band two orders
 * above the rounding and far below any real error in the alt/az maths. */
#define UNIT_NORM_TOLERANCE 1e-6f

static void run_pan_pair_cases(void)
{
    struct star_view view = {0};
    struct star_basis basis;
    int view_index;
    int star_index;
    int cases = 0;
    int mismatches = 0;
    int forward_culls = 0;
    float max_dx = 0.0f;
    float max_dy = 0.0f;

    view = k_pan_opening_view;

    for (view_index = 0; view_index < PAN_VIEW_COUNT; ++view_index) {
        int view_culled = 0;

        starfield_apply_view(PAN_DELTAS[view_index][0], PAN_DELTAS[view_index][1], &view);
        starfield_build_basis(&view, &basis);

        printf("panview index=%d az=%.6f alt=%.6f fwd_n=%.6f fwd_e=%.6f fwd_u=%.6f"
               " tan_x=%.6f tan_y=%.6f\n",
               view_index, view.azimuth_degrees, view.altitude_degrees,
               basis.forward.north, basis.forward.east, basis.forward.up,
               basis.tan_half_fov_x, basis.tan_half_fov_y);

        for (star_index = 0; star_index < PAN_STAR_COUNT; ++star_index) {
            const float star_azimuth = PAN_STARS[star_index][0];
            const float star_altitude = PAN_STARS[star_index][1];
            struct sky_altaz star;
            struct star_unit_vector vector;
            struct star_screen old_screen;
            struct star_screen new_screen;
            float forward;
            float dx;
            float dy;
            int bad;

            star.azimuth_degrees = star_azimuth;
            star.altitude_degrees = star_altitude;

            starfield_unit_vector(star_altitude, star_azimuth, &vector);
            starfield_project(&star, &view, &old_screen);
            starfield_project_vector(&vector, &basis, &new_screen);

            forward = basis.forward.north * vector.north + basis.forward.east * vector.east
                      + basis.forward.up * vector.up;
            dx = new_screen.x - old_screen.x;
            dy = new_screen.y - old_screen.y;

            printf("panpair index=%d view_index=%d view_az=%.6f view_alt=%.6f"
                   " star_az=%.6f star_alt=%.6f forward=%.6f old_x=%.6f old_y=%.6f"
                   " new_x=%.6f new_y=%.6f dx=%.6f dy=%.6f old_visible=%d"
                   " new_visible=%d old_size=%.6f new_size=%.6f\n",
                   cases, view_index, view.azimuth_degrees, view.altitude_degrees,
                   star_azimuth, star_altitude, forward, (double)old_screen.x,
                   (double)old_screen.y, (double)new_screen.x, (double)new_screen.y,
                   (double)dx, (double)dy, old_screen.visible, new_screen.visible,
                   (double)old_screen.size, (double)new_screen.size);

            bad = !isfinite(forward) || !isfinite(new_screen.x) || !isfinite(new_screen.y)
                  || new_screen.visible != old_screen.visible
                  || new_screen.size != old_screen.size
                  || fabsf(dx) > PAIR_TOLERANCE_PX || fabsf(dy) > PAIR_TOLERANCE_PX;

            if (forward <= PAIR_CULL_FORWARD_EPSILON) {
                /* The far-hemisphere half of the set: the cached path stops here, on
                 * the sign of one dot product.  x and y stay exactly 0 because no
                 * division by the forward component is ever attempted, and the
                 * reference path, which culls on the separation the same component
                 * measures, leaves the same zeroed record. */
                ++forward_culls;
                ++view_culled;
                bad = bad || new_screen.x != 0.0f || new_screen.y != 0.0f
                      || old_screen.x != 0.0f || old_screen.y != 0.0f
                      || new_screen.visible != 0 || old_screen.visible != 0;
            }

            if (isfinite(dx) && fabsf(dx) > max_dx) {
                max_dx = fabsf(dx);
            }
            if (isfinite(dy) && fabsf(dy) > max_dy) {
                max_dy = fabsf(dy);
            }

            ++cases;
            if (bad) {
                ++mismatches;
                ++failures;
                printf("panpair mismatch index=%d view_index=%d forward=%.6f dx=%.6f"
                       " dy=%.6f old_visible=%d new_visible=%d old_size=%.6f"
                       " new_size=%.6f\n",
                        cases - 1, view_index, forward, (double)dx, (double)dy,
                        old_screen.visible, new_screen.visible, (double)old_screen.size,
                        (double)new_screen.size);
            }
        }

        if (view_culled == 0) {
            /* Per view, not just over the whole pan: the total below would stay green on
             * a view that culled nothing as long as another view culled twice, and the
             * forward-component cull is a property of every look direction the pan
             * reaches, not of the pan as a whole. */
            ++mismatches;
            ++failures;
            printf("panpair mismatch view_index=%d forward_culls=0: this pan view paired no"
                   " star at or past the 90 degree asymptote\n", view_index);
        }
    }

    if (forward_culls < PAN_VIEW_COUNT) {
        ++mismatches;
        ++failures;
        printf("panpair mismatch forward_culls=%d: a pan view paired no star at or past"
               " the 90 degree asymptote\n", forward_culls);
    }

    printf("panpair summary views=%d stars=%d cases=%d forward_culls=%d max_dx=%.6f"
           " max_dy=%.6f\n",
           PAN_VIEW_COUNT, PAN_STAR_COUNT, cases, forward_culls, (double)max_dx,
           (double)max_dy);
    printf("panpair mismatches %d of %d\n", mismatches, cases);
}

static void run_unit_vector_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < UNIT_CASE_COUNT; ++index) {
        struct star_unit_vector vec;
        float norm;
        int bad;

        starfield_unit_vector(UNIT_ALTS[index], UNIT_AZS[index], &vec);
        norm = sqrtf(vec.north * vec.north + vec.east * vec.east + vec.up * vec.up);

        printf("unit index=%d alt=%.6f az=%.6f north=%.6f east=%.6f up=%.6f"
               " norm=%.6f\n",
               index, UNIT_ALTS[index], UNIT_AZS[index], (double)vec.north,
               (double)vec.east, (double)vec.up, (double)norm);

        bad = !isfinite(vec.north) || !isfinite(vec.east) || !isfinite(vec.up)
              || !isfinite(norm) || fabsf(norm - 1.0f) > UNIT_NORM_TOLERANCE;
        if (bad) {
            ++mismatches;
            ++failures;
            printf("unit mismatch index=%d norm=%.6f north=%.6f east=%.6f"
                   " up=%.6f\n",
                   index, (double)norm, (double)vec.north, (double)vec.east,
                   (double)vec.up);
        }
    }

    printf("unit mismatches %d of %d\n", mismatches, UNIT_CASE_COUNT);
}

/* The look directions the basis is built for: the views of the projection
 * cases plus the two bounds of the view altitude range. */
static const float BASIS_VIEWS[][2] = {
    {180.0f, 30.0f}, {180.0f, 60.0f}, {180.0f, 0.0f}, {0.0f, 90.0f},
    {90.0f, 0.0f},   {270.0f, 45.0f}, {180.0f, 89.9999f},
};

#define BASIS_CASE_COUNT ((int)(sizeof(BASIS_VIEWS) / sizeof((BASIS_VIEWS)[0])))

/* Orthonormality band on a basis vector: each component is one sinf or cosf
 * product, so a vector is unit length to a few ulp and two such vectors are
 * perpendicular to the rounding of a three-term dot product of numbers near 1
 * (~1e-7).  1e-6 sits above that rounding and far below a wrong triad. */
#define BASIS_ORTHONORMAL_TOLERANCE 1e-6f

static float enu_norm(const struct star_unit_vector *vec)
{
    return sqrtf(vec->north * vec->north + vec->east * vec->east + vec->up * vec->up);
}

static float enu_cross_dot(const struct star_unit_vector *a,
                           const struct star_unit_vector *b)
{
    return a->north * b->north + a->east * b->east + a->up * b->up;
}

static void run_basis_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < BASIS_CASE_COUNT; ++index) {
        struct star_view view = {0};
        struct star_basis basis;
        struct star_unit_vector look;
        float look_diff;
        int bad;

        view.azimuth_degrees = BASIS_VIEWS[index][0];
        view.altitude_degrees = BASIS_VIEWS[index][1];
        starfield_build_basis(&view, &basis);
        starfield_unit_vector(BASIS_VIEWS[index][1], BASIS_VIEWS[index][0], &look);

        /* look_basis builds forward from the same products starfield_unit_vector
         * uses, so the forward of a basis is the unit vector of the look alt/az
         * bit for bit; the band only has to cover the print rounding. */
        look_diff = fabsf(basis.forward.north - look.north);
        if (fabsf(basis.forward.east - look.east) > look_diff) {
            look_diff = fabsf(basis.forward.east - look.east);
        }
        if (fabsf(basis.forward.up - look.up) > look_diff) {
            look_diff = fabsf(basis.forward.up - look.up);
        }

        printf("basis index=%d view_az=%.6f view_alt=%.6f fwd_n=%.6f fwd_e=%.6f"
               " fwd_u=%.6f right_n=%.6f right_e=%.6f right_u=%.6f up_n=%.6f"
               " up_e=%.6f up_u=%.6f tan_x=%.6f tan_y=%.6f look_diff=%.6f\n",
               index, view.azimuth_degrees, view.altitude_degrees,
               (double)basis.forward.north, (double)basis.forward.east,
               (double)basis.forward.up, (double)basis.right.north,
               (double)basis.right.east, (double)basis.right.up,
               (double)basis.up.north, (double)basis.up.east, (double)basis.up.up,
               (double)basis.tan_half_fov_x, (double)basis.tan_half_fov_y,
               (double)look_diff);

        bad = !isfinite(basis.tan_half_fov_x) || !isfinite(basis.tan_half_fov_y)
              || basis.tan_half_fov_x <= 0.0f || basis.tan_half_fov_y <= 0.0f
              || look_diff > BASIS_ORTHONORMAL_TOLERANCE
              || fabsf(enu_norm(&basis.forward) - 1.0f) > BASIS_ORTHONORMAL_TOLERANCE
              || fabsf(enu_norm(&basis.right) - 1.0f) > BASIS_ORTHONORMAL_TOLERANCE
              || fabsf(enu_norm(&basis.up) - 1.0f) > BASIS_ORTHONORMAL_TOLERANCE
              || fabsf(enu_cross_dot(&basis.forward, &basis.right))
                     > BASIS_ORTHONORMAL_TOLERANCE
              || fabsf(enu_cross_dot(&basis.forward, &basis.up))
                     > BASIS_ORTHONORMAL_TOLERANCE
              || fabsf(enu_cross_dot(&basis.right, &basis.up))
                     > BASIS_ORTHONORMAL_TOLERANCE;
        if (bad) {
            ++mismatches;
            ++failures;
            printf("basis mismatch index=%d view_az=%.6f view_alt=%.6f"
                   " look_diff=%.6f\n",
                   index, view.azimuth_degrees, view.altitude_degrees,
                   (double)look_diff);
        }
    }

    printf("basis mismatches %d of %d\n", mismatches, BASIS_CASE_COUNT);
}

/* The field-of-view rows of docs/specs/N64P-12-prd.yaml EPIC-1: struct
 * star_view's fov_degrees field drives the basis tangents -- the horizontal
 * field, the vertical 0.75x it -- and a zero, negative or non-finite field
 * falls back to the rung-0 default STARFIELD_FOV_X_DEGREES, the fixed
 * 90 x 67.5 degree view.  The ladder rungs the zoom steps walk are the five
 * named here; the fallback rows are the cases a caller that never sets the
 * field lands in.  The rows print the stored tangents for the Python gate to
 * compare against the double oracle; the harness itself holds every row to
 * positive, finite tangents, the invariant the basis section states for the
 * fixed view and the field extends to every rung. */
struct FovCase {
    const char *kind;        /* printed with the row so the gate can name it */
    float fov_degrees;       /* the field value under test */
};

static const struct FovCase FOV_CASES[] = {
    {"zero", 0.0f},          /* the zero-initialised field: falls back */
    {"ninety", 90.0f},       /* rung 0, spelled out */
    {"sixty", 60.0f},        /* rung 1 */
    {"forty", 40.0f},        /* rung 2 */
    {"twentyfive", 25.0f},   /* rung 3 */
    {"ten", 10.0f},          /* rung 4 */
    {"negative", -30.0f},    /* a field below zero: falls back */
    {"nan", NAN},            /* a non-finite field: falls back */
    {"infinite", INFINITY},  /* the other non-finite field: falls back */
};

#define FOV_CASE_COUNT ((int)(sizeof(FOV_CASES) / sizeof((FOV_CASES)[0])))

static void run_fov_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < FOV_CASE_COUNT; ++index) {
        const struct FovCase *case_data = &FOV_CASES[index];
        struct star_view view = {0};
        struct star_basis basis;
        struct sky_altaz star;
        struct star_screen old_screen;
        struct star_screen new_screen;
        struct star_unit_vector vec;
        float dx;
        float dy;
        int bad;

        view.azimuth_degrees = 180.0f;
        view.altitude_degrees = 30.0f;
        view.fov_degrees = case_data->fov_degrees;
        starfield_build_basis(&view, &basis);

        printf("fov index=%d kind=%s tan_x=%.6f tan_y=%.6f\n",
               index, case_data->kind,
               (double)basis.tan_half_fov_x, (double)basis.tan_half_fov_y);

        /* The same view through the reference path: a star 20 degrees of
         * azimuth off the look direction, projected by starfield_project and
         * by the cached path through the basis just built.  The two must land
         * on the same pixel and agree on visible at every fov_degrees -- the
         * pairing the fixed view had, now over the whole field -- which is
         * what ties the reference path's own derivation of the tangents to
         * the basis' stored ones. */
        star.altitude_degrees = 30.0f;
        star.azimuth_degrees = 200.0f;
        starfield_project(&star, &view, &old_screen);
        starfield_unit_vector(star.altitude_degrees, star.azimuth_degrees, &vec);
        starfield_project_vector(&vec, &basis, &new_screen);
        dx = fabsf(old_screen.x - new_screen.x);
        dy = fabsf(old_screen.y - new_screen.y);

        printf("fovproj index=%d kind=%s old_x=%.6f old_y=%.6f new_x=%.6f"
               " new_y=%.6f dx=%.6f dy=%.6f old_visible=%d new_visible=%d\n",
               index, case_data->kind,
               (double)old_screen.x, (double)old_screen.y,
               (double)new_screen.x, (double)new_screen.y,
               (double)dx, (double)dy,
               old_screen.visible, new_screen.visible);

        bad = !isfinite(basis.tan_half_fov_x) || !isfinite(basis.tan_half_fov_y)
              || basis.tan_half_fov_x <= 0.0f || basis.tan_half_fov_y <= 0.0f
              || !isfinite(old_screen.x) || !isfinite(old_screen.y)
              || !isfinite(new_screen.x) || !isfinite(new_screen.y)
              || dx > PAIR_TOLERANCE_PX || dy > PAIR_TOLERANCE_PX
              || old_screen.visible != new_screen.visible;
        if (bad) {
            ++mismatches;
            ++failures;
            printf("fov mismatch index=%d kind=%s dx=%.6f dy=%.6f"
                   " old_visible=%d new_visible=%d\n",
                   index, case_data->kind, (double)dx, (double)dy,
                   old_screen.visible, new_screen.visible);
        }
    }

    printf("fov mismatches %d of %d\n", mismatches, FOV_CASE_COUNT);
}

static void run_view_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < VIEW_CASE_COUNT; ++index) {
        const struct ViewCase *case_data = &VIEW_CASES[index];
        struct star_view view = {0};
        int bad;

        view.azimuth_degrees = case_data->azimuth;
        view.altitude_degrees = case_data->altitude;
        starfield_apply_view(case_data->delta_azimuth, case_data->delta_altitude, &view);

        printf("view index=%d az=%.6f alt=%.6f daz=%.6f dalt=%.6f got_az=%.6f"
               " got_alt=%.6f\n",
               index, case_data->azimuth, case_data->altitude,
               case_data->delta_azimuth, case_data->delta_altitude,
               (double)view.azimuth_degrees, (double)view.altitude_degrees);

        bad = view.azimuth_degrees < 0.0f || view.azimuth_degrees >= 360.0f
              || view.altitude_degrees < 0.0f || view.altitude_degrees > 90.0f
              || !isfinite(view.azimuth_degrees) || !isfinite(view.altitude_degrees);
        if (bad) {
            ++mismatches;
            ++failures;
            printf("view mismatch index=%d got_az=%.6f got_alt=%.6f\n",
                   index, (double)view.azimuth_degrees, (double)view.altitude_degrees);
        }
    }

    printf("view mismatches %d of %d\n", mismatches, VIEW_CASE_COUNT);
}

/* The magnitude map probes: the two breakpoints of the packed range, each one
 * approached from outside and from the bound itself, and the BSC5 magnitudes that
 * sit below the range (the catalogue's brightest is Sirius at -1.46). */
struct MagCase {
    float vmag;
    int kind; /* KIND_MAG_* below */
};

#define KIND_MAG_MAX 0      /* vmag exactly at the lower breakpoint: 3 px exactly */
#define KIND_MAG_CLAMP_MAX 1 /* vmag below it: 3 px within tolerance */
#define KIND_MAG_MIN 2      /* vmag exactly at the upper breakpoint: 1 px exactly */
#define KIND_MAG_CLAMP_MIN 3 /* vmag above it: 1 px within tolerance */

static const struct MagCase MAG_CASES[] = {
    {-12.0f, KIND_MAG_CLAMP_MAX},  /* far below the packed range */
    {-1.46f, KIND_MAG_CLAMP_MAX},  /* BSC5's brightest entry, Sirius */
    {-0.0001f, KIND_MAG_CLAMP_MAX}, /* a hair under the lower breakpoint */
    {0.0f, KIND_MAG_MAX},          /* the lower breakpoint itself */
    {6.5f, KIND_MAG_MIN},          /* the upper breakpoint itself */
    {6.500001f, KIND_MAG_CLAMP_MIN}, /* a hair over the upper breakpoint */
    {9.9f, KIND_MAG_CLAMP_MIN},    /* a magnitude the packer never keeps */
    {25.0f, KIND_MAG_CLAMP_MIN},   /* far above the packed range */
};

#define MAG_CASE_COUNT ((int)(sizeof(MAG_CASES) / sizeof((MAG_CASES)[0])))

/* The monotone sweep across the packed range: 0.0 .. 6.25 in 0.25 magnitude steps,
 * then a 0.05 run closing on the upper breakpoint and a 0.0009 last step, so a map
 * that was constant, that increased with magnitude, or that extrapolated past a
 * breakpoint shows up as a printed mismatch here rather than only in the Python
 * comparison. */
static const float MAG_SWEEP_VMAGS[] = {
    0.0f, 0.25f, 0.5f, 0.75f, 1.0f, 1.25f, 1.5f, 1.75f, 2.0f, 2.25f, 2.5f, 2.75f,
    3.0f, 3.25f, 3.5f, 3.75f, 4.0f, 4.25f, 4.5f, 4.75f, 5.0f, 5.25f, 5.5f, 5.75f,
    6.0f, 6.25f,
    6.3f, 6.35f, 6.4f, 6.45f, 6.49f,
    6.499f, 6.4999f, 6.5f,
};

#define MAG_SWEEP_COUNT ((int)(sizeof(MAG_SWEEP_VMAGS) / sizeof((MAG_SWEEP_VMAGS)[0])))

/* A gap in vmag that must produce a strictly smaller size: every sweep gap except
 * the last (0.0009) is above it, and each one is worth at least 2.7e-4 px, which is
 * three orders above the float32 ulp of a size near 3. */
#define MAG_STRICT_GAP 0.005f

/* The band on a clamped size, in pixels: a magnitude past a breakpoint takes the
 * size of that breakpoint, and the ulp of a float32 size near 3 px is 2.4e-7, so
 * this band only has to cover the rounding of the arithmetic, not any real slack in
 * the map.  The breakpoints themselves are held to exact equality. */
#define MAG_SIZE_TOLERANCE 1e-5f

static int magnitude_size_is_sane(float size)
{
    return isfinite(size) && size >= 1.0f && size <= 3.0f;
}

static const char *magnitude_kind_name(int kind)
{
    switch (kind) {
    case KIND_MAG_MAX:
        return "max";
    case KIND_MAG_CLAMP_MAX:
        return "clamp-max";
    case KIND_MAG_MIN:
        return "min";
    default:
        return "clamp-min";
    }
}

static int magnitude_case_is_bad(int kind, float size)
{
    if (!magnitude_size_is_sane(size)) {
        return 1;
    }
    switch (kind) {
    case KIND_MAG_MAX:
        return size != 3.0f;
    case KIND_MAG_MIN:
        return size != 1.0f;
    case KIND_MAG_CLAMP_MAX:
        return fabsf(size - 3.0f) > MAG_SIZE_TOLERANCE;
    default:
        return fabsf(size - 1.0f) > MAG_SIZE_TOLERANCE;
    }
}

static void run_magnitude_cases(void)
{
    int walked = 0;
    int mismatches = 0;
    int case_index;
    int sweep_index;
    int have_previous = 0;
    float previous_vmag = 0.0f;
    float previous_size = 0.0f;

    for (case_index = 0; case_index < MAG_CASE_COUNT; ++case_index) {
        const struct MagCase *case_data = &MAG_CASES[case_index];
        float size = starfield_magnitude_scale(case_data->vmag);

        printf("mag index=%d kind=%s vmag=%.6f size=%.6f\n",
               case_index, magnitude_kind_name(case_data->kind),
               case_data->vmag, (double)size);
        ++walked;

        if (magnitude_case_is_bad(case_data->kind, size)) {
            ++mismatches;
            ++failures;
            printf("mag mismatch index=%d vmag=%.6f size=%.6f want=%s\n",
                   case_index, case_data->vmag, (double)size,
                   case_data->kind == KIND_MAG_MAX || case_data->kind == KIND_MAG_CLAMP_MAX
                       ? "3.0"
                       : "1.0");
        }
    }

    for (sweep_index = 0; sweep_index < MAG_SWEEP_COUNT; ++sweep_index) {
        float vmag = MAG_SWEEP_VMAGS[sweep_index];
        float size = starfield_magnitude_scale(vmag);
        int bad;

        printf("mag index=%d kind=sweep vmag=%.6f size=%.6f\n",
               MAG_CASE_COUNT + sweep_index, vmag, (double)size);
        ++walked;

        bad = !magnitude_size_is_sane(size);
        if (!bad && have_previous) {
            bad = previous_size < size;
            if (!bad && vmag - previous_vmag >= MAG_STRICT_GAP) {
                bad = !(previous_size > size);
            }
        }
        if (bad) {
            ++mismatches;
            ++failures;
            printf("mag mismatch index=%d vmag=%.6f size=%.6f prev_vmag=%.6f prev_size=%.6f\n",
                   MAG_CASE_COUNT + sweep_index, vmag, (double)size,
                   previous_vmag, (double)previous_size);
        }

        previous_vmag = vmag;
        previous_size = size;
        have_previous = 1;
    }

    printf("magnitude mismatches %d of %d\n", mismatches, walked);
}

/* The packed catalog the ROM ships, read here exactly the way rom/main.c reads
 * it, and put through the opening view twice: once the way the frame loop used to
 * project a star (starfield_project plus starfield_magnitude_scale) and once the
 * way it does now (the star's startup unit vector through the frame's basis).
 * That is the parity the ROM depends on over a real catalog of thousands of
 * positions rather than over the hand-written cases above: same visible flag,
 * same size, coordinates inside PAIR_TOLERANCE_PX.  The grey needs no separate
 * row because it is a function of the size alone, so equal sizes are equal greys.
 *
 * The catalog is read into a static buffer, as in the ROM, and the kept stars are
 * the ones above the horizon at the fixed instant -- the same keep rule
 * rom/main.c's sky_precompute applies -- so the stars this section compares are
 * the stars the ROM draws. */
#define CATALOG_MAGIC "N64P"
#define CATALOG_FORMAT_VERSION 1u
#define CATALOG_HEADER_BYTES 16
#define CATALOG_RECORD_BYTES 16
#define CATALOG_MAX_RECORDS 9096

/* The fixed instant and the opening view of rom/main.c (docs/specs/N64P-3-prd.yaml),
 * restated so the catalog is precomputed at the instant and panned to the view the
 * ROM itself precomputes at. */
#define CATALOG_YEAR 2026
#define CATALOG_MONTH 11
#define CATALOG_DAY 29
#define CATALOG_HOUR 3
#define CATALOG_MINUTE 0
#define CATALOG_SECOND 0

static const struct star_view k_catalog_view = {
    .azimuth_degrees = 180.0f,
    .altitude_degrees = 30.0f,
};

static uint16_t catalog_le_u16(const uint8_t *bytes)
{
    return (uint16_t)((uint16_t)bytes[0] | ((uint16_t)bytes[1] << 8));
}

static uint32_t catalog_le_u32(const uint8_t *bytes)
{
    return (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8) | ((uint32_t)bytes[2] << 16)
           | ((uint32_t)bytes[3] << 24);
}

static float catalog_le_f32(const uint8_t *bytes)
{
    uint32_t bits = catalog_le_u32(bytes);
    float value;

    memcpy(&value, &bits, sizeof(value));
    return value;
}

/* The header check and the body read of rom/main.c's catalog loader, in host C:
 * magic, version, record size, then the records themselves.  Anything off is a
 * printed mismatch and a negative return, because comparing nothing is not a pass. */
static int catalog_read(const char *path, uint8_t *body, int capacity)
{
    uint8_t header[CATALOG_HEADER_BYTES];
    size_t want;
    FILE *file;
    uint32_t record_size;
    uint32_t record_count;

    file = fopen(path, "rb");
    if (file == NULL) {
        printf("catalog mismatch path=%s open failed\n", path);
        ++failures;
        return -1;
    }
    if (fread(header, 1, CATALOG_HEADER_BYTES, file) != CATALOG_HEADER_BYTES) {
        printf("catalog mismatch path=%s header truncated\n", path);
        fclose(file);
        ++failures;
        return -1;
    }
    if (memcmp(header, CATALOG_MAGIC, 4) != 0
        || catalog_le_u16(header + 4) != CATALOG_FORMAT_VERSION) {
        printf("catalog mismatch path=%s magic or version wrong\n", path);
        fclose(file);
        ++failures;
        return -1;
    }
    record_size = catalog_le_u16(header + 6);
    record_count = catalog_le_u32(header + 8);
    if (record_size != CATALOG_RECORD_BYTES) {
        printf("catalog mismatch record_size=%lu want=%d\n", (unsigned long)record_size,
               CATALOG_RECORD_BYTES);
        fclose(file);
        ++failures;
        return -1;
    }
    if (record_count > (uint32_t)capacity) {
        printf("catalog mismatch records=%lu capacity=%d\n", (unsigned long)record_count,
               capacity);
        fclose(file);
        ++failures;
        return -1;
    }
    want = (size_t)record_count * CATALOG_RECORD_BYTES;
    if (fread(body, 1, want, file) != want) {
        printf("catalog mismatch path=%s body truncated records=%lu\n", path,
               (unsigned long)record_count);
        fclose(file);
        ++failures;
        return -1;
    }
    fclose(file);
    return (int)record_count;
}

static void run_catalog_cases(int argc, char **argv)
{
    static uint8_t body[CATALOG_MAX_RECORDS * CATALOG_RECORD_BYTES];
    struct sky_time time;
    struct star_basis basis;
    float max_dx = 0.0f;
    float max_dy = 0.0f;
    int old_drawn = 0;
    int new_drawn = 0;
    int drawn_rows = 0;
    int above_horizon = 0;
    int mismatches = 0;
    int packed;
    int index;

    if (argc < 2) {
        printf("catalog mismatch argv[1] missing: this section needs the path to a"
               " packed stars.bin\n");
        ++failures;
        printf("catalog mismatches 1 of 0\n");
        return;
    }

    packed = catalog_read(argv[1], body, CATALOG_MAX_RECORDS);
    if (packed < 0) {
        printf("catalog mismatches 1 of 0\n");
        return;
    }

    sky_time_build(CATALOG_YEAR, CATALOG_MONTH, CATALOG_DAY, CATALOG_HOUR,
                   CATALOG_MINUTE, CATALOG_SECOND, &SKY_OBSERVER_BEACON, &time);

    /* One basis for the whole run, exactly as one basis per frame is built in the
     * ROM: the opening view is the look direction of the frame this section mirrors. */
    starfield_build_basis(&k_catalog_view, &basis);

    for (index = 0; index < packed; ++index) {
        const uint8_t *record = body + (size_t)index * CATALOG_RECORD_BYTES;
        struct sky_radec of_date;
        struct sky_altaz star;
        struct star_unit_vector vector;
        struct star_screen old_screen;
        struct star_screen new_screen;
        float draw_size;
        float dx;
        float dy;
        int bad;

        sky_precess(catalog_le_f32(record), catalog_le_f32(record + 4), &time,
                    &of_date);
        star = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees, &time,
                                         &SKY_OBSERVER_BEACON);
        if (star.altitude_degrees <= 0.0f) {
            continue;
        }
        ++above_horizon;

        starfield_unit_vector(star.altitude_degrees, star.azimuth_degrees, &vector);
        starfield_project(&star, &k_catalog_view, &old_screen);
        starfield_project_vector(&vector, &basis, &new_screen);
        draw_size = starfield_magnitude_scale(catalog_le_f32(record + 8));
        dx = new_screen.x - old_screen.x;
        dy = new_screen.y - old_screen.y;

        if (old_screen.visible) {
            ++old_drawn;
        }
        if (new_screen.visible) {
            ++new_drawn;
        }

        if (old_screen.visible || new_screen.visible) {
            ++drawn_rows;
            printf("catalog star index=%d alt=%.6f az=%.6f old_x=%.6f old_y=%.6f"
                   " new_x=%.6f new_y=%.6f dx=%.6f dy=%.6f old_visible=%d"
                   " new_visible=%d old_size=%.6f new_size=%.6f draw_size=%.6f\n",
                   index, (double)star.altitude_degrees, (double)star.azimuth_degrees,
                   (double)old_screen.x, (double)old_screen.y, (double)new_screen.x,
                   (double)new_screen.y, (double)dx, (double)dy, old_screen.visible,
                   new_screen.visible, (double)old_screen.size, (double)new_screen.size,
                   (double)draw_size);
        }

        if (isfinite(dx) && fabsf(dx) > max_dx) {
            max_dx = fabsf(dx);
        }
        if (isfinite(dy) && fabsf(dy) > max_dy) {
            max_dy = fabsf(dy);
        }

        bad = !isfinite(new_screen.x) || !isfinite(new_screen.y)
              || !isfinite(draw_size) || draw_size < 1.0f || draw_size > 3.0f
              || new_screen.visible != old_screen.visible
              || new_screen.size != old_screen.size
              || fabsf(dx) > PAIR_TOLERANCE_PX || fabsf(dy) > PAIR_TOLERANCE_PX;
        if (bad) {
            ++mismatches;
            ++failures;
            printf("catalog mismatch index=%d dx=%.6f dy=%.6f old_visible=%d"
                   " new_visible=%d old_size=%.6f new_size=%.6f draw_size=%.6f\n",
                   index, (double)dx, (double)dy, old_screen.visible,
                   new_screen.visible, (double)old_screen.size, (double)new_screen.size,
                   (double)draw_size);
        }
    }

    if (above_horizon <= 0) {
        ++mismatches;
        ++failures;
        printf("catalog mismatch above_horizon=%d: the catalog kept no star to"
               " compare\n", above_horizon);
    }
    if (new_drawn != old_drawn) {
        ++mismatches;
        ++failures;
        printf("catalog mismatch drawn counts differ: old=%d new=%d\n", old_drawn,
               new_drawn);
    }

    printf("catalog summary packed=%d above_horizon=%d drawn_rows=%d old_drawn=%d"
           " new_drawn=%d max_dx=%.6f max_dy=%.6f\n", packed, above_horizon, drawn_rows,
           old_drawn, new_drawn, (double)max_dx, (double)max_dy);
    printf("catalog mismatches %d of %d\n", mismatches, above_horizon);
}

/* The segment cases (docs/specs/N64P-5-prd.yaml "Whole-segment skipping"): pairs
 * of endpoint places at one look direction, written so that every rule of the
 * whole-segment decision has a case of its own -- one case per rule failing at
 * the first endpoint, one per rule failing at the second, one pair that must stay
 * drawable with an endpoint past the screen edge, and a clean pair.  Every endpoint
 * is an alt/az place because that is how a precessed endpoint reaches the render
 * layer: as a site-frame struct star_unit_vector. */
#define SEG_BOTH (-1)
#define SEG_RULE_NONE 0
#define SEG_RULE_CULL 1
#define SEG_RULE_HORIZON 2
#define SEG_RULE_BAND 3
#define SEG_RULE_EDGE 4

static const char *const SEG_KIND_NAMES[] = {
    "clean", "edge", "cull_start", "cull_end", "horizon_start",
    "horizon_end", "band_start", "band_end",
};

/* The look direction the segments are projected at: rom/main.c's opening view
 * again, so an endpoint's site-frame altitude and its position on the screen are
 * both in play in the same case. */
static const struct star_view k_segment_view = {
    .azimuth_degrees = 180.0f,
    .altitude_degrees = 30.0f,
};

/* The screen rectangle the harness measures the edge case against, restated here
 * from the PRD rather than from src/render/starfield.c's private bounds: the point
 * of the edge case is that the segment rule does not consult these numbers. */
#define SEG_SCREEN_MAX_X 319.0f
#define SEG_SCREEN_MAX_Y 239.0f

struct SegCase {
    int kind;          /* index into SEG_KIND_NAMES */
    int endpoint;      /* the endpoint the case makes fail: 0, 1, or SEG_BOTH */
    int rule;          /* SEG_RULE_*: which rule that endpoint must trip */
    int want_drawable; /* what the whole-segment rule must answer */
    float start_altitude;
    float start_azimuth;
    float end_altitude;
    float end_azimuth;
};

static const struct SegCase SEG_CASES[] = {
    /* kind, endpoint, rule, want, start alt/az, end alt/az */
    {0, SEG_BOTH, SEG_RULE_NONE, 1, 36.0f, 172.0f, 24.0f, 188.0f},
    /* start projects at column ~352: past the screen edge, inside the guard band,
     * in front of the view and above the horizon, so the segment stays drawable. */
    {1, 0, SEG_RULE_EDGE, 1, 30.0f, 240.0f, 30.0f, 180.0f},
    /* azimuth 0 against a look azimuth of 180: 180 degrees away, forward component
     * clearly negative, so the whole segment is skipped with zeroed coordinates. */
    {2, 0, SEG_RULE_CULL, 0, 30.0f, 0.0f, 30.0f, 180.0f},
    /* the same cull at the other endpoint, at an altitude the start does not share. */
    {3, 1, SEG_RULE_CULL, 0, 30.0f, 180.0f, 45.0f, 0.0f},
    /* 3 degrees below the horizon but in front of the view and inside both the
     * screen and the guard band: the horizon rule alone skips it. */
    {4, 0, SEG_RULE_HORIZON, 0, -3.0f, 180.0f, 40.0f, 180.0f},
    /* exactly on the horizon: up is 0, and 0 is not above the horizon -- the same
     * keep rule the star path applies to an alt/az place. */
    {5, 1, SEG_RULE_HORIZON, 0, 35.0f, 175.0f, 0.0f, 180.0f},
    /* 1 degree above the horizon and 89.5 degrees from the look direction: in front
     * of the view, above the horizon, and at a coordinate far past the guard band. */
    {6, 0, SEG_RULE_BAND, 0, 1.0f, 90.0f, 30.0f, 180.0f},
    /* the same near-asymptote endpoint at the other end of the segment. */
    {7, 1, SEG_RULE_BAND, 0, 30.0f, 180.0f, 1.0f, 270.0f},
};

#define SEG_CASE_COUNT ((int)(sizeof(SEG_CASES) / sizeof((SEG_CASES)[0])))

/* The band test the harness holds starfield_segment_in_guard_band against, written
 * from the bounds the header names rather than from the function being checked. */
static int band_is_inside(float x, float y)
{
    return x >= STARFIELD_GUARD_BAND_MIN_X && x <= STARFIELD_GUARD_BAND_MAX_X
           && y >= STARFIELD_GUARD_BAND_MIN_Y && y <= STARFIELD_GUARD_BAND_MAX_Y;
}

static int segment_endpoint_is_in_front(const struct star_unit_vector *vec,
                                        const struct star_basis *basis)
{
    return enu_cross_dot(vec, &basis->forward) > PAIR_CULL_FORWARD_EPSILON;
}

static int segment_endpoint_is_above_horizon(const struct star_unit_vector *vec)
{
    return vec->up > 0.0f;
}

static int segment_is_off_the_screen(const struct star_screen *start,
                                     const struct star_screen *end)
{
    return start->x < 0.0f || start->x > SEG_SCREEN_MAX_X || start->y < 0.0f
           || start->y > SEG_SCREEN_MAX_Y || end->x < 0.0f || end->x > SEG_SCREEN_MAX_X
           || end->y < 0.0f || end->y > SEG_SCREEN_MAX_Y;
}

static int segment_coordinates_are_zero(const struct star_segment_screen *segment)
{
    return segment->start_x == 0.0f && segment->start_y == 0.0f
           && segment->end_x == 0.0f && segment->end_y == 0.0f;
}

static int segment_coordinates_are_finite(const struct star_segment_screen *segment)
{
    return isfinite(segment->start_x) && isfinite(segment->start_y)
           && isfinite(segment->end_x) && isfinite(segment->end_y);
}

static void run_segment_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < SEG_CASE_COUNT; ++index) {
        const struct SegCase *cas = &SEG_CASES[index];
        struct star_basis basis;
        struct star_unit_vector start;
        struct star_unit_vector end;
        struct star_screen start_screen;
        struct star_screen end_screen;
        struct star_segment_screen raw;
        struct star_segment_screen segment;
        float start_forward;
        float end_forward;
        int band_start;
        int band_end;
        int want;
        int bad;

        starfield_build_basis(&k_segment_view, &basis);
        starfield_unit_vector(cas->start_altitude, cas->start_azimuth, &start);
        starfield_unit_vector(cas->end_altitude, cas->end_azimuth, &end);

        /* The endpoints projected on their own first: a drawable segment must land on
         * exactly these pixels, and the rules are decided on these coordinates. */
        starfield_project_vector(&start, &basis, &start_screen);
        starfield_project_vector(&end, &basis, &end_screen);

        start_forward = enu_cross_dot(&start, &basis.forward);
        end_forward = enu_cross_dot(&end, &basis.forward);
        band_start = band_is_inside(start_screen.x, start_screen.y);
        band_end = band_is_inside(end_screen.x, end_screen.y);

        raw.start_x = start_screen.x;
        raw.start_y = start_screen.y;
        raw.end_x = end_screen.x;
        raw.end_y = end_screen.y;
        raw.drawable = 0;

        want = segment_endpoint_is_in_front(&start, &basis)
               && segment_endpoint_is_in_front(&end, &basis)
               && segment_endpoint_is_above_horizon(&start)
               && segment_endpoint_is_above_horizon(&end) && band_start && band_end;

        starfield_project_segment_vector(&start, &end, &basis, &segment);

        printf("segment index=%d kind=%s view_az=%.6f view_alt=%.6f s_alt=%.6f"
               " s_az=%.6f s_fwd=%.6f s_up=%.6f s_x=%.6f s_y=%.6f e_alt=%.6f"
               " e_az=%.6f e_fwd=%.6f e_up=%.6f e_x=%.6f e_y=%.6f band0=%d band1=%d"
               " want=%d got=%d got_sx=%.6f got_sy=%.6f got_ex=%.6f got_ey=%.6f\n",
               index, SEG_KIND_NAMES[cas->kind], k_segment_view.azimuth_degrees,
               k_segment_view.altitude_degrees, cas->start_altitude, cas->start_azimuth,
               (double)start_forward, (double)start.up, (double)start_screen.x,
               (double)start_screen.y, cas->end_altitude, cas->end_azimuth,
               (double)end_forward, (double)end.up, (double)end_screen.x,
               (double)end_screen.y, band_start, band_end, want, segment.drawable,
               (double)segment.start_x, (double)segment.start_y, (double)segment.end_x,
               (double)segment.end_y);

        bad = segment.drawable != cas->want_drawable || want != cas->want_drawable
              || !segment_coordinates_are_finite(&raw)
              || starfield_segment_in_guard_band(&raw) != (band_start && band_end)
              || (segment.drawable && (segment.start_x != start_screen.x
                                       || segment.start_y != start_screen.y
                                       || segment.end_x != end_screen.x
                                       || segment.end_y != end_screen.y
                                       || !segment_coordinates_are_finite(&segment)
                                       || !band_is_inside(segment.start_x, segment.start_y)
                                       || !band_is_inside(segment.end_x, segment.end_y)))
              || (!segment.drawable
                  && !segment_coordinates_are_zero(&segment));

        switch (cas->rule) {
        case SEG_RULE_NONE:
            break;
        case SEG_RULE_CULL:
            bad = bad || (cas->endpoint == 0 ? start_forward > PAIR_CULL_FORWARD_EPSILON
                                             : end_forward > PAIR_CULL_FORWARD_EPSILON);
            break;
        case SEG_RULE_HORIZON:
            bad = bad || (cas->endpoint == 0 ? segment_endpoint_is_above_horizon(&start)
                                             : segment_endpoint_is_above_horizon(&end));
            break;
        case SEG_RULE_BAND:
            bad = bad || (cas->endpoint == 0 ? band_start : band_end);
            break;
        case SEG_RULE_EDGE:
            bad = bad || !segment_is_off_the_screen(&start_screen, &end_screen)
                  || !band_start || want != 1;
            break;
        default:
            bad = 1;
            break;
        }

        if (bad) {
            ++mismatches;
            ++failures;
            printf("segment mismatch index=%d kind=%s endpoint=%d rule=%d want=%d"
                   " got=%d s_fwd=%.6f s_up=%.6f e_fwd=%.6f e_up=%.6f band0=%d"
                   " band1=%d\n",
                   index, SEG_KIND_NAMES[cas->kind], cas->endpoint, cas->rule, want,
                   segment.drawable, (double)start_forward, (double)start.up,
                   (double)end_forward, (double)end.up, band_start, band_end);
        }
    }

    printf("segment mismatches %d of %d\n", mismatches, SEG_CASE_COUNT);
}

/* ---------------------------------------------------------------------------
 * The compass points and the aim-to-view helper (docs/specs/N64P-7-prd.yaml
 * EPIC-3): the eight 45-degree buckets the tonight list names each entry by,
 * and the view an alt/az place aims.  The azimuth convention is the one
 * src/sky/sky.h's sky_altaz_from_equatorial documents -- north through east --
 * so the buckets run N at 0, E at 90, S at 180 and W at 270, with the bucket
 * boundaries at 22.5 + 45*k degrees.
 * ------------------------------------------------------------------------- */

struct CompassCase {
    float azimuth;
    const char *want;
};

/* The eight points at their exact azimuths, the two sides of the N / NE
 * boundary (22.5 degrees) and of the NW / N boundary (337.5 degrees) the
 * bucket index wraps at, and the wraps: negative and over-360 azimuths must
 * name the same point as the value they wrap to. */
static const struct CompassCase COMPASS_CASES[] = {
    {0.0f, "N"},
    {45.0f, "NE"},
    {90.0f, "E"},
    {135.0f, "SE"},
    {180.0f, "S"},
    {225.0f, "SW"},
    {270.0f, "W"},
    {315.0f, "NW"},
    {22.4f, "N"},     /* under the 22.5 degree N / NE boundary */
    {22.6f, "NE"},    /* just past it */
    {337.4f, "NW"},   /* under the 337.5 degree NW / N boundary */
    {337.6f, "N"},    /* just past it: the bucket index wraps back to N */
    {-10.0f, "N"},    /* wraps to 350 */
    {-45.0f, "NW"},   /* wraps to 315 */
    {-135.0f, "SW"},  /* wraps to 225 */
    {370.0f, "N"},    /* wraps to 10 */
    {405.0f, "NE"},   /* wraps to 45 */
    {1000.0f, "W"},   /* wraps to 280 */
};

#define COMPASS_CASE_COUNT ((int)(sizeof(COMPASS_CASES) / sizeof((COMPASS_CASES)[0])))

static void run_compass_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < COMPASS_CASE_COUNT; ++index) {
        const struct CompassCase *case_data = &COMPASS_CASES[index];
        const char *name = starfield_compass_direction(case_data->azimuth);
        int bad;

        printf("compass index=%d az=%.6f want=%s got=%s\n",
               index, case_data->azimuth, case_data->want,
               name != NULL ? name : "(null)");

        bad = name == NULL || strcmp(name, case_data->want) != 0;
        if (bad) {
            ++mismatches;
            ++failures;
            printf("compass mismatch index=%d az=%.6f want=%s got=%s\n",
                   index, case_data->azimuth, case_data->want,
                   name != NULL ? name : "(null)");
        }
    }

    printf("compass mismatches %d of %d\n", mismatches, COMPASS_CASE_COUNT);
}

struct AimCase {
    float altitude;
    float azimuth;
    float want_altitude;
    float want_azimuth;
};

/* An aimed view inside both ranges, one past each altitude bound, and the
 * azimuth wraps: negative, one whole turn and a half degree under zero.  The
 * wanted values are the documented limits taken on the inputs: altitude
 * clamped into [0, 90], azimuth wrapped into [0, 360).  Every value here is
 * exactly representable in float32 and fmod is exact on it, so the aimed view
 * is held to exact equality with them. */
static const struct AimCase AIM_CASES[] = {
    {30.0f, 180.0f, 30.0f, 180.0f},
    {-15.0f, 200.0f, 0.0f, 200.0f},   /* altitude clamps to 0 */
    {120.0f, -30.0f, 90.0f, 330.0f},  /* altitude clamps to 90, azimuth wraps */
    {0.0f, 360.0f, 0.0f, 0.0f},       /* the azimuth bound wraps to 0 */
    {90.0f, 720.0f, 90.0f, 0.0f},     /* both bounds: two whole turns */
    {45.0f, -0.5f, 45.0f, 359.5f},    /* a half degree under zero wraps */
};

#define AIM_CASE_COUNT ((int)(sizeof(AIM_CASES) / sizeof((AIM_CASES)[0])))

static void run_view_aim_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < AIM_CASE_COUNT; ++index) {
        const struct AimCase *case_data = &AIM_CASES[index];
        struct star_view view = {0};
        int bad;

        starfield_view_aim(case_data->altitude, case_data->azimuth, &view);

        printf("aim index=%d alt=%.6f az=%.6f got_alt=%.6f got_az=%.6f\n",
               index, case_data->altitude, case_data->azimuth,
               (double)view.altitude_degrees, (double)view.azimuth_degrees);

        /* The documented view limits first: whatever the place, the aimed view
         * stays inside [0, 90] altitude and [0, 360) azimuth, and both fields
         * stay finite; then the exact clamped and wrapped values the limits
         * state for the case. */
        bad = !isfinite(view.altitude_degrees) || !isfinite(view.azimuth_degrees)
              || view.altitude_degrees < 0.0f || view.altitude_degrees > 90.0f
              || view.azimuth_degrees < 0.0f || view.azimuth_degrees >= 360.0f
              || view.altitude_degrees != case_data->want_altitude
              || view.azimuth_degrees != case_data->want_azimuth;
        if (bad) {
            ++mismatches;
            ++failures;
            printf("aim mismatch index=%d alt=%.6f az=%.6f got_alt=%.6f"
                   " got_az=%.6f want_alt=%.6f want_az=%.6f\n",
                   index, case_data->altitude, case_data->azimuth,
                   (double)view.altitude_degrees, (double)view.azimuth_degrees,
                   case_data->want_altitude, case_data->want_azimuth);
        }
    }

    printf("aim mismatches %d of %d\n", mismatches, AIM_CASE_COUNT);
}

int main(int argc, char **argv)
{
    run_projection_cases();
    run_projection_pair_cases();
    run_pan_pair_cases();
    run_unit_vector_cases();
    run_basis_cases();
    run_fov_cases();
    run_view_cases();
    run_magnitude_cases();
    run_segment_cases();
    run_compass_cases();
    run_view_aim_cases();
    run_catalog_cases(argc, argv);
    printf("starfield mismatches %d\n", failures);
    return failures == 0 ? 0 : 1;
}
