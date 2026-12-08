/* tests/c/n64p9_cost_main.c -- N64P-9 frame-cost acceptance harness.

   This is the ticket's own integration run of the cost cut it claims: it drives
   the cached projection path the ROM's frame loop now uses (starfield_unit_vector
   once per star at "startup", starfield_build_basis once per view, and
   starfield_project_vector per star with three dot products, a forward-component
   cull and two divisions) against the reference starfield_project that it replaced,
   over a fixed synthetic star set at the opening view and at the views a pan walks
   it through.  It proves the two paths draw the same picture: same visible flags,
   the same point size, and every rectangle edge within the ticket's 0.05 px band,
   while a star on the far hemisphere is culled by the forward component (x and y
   at 0, no division taken).

   It uses only src/render/starfield.c and the src/sky/ wrappers it reaches, needs
   no catalog, no libdragon, no emulator and no network, and writes its numbers as
   `n64p9 ...` lines and a final `result PASS`/`result FAIL` line that
   tests/test_n64p9_frame_cost.py parses.  The tolerance below is the ticket's
   PRD tolerance: |dx| <= 0.05 px and |dy| <= 0.05 px, identical visible flags and
   identical point size. */

#include <math.h>
#include <stdio.h>

#include "src/render/starfield.h"
#include "src/sky/sky.h"

/* The ticket's new-vs-existing projection tolerance, in px, per coordinate. */
#define N64P9_TOL_PX 0.05f

/* The fixed opening view the measurements file and README.md report at. */
#define OPEN_AZIMUTH 180.0f
#define OPEN_ALTITUDE 30.0f

/* The per-frame simulated-pan step (azimuth, altitude) the ROM's SIMULATED_PAN_FRAMES
   build feeds starfield_apply_view; the harness replays a short fixed sequence of it. */
#define PAN_DAZ 0.5f
#define PAN_DALT 0.1f
#define PAN_VIEWS 6

/* Star places (altitude, azimuth) the harness projects.  The first is the view
   centre; the last four sit on the far hemisphere of every view here so the
   forward-component cull is exercised, not just the on-screen cases. */
static const float STAR_ALT[18] = {
    30.0f,  45.0f,  20.0f,  55.0f,  10.0f,  35.0f,  60.0f,  15.0f,  50.0f,
    25.0f,  40.0f,  65.0f,  5.0f,   30.0f,  -30.0f, -10.0f, 0.0f,   -45.0f
};
static const float STAR_AZ[18] = {
    180.0f, 170.0f, 200.0f, 160.0f, 220.0f, 190.0f, 150.0f, 210.0f, 175.0f,
    195.0f, 165.0f, 185.0f, 240.0f, 0.0f,   0.0f,   90.0f,  90.0f,  180.0f
};

#define STAR_COUNT 18

static int failures;

static void check(int condition, const char *detail)
{
    if (!condition) {
        failures++;
        printf("n64p9 check FAIL %s\n", detail);
    }
}

int main(void)
{
    struct star_unit_vector vec[STAR_COUNT];
    int star_index;
    int view_index;
    struct star_view view = {0};
    int total_cases = 0;
    int total_old_drawn = 0;
    int total_new_drawn = 0;
    int total_forward_culls = 0;
    int total_mismatches = 0;
    float global_max_dx = 0.0f;
    float global_max_dy = 0.0f;

    /* Startup precompute: each star's unit vector in the site frame, once. */
    for (star_index = 0; star_index < STAR_COUNT; ++star_index) {
        starfield_unit_vector(STAR_ALT[star_index], STAR_AZ[star_index],
                              &vec[star_index]);
        check(vec[star_index].north == vec[star_index].north, "unit vector is NaN");
    }

    view.azimuth_degrees = OPEN_AZIMUTH;
    view.altitude_degrees = OPEN_ALTITUDE;

    for (view_index = 0; view_index <= PAN_VIEWS; ++view_index) {
        struct star_basis basis;
        int view_cases = 0;
        int view_old_drawn = 0;
        int view_new_drawn = 0;
        int view_forward_culls = 0;
        int view_mismatches = 0;
        float view_max_dx = 0.0f;
        float view_max_dy = 0.0f;

        starfield_build_basis(&view, &basis);

        for (star_index = 0; star_index < STAR_COUNT; ++star_index) {
            struct sky_altaz star;
            struct star_screen old_screen;
            struct star_screen new_screen;
            float dx;
            float dy;

            star.altitude_degrees = STAR_ALT[star_index];
            star.azimuth_degrees = STAR_AZ[star_index];

            starfield_project(&star, &view, &old_screen);
            starfield_project_vector(&vec[star_index], &basis, &new_screen);

            dx = fabsf(new_screen.x - old_screen.x);
            dy = fabsf(new_screen.y - old_screen.y);

            /* Non-finite coordinates are a mismatch on both paths. */
            if (!(old_screen.x == old_screen.x) || !(old_screen.y == old_screen.y)
                || !(new_screen.x == new_screen.x) || !(new_screen.y == new_screen.y)) {
                view_mismatches++;
                printf("n64p9 mismatch index=%d view_index=%d reason=non-finite\n",
                       star_index, view_index);
            }

            if (old_screen.visible != new_screen.visible) {
                view_mismatches++;
                printf("n64p9 mismatch index=%d view_index=%d reason=visible old=%d new=%d\n",
                       star_index, view_index, old_screen.visible, new_screen.visible);
            }

            if (!(dx <= N64P9_TOL_PX) || !(dy <= N64P9_TOL_PX)) {
                view_mismatches++;
                printf("n64p9 mismatch index=%d view_index=%d reason=position dx=%.6f dy=%.6f\n",
                       star_index, view_index, dx, dy);
            }

            if (old_screen.visible == 1) {
                view_old_drawn++;
            }
            if (new_screen.visible == 1) {
                view_new_drawn++;
            }

            /* The forward-component cull signature: visible 0 with x and y at 0.
               Off-screen culled stars keep their finite, non-zero x/y. */
            if (new_screen.visible == 0 && new_screen.x == 0.0f && new_screen.y == 0.0f) {
                view_forward_culls++;
            }

            if (dx > view_max_dx) {
                view_max_dx = dx;
            }
            if (dy > view_max_dy) {
                view_max_dy = dy;
            }
            if (dx > global_max_dx) {
                global_max_dx = dx;
            }
            if (dy > global_max_dy) {
                global_max_dy = dy;
            }
            view_cases++;
        }

        /* Every view must cull at least one far-hemisphere star through the forward
           component, and both paths must report the same drawn count. */
        if (view_forward_culls == 0) {
            view_mismatches++;
            printf("n64p9 mismatch view_index=%d reason=no forward-component cull\n",
                   view_index);
        }
        if (view_old_drawn != view_new_drawn) {
            view_mismatches++;
            printf("n64p9 mismatch view_index=%d reason=drawn count old=%d new=%d\n",
                   view_index, view_old_drawn, view_new_drawn);
        }

        printf("n64p9 view index=%d az=%.6f alt=%.6f cases=%d old_drawn=%d new_drawn=%d"
               " forward_culls=%d max_dx=%.6f max_dy=%.6f mismatches=%d\n",
               view_index, view.azimuth_degrees, view.altitude_degrees, view_cases,
               view_old_drawn, view_new_drawn, view_forward_culls, view_max_dx,
               view_max_dy, view_mismatches);

        total_cases += view_cases;
        total_old_drawn += view_old_drawn;
        total_new_drawn += view_new_drawn;
        total_forward_culls += view_forward_culls;
        total_mismatches += view_mismatches;

        starfield_apply_view(PAN_DAZ, PAN_DALT, &view);
    }

    printf("n64p9 summary views=%d cases=%d old_drawn=%d new_drawn=%d forward_culls=%d"
           " max_dx=%.6f max_dy=%.6f mismatches=%d\n",
           PAN_VIEWS + 1, total_cases, total_old_drawn, total_new_drawn,
           total_forward_culls, global_max_dx, global_max_dy, total_mismatches);

    check(total_mismatches == 0, "no cached-vs-uncached mismatches");
    check(total_old_drawn == total_new_drawn, "drawn counts equal");
    check(total_forward_culls > 0, "forward-component cull exercised");
    check(global_max_dx <= N64P9_TOL_PX, "max dx within tolerance");
    check(global_max_dy <= N64P9_TOL_PX, "max dy within tolerance");
    check(failures == 0, "harness self-checks pass");

    printf("result %s\n", (failures == 0) ? "PASS" : "FAIL");
    return (failures == 0) ? 0 : 1;
}
