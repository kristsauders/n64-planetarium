/* src/render/starfield.c -- the gnomonic projection and the look direction.
 *
 * The whole host-testable render maths of build-order step 3 part 1: one star's
 * alt/az place, the fixed 90 x 67.5 degree view, and the 320x240 screen.  Plain
 * C99: <stddef.h>, <math.h>, <assert.h>, "src/sky/sky.h" and
 * "src/render/starfield.h" only; no libdragon or ROM header, nothing allocated,
 * no status code, and every angle and coordinate is float32 -- the trig goes
 * through the src/sky/coords.c wrappers (sky_sinf, sky_cosf, sky_sqrtf,
 * sky_deg_to_rad, sky_rad_to_deg) and only the tangent-plane maths reaches
 * <math.h> (tanf, atan2f) directly.
 *
 * The projection, in the four steps it is written in:
 *
 *   1. the star's unit vector in the site's north/east/up frame, from its
 *      altitude and its azimuth measured north through east -- exactly the
 *      convention src/sky/coords.c produces the alt/az it is fed in;
 *   2. the look direction's orthonormal triad in that same frame: forward along
 *      the look alt/az, right horizontal 90 degrees of azimuth to the east of it
 *      (screen +x), and up 90 degrees further along the vertical great circle
 *      (the sky's up, which is drawn towards smaller screen rows);
 *   3. the separation between star and look direction: atan2 of the transverse
 *      magnitude over the forward component, which is the angle between the two
 *      directions without an acos and without a sqrt of 1 - x^2 near the poles;
 *   4. the tangent plane: each transverse component over the forward component
 *      is tan(theta_x) and tan(theta_y), divided by tan(fov/2) to land in the
 *      [-1, 1] view box, and scaled to the screen.
 *
 * The cull of step 3 happens before any tangent is taken, at 90 degrees
 * inclusive rather than strictly above it: at exactly 90 degrees the star lies
 * on the tangent plane's asymptote, so its projection is not a finite
 * coordinate at all (src/render/starfield.h "RANGE finite angles"), and every
 * such star is off the 320x240 screen anyway -- 45 degrees of azimuth from the
 * look direction already reaches tan(45 deg) and the edge of the 90 degree view.
 * A culled star is reported with x and y at 0 and visible 0, never with a NaN or
 * an infinity left in the record the caller iterates.
 *
 * The screen mapping puts the view centre at (160, 120) with half-extents of
 * 160 and 120 px, so the [-1, 1] view box spans [0, 320] x [0, 240] and a star
 * exactly on the edge of the field of view lands just past the last drawn
 * column and row (319 and 239) and is reported not visible.  Screen rows grow
 * downward, from row 0 at the top of the screen to row 239 at the bottom, so
 * the up component is taken off the centre row rather than added to it: the
 * screen's top edge is the high-altitude edge of the field, and a star higher
 * in the sky than the look direction always gets a smaller row than it.
 *
 * The magnitude layer (starfield_magnitude_scale) is a linear map, not a photometric
 * one: the packed vmag range is clamped onto [STARFIELD_MAG_DIM, STARFIELD_MAG_BRIGHT]
 * and walked as one float32 fraction from one breakpoint to the other, which sizes
 * the brightest star at STARFIELD_SIZE_MAX px and the dimmest packed one at
 * STARFIELD_SIZE_MIN px.  The B-V colour index packed in the fourth field of
 * struct star_entry is not consulted here at all: part 1 sizes dots and does not
 * tint them (PRD "Magnitude mapping").
 */

#include <stddef.h>
#include <math.h>
#include <assert.h>

#include "src/sky/sky.h"
#include "src/render/starfield.h"

/* The fixed view (src/render/starfield.h "Projection and view", PRD
 * "Gnomonic projection"): 90 degrees across, 67.5 degrees up, on the N64's
 * 320x240 screen.  float32 literals: these are angles, so they follow
 * docs/ACCURACY.md's float32 rule rather than staying double. */
#define STARFIELD_FOV_X_DEGREES 90.0f
#define STARFIELD_FOV_Y_DEGREES 67.5f
#define STARFIELD_SCREEN_WIDTH 320.0f
#define STARFIELD_SCREEN_HEIGHT 240.0f
#define STARFIELD_SCREEN_HALF_WIDTH (STARFIELD_SCREEN_WIDTH * 0.5f)
#define STARFIELD_SCREEN_HALF_HEIGHT (STARFIELD_SCREEN_HEIGHT * 0.5f)

/* The last drawn column and row, i.e. the bounds src/render/starfield.h states
 * for a visible star's x and y. */
#define STARFIELD_SCREEN_MAX_X 319.0f
#define STARFIELD_SCREEN_MAX_Y 239.0f

/* The cull bound, and the point size starfield_project leaves the record at
 * before the magnitude layer (starfield_magnitude_scale) sizes it.  The two
 * bounds of the size the magnitude layer may return, i.e. the pair
 * src/render/starfield.h names STARFIELD_SIZE_MIN/MAX. */
#define STARFIELD_CULL_DEGREES 90.0f
#define STARFIELD_SIZE_MIN 1.0f
#define STARFIELD_SIZE_MAX 3.0f

/* The magnitude breakpoints starfield_magnitude_scale clamps against (the header's
 * "RANGE magnitude", PRD "Magnitude mapping").  STARFIELD_MAG_BRIGHT is the bright
 * cut end of the packed range: the dimmest magnitude stars.bin keeps, i.e. the
 * packer's vmag < 6.5 cutoff, which is the magnitude drawn at the smallest dot.
 * STARFIELD_MAG_DIM is the other end: the brightest magnitude the map sizes, taken
 * as 0.0, so the negative magnitudes BSC5 does hold (Sirius is -1.46) clamp onto it
 * and are drawn at the largest dot. */
#define STARFIELD_MAG_BRIGHT 6.5f
#define STARFIELD_MAG_DIM 0.0f

/* The bound src/render/starfield.h names STARFIELD_RANGE_ALTITUDE_DEGREES. */
#define STARFIELD_RANGE_ALTITUDE_DEGREES 90.0f

/* A unit direction in the site's local frame: north, east, up. */
struct enu {
    float north;
    float east;
    float up;
};

static float enu_dot(const struct enu *a, const struct enu *b)
{
    return a->north * b->north + a->east * b->east + a->up * b->up;
}

/* The unit vector of an alt/az place: the inverse of what src/sky/coords.c
 * builds the alt/az out of, so the frame used here is the frame the star was
 * produced in. */
static void star_unit_vector(float altitude_degrees, float azimuth_degrees,
                             struct enu *out)
{
    const float altitude_radians = sky_deg_to_rad(altitude_degrees);
    const float azimuth_radians = sky_deg_to_rad(azimuth_degrees);
    const float cos_altitude = sky_cosf(altitude_radians);

    out->north = cos_altitude * sky_cosf(azimuth_radians);
    out->east = cos_altitude * sky_sinf(azimuth_radians);
    out->up = sky_sinf(altitude_radians);
}

/* The look direction's screen basis in the same frame: forward into the field of
 * view, right along the horizon 90 degrees of azimuth further east, and up the
 * vertical great circle 90 degrees past forward.  Each one is unit length, they
 * are mutually perpendicular for every look altitude in [0, 90], and right is
 * horizontal, which is what keeps the horizon level on the screen. */
static void look_basis(float altitude_degrees, float azimuth_degrees,
                       struct enu *forward, struct enu *right, struct enu *up)
{
    const float altitude_radians = sky_deg_to_rad(altitude_degrees);
    const float azimuth_radians = sky_deg_to_rad(azimuth_degrees);
    const float sin_altitude = sky_sinf(altitude_radians);
    const float cos_altitude = sky_cosf(altitude_radians);
    const float sin_azimuth = sky_sinf(azimuth_radians);
    const float cos_azimuth = sky_cosf(azimuth_radians);

    forward->north = cos_altitude * cos_azimuth;
    forward->east = cos_altitude * sin_azimuth;
    forward->up = sin_altitude;

    right->north = -sin_azimuth;
    right->east = cos_azimuth;
    right->up = 0.0f;

    up->north = -sin_altitude * cos_azimuth;
    up->east = -sin_altitude * sin_azimuth;
    up->up = cos_altitude;
}

void starfield_project(const struct sky_altaz *star,
                       const struct star_view *view, struct star_screen *out)
{
    struct enu star_vector;
    struct enu forward;
    struct enu right;
    struct enu up;
    float forward_component;
    float right_component;
    float up_component;
    float transverse;
    float separation_degrees;
    float tan_half_fov_x;
    float tan_half_fov_y;

    assert(star != NULL);
    assert(view != NULL);
    assert(out != NULL);

    star_unit_vector(star->altitude_degrees, star->azimuth_degrees, &star_vector);
    look_basis(view->altitude_degrees, view->azimuth_degrees, &forward, &right, &up);

    forward_component = enu_dot(&star_vector, &forward);
    right_component = enu_dot(&star_vector, &right);
    up_component = enu_dot(&star_vector, &up);

    /* The transverse magnitude is |star - forward_component * forward|, which on
     * an orthonormal basis with a unit star vector is exactly sin(separation);
     * atan2 of it over the forward component is then the separation itself, valid
     * across the whole 0..180 degree range and free of an acos or of a
     * sqrt(1 - x^2) that loses precision near the poles. */
    transverse = sky_sqrtf(right_component * right_component
                            + up_component * up_component);
    separation_degrees = sky_rad_to_deg(atan2f(transverse, forward_component));

    out->size = STARFIELD_SIZE_MIN;

    if (separation_degrees >= STARFIELD_CULL_DEGREES) {
        out->x = 0.0f;
        out->y = 0.0f;
        out->visible = 0;
        return;
    }
    assert(forward_component > 0.0f);

    tan_half_fov_x = tanf(sky_deg_to_rad(STARFIELD_FOV_X_DEGREES * 0.5f));
    tan_half_fov_y = tanf(sky_deg_to_rad(STARFIELD_FOV_Y_DEGREES * 0.5f));

    out->x = STARFIELD_SCREEN_HALF_WIDTH
             + (right_component / forward_component)
               * (STARFIELD_SCREEN_HALF_WIDTH / tan_half_fov_x);
    /* The vertical term is subtracted: out->y is a screen row, and rows grow
     * downward from row 0 at the top of the screen, so a star above the look
     * direction (a positive up_component) is drawn towards row 0 and one below
     * it towards row 239.  Adding the up component instead would draw the sky
     * mirrored, with the high altitudes at the bottom of the screen. */
    out->y = STARFIELD_SCREEN_HALF_HEIGHT
             - (up_component / forward_component)
               * (STARFIELD_SCREEN_HALF_HEIGHT / tan_half_fov_y);

    /* A NaN comparison is false, so an out-of-range or non-finite coordinate --
     * only reachable from input outside the documented ranges -- lands in the
     * invisible branch rather than being drawn at a garbage pixel. */
    out->visible = (out->x >= 0.0f && out->x <= STARFIELD_SCREEN_MAX_X
                    && out->y >= 0.0f && out->y <= STARFIELD_SCREEN_MAX_Y) ? 1 : 0;
}

float starfield_magnitude_scale(float vmag)
{
    float clamped_vmag;
    float fraction;

    /* Clamp against the packed magnitude range first, so a magnitude outside it
     * takes the size of the end it is past and no extrapolated size leaves the
     * 1..3 px band the header states. */
    clamped_vmag = vmag;
    if (clamped_vmag < STARFIELD_MAG_DIM) {
        clamped_vmag = STARFIELD_MAG_DIM;
    }
    if (clamped_vmag > STARFIELD_MAG_BRIGHT) {
        clamped_vmag = STARFIELD_MAG_BRIGHT;
    }

    /* The walk from one breakpoint to the other as a fraction, which is the one
     * division the map does and is single precision throughout: it is exactly 0 at
     * STARFIELD_MAG_DIM and exactly 1 at STARFIELD_MAG_BRIGHT, because each of
     * those is a float32 number divided by itself, and it cannot round above 1 for
     * a numerator that is not above the denominator.  The size runs down from
     * STARFIELD_SIZE_MAX to STARFIELD_SIZE_MIN over that fraction, so it is
     * non-increasing as vmag increases and hits both size bounds exactly. */
    fraction = (clamped_vmag - STARFIELD_MAG_DIM)
               / (STARFIELD_MAG_BRIGHT - STARFIELD_MAG_DIM);

    return STARFIELD_SIZE_MAX - fraction * (STARFIELD_SIZE_MAX - STARFIELD_SIZE_MIN);
}

void starfield_apply_view(float daz, float dalt, struct star_view *view)
{
    float altitude_degrees;

    assert(view != NULL);

    altitude_degrees = view->altitude_degrees + dalt;
    if (altitude_degrees < 0.0f) {
        altitude_degrees = 0.0f;
    }
    if (altitude_degrees > STARFIELD_RANGE_ALTITUDE_DEGREES) {
        altitude_degrees = STARFIELD_RANGE_ALTITUDE_DEGREES;
    }

    view->azimuth_degrees = skytime_normalize_deg(view->azimuth_degrees + daz);
    view->altitude_degrees = altitude_degrees;
}
