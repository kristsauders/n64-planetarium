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
 * The cached path (starfield_unit_vector, starfield_build_basis and
 * starfield_project_vector) is the same maths split around the trig: the star's
 * unit vector and the look direction's triad are computed once (at startup and
 * once per view), the two half-field tangents are stored in the basis, and the
 * per-star work is then three dot products, a cull on the forward component
 * alone, and the two tangent-plane divisions -- no sine, no tangent, no atan2
 * and no square root per star.  The cull is equivalent because the forward
 * component is cos(separation) on an orthonormal basis with a unit star vector,
 * which is exactly where step 3 culls, once the component is compared against
 * the float32 rounding band of the dot product that builds it (a star aimed at
 * the asymptote never produces an exact 0 there); the divisions use the same
 * float32 expressions, so the two paths report the same star_screen.
 * starfield_project stays the reference the harnesses compare it against.
 *
 * The magnitude layer (starfield_magnitude_scale) is a linear map, not a photometric
 * one: the packed vmag range is clamped onto [STARFIELD_MAG_DIM, STARFIELD_MAG_BRIGHT]
 * and walked as one float32 fraction from one breakpoint to the other, which sizes
 * the brightest star at STARFIELD_SIZE_MAX px and the dimmest packed one at
 * STARFIELD_SIZE_MIN px.  The B-V colour index packed in the fourth field of
 * struct star_entry is not consulted here at all: part 1 sizes dots and does not
 * tint them (PRD "Magnitude mapping").
 *
 * The segment layer (starfield_project_segment_vector and
 * starfield_segment_in_guard_band) is the same cached projection taken twice,
 * once per constellation endpoint, with a whole-segment decision on top
 * (docs/specs/N64P-5-prd.yaml "Whole-segment skipping"): drawable only when
 * both endpoints are in front of the view, above the horizon and inside the
 * guard band the header names, and all four coordinates at 0 otherwise, so a
 * skipped segment never leaves an asymptote-sized coordinate for the rasteriser
 * to turn into fixed point.  The 320x240 screen bounds are not part of that
 * decision -- an endpoint past the edge stays at its projected position and the
 * RDP scissor clips the line -- which is the one thing that separates a segment
 * from a star here.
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

/* The forward-component band starfield_project_vector culls inside.  The
 * forward component is cos(separation), so the 90 degree asymptote sits at
 * forward_component == 0; a star aimed at the asymptote reaches it as a number
 * of the order of the float32 rounding of the three sinf/cosf products and the
 * dot product that built it (a few times 1e-7 at most), never as an exact 0.
 * STARFIELD_CULL_DEGREES on the reference path culls that star because
 * atan2f of the transverse magnitude over such a component is pi/2 there, and
 * this band is the same decision taken on the component itself: inside it the
 * tangent-plane coordinate is at least 1e6 px from the screen centre, so every
 * star it culls is far off the 320x240 screen and the two paths report the same
 * invisible, zeroed record. */
#define STARFIELD_CULL_FORWARD_EPSILON 1e-6f

/* A unit direction in the site's local frame: north, east, up.  It is the
 * struct src/render/starfield.h exposes as struct star_unit_vector; the private
 * name is kept so the maths below reads as it always did, and one struct serves
 * both the internal triad and the public basis, with no cast between them. */
typedef struct star_unit_vector enu;

static float enu_dot(const enu *a, const enu *b)
{
    return a->north * b->north + a->east * b->east + a->up * b->up;
}

void starfield_unit_vector(float altitude_degrees, float azimuth_degrees,
                           struct star_unit_vector *out)
{
    const float altitude_radians = sky_deg_to_rad(altitude_degrees);
    const float azimuth_radians = sky_deg_to_rad(azimuth_degrees);
    const float cos_altitude = sky_cosf(altitude_radians);

    assert(out != NULL);

    /* The unit vector of an alt/az place: the inverse of what src/sky/coords.c
     * builds the alt/az out of, so the frame used here is the frame the star was
     * produced in. */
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
                       enu *forward, enu *right, enu *up)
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
    enu star_vector;
    enu forward;
    enu right;
    enu up;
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

    starfield_unit_vector(star->altitude_degrees, star->azimuth_degrees, &star_vector);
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

void starfield_build_basis(const struct star_view *view, struct star_basis *out)
{
    assert(view != NULL);
    assert(out != NULL);

    look_basis(view->altitude_degrees, view->azimuth_degrees, &out->forward,
               &out->right, &out->up);

    /* The two tangents of the fixed 90 x 67.5 degree view, stated once here
     * rather than per star: they are the same float32 expressions
     * starfield_project evaluates on every call, which is why the cached path
     * and the reference path land on the same pixel. */
    out->tan_half_fov_x = tanf(sky_deg_to_rad(STARFIELD_FOV_X_DEGREES * 0.5f));
    out->tan_half_fov_y = tanf(sky_deg_to_rad(STARFIELD_FOV_Y_DEGREES * 0.5f));
}

void starfield_project_vector(const struct star_unit_vector *vec,
                              const struct star_basis *basis,
                              struct star_screen *out)
{
    float forward_component;
    float right_component;
    float up_component;

    assert(vec != NULL);
    assert(basis != NULL);
    assert(out != NULL);

    forward_component = enu_dot(vec, &basis->forward);
    right_component = enu_dot(vec, &basis->right);
    up_component = enu_dot(vec, &basis->up);

    out->size = STARFIELD_SIZE_MIN;

    /* The cull on the forward component alone: on an orthonormal basis with a
     * unit star vector the forward component is cos(separation), so it is not
     * clearly positive exactly when the separation reaches the 90 degree
     * asymptote starfield_project culls at.  A star on the asymptote or past it
     * has no finite tangent-plane coordinate, so no division is done at all: x
     * and y stay 0 and the record stays finite, exactly as starfield_project
     * leaves it.  The band is the float32 rounding of the dot product that
     * builds the component, which is what makes the two paths agree on the
     * exactly-90 degree cases (STARFIELD_CULL_FORWARD_EPSILON). */
    if (forward_component <= STARFIELD_CULL_FORWARD_EPSILON) {
        out->x = 0.0f;
        out->y = 0.0f;
        out->visible = 0;
        return;
    }

    out->x = STARFIELD_SCREEN_HALF_WIDTH
             + (right_component / forward_component)
               * (STARFIELD_SCREEN_HALF_WIDTH / basis->tan_half_fov_x);
    /* The vertical term is subtracted for the same reason starfield_project
     * subtracts it: screen rows grow downward, so the up component moves a star
     * towards row 0. */
    out->y = STARFIELD_SCREEN_HALF_HEIGHT
             - (up_component / forward_component)
               * (STARFIELD_SCREEN_HALF_HEIGHT / basis->tan_half_fov_y);

    out->visible = (out->x >= 0.0f && out->x <= STARFIELD_SCREEN_MAX_X
                    && out->y >= 0.0f && out->y <= STARFIELD_SCREEN_MAX_Y) ? 1 : 0;
}

/* 1 when the endpoint direction is in front of the look basis: its forward
 * component is clearly positive, which is the one decision
 * starfield_project_vector culls on (STARFIELD_CULL_FORWARD_EPSILON), restated
 * here because a segment needs the cull on its own rather than mixed with the
 * screen bounds the segment rule leaves to the scissor. */
static int endpoint_in_front(const struct star_unit_vector *vec,
                             const struct star_basis *basis)
{
    return enu_dot(vec, &basis->forward) > STARFIELD_CULL_FORWARD_EPSILON;
}

/* 1 when the endpoint direction points above the horizon: struct
 * star_unit_vector's up component is the sine of the altitude in the site
 * frame, so its sign is the sign of the altitude, and > 0 is the same keep rule
 * the star path applies to an alt/az place. */
static int endpoint_above_horizon(const struct star_unit_vector *vec)
{
    return vec->up > 0.0f;
}

int starfield_segment_in_guard_band(const struct star_segment_screen *segment)
{
    assert(segment != NULL);

    /* Four coordinates against four finite bounds: a NaN -- only reachable from
     * input outside the documented ranges -- fails every comparison it touches,
     * so an unusable endpoint is never inside the band. */
    return segment->start_x >= STARFIELD_GUARD_BAND_MIN_X
           && segment->start_x <= STARFIELD_GUARD_BAND_MAX_X
           && segment->start_y >= STARFIELD_GUARD_BAND_MIN_Y
           && segment->start_y <= STARFIELD_GUARD_BAND_MAX_Y
           && segment->end_x >= STARFIELD_GUARD_BAND_MIN_X
           && segment->end_x <= STARFIELD_GUARD_BAND_MAX_X
           && segment->end_y >= STARFIELD_GUARD_BAND_MIN_Y
           && segment->end_y <= STARFIELD_GUARD_BAND_MAX_Y;
}

void starfield_project_segment_vector(const struct star_unit_vector *start,
                                      const struct star_unit_vector *end,
                                      const struct star_basis *basis,
                                      struct star_segment_screen *out)
{
    struct star_screen start_screen;
    struct star_screen end_screen;
    int drawable;

    assert(start != NULL);
    assert(end != NULL);
    assert(basis != NULL);
    assert(out != NULL);

    /* Both endpoints go through the cached per-vector path untouched, so a
     * segment endpoint lands bit for bit on the pixel the same direction is
     * drawn at as a star, and the whole-segment work stays what it is written
     * to be: three dot products, a forward-component cull and two divisions per
     * endpoint, no trig of its own and no second basis maths. */
    starfield_project_vector(start, basis, &start_screen);
    starfield_project_vector(end, basis, &end_screen);

    out->start_x = start_screen.x;
    out->start_y = start_screen.y;
    out->end_x = end_screen.x;
    out->end_y = end_screen.y;

    /* The whole-segment rule, decided per endpoint and combined: in front of the
     * view, above the horizon, and inside the guard band.  starfield_project_vector's
     * visible flag is deliberately not consulted -- it folds the screen bounds into
     * the cull, and a segment keeps an endpoint past the screen bounds so the RDP
     * scissor clips the line at the edge instead of the line disappearing whenever a
     * star of the stick figure nears that edge. */
    drawable = endpoint_in_front(start, basis) && endpoint_in_front(end, basis)
               && endpoint_above_horizon(start) && endpoint_above_horizon(end)
               && starfield_segment_in_guard_band(out);

    if (!drawable) {
        out->start_x = 0.0f;
        out->start_y = 0.0f;
        out->end_x = 0.0f;
        out->end_y = 0.0f;
        out->drawable = 0;
        return;
    }

    out->drawable = 1;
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
