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
 *      every gap of 0.005 magnitudes or more.
 *
 * Exit status 0 means every one of those held.  The lines are also the data the
 * Python gate compares against its oracle.
 */

#include <math.h>
#include <stdio.h>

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
        struct star_view view;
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

static void run_view_cases(void)
{
    int index;
    int mismatches = 0;

    for (index = 0; index < VIEW_CASE_COUNT; ++index) {
        const struct ViewCase *case_data = &VIEW_CASES[index];
        struct star_view view;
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

int main(void)
{
    run_projection_cases();
    run_view_cases();
    run_magnitude_cases();
    printf("starfield mismatches %d\n", failures);
    return failures == 0 ? 0 : 1;
}
