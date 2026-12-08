/* src/render/starfield.c -- the gnomonic projection and the look direction.
 *
 * The whole host-testable render maths of build-order step 3 part 1: one star's
 * alt/az place, the gnomonic view -- fixed 90 x 67.5 degrees until the view's
 * fov_degrees field walks the zoom ladder, the rung-0 default -- and the
 * 320x240 screen.  Plain C99: <stddef.h>, <stdint.h>, <math.h>, <assert.h>,
 * <string.h>, "src/sky/sky.h" and "src/render/starfield.h" only; no libdragon
 * or ROM header, nothing allocated, no status code, and every angle and
 * coordinate is float32 -- the trig goes through the src/sky/coords.c wrappers
 * (sky_sinf, sky_cosf, sky_sqrtf, sky_deg_to_rad, sky_rad_to_deg) and only
 * the tangent-plane maths, the colour-index fit, the fov fallback and the
 * moon phase lit rows reach <math.h> (tanf, atan2f, powf, logf, floorf,
 * isfinite) directly.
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
 * The sidereal rotation (starfield_rotate_around_axis) is the per-frame
 * transform the time-flow ticket turns the precomputed star vectors with
 * (docs/specs/N64P-8-prd.yaml EPIC-2): the Rodrigues rotation of a site-frame
 * unit vector around the north celestial pole axis by an angle, v' = v cos a +
 * (k x v) sin a + k (k.v)(1 - cos a), in float32 and with the trig only through
 * the sky_ wrappers, writing into a caller-provided out so the frozen draw
 * table is never rewritten; the rotated vector is then projected through the
 * cached basis above, so no star position entry point runs per frame while time
 * runs.  The cross product is taken componentwise in the (north, east, up)
 * storage order, which is a left-handed frame, so a positive angle_degrees is
 * the sense the sky actually turns -- stars sweep counterclockwise about the
 * pole as seen facing north -- and the per-frame ticket feeds the positive
 * sidereal angle accrued since the freeze straight in.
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
 *
 * The horizon line (starfield_horizon_line) is the same cached basis read as
 * geometry rather than as a projection: the altitude-0 great circle projects
 * to a straight line, the line is the set of directions whose site-up
 * component -- the site-up direction taken in basis coordinates -- vanishes,
 * and the two endpoints are where that line meets the 320x240 frame
 * (docs/specs/N64P-11-prd.yaml EPIC-1).  A straight-up or straight-down view,
 * a horizon wholly off the screen or endpoints past the guard band report
 * visible 0 with zeroed coordinates, so a near-zenith view never hands the
 * rasteriser a coordinate its fixed point cannot hold.
 *
 * The label layer (starfield_label_anchor and starfield_label_place) is the
 * cached projection taken a step further for the text labels: the anchor of a
 * label is a J2000 place precessed and turned into the same site-frame unit
 * vector a star's or a segment endpoint's vector is, at startup, and each frame
 * it is placed through the same cached basis with the one rule the labels add
 * (docs/specs/N64P-6-prd.yaml EPIC-3): a placement behind the view, off the
 * 320x240 screen or inside the reserved readout rectangle the header names is
 * reported not visible with x and y at 0, so no label is ever drawn over the
 * frame-time readout.
 *
 * The colour layer (starfield_bv_to_rgb) is the Ballesteros 2012 blackbody
 * temperature of a B-V index followed by the Helland 2012 piecewise fit of RGB
 * channels to that temperature (src/render/starfield.h "Colour"), with the
 * channels' spread about their luma widened by STARFIELD_CHROMA_BOOST so the tint
 * survives a CRT-scale dot, and that chroma then placed on the grey level the star
 * would have been drawn at untinted: the tint moves luma between the channels
 * instead of adding it, so the brightness ordering the magnitude layer
 * produced is kept (docs/specs/N64P-10-interview.yaml "luma ordering").  Like the
 * magnitude layer it clamps its input onto the packed range it documents, and it is
 * the only part of this file that reads struct star_entry's fourth field.
 *
 * The luma-order pass (starfield_luma_order_pass) is the guard on top of that colour
 * layer: the tint costs brightness only where a channel had to be clamped at 255, the
 * size of that cost is a property of the colour, and so the ordering the grey ramp
 * gives the stars can survive per-B-V monotonicity and still put a clamped blue-white
 * star under the near-neutral star one step fainter.  The pass walks the draw records
 * from the faintest back to the brightest and pays the dip back out of the brighter
 * record's chroma, never out of its grey (src/render/starfield.h "Cross-colour luma
 * ordering", PRD EPIC-3).
 *
 * The compass and aim helpers (starfield_compass_direction and
 * starfield_view_aim) are the two presentation helpers of the tonight list
 * (docs/specs/N64P-7-prd.yaml EPIC-3), beside starfield_apply_view because both
 * keep the struct star_view ranges and the north-through-east azimuth
 * convention: the eight-point compass name of an azimuth, bucketed at 22.5 +
 * 45*k degrees with no trig, and the clamped, wrapped view an alt/az place
 * aims, through the same clamp and wrap starfield_apply_view uses.
 *
 * The tonight list itself (starfield_tonight_build) is the third presentation
 * helper: the Moon, the five committed planets and the first ten committed star
 * rows gathered at one instant into the fixed 16-slot list, gated uniformly
 * above ten degrees, inserted in descending-altitude order with ties kept in
 * the gathered (table) order, each entry carrying the compass point of its
 * azimuth, and an empty build carrying the deterministic reason the PRD's
 * "never a blank panel" rule asks for (src/render/starfield.h "The tonight
 * list").  No allocation and no runtime magnitude read: the star source is the
 * committed table's own brightest-first order.
 *
 * The twilight ramp (starfield_twilight_rgb) is the background colour the
 * frame loop clears with (docs/specs/N64P-8-prd.yaml EPIC-3): the Sun's
 * geometric altitude walked through five named rung colours -- night pure
 * black, astronomical, nautical, civil and day -- at the four limits
 * src/sky/twilight.c's ladder uses, interpolated piecewise-linearly between
 * rungs and clamped to the night colour below -18 degrees and the day colour
 * at or above -0.8333.  The class decisions and their double thresholds stay
 * in src/sky/twilight.c; this is the colour, not a second ladder.
 *
 * The per-star fade factor (starfield_star_fade) is the other half of that
 * ticket's twilight story: each star fades over its own window of the Sun's
 * altitude, the window mapped linearly onto vmag along the same magnitude
 * axis starfield_magnitude_scale walks, so the faintest packed star (vmag
 * 6.5) fades over [-18, -12] and the brightest (vmag 0) over [-6, -0.8333]
 * and faint stars vanish first; the factor is 1 below the window, 0 above
 * it, linear 1 to 0 inside, clamped onto [0, 1] with a NaN altitude landing
 * on the undimmed side (src/render/starfield.h "The per-star fade factor").
 */

#include <stddef.h>
#include <stdint.h>
#include <math.h>
#include <assert.h>
#include <string.h>

#include "src/sky/sky.h"
#include "src/render/starfield.h"

/* The view's field of view (src/render/starfield.h "Projection and view", PRD
 * "Gnomonic projection" and docs/specs/N64P-12-prd.yaml EPIC-1): the rung-0
 * default a struct star_view's fov_degrees falls back to when it is zero or
 * non-finite -- 90 degrees across, 67.5 degrees up, on the N64's 320x240
 * screen -- and the ratio the vertical field takes of the horizontal one at
 * every rung of the zoom ladder, 0.75, which is what the rung-0 pair states
 * and what keeps the 4:3 screen's shape at every zoom.  float32 literals:
 * these are angles, so they follow docs/ACCURACY.md's float32 rule rather
 * than staying double. */
#define STARFIELD_FOV_X_DEGREES 90.0f
#define STARFIELD_FOV_Y_DEGREES 67.5f
#define STARFIELD_FOV_Y_RATIO (STARFIELD_FOV_Y_DEGREES / STARFIELD_FOV_X_DEGREES)
#define STARFIELD_SCREEN_WIDTH 320.0f
#define STARFIELD_SCREEN_HEIGHT 240.0f
#define STARFIELD_SCREEN_HALF_WIDTH (STARFIELD_SCREEN_WIDTH * 0.5f)
#define STARFIELD_SCREEN_HALF_HEIGHT (STARFIELD_SCREEN_HEIGHT * 0.5f)

/* The zoom ladder of docs/specs/N64P-12-prd.yaml EPIC-1: the five horizontal
 * fields of view the view steps through, rung 0 -- STARFIELD_FOV_X_DEGREES,
 * the rung-0 default the projection path falls back to -- down to the narrow
 * 10-degree rung, with the vertical field 0.75x the horizontal at every rung
 * (STARFIELD_FOV_Y_RATIO), the 4:3 ratio of the 320x240 screen.  The table is
 * the one place the ladder is stated: starfield_fov_degrees answers a rung,
 * starfield_zoom steps a view through it and starfield_pan_scale turns a
 * field into the pan-rate factor, so no caller restates the rungs.  float32
 * literals, as every number here. */
static const float starfield_zoom_ladder[STARFIELD_ZOOM_STEP_COUNT] = {
    STARFIELD_FOV_X_DEGREES, 60.0f, 40.0f, 25.0f, 10.0f,
};

/* The rung a view's fov_degrees sits at: the ladder rung nearest the field,
 * with a zero or non-finite field -- the zero-initialised case of a caller
 * that does not set it -- at rung 0, the same fallback the projection path
 * takes (effective_fov_degrees).  A field on the ladder compares exactly; the
 * nearest-rung rule only matters for a field no caller on the ladder ever
 * writes. */
static int starfield_view_rung(const struct star_view *view)
{
    float fov_degrees;
    int rung;
    int best;
    float best_distance;

    fov_degrees = view->fov_degrees;
    if (!isfinite(fov_degrees) || fov_degrees <= 0.0f) {
        return 0;
    }

    best = 0;
    best_distance = fabsf(fov_degrees - starfield_zoom_ladder[0]);
    for (rung = 1; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        float distance = fabsf(fov_degrees - starfield_zoom_ladder[rung]);
        if (distance < best_distance) {
            best_distance = distance;
            best = rung;
        }
    }
    return best;
}

float starfield_fov_degrees(int step)
{
    if (step < 0) {
        step = 0;
    } else if (step >= STARFIELD_ZOOM_STEP_COUNT) {
        step = STARFIELD_ZOOM_STEP_COUNT - 1;
    }
    return starfield_zoom_ladder[step];
}

int starfield_zoom(struct star_view *view, int delta_steps)
{
    int rung;
    int target;

    assert(view != NULL);

    /* The step saturates before it is added: a delta past the ladder's span
     * lands on the end it steps past from any rung, and clamping first keeps
     * the sum inside the int range on every target (the console build has no
     * wider integer to fall back on). */
    if (delta_steps > STARFIELD_ZOOM_STEP_COUNT - 1) {
        delta_steps = STARFIELD_ZOOM_STEP_COUNT - 1;
    } else if (delta_steps < -(STARFIELD_ZOOM_STEP_COUNT - 1)) {
        delta_steps = -(STARFIELD_ZOOM_STEP_COUNT - 1);
    }

    rung = starfield_view_rung(view);
    target = rung + delta_steps;
    if (target < 0) {
        target = 0;
    } else if (target > STARFIELD_ZOOM_STEP_COUNT - 1) {
        target = STARFIELD_ZOOM_STEP_COUNT - 1;
    }

    /* The rung was already at an end: the clamp kept the step from moving it,
     * so the view is left untouched and the caller skips its cache rebuild. */
    if (target == rung) {
        return 0;
    }
    view->fov_degrees = starfield_zoom_ladder[target];
    return 1;
}

float starfield_pan_scale(float fov_degrees)
{
    return fov_degrees / STARFIELD_FOV_X_DEGREES;
}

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

/* The near-zero band the horizon line (starfield_horizon_line) reads the
 * site-up direction's basis coordinates against.  The band is the same
 * order as STARFIELD_CULL_FORWARD_EPSILON -- a few times the float32
 * rounding of the dot products that build the components -- and it decides
 * two things: a view whose site-up direction has no forward and no up
 * component (straight up or straight down, where the horizon equation has
 * no solution at all) reports no line, and a site-up direction with a near
 * zero right component takes the two x-edge intersections directly, the
 * level-line path the basis' horizontal right vector makes the normal case
 * rather than the exception.  A view the band could misjudge is one within
 * a hair of the zenith or nadir, whose horizon line sits hundreds of
 * thousands of pixels off the screen and is rejected by the guard band
 * either way, so the band moves no verdict but the degenerate one. */
#define STARFIELD_HORIZON_EPSILON 1e-6f

/* The packed B-V colour range starfield_bv_to_rgb clamps against (the header's
 * "RANGE B-V colour index").  stars.bin holds BSC5's B-V values for the packed
 * stars, which span -0.28 .. 3.86, and the float32 NaN sentinel of a blank one;
 * these two ends bracket that span on float32 values the fits are comfortable
 * with.  STARFIELD_BV_MIN is also the guard against the singularity of the
 * Ballesteros formula: its nearer denominator reaches 0 at bv = -0.67, so a
 * lower clamp would let a colour index walk into a division by zero. */
#define STARFIELD_BV_MIN (-0.4f)
#define STARFIELD_BV_MAX 4.0f

/* The bit fields of an IEEE-754 binary32, which is what a float32 is on the N64 and
 * on every host gate here: the exponent field with the sign masked off, and the
 * mantissa field.  A NaN is the exponent all ones with a non-zero mantissa; infinity
 * is the same exponent with a zero mantissa.  starfield_bv_to_rgb's NaN test reads
 * these masks off a copy of the sentinel's bits rather than comparing the value with
 * itself, because the console build compiles this file with -ffast-math (rom/Makefile
 * documents n64.mk's flags), whose -ffinite-math-only tells the compiler that no NaN
 * exists at all -- a self-comparison is then answered "no" and the sentinel runs the
 * fits, which is what makes the blank-B-V stars of the packed catalog crash the ROM
 * instead of drawing untinted.  Integer masks on a copied bit pattern are not
 * something -ffast-math rewrites. */
#define STARFIELD_FLOAT32_EXPONENT_BITS 0x7f800000u
#define STARFIELD_FLOAT32_MANTISSA_BITS 0x007fffffu

/* Ballesteros 2012's blackbody temperature of a B-V colour index, in kelvins
 * (src/render/starfield.h "Colour" item 1): two reciprocal linear terms in the
 * index, scaled to kelvins.  float32 literals, as every number here. */
#define STARFIELD_BV_TEMP_SCALE 4600.0f
#define STARFIELD_BV_TEMP_FACTOR 0.92f
#define STARFIELD_BV_TEMP_OFFSET_NEAR 1.7f
#define STARFIELD_BV_TEMP_OFFSET_FAR 0.62f

/* Helland 2012's piecewise RGB fit (src/render/starfield.h "Colour" item 2),
 * written on units of 100 K -- the fit's own variable is the temperature divided
 * by 100, and every breakpoint and shift below is on that scale.  The two
 * breakpoints split the fit into its warm branch (STARFIELD_HELLAND_SPLIT, at
 * 6600 K) and its cool branch, with STARFIELD_HELLAND_BLUE_ZERO the point below
 * which the fit gives no blue light at all.
 *
 * The fit is a fit: its constants are quoted as the reference implementation
 * states them, they are not derived here, and their accuracy is that of a
 * blackbody approximation of a stellar photosphere.  The hue-order and
 * near-neutral-property checks of the host render harness (tests/c/render_main.c)
 * are what hold it up, rather than a claim about any individual constant. */
#define STARFIELD_BV_TEMP_UNITS 100.0f
#define STARFIELD_HELLAND_SPLIT 66.0f
#define STARFIELD_HELLAND_BLUE_ZERO 19.0f
#define STARFIELD_HELLAND_RED_WARM 329.698727446f
#define STARFIELD_HELLAND_RED_WARM_EXPONENT (-0.1332047592f)
#define STARFIELD_HELLAND_GREEN_COOL 99.4708025861f
#define STARFIELD_HELLAND_GREEN_COOL_OFFSET 161.1195681661f
#define STARFIELD_HELLAND_GREEN_WARM 288.1221695283f
#define STARFIELD_HELLAND_GREEN_WARM_EXPONENT (-0.0755148492f)
#define STARFIELD_HELLAND_BLUE_COOL 138.5177312231f
#define STARFIELD_HELLAND_BLUE_COOL_OFFSET 305.0447927307f
#define STARFIELD_HELLAND_BLUE_SHIFT 10.0f
#define STARFIELD_HELLAND_TEMP_SHIFT 60.0f

/* The channel bounds of the 8-bit triple starfield_bv_to_rgb writes (the
 * header's "RANGE grey level"), and the grey level it is stated on. */
#define STARFIELD_CHANNEL_MIN 0.0f
#define STARFIELD_CHANNEL_MAX 255.0f

/* The saturation of the tint: how much wider the fit's channels are drawn
 * about their luma than the fit itself gives them, so the colour survives a
 * dot a few pixels across on a CRT.  STARFIELD_CHROMA_BOOST is what this layer
 * applies, and the two limits are the extremes of the strength it documents and
 * asserts its boost sits inside (docs/specs/N64P-10-prd.yaml US-1): the lower is
 * the fit's own colour with no tint, the upper the widest tint this layer draws
 * before the grey level it is drawn at caps it. */
#define STARFIELD_CHROMA_BOOST 1.5f
#define STARFIELD_CHROMA_BOOST_MIN 1.0f
#define STARFIELD_CHROMA_BOOST_MAX 1.5f

/* The Rec. 601 luma weights -- the same weights tools/check_screenshot.py compares a
 * screenshot on -- and the half added to a non-negative channel to round it to
 * the nearest 8-bit value. */
#define STARFIELD_REC601_LUMA_RED 0.299f
#define STARFIELD_REC601_LUMA_GREEN 0.587f
#define STARFIELD_REC601_LUMA_BLUE 0.114f
#define STARFIELD_ROUND_HALF 0.5f

/* The luma-order pass (starfield_luma_order_pass): the factor each extra repair step
 * shrinks the chroma scale by, and how many repair steps the pass spends before it
 * accepts the untinted grey.  Halving is exact in binary floating point, so the repair
 * ladder is the same ladder in the host tests' double reference and in the float32 of
 * this file, and nine of them are enough to reach that grey: halving a channel's
 * deviation from grey nine times leaves at most 255 / 512 of it, which is under the
 * half a unit the byte rounding of a channel swallows, so the last rung of the ladder
 * is the untinted colour itself. */
#define STARFIELD_LUMA_ORDER_SCALE_STEP 0.5f
#define STARFIELD_LUMA_ORDER_SCALE_STEPS 9

/* BEGIN GENERATED STAR NAME TABLE */
/* The 25 committed bright-star name rows of docs/specs/N64P-6-prd.yaml
 * US-3, generated by tools/generate_star_names.py from data/bsc5.dat.gz
 * through src/skymodel/catalog.py: every HR resolves by catalog lookup, every
 * row carries a curated proper name, and the J2000 RA hours and Dec degrees
 * are the catalog record's own rounded to the nearest float32 (nine
 * significant digits, so each literal reads back bit for bit).  Ordered by
 * (vmag, hr), the total order the packed catalog commits.  Every row is
 * inside the packer's 6.5 magnitude cut, so every named star is in
 * stars.bin and drawn.  Do not edit this block by hand: rerun the
 * generator. */
const struct star_name_entry
starfield_star_names[STARFIELD_STAR_NAME_COUNT] = {
    { 2491, "Sirius", 6.7524724f, -16.7161102f },
    { 2326, "Canopus", 6.39919424f, -52.6958351f },
    { 5340, "Arcturus", 14.2610273f, 19.1825008f },
    { 5459, "Rigil Kentaurus", 14.6599722f, -60.8352776f },
    { 7001, "Vega", 18.6156387f, 38.7836113f },
    { 1708, "Capella", 5.27816677f, 45.9980545f },
    { 1713, "Rigel", 5.24230576f, -8.20166683f },
    { 2943, "Procyon", 7.65502787f, 5.2249999f },
    { 472, "Achernar", 1.62858331f, -57.2366676f },
    { 2061, "Betelgeuse", 5.91952801f, 7.40694427f },
    { 5267, "Hadar", 14.0637226f, -60.3730545f },
    { 7557, "Altair", 19.8463898f, 8.86833286f },
    { 1457, "Aldebaran", 4.59866667f, 16.5091667f },
    { 6134, "Antares", 16.4901104f, -26.4319439f },
    { 5056, "Spica", 13.4198885f, -11.1613894f },
    { 2990, "Pollux", 7.75524998f, 28.0261116f },
    { 8728, "Fomalhaut", 22.9608612f, -29.6222229f },
    { 4853, "Mimosa", 12.7953329f, -59.6886101f },
    { 7924, "Deneb", 20.690527f, 45.2802773f },
    { 4730, "Acrux", 12.443306f, -63.0991669f },
    { 3982, "Regulus", 10.1395273f, 11.9672222f },
    { 6527, "Shaula", 17.5601387f, -37.1038895f },
    { 4905, "Alkaid", 12.9004726f, 55.9597206f },
    { 1017, "Mirfak", 3.40538883f, 49.8611107f },
    { 424, "Polaris", 2.53019452f, 89.2641678f },
};
/* END GENERATED STAR NAME TABLE */

/* BEGIN GENERATED CONSTELLATION NAME TABLE */
/* The 88 committed constellation full-name rows of
 * docs/specs/N64P-6-prd.yaml US-4, generated by
 * tools/generate_constellation_names.py from
 * data/constellations/constellations.lines.json: one row per distinct
 * feature id in the file -- where an id is carried by more than one
 * feature, the file's Serpens head and tail groups, every committed
 * endpoint direction of all of them is averaged into that id's one
 * anchor.  Each anchor is the normalised spherical mean of those
 * directions, written as the nearest float32 right ascension in hours
 * [0, 24) and declination in degrees [-90, +90] (nine significant
 * digits, so each literal reads back bit for bit); the full names are
 * the generator's curated mapping and the ids are the file's own, in
 * first-appearance order.  Do not edit this block by hand: rerun the
 * generator. */
const struct constellation_name_entry
starfield_constellation_names[STARFIELD_CONSTELLATION_NAME_COUNT] = {
    { "And", "Andromeda", 0.515390873f, 38.671917f },
    { "Ant", "Antlia", 10.295784f, -35.0519867f },
    { "Aps", "Apus", 16.1320782f, -78.7565002f },
    { "Aqr", "Aquarius", 22.3809776f, -7.35894346f },
    { "Aql", "Aquila", 19.650507f, 5.03733826f },
    { "Ara", "Ara", 17.2455997f, -55.8767776f },
    { "Ari", "Aries", 2.17981076f, 22.8060913f },
    { "Aur", "Auriga", 5.44780922f, 42.1110573f },
    { "Boo", "Bootes", 14.4428167f, 32.8966827f },
    { "Cae", "Caelum", 4.75063133f, -39.9019394f },
    { "Cam", "Camelopardalis", 4.78303003f, 66.2490768f },
    { "Cnc", "Cancer", 8.70413113f, 17.9538231f },
    { "CVn", "Canes Venatici", 12.7520304f, 39.8694496f },
    { "CMa", "Canis Major", 6.91168451f, -21.9121323f },
    { "CMi", "Canis Minor", 7.55409431f, 6.75950289f },
    { "Cap", "Capricornus", 20.9442291f, -18.2624588f },
    { "Car", "Carina", 9.47276688f, -61.316658f },
    { "Cas", "Cassiopeia", 0.989826202f, 60.3625717f },
    { "Cen", "Centaurus", 13.3904095f, -49.6719437f },
    { "Cep", "Cepheus", 21.8419323f, 64.6040192f },
    { "Cet", "Cetus", 2.09303069f, -2.6007278f },
    { "Cha", "Chamaeleon", 10.7069597f, -79.3547668f },
    { "Cir", "Circinus", 15.1564312f, -61.1016121f },
    { "Col", "Columba", 5.87178135f, -36.2885208f },
    { "Com", "Coma Berenices", 12.9445524f, 24.6506672f },
    { "CrA", "Corona Australis", 19.0023842f, -40.0061226f },
    { "CrB", "Corona Borealis", 15.7312822f, 28.0705853f },
    { "Crv", "Corvus", 12.3031788f, -21.2571907f },
    { "Crt", "Crater", 11.4333153f, -16.4863949f },
    { "Cru", "Crux", 12.5027103f, -59.6950455f },
    { "Cyg", "Cygnus", 20.1775227f, 40.6832771f },
    { "Del", "Delphinus", 20.660862f, 14.6034975f },
    { "Dor", "Dorado", 5.08038473f, -59.4067726f },
    { "Dra", "Draco", 17.0918903f, 66.4656754f },
    { "Equ", "Equuleus", 21.2259598f, 8.46298695f },
    { "Eri", "Eridanus", 3.56450844f, -26.4452763f },
    { "For", "Fornax", 2.69774389f, -30.4193687f },
    { "Gem", "Gemini", 7.0609355f, 23.0407486f },
    { "Gru", "Grus", 22.4388542f, -45.140995f },
    { "Her", "Hercules", 16.9848022f, 32.7872467f },
    { "Hor", "Horologium", 3.09234524f, -54.3480263f },
    { "Hya", "Hydra", 10.1713381f, -10.2203302f },
    { "Hyi", "Hydrus", 2.22854686f, -70.0674133f },
    { "Ind", "Indus", 21.0080509f, -52.4500275f },
    { "Lac", "Lacerta", 22.4342308f, 46.1953545f },
    { "Leo", "Leo", 10.4837255f, 18.786438f },
    { "LMi", "Leo Minor", 10.2702227f, 35.4184494f },
    { "Lep", "Lepus", 5.54246235f, -17.2848034f },
    { "Lib", "Libra", 15.3065662f, -19.3399124f },
    { "Lup", "Lupus", 15.4796677f, -41.4351387f },
    { "Lyn", "Lynx", 8.30637741f, 47.2474937f },
    { "Lyr", "Lyra", 18.7923641f, 36.7817116f },
    { "Men", "Mensa", 5.39474249f, -74.4595032f },
    { "Mic", "Microscopium", 21.0241909f, -36.1734047f },
    { "Mon", "Monoceros", 6.93658781f, -0.26384145f },
    { "Mus", "Musca", 12.5001812f, -69.3448486f },
    { "Nor", "Norma", 16.2086887f, -47.4803696f },
    { "Oct", "Octans", 19.7021389f, -85.1359482f },
    { "Oph", "Ophiuchus", 16.9999142f, -8.04021454f },
    { "Ori", "Orion", 5.44368172f, 6.50973845f },
    { "Pav", "Pavo", 19.5702705f, -66.259079f },
    { "Peg", "Pegasus", 22.7695713f, 21.1001472f },
    { "Per", "Perseus", 3.38675928f, 45.2845154f },
    { "Phe", "Phoenix", 0.906557024f, -46.6543465f },
    { "Pic", "Pictor", 6.08974838f, -56.5738029f },
    { "Psc", "Pisces", 0.55982846f, 9.86082554f },
    { "PsA", "Piscis Austrinus", 22.4512386f, -31.3021126f },
    { "Pup", "Puppis", 7.71795368f, -31.0929432f },
    { "Pyx", "Pyxis", 8.58891487f, -34.1331215f },
    { "Ret", "Reticulum", 4.10283995f, -62.1251068f },
    { "Sge", "Sagitta", 19.7818336f, 18.4173412f },
    { "Sgr", "Sagittarius", 18.9866524f, -27.8235741f },
    { "Sco", "Scorpius", 16.7510777f, -32.9337044f },
    { "Scl", "Sculptor", 23.9247723f, -32.3246346f },
    { "Sct", "Scutum", 18.6310196f, -8.9731493f },
    { "Ser", "Serpens", 16.6991463f, 3.80938721f },
    { "Sex", "Sextans", 10.2518349f, -2.96885443f },
    { "Tau", "Taurus", 4.24166393f, 14.3026638f },
    { "Tel", "Telescopium", 18.3703003f, -47.0147896f },
    { "Tri", "Triangulum", 2.04997444f, 32.0251961f },
    { "TrA", "Triangulum Australe", 16.1941395f, -67.8084717f },
    { "Tuc", "Tucana", 23.2798557f, -63.0985756f },
    { "UMa", "Ursa Major", 10.9957047f, 53.1209106f },
    { "UMi", "Ursa Minor", 15.758934f, 79.7391968f },
    { "Vel", "Vela", 9.49407101f, -48.9836617f },
    { "Vir", "Virgo", 13.2253962f, -0.822404563f },
    { "Vol", "Volans", 8.20836735f, -68.1340942f },
    { "Vul", "Vulpecula", 19.7780151f, 25.2398586f },
};
/* END GENERATED CONSTELLATION NAME TABLE */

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

/* The horizontal field of view a view projects with: its own fov_degrees when
 * that is a usable angle, and the rung-0 default STARFIELD_FOV_X_DEGREES when
 * it is zero or non-finite -- the zero-initialised case of a caller that does
 * not set the field -- so such a view keeps the fixed 90 x 67.5 degree view
 * (docs/specs/N64P-12-prd.yaml EPIC-1).  The vertical field is 0.75x this at
 * every rung (STARFIELD_FOV_Y_RATIO), which the two callers that build
 * half-field tangents fold in beside it. */
static float effective_fov_degrees(float fov_degrees)
{
    if (!isfinite(fov_degrees) || fov_degrees <= 0.0f) {
        return STARFIELD_FOV_X_DEGREES;
    }
    return fov_degrees;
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
    float fov_degrees;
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

    /* The two half-field tangents of the view's own field of view: the
     * horizontal fov_degrees -- zero or non-finite falling back to the rung-0
     * default -- and 0.75x it vertically, the 4:3 ratio at every rung.  These
     * are the same float32 expressions starfield_build_basis stores once per
     * view, which is why the cached path and the reference path land on the
     * same pixel. */
    fov_degrees = effective_fov_degrees(view->fov_degrees);
    tan_half_fov_x = tanf(sky_deg_to_rad(fov_degrees * 0.5f));
    tan_half_fov_y = tanf(sky_deg_to_rad(fov_degrees * STARFIELD_FOV_Y_RATIO * 0.5f));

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
    float fov_degrees;

    assert(view != NULL);
    assert(out != NULL);

    look_basis(view->altitude_degrees, view->azimuth_degrees, &out->forward,
               &out->right, &out->up);

    /* The two tangents of the view's half fields of view, stated once here
     * rather than per star: they are the same float32 expressions
     * starfield_project evaluates on every call, which is why the cached path
     * and the reference path land on the same pixel.  The horizontal field is
     * the view's own fov_degrees -- zero or non-finite falling back to the
     * rung-0 default -- and the vertical is 0.75x it, the 4:3 ratio at every
     * rung of the zoom ladder. */
    fov_degrees = effective_fov_degrees(view->fov_degrees);
    out->tan_half_fov_x = tanf(sky_deg_to_rad(fov_degrees * 0.5f));
    out->tan_half_fov_y = tanf(sky_deg_to_rad(fov_degrees * STARFIELD_FOV_Y_RATIO * 0.5f));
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

/* ---------------------------------------------------------------------------
 * The altitude-0 horizon line (src/render/starfield.h "The altitude-0
 * horizon line", docs/specs/N64P-11-prd.yaml EPIC-1).
 * ------------------------------------------------------------------------- */

/* 1 when a coordinate lies inside the guard band the header names.  The
 * comparisons are written so a NaN or an infinity fails them -- an unusable
 * endpoint is never inside the band, the arrangement starfield_segment_in_guard_band
 * keeps -- and so the band check doubles as the finiteness check that keeps
 * a NaN or an infinity out of the record this function writes. */
static int horizon_coord_in_guard_band_x(float x)
{
    return x >= STARFIELD_GUARD_BAND_MIN_X && x <= STARFIELD_GUARD_BAND_MAX_X;
}

static int horizon_coord_in_guard_band_y(float y)
{
    return y >= STARFIELD_GUARD_BAND_MIN_Y && y <= STARFIELD_GUARD_BAND_MAX_Y;
}

/* The band two candidate intersections may differ by and still be the same
 * point: a line through a frame corner meets two edges at that corner, and
 * the two edge equations reach it by different divisions, so the same corner
 * can arrive as two float32 numbers a rounding apart.  A point within this
 * band of one already kept is that point, not a second endpoint; two truly
 * distinct intersections of one line are farther apart than this unless the
 * line clips a sub-thousandth-of-a-pixel corner, which is not a drawable
 * segment anyway. */
#define STARFIELD_HORIZON_DEDUPLICATE_PX 0.001f

/* Adds one candidate intersection to the kept list held in kept_x/kept_y and
 * returns the new count.  A candidate outside the 0..320 x 0..240 frame is
 * dropped (the comparisons are written so a NaN or an infinity fails them),
 * as is a candidate within STARFIELD_HORIZON_DEDUPLICATE_PX of one already
 * kept, and the list is capped at two entries, so it never holds more than
 * the two endpoints of the clipped line and a corner met through two edges
 * is never counted twice. */
static int horizon_keep_point(float x, float y, float *kept_x, float *kept_y,
                              int kept)
{
    int i;

    if (kept >= 2) {
        return kept;
    }
    if (!(x >= 0.0f && x <= STARFIELD_SCREEN_WIDTH
          && y >= 0.0f && y <= STARFIELD_SCREEN_HEIGHT)) {
        return kept;
    }
    for (i = 0; i < kept; i++) {
        if (fabsf(x - kept_x[i]) <= STARFIELD_HORIZON_DEDUPLICATE_PX
            && fabsf(y - kept_y[i]) <= STARFIELD_HORIZON_DEDUPLICATE_PX) {
            return kept;
        }
    }
    kept_x[kept] = x;
    kept_y[kept] = y;
    return kept + 1;
}

void starfield_horizon_line(const struct star_basis *basis,
                            struct star_horizon *out)
{
    struct star_unit_vector site_up;
    float su_f;
    float su_r;
    float su_u;
    float kx;
    float ky;
    float k0;
    float y_at_left;
    float y_at_right;
    float x_at_top;
    float x_at_bottom;
    float kept_x[2];
    float kept_y[2];
    int kept;

    assert(basis != NULL);
    assert(out != NULL);

    /* The not-visible record first, so every early return below leaves the
     * zeroed coordinates the contract states and no path can leave a stale
     * or uninitialised value in out. */
    out->x0 = 0.0f;
    out->y0 = 0.0f;
    out->x1 = 0.0f;
    out->y1 = 0.0f;
    out->visible = 0;

    /* The site-up direction -- altitude 90 -- reconstructed the same way the
     * stars' vectors are built, and taken in the basis' coordinates:
     * (su_f, su_r, su_u) = (dot(up, forward), dot(up, right), dot(up, up)).
     * A direction d = a*forward + b*right + c*up lies on the horizon exactly
     * when its site-up component vanishes, which on this basis is
     * a*su_f + b*su_r + c*su_u = 0. */
    starfield_unit_vector(90.0f, 0.0f, &site_up);
    su_f = enu_dot(&site_up, &basis->forward);
    su_r = enu_dot(&site_up, &basis->right);
    su_u = enu_dot(&site_up, &basis->up);

    /* Straight up or straight down: the site-up direction is the view axis
     * itself (or its negative), so su_f is +/-1 and the other two components
     * are the float32 rounding of zero.  The horizon equation then reads
     * +/-1 = 0, which has no solution -- the horizon sits on the 90 degree
     * asymptote and has no finite image -- so the view reports no line. */
    if (fabsf(su_r) <= STARFIELD_HORIZON_EPSILON
        && fabsf(su_u) <= STARFIELD_HORIZON_EPSILON) {
        return;
    }

    /* The horizon line in the screen space starfield_project_vector produces.
     * A direction with a positive forward component a lands at
     * x = 160 + (b/a) * (160 / tan_half_fov_x) and
     * y = 120 - (c/a) * (120 / tan_half_fov_y), so dividing the horizon
     * equation by a and substituting those two ratios gives the straight
     * line kx*x + ky*y + k0 = 0 below: the gnomonic image of a great
     * circle is a straight line, and this is it, in the same pixel space
     * the stars land in. */
    kx = su_r * basis->tan_half_fov_x / STARFIELD_SCREEN_HALF_WIDTH;
    ky = -su_u * basis->tan_half_fov_y / STARFIELD_SCREEN_HALF_HEIGHT;
    k0 = su_f
         - STARFIELD_SCREEN_HALF_WIDTH * kx
         - STARFIELD_SCREEN_HALF_HEIGHT * ky;

    if (fabsf(su_r) <= STARFIELD_HORIZON_EPSILON) {
        /* su_r near zero -- the normal case, since the basis' right vector
         * is horizontal by construction: solve y at each x edge directly,
         * the two x-edge intersections the line meets (or fails to meet)
         * the frame borders at.  ky cannot be zero here: the degenerate
         * view returned above, and any view with |su_u| above the band has
         * a ky above the band's own scaling, so the divisions are finite. */
        y_at_left = -k0 / ky;
        y_at_right = -(k0 + kx * STARFIELD_SCREEN_WIDTH) / ky;

        /* The guard band first: a near-zenith view puts the line's row far
         * past STARFIELD_GUARD_BAND_MAX_Y, and a row that far out must be
         * rejected here rather than clipped, because the fixed-point
         * conversion the draw stage runs cannot hold it. */
        if (!horizon_coord_in_guard_band_y(y_at_left)
            || !horizon_coord_in_guard_band_y(y_at_right)) {
            return;
        }

        /* Keep the intersections that lie inside the frame; a line that
         * meets fewer than two of them leaves the horizon wholly off the
         * screen and reports no line. */
        kept = (y_at_left >= 0.0f && y_at_left <= STARFIELD_SCREEN_HEIGHT)
               + (y_at_right >= 0.0f && y_at_right <= STARFIELD_SCREEN_HEIGHT);
        if (kept < 2) {
            return;
        }

        out->x0 = 0.0f;
        out->y0 = y_at_left;
        out->x1 = STARFIELD_SCREEN_WIDTH;
        out->y1 = y_at_right;
        out->visible = 1;
        return;
    }

    /* The general line: solve y at each x edge and x at each y edge, keeping
     * the intersections that lie inside the frame.  An edge the line is
     * parallel to contributes nothing (its coordinate's coefficient is
     * inside the near-zero band), and horizon_keep_point holds at most the
     * two distinct endpoints of the clipped line -- a line through a frame
     * corner meets two edges at that one corner and is counted once, so no
     * endpoint slot is ever overwritten by a duplicate.  Kept endpoints are
     * inside the frame and so inside the guard band by construction; the
     * band check runs on them anyway so the record can never carry a
     * coordinate the draw stage must not convert to fixed point. */
    kept_x[0] = 0.0f;
    kept_x[1] = 0.0f;
    kept_y[0] = 0.0f;
    kept_y[1] = 0.0f;
    kept = 0;
    if (fabsf(ky) > STARFIELD_HORIZON_EPSILON) {
        y_at_left = -k0 / ky;
        kept = horizon_keep_point(0.0f, y_at_left, kept_x, kept_y, kept);
        y_at_right = -(k0 + kx * STARFIELD_SCREEN_WIDTH) / ky;
        kept = horizon_keep_point(STARFIELD_SCREEN_WIDTH, y_at_right,
                                  kept_x, kept_y, kept);
    }
    if (fabsf(kx) > STARFIELD_HORIZON_EPSILON) {
        x_at_top = -k0 / kx;
        kept = horizon_keep_point(x_at_top, 0.0f, kept_x, kept_y, kept);
        x_at_bottom = -(k0 + ky * STARFIELD_SCREEN_HEIGHT) / kx;
        kept = horizon_keep_point(x_at_bottom, STARFIELD_SCREEN_HEIGHT,
                                  kept_x, kept_y, kept);
    }

    if (kept < 2) {
        return;
    }

    if (!horizon_coord_in_guard_band_x(kept_x[0])
        || !horizon_coord_in_guard_band_x(kept_x[1])
        || !horizon_coord_in_guard_band_y(kept_y[0])
        || !horizon_coord_in_guard_band_y(kept_y[1])) {
        return;
    }

    out->x0 = kept_x[0];
    out->y0 = kept_y[0];
    out->x1 = kept_x[1];
    out->y1 = kept_y[1];
    out->visible = 1;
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

/* 1 when the projected position lies inside the reserved readout rectangle the
 * header names (x < STARFIELD_LABEL_RESERVED_MAX_X and
 * y < STARFIELD_LABEL_RESERVED_MAX_Y): the band of the screen the frame-time
 * readout owns, so a label whose anchor lands there is skipped instead of
 * drawn over the readout.  The bounds are the header's, not restated here. */
static int label_in_reserved_rectangle(float x, float y)
{
    return x < STARFIELD_LABEL_RESERVED_MAX_X
           && y < STARFIELD_LABEL_RESERVED_MAX_Y;
}

void starfield_label_anchor(float ra_hours, float dec_degrees,
                            const struct sky_time *time,
                            struct star_unit_vector *out)
{
    struct sky_radec of_date;
    struct sky_altaz horizon;

    assert(time != NULL);
    assert(out != NULL);

    /* The same three steps rom/main.c's endpoint_precompute runs per
     * constellation endpoint: the one precession from J2000 to the equator and
     * equinox of the date, the one horizon conversion at the fixed Beacon
     * site, and the site-frame unit vector of the horizon place -- the frame
     * the stars and the segment endpoints are held in, so a label anchor and
     * the star or figure it names land in one and the same frame. */
    sky_precess(ra_hours, dec_degrees, time, &of_date);
    horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                        time, &SKY_OBSERVER_BEACON);
    starfield_unit_vector(horizon.altitude_degrees, horizon.azimuth_degrees,
                          out);
}

void starfield_label_place(const struct star_unit_vector *anchor,
                           const struct star_basis *basis,
                           struct star_screen *out)
{
    assert(anchor != NULL);
    assert(basis != NULL);
    assert(out != NULL);

    /* The projection itself is starfield_project_vector's, untouched: a label
     * anchor lands bit for bit where a star of the same direction is drawn,
     * through the same three dot products, forward-component cull and two
     * tangent-plane divisions, and a behind-view anchor is culled there
     * exactly as a star past the asymptote is. */
    starfield_project_vector(anchor, basis, out);

    /* The one rule the labels add: the reserved readout rectangle.  A star at
     * (60, 20) is drawn there; a label there would sit on the frame-time
     * readout, so its placement is skipped and zeroed like every other culled
     * one.  The flag is folded only from a visible placement -- a record
     * starfield_project_vector already culled stays culled -- and every not
     * visible record has its x and y zeroed on the way out, including the
     * off-screen one that path keeps at its projected coordinates: a label
     * never hands a coordinate it is not allowed to draw at to the text
     * stage. */
    if (out->visible == 1 && label_in_reserved_rectangle(out->x, out->y)) {
        out->visible = 0;
    }
    if (out->visible == 0) {
        out->x = 0.0f;
        out->y = 0.0f;
    }
}

/* ---------------------------------------------------------------------------
 * Title-safe text bounds (src/render/starfield.h "Title-safe text bounds",
 * docs/specs/N64P-11-prd.yaml).
 * ------------------------------------------------------------------------- */

int starfield_text_inside_bounds(float x, float y, int chars,
                                 float advance, float height)
{
    /* The title-safe rectangle, derived: the header's margins measured off
     * the 320x240 screen this file's projections land on, so 32..288 x
     * 24..216 at the committed margins and never a restated bound of its
     * own. */
    const float safe_min_x = STARFIELD_TITLE_SAFE_MARGIN_X;
    const float safe_max_x = STARFIELD_SCREEN_WIDTH - STARFIELD_TITLE_SAFE_MARGIN_X;
    const float safe_min_y = STARFIELD_TITLE_SAFE_MARGIN_Y;
    const float safe_max_y = STARFIELD_SCREEN_HEIGHT - STARFIELD_TITLE_SAFE_MARGIN_Y;

    /* The four inclusive comparisons the header states: the text rectangle
     * [x, x + chars * advance] x [y - height, y] -- the baseline sense the
     * glyph metrics document -- against the four sides of the safe
     * rectangle.  A rectangle flush with a bound is inside; a non-finite
     * coordinate fails every comparison it touches and is reported outside,
     * the same arrangement starfield_segment_in_guard_band keeps. */
    return x >= safe_min_x
           && x + (float)chars * advance <= safe_max_x
           && y - height >= safe_min_y
           && y <= safe_max_y;
}

/* ---------------------------------------------------------------------------
 * The compass-point placements (src/render/starfield.h "The compass-point
 * placements", docs/specs/N64P-11-prd.yaml EPIC-2 / US-3).
 * ------------------------------------------------------------------------- */

void starfield_compass_place(float azimuth_degrees, int chars,
                             const struct star_basis *basis,
                             struct star_screen *out)
{
    struct star_unit_vector horizon_direction;

    assert(basis != NULL);
    assert(out != NULL);

    /* The compass point's place: altitude 0 at the azimuth, the horizon point
     * the label hangs over.  The projection is starfield_project_vector's
     * untouched -- the same three dot products, the same forward-component
     * cull and the same two divisions -- so a behind-view azimuth is culled
     * there exactly as a star past the asymptote is, and the placement lands
     * on the pixel a star of the same direction is drawn at. */
    starfield_unit_vector(0.0f, azimuth_degrees, &horizon_direction);
    starfield_project_vector(&horizon_direction, basis, out);

    if (out->visible != 1) {
        /* Behind the view or off the 320x240 screen: the zeroed record, and
         * the offset is never applied to a placement that is not drawn.  The
         * zeroing also catches the non-finite case -- a NaN coordinate fails
         * the screen-bound comparisons starfield_project_vector decides
         * visible with, so it arrives here and leaves as the zeroed record
         * instead of carrying a NaN out. */
        out->x = 0.0f;
        out->y = 0.0f;
        return;
    }

    /* The anchor offset: the baseline one glyph height above the horizon
     * point, so the label sits above the horizon line instead of on it.  The
     * offset is vertical only; the column is the horizon point's own. */
    out->y -= STARFIELD_GLYPH_HEIGHT_PX;

    /* The two rules a label adds on top of the projection, both decided on
     * the offset placement -- the position the text is actually drawn at:
     * the reserved readout rectangle starfield_label_place culls on, and the
     * title-safe rectangle the label's text rectangle must fit.  A
     * non-finite coordinate fails starfield_text_inside_bounds' comparisons
     * and is culled here too, so neither a NaN nor an infinity can leave in
     * out, and every not-visible record leaves with x and y at 0. */
    if (label_in_reserved_rectangle(out->x, out->y)
        || !starfield_text_inside_bounds(out->x, out->y, chars,
                                         STARFIELD_GLYPH_ADVANCE_PX,
                                         STARFIELD_GLYPH_HEIGHT_PX)) {
        out->visible = 0;
    }
    if (out->visible == 0) {
        out->x = 0.0f;
        out->y = 0.0f;
    }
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

/* Clamps one look altitude into the range struct star_view states: [0,
 * STARFIELD_RANGE_ALTITUDE_DEGREES], not wrapped.  starfield_apply_view and
 * starfield_view_aim both keep an altitude within it, so the limits are
 * stated once here rather than re-derived at each caller. */
static float clamp_view_altitude(float altitude_degrees)
{
    float clamped;

    clamped = altitude_degrees;
    if (clamped < 0.0f) {
        clamped = 0.0f;
    }
    if (clamped > STARFIELD_RANGE_ALTITUDE_DEGREES) {
        clamped = STARFIELD_RANGE_ALTITUDE_DEGREES;
    }
    return clamped;
}

void starfield_apply_view(float daz, float dalt, struct star_view *view)
{
    assert(view != NULL);

    view->azimuth_degrees = skytime_normalize_deg(view->azimuth_degrees + daz);
    view->altitude_degrees = clamp_view_altitude(view->altitude_degrees + dalt);
}

/* The eight compass points of starfield_compass_direction, in the order the
 * bucket index walks them from north through east, and the two numbers of the
 * bucketing: one bucket is 360 / 8 = 45 degrees wide, and the first boundary
 * sits half a bucket from north, so the boundaries are 22.5 + 45*k degrees
 * (src/render/starfield.h "Compass naming and aim-to-view").  float32
 * literals, as every other bound here. */
#define STARFIELD_COMPASS_POINT_COUNT 8
#define STARFIELD_COMPASS_BUCKET_DEGREES 45.0f
#define STARFIELD_COMPASS_FIRST_BOUNDARY_DEGREES 22.5f

static const char *const starfield_compass_points[STARFIELD_COMPASS_POINT_COUNT] = {
    "N", "NE", "E", "SE", "S", "SW", "W", "NW",
};

const char *starfield_compass_direction(float azimuth_degrees)
{
    float normalised;
    int bucket;

    /* Normalise first, through the same helper starfield_apply_view wraps the
     * look azimuth with, so a negative or over-360 input lands on the same
     * point as the value it wraps to. */
    normalised = skytime_normalize_deg(azimuth_degrees);

    /* Half a bucket added and one divided out turns the azimuth into the index
     * of the bucket it is nearest to: the numerator runs from half a bucket at
     * north to eight and a half at the top of the range, so the truncated
     * quotient is 0..8, and 8 -- reached only from 337.5 degrees up, the N
     * boundary -- wraps back to N.  No trig and no double: one addition, one
     * division and one comparison. */
    bucket = (int)((normalised + STARFIELD_COMPASS_FIRST_BOUNDARY_DEGREES)
                   / STARFIELD_COMPASS_BUCKET_DEGREES);
    if (bucket >= STARFIELD_COMPASS_POINT_COUNT) {
        bucket -= STARFIELD_COMPASS_POINT_COUNT;
    }

    return starfield_compass_points[bucket];
}

void starfield_view_aim(float altitude_degrees, float azimuth_degrees,
                        struct star_view *out)
{
    assert(out != NULL);

    /* The same two limits starfield_apply_view keeps a view within, taken
     * through its own clamp and wrap rather than re-derived here: an aimed
     * view stays inside [0, 90] altitude and [0, 360) azimuth whatever place
     * it is aimed at. */
    out->altitude_degrees = clamp_view_altitude(altitude_degrees);
    out->azimuth_degrees = skytime_normalize_deg(azimuth_degrees);
}

/* ---------------------------------------------------------------------------
 * The panel's direction line (src/render/starfield.h "The panel's direction
 * line").
 * ------------------------------------------------------------------------- */

/* Appends the `digits` zero-padded decimal digits of value to line and
 * returns the new end pointer.  value must be below 10^digits; the formatter
 * only ever calls it with values its own wraps and clamps bound, so the
 * bound holds by construction. */
static char *readout_append_digits(char *line, unsigned value, int digits)
{
    char buffer[3];
    int i;

    for (i = digits - 1; i >= 0; i--) {
        buffer[i] = (char)('0' + (int)(value % 10u));
        value /= 10u;
    }
    for (i = 0; i < digits; i++) {
        *line++ = buffer[i];
    }
    return line;
}

void starfield_view_readout(const struct star_view *view, char *out,
                            size_t out_size)
{
    char line[STARFIELD_READOUT_MAX_BYTES];
    char *end;
    const char *direction;
    float azimuth;
    float altitude;
    int az_digits;
    int alt_digits;

    /* The buffer-size guard: the line is built in a local buffer of exactly
     * the maximum size and copied out only when out can hold it, so a buffer
     * that cannot hold the longest possible line is left untouched rather
     * than overflowed or truncated mid-line. */
    if (out == NULL || out_size < STARFIELD_READOUT_MAX_BYTES) {
        return;
    }

    /* The compass point is the existing bucket's name, taken from the raw
     * azimuth: starfield_compass_direction normalises before it buckets, so
     * the name and the digits below -- which wrap through the same helper --
     * always describe the same direction. */
    direction = starfield_compass_direction(view->azimuth_degrees);

    /* The wrap and the clamp the line is total in: the azimuth through the
     * same skytime_normalize_deg starfield_apply_view and
     * starfield_compass_direction wrap with, and the altitude onto the
     * [-90, 90] display band before the integer conversion, so no
     * out-of-band value can reach the cast. */
    azimuth = skytime_normalize_deg(view->azimuth_degrees);
    altitude = view->altitude_degrees;
    if (altitude < -90.0f) {
        altitude = -90.0f;
    }
    if (altitude > 90.0f) {
        altitude = 90.0f;
    }
    az_digits = (int)azimuth;   /* [0, 359] after the wrap */
    alt_digits = (int)altitude; /* [-90, 90] after the clamp, truncated
                                 * towards zero the way the tonight panel
                                 * prints its altitudes */

    /* "%s %03d / %02d", written out digit by digit: no printf-family call
     * lives in this layer, and the harness prints the result. */
    end = line;
    for (; *direction != '\0'; direction++) {
        *end++ = *direction;
    }
    *end++ = ' ';
    end = readout_append_digits(end, (unsigned)az_digits, 3);
    *end++ = ' ';
    *end++ = '/';
    *end++ = ' ';
    if (alt_digits < 0) {
        /* The signed form %02d prints for a negative: the sign and the
         * magnitude's own digits, no zero padding below ten. */
        *end++ = '-';
        alt_digits = -alt_digits; /* [1, 90] */
        if (alt_digits >= 10) {
            *end++ = (char)('0' + alt_digits / 10);
        }
        *end++ = (char)('0' + alt_digits % 10);
    } else if (alt_digits < 10) {
        /* %02d zero-pads a positive single digit: 5 prints as "05". */
        *end++ = '0';
        *end++ = (char)('0' + alt_digits);
    } else {
        *end++ = (char)('0' + alt_digits / 10);
        *end++ = (char)('0' + alt_digits % 10);
    }
    *end = '\0';

    memcpy(out, line, (size_t)(end - line) + 1);
}

/* ---------------------------------------------------------------------------
 * The tonight list (src/render/starfield.h "The tonight list").
 * ------------------------------------------------------------------------- */

/* The gate: an entry is kept only when its altitude is strictly above this
 * many degrees -- one uniform gate for the Moon, the planets and the stars
 * alike, with no solar-elongation or daytime filtering
 * (docs/specs/N64P-7-interview.yaml Q03a and Q03b).  float32, as every bound
 * here. */
#define STARFIELD_TONIGHT_MIN_ALTITUDE_DEGREES 10.0f

/* The number of star rows the builder gathers: the first ten rows of the
 * committed star name table, already ordered brightest first (by vmag then
 * hr), so "the ten brightest stars" is a row count and no magnitude is read
 * at runtime (docs/specs/N64P-7-prd.yaml "the 10 brightest stars are the
 * first 10 rows"). */
#define STARFIELD_TONIGHT_STAR_ROWS 10

/* The five committed planet names, in the order src/sky/sky.h's RANGE planet
 * names lists them and rom/main.c's body table draws them: the five visible
 * planets the ROM places, no Uranus, Neptune or Pluto
 * (docs/specs/N64P-6-prd.yaml US-1's out-of-scope list).  The catalog name is
 * the one sky_planet_altaz accepts; the label is the display name the entry
 * carries. */
#define STARFIELD_TONIGHT_PLANET_COUNT 5

struct star_tonight_planet {
    const char *catalog_name;
    const char *label;
};

static const struct star_tonight_planet
starfield_tonight_planets[STARFIELD_TONIGHT_PLANET_COUNT] = {
    { "mercury", "Mercury" },
    { "venus", "Venus" },
    { "mars", "Mars" },
    { "jupiter", "Jupiter" },
    { "saturn", "Saturn" },
};

/* Inserts one gathered body into the ordered list, or drops it.  The uniform
 * ten-degree gate comes first: an altitude not strictly above the gate is not
 * kept, for every body alike.  Then the capacity: the guard is unreachable
 * today -- one Moon, five planets and ten star rows fill the sixteen slots
 * exactly -- and it keeps the builder total if the gathered set ever grows.
 *
 * The ordered insert walks up from the end of the list while the entry below
 * the candidate's slot is outranked by it, and lands the candidate before the
 * first entry it outranks, so the list stays in descending altitude.  Because
 * the builder gathers in table order (Moon, then the five committed planets,
 * then the star rows), an equal-altitude candidate lands behind the entries
 * gathered ahead of it: ties keep table order, the documented tie rule, with
 * no second key needed -- each body holds one table position, so the rule's
 * name clause never has to decide a pair. */
static void tonight_insert(struct star_tonight_list *list,
                           const char *name, float altitude_degrees,
                           float azimuth_degrees)
{
    struct star_tonight_entry entry;
    int position;
    int i;

    if (altitude_degrees <= STARFIELD_TONIGHT_MIN_ALTITUDE_DEGREES) {
        return;
    }
    if (list->count >= STARFIELD_TONIGHT_CAPACITY) {
        return;
    }

    entry.name = name;
    entry.altitude_degrees = altitude_degrees;
    entry.azimuth_degrees = azimuth_degrees;
    entry.direction = starfield_compass_direction(azimuth_degrees);

    position = list->count;
    while (position > 0
           && list->entries[position - 1].altitude_degrees
                  < altitude_degrees) {
        position--;
    }
    for (i = list->count; i > position; i--) {
        list->entries[i] = list->entries[i - 1];
    }
    list->entries[position] = entry;
    list->count = list->count + 1;
}

void starfield_tonight_build(const struct sky_time *time,
                             const struct sky_observer *observer,
                             struct star_tonight_list *out)
{
    struct sky_altaz horizon;
    int i;

    assert(time != NULL);
    assert(observer != NULL);
    assert(out != NULL);
    assert(STARFIELD_STAR_NAME_COUNT >= STARFIELD_TONIGHT_STAR_ROWS);

    out->count = 0;
    out->reason = NULL;

    /* The Moon, through the one horizon entry point that takes no name: the
     * geocentric place, the same one rom/main.c's bodies_precompute uses. */
    horizon = sky_moon_altaz(time, observer);
    tonight_insert(out, "Moon", horizon.altitude_degrees,
                   horizon.azimuth_degrees);

    /* The five committed planets, in the committed order. */
    for (i = 0; i < STARFIELD_TONIGHT_PLANET_COUNT; i++) {
        horizon = sky_planet_altaz(starfield_tonight_planets[i].catalog_name,
                                   time, observer);
        tonight_insert(out, starfield_tonight_planets[i].label,
                       horizon.altitude_degrees, horizon.azimuth_degrees);
    }

    /* The first ten rows of the committed star table, precessed from J2000 to
     * the equator and equinox of date and turned into horizon places through
     * the one conversion every other horizon place goes through -- the same
     * chain starfield_label_anchor runs for a star's anchor, so a listed star
     * sits where its label anchor and its drawn dot sit. */
    for (i = 0; i < STARFIELD_TONIGHT_STAR_ROWS; i++) {
        struct sky_radec of_date;

        sky_precess(starfield_star_names[i].ra_hours,
                    starfield_star_names[i].dec_degrees, time, &of_date);
        horizon = sky_altaz_from_equatorial(of_date.ra_hours,
                                            of_date.dec_degrees, time,
                                            observer);
        tonight_insert(out, starfield_star_names[i].name,
                       horizon.altitude_degrees, horizon.azimuth_degrees);
    }

    /* The reason, only for an empty build: "Sun is up" when the Sun stands
     * above the horizon at the built instant and site, "nothing above 10 deg"
     * otherwise (docs/specs/N64P-7-prd.yaml US-4).  A non-empty build carries
     * no reason. */
    if (out->count == 0) {
        out->reason = (sky_sun_altitude(time, observer) > 0.0f)
                          ? "Sun is up"
                          : "nothing above 10 deg";
    }
}

/* Clamps one colour channel onto the 8-bit range and rounds it to the nearest
 * byte: the clamp comes first, so the value rounded is non-negative and adding
 * STARFIELD_ROUND_HALF is rounding to nearest rather than a truncation of a
 * negative number, which would round the wrong way. */
static uint8_t starfield_channel_byte(float channel)
{
    float clamped;

    clamped = channel;
    if (clamped < STARFIELD_CHANNEL_MIN) {
        clamped = STARFIELD_CHANNEL_MIN;
    }
    if (clamped > STARFIELD_CHANNEL_MAX) {
        clamped = STARFIELD_CHANNEL_MAX;
    }
    return (uint8_t)(clamped + STARFIELD_ROUND_HALF);
}

/* The Rec. 601 luma of a triple: the weighted sum the harnesses measure a tinted
 * star's brightness with, and the same weighting tools/check_screenshot.py
 * compares a screenshot on.  The three weights sum to 1, which is what makes the
 * constant shift starfield_bv_to_rgb applies to all three channels move the luma
 * by exactly that shift. */
static float starfield_rec601_luma(float red, float green, float blue)
{
    return STARFIELD_REC601_LUMA_RED * red
           + STARFIELD_REC601_LUMA_GREEN * green
           + STARFIELD_REC601_LUMA_BLUE * blue;
}

/* The public half of the same weighting (src/render/starfield.h): the luma of a
 * stored triple, so a caller holding tinted records can hold each triple against the
 * grey it was tinted from without reaching the weights themselves.  The bytes are
 * exact in float32 -- every integer up to 255 is -- so this is the luma of the stored
 * channels and not of a nearby one. */
float starfield_luma(uint8_t red, uint8_t green, uint8_t blue)
{
    return starfield_rec601_luma((float)red, (float)green, (float)blue);
}

/* Ballesteros 2012: the effective temperature, in kelvins, of the blackbody whose
 * colour matches the B-V index.  Two reciprocals of linear terms in the index --
 * the one that reaches its pole at bv = -0.67 is the reason for the clamp in
 * starfield_bv_to_rgb, and inside the packed B-V range both denominators are
 * comfortably positive and the temperature runs from about 1900 K at the red end
 * to about 21700 K at the blue end. */
static float bv_temperature_kelvin(float bv)
{
    return STARFIELD_BV_TEMP_SCALE
           * (1.0f / (STARFIELD_BV_TEMP_FACTOR * bv + STARFIELD_BV_TEMP_OFFSET_NEAR)
              + 1.0f / (STARFIELD_BV_TEMP_FACTOR * bv + STARFIELD_BV_TEMP_OFFSET_FAR));
}

/* Helland 2012, the red channel: saturated at the top of the range for every
 * temperature at or below the 6600 K breakpoint, and a decaying power law of the
 * temperature above it.  Above the breakpoint the argument of the power is
 * positive by the breakpoint itself (66 > 60). */
static float helland_red(float temperature_units)
{
    float red;

    if (temperature_units <= STARFIELD_HELLAND_SPLIT) {
        red = STARFIELD_CHANNEL_MAX;
    } else {
        red = STARFIELD_HELLAND_RED_WARM
              * powf(temperature_units - STARFIELD_HELLAND_TEMP_SHIFT,
                     STARFIELD_HELLAND_RED_WARM_EXPONENT);
    }
    if (red > STARFIELD_CHANNEL_MAX) {
        red = STARFIELD_CHANNEL_MAX;
    }
    if (red < STARFIELD_CHANNEL_MIN) {
        red = STARFIELD_CHANNEL_MIN;
    }
    return red;
}

/* Helland 2012, the green channel: the logarithmic branch at and below the
 * breakpoint -- whose argument is positive because the packed B-V range keeps the
 * temperature above 1900 K -- and the same decaying power law as red above it. */
static float helland_green(float temperature_units)
{
    float green;

    if (temperature_units <= STARFIELD_HELLAND_SPLIT) {
        green = STARFIELD_HELLAND_GREEN_COOL * logf(temperature_units)
                - STARFIELD_HELLAND_GREEN_COOL_OFFSET;
    } else {
        green = STARFIELD_HELLAND_GREEN_WARM
                * powf(temperature_units - STARFIELD_HELLAND_TEMP_SHIFT,
                       STARFIELD_HELLAND_GREEN_WARM_EXPONENT);
    }
    if (green > STARFIELD_CHANNEL_MAX) {
        green = STARFIELD_CHANNEL_MAX;
    }
    if (green < STARFIELD_CHANNEL_MIN) {
        green = STARFIELD_CHANNEL_MIN;
    }
    return green;
}

/* Helland 2012, the blue channel: saturated above the breakpoint, zero below the
 * point where the fit runs out of blue light, and a logarithmic branch in
 * between -- where the argument of the logarithm is positive because the branch
 * starts above 19 units, i.e. 1900 K, and the shift is 10 units. */
static float helland_blue(float temperature_units)
{
    float blue;

    if (temperature_units >= STARFIELD_HELLAND_SPLIT) {
        blue = STARFIELD_CHANNEL_MAX;
    } else if (temperature_units <= STARFIELD_HELLAND_BLUE_ZERO) {
        blue = STARFIELD_CHANNEL_MIN;
    } else {
        blue = STARFIELD_HELLAND_BLUE_COOL
               * logf(temperature_units - STARFIELD_HELLAND_BLUE_SHIFT)
               - STARFIELD_HELLAND_BLUE_COOL_OFFSET;
    }
    if (blue > STARFIELD_CHANNEL_MAX) {
        blue = STARFIELD_CHANNEL_MAX;
    }
    if (blue < STARFIELD_CHANNEL_MIN) {
        blue = STARFIELD_CHANNEL_MIN;
    }
    return blue;
}

/* The largest chroma scale that keeps one channel of a star at grey inside the
 * bottom of the 8-bit range: grey + scale * deviation is 0 at
 * scale = grey / -deviation, and only a negative deviation can reach it.  The
 * top of the range is deliberately not capped here -- a channel that cannot fit
 * below 255 is clamped there, and that is the one case where a star ends up a
 * little dimmer than its grey (docs/specs/N64P-10-interview.yaml, "Colour->grey
 * luma interaction").  The bottom is capped instead of clamped because a channel
 * clamped at 0 stops carrying its share of the luma, and the other channels
 * cannot give it back: the star would end up BRIGHTER than the grey the magnitude
 * layer gave it, which is the ordering error the luma rule exists to prevent. */
static float chroma_scale_cap(float scale, float grey, float deviation)
{
    float limit;

    if (deviation >= 0.0f) {
        return scale;
    }
    limit = grey / -deviation;
    return (limit < scale) ? limit : scale;
}

void starfield_bv_to_rgb(float bv, float grey, uint8_t out[3])
{
    float clamped_bv;
    float grey_level;
    float temperature_units;
    float red;
    float green;
    float blue;
    float luma;
    float deviation_red;
    float deviation_green;
    float deviation_blue;
    float scale;
    uint32_t bv_bits;

    assert(out != NULL);
    assert(STARFIELD_CHROMA_BOOST >= STARFIELD_CHROMA_BOOST_MIN);
    assert(STARFIELD_CHROMA_BOOST <= STARFIELD_CHROMA_BOOST_MAX);

    /* The grey the magnitude layer hands over is clamped onto the 8-bit range first,
     * the way starfield_magnitude_scale clamps its magnitude onto the packed range:
     * the black-floor cap below divides by a channel deviation to find the scale at
     * which that channel reaches 0, and a negative grey would make that limit
     * negative, which is not a scale at all.  A caller cannot ask for a star brighter
     * than white or blacker than black. */
    grey_level = grey;
    if (grey_level < STARFIELD_CHANNEL_MIN) {
        grey_level = STARFIELD_CHANNEL_MIN;
    }
    if (grey_level > STARFIELD_CHANNEL_MAX) {
        grey_level = STARFIELD_CHANNEL_MAX;
    }

    /* The NaN test first, before anything reads bv: a float32 whose exponent is all
     * ones and whose mantissa is not zero is a NaN, and that bit pattern is the packed
     * sentinel of a star BSC5 gives no colour index for.  Such a star is drawn untinted
     * -- three channels at grey, which is white at the brightness the magnitude layer
     * sized it at -- so its luma stays the grey it was meant to have and no NaN reaches
     * the byte conversion, where it is no colour at all.
     *
     * The bits are read out of a copy (the only way <string.h> is used here) rather
     * than by the self-comparison bv != bv, which is true of no other float32 but which
     * the console build's -ffast-math answers as false; see the exponent and mantissa
     * masks above.  Infinity -- exponent all ones, mantissa zero -- is deliberately not
     * caught here: it is not a value the packer emits, and it takes the clamp below and
     * so the colour of the end it is past, as the header states. */
    memcpy(&bv_bits, &bv, sizeof(bv_bits));
    if ((bv_bits & STARFIELD_FLOAT32_EXPONENT_BITS) == STARFIELD_FLOAT32_EXPONENT_BITS &&
        (bv_bits & STARFIELD_FLOAT32_MANTISSA_BITS) != 0u) {
        out[0] = starfield_channel_byte(grey_level);
        out[1] = out[0];
        out[2] = out[0];
        return;
    }

    /* Clamp onto the packed B-V range exactly as starfield_magnitude_scale clamps
     * onto the packed magnitude range: a colour index outside it takes the colour
     * of the end it is past, and nothing extrapolates past the ends of the fits.
     * An infinity -- not a value the packer emits -- lands on the end it is past
     * through the same two comparisons, and the clamp is also what keeps both
     * Ballesteros denominators away from the pole at bv = -0.67. */
    clamped_bv = bv;
    if (clamped_bv < STARFIELD_BV_MIN) {
        clamped_bv = STARFIELD_BV_MIN;
    }
    if (clamped_bv > STARFIELD_BV_MAX) {
        clamped_bv = STARFIELD_BV_MAX;
    }

    temperature_units = bv_temperature_kelvin(clamped_bv) / STARFIELD_BV_TEMP_UNITS;
    assert(temperature_units > STARFIELD_HELLAND_BLUE_SHIFT);

    red = helland_red(temperature_units);
    green = helland_green(temperature_units);
    blue = helland_blue(temperature_units);

    /* Scaling the triple's chroma: each channel's deviation from the luma of the
     * triple is scaled by STARFIELD_CHROMA_BOOST, so the colour gets stronger --
     * at STARFIELD_CHROMA_BOOST_MIN it is the fit's own colour untouched, at
     * STARFIELD_CHROMA_BOOST_MAX the widest tint this layer draws -- and the
     * deviations stay luma-neutral at every scale between them.
     *
     * The deviations are taken from the luma rather than from the arithmetic mean
     * of the triple for that reason: a mean-centred deviation set is not
     * luma-neutral (the mean of a triple is not its Rec. 601 luma -- the green
     * weight is five times the blue one), so boosting about the mean and then
     * correcting the luma would leave the boost's strength dependent on how far
     * the two were apart for that colour. */
    luma = starfield_rec601_luma(red, green, blue);
    /* The three deviations have zero luma between them -- the weights sum to 1, so
     * summing w * (channel - luma) gives luma - luma -- which is what makes scaling
     * them a colour change that costs no brightness at any scale. */
    deviation_red = red - luma;
    deviation_green = green - luma;
    deviation_blue = blue - luma;

    scale = STARFIELD_CHROMA_BOOST;
    scale = chroma_scale_cap(scale, grey_level, deviation_red);
    scale = chroma_scale_cap(scale, grey_level, deviation_green);
    scale = chroma_scale_cap(scale, grey_level, deviation_blue);

    /* Placing the boosted chroma on the star's grey: grey plus a luma-neutral
     * deviation set has the luma grey, by the weights summing to 1, up to the
     * float32 rounding of the weights and of the arithmetic -- far under the
     * half-unit the byte rounding costs.  A scale capped below
     * STARFIELD_CHROMA_BOOST is a star whose grey cannot pay for the full tint at
     * the dark end; the clamp below is a star whose grey cannot pay for it at the
     * bright end, and it is the only case where the luma ends up under grey. */
    red = grey_level + scale * deviation_red;
    green = grey_level + scale * deviation_green;
    blue = grey_level + scale * deviation_blue;

    out[0] = starfield_channel_byte(red);
    out[1] = starfield_channel_byte(green);
    out[2] = starfield_channel_byte(blue);
}

/* ---------------------------------------------------------------------------
 * The cross-colour luma-order pass (src/render/starfield.h "Cross-colour luma
 * ordering").
 * ------------------------------------------------------------------------- */

/* The Rec. 601 luma of a record's channels, measured the way the harnesses and
 * tools/check_screenshot.py measure a drawn dot's brightness. */
static float record_luma(const struct star_colour_record *record)
{
    return starfield_rec601_luma((float)record->rgb[0], (float)record->rgb[1],
                                 (float)record->rgb[2]);
}

/* The record's colour at one chroma scale: its grey plus scale times each channel's
 * deviation from that grey, which is the same luma-neutral construction
 * starfield_bv_to_rgb builds the tint out of, taken from the tint already in the
 * record instead of from the fit.  A scale in [0, 1] interpolates between the grey
 * and the tint that is already there, so every channel stays between the two values
 * it already sits between -- inside [0, 255], with nothing new to clamp -- and the
 * luma of the result is grey + scale * (luma of the record - grey), a straight line
 * in scale, because the deviations have zero luma between them. */
static void tint_scale_channels(int grey, const uint8_t rgb[3], float scale, uint8_t out[3])
{
    const float grey_level = (float)grey;

    out[0] = starfield_channel_byte(grey_level + scale * ((float)rgb[0] - grey_level));
    out[1] = starfield_channel_byte(grey_level + scale * ((float)rgb[1] - grey_level));
    out[2] = starfield_channel_byte(grey_level + scale * ((float)rgb[2] - grey_level));
}

/* The untinted colour of a record: three channels at its grey, i.e. the colour it
 * would have been drawn in before any tint, and the ceiling a chroma scale can
 * raise its luma to. */
static void tint_clear_channels(int grey, uint8_t out[3])
{
    out[0] = starfield_channel_byte((float)grey);
    out[1] = out[0];
    out[2] = out[0];
}

/* Raises one record's luma to the brightest luma already settled among its fainter records by
 * shrinking its chroma, and leaves it alone when it is already within the rounding band of
 * that brightest one.  settled_luma is the largest Rec. 601 luma of any record the walk has
 * already finished, i.e. of any record fainter than this one: measuring against it, rather than
 * against the immediate neighbour alone, is what keeps the guarantee the PRD states -- for any
 * two records, not for neighbours only -- because a run of dips that each sit inside the band
 * would otherwise add up along the array into one pair that does not. */
static void luma_repair_record(struct star_colour_record *record, float settled_luma)
{
    const float grey = (float)record->grey;
    float luma = record_luma(record);
    float scale;
    uint8_t tinted[3];
    int step;

    if (luma + STARFIELD_LUMA_ORDER_TOLERANCE >= settled_luma) {
        return;
    }

    /* The dip is real, and a real dip means this record sits under its own grey: the brightest
     * luma among the fainter records is at most their own grey plus the byte rounding, the
     * greys do not increase along the array, and a record at or above its grey cannot then be
     * under that luma.  So shrinking the chroma raises this record's luma, with its grey as the
     * ceiling, and a record that is not under its grey has nothing here to take back. */
    if (luma >= grey) {
        return;
    }

    /* Solving the straight line grey + scale * (luma - grey) for the settled luma: the scale
     * that lands exactly on it, which is the first thing the ladder below refines rather than a
     * search for it.  It lies in (0, 1) for every pair the array ordering allows -- the settled
     * luma is above this record's luma (that is the dip) and at most this record's grey (the
     * greys do not increase) -- and the two guards below are the ordering violations that band
     * allows for, which are resolved at the ceiling rather than by extrapolating a chroma. */
    scale = (settled_luma - grey) / (luma - grey);
    if (scale <= 0.0f) {
        tint_clear_channels(record->grey, record->rgb);
        return;
    }
    if (scale > 1.0f) {
        scale = 1.0f;
    }

    /* The solve is in float32 and the channels it produces are rounded to bytes, so
     * the pair can still come out a fraction of a channel the wrong way round.  Each
     * step halves the chroma, which moves the luma half of the remaining distance up
     * towards the grey -- halving being exact in binary floating point, the ladder
     * is the same one the host tests walk in double. */
    for (step = 0; step < STARFIELD_LUMA_ORDER_SCALE_STEPS; ++step) {
        tint_scale_channels(record->grey, record->rgb, scale, tinted);
        luma = starfield_rec601_luma((float)tinted[0], (float)tinted[1], (float)tinted[2]);
        if (luma >= settled_luma) {
            record->rgb[0] = tinted[0];
            record->rgb[1] = tinted[1];
            record->rgb[2] = tinted[2];
            return;
        }
        scale *= STARFIELD_LUMA_ORDER_SCALE_STEP;
    }

    /* Out of ladder, the ceiling: the untinted grey, which is the brightest colour a
     * chroma scale can put this record in and the whole luma clamping took away.
     * It is still short of the settled luma only when that record shares this
     * record's grey and its byte rounding put its luma above that grey, i.e. inside
     * STARFIELD_LUMA_ORDER_TOLERANCE -- the residual the header documents. */
    tint_clear_channels(record->grey, record->rgb);
}

void starfield_luma_order_pass(size_t count, struct star_colour_record *records)
{
    size_t i = count;
    float settled_luma;

    assert(records != NULL || count == 0);

    if (count == 0) {
        return;
    }

    /* The brightest luma of the records the walk has already finished, i.e. of the
     * fainter ones: the luma every record above it has to be within one rounding
     * band of, which is the pair the PRD's ordering names -- any two records, not
     * just neighbours. */
    settled_luma = record_luma(&records[count - 1]);

    /* One walk, faintest to brightest: repairing a record raises its luma, so it has
     * to be done against a neighbour that will not move afterwards, and the only
     * neighbours that are already settled are the ones below it in a walk that starts
     * at the end of the array.  A repair can then never undo a pair the pass has
     * already settled, because every pair below it was settled against this record's
     * final colour. */
    while (i > 1) {
        float this_luma;

        --i;
        luma_repair_record(&records[i - 1], settled_luma);
        this_luma = record_luma(&records[i - 1]);
        if (this_luma > settled_luma) {
            settled_luma = this_luma;
        }
    }
}

/* ---------------------------------------------------------------------------
 * The sidereal rotation (src/render/starfield.h "Sidereal rotation around an
 * axis").
 * ------------------------------------------------------------------------- */

/* The Rodrigues rotation of a site-frame unit vector around a unit axis, in
 * float32: the angle goes through sky_deg_to_rad and the two trig values are
 * sky_sinf and sky_cosf, so the file's no-double and no-bare-libc-trig rules
 * hold here as everywhere else.  The three terms of the formula are the
 * geometry: v cos a plus the perpendicular component spun by a -- the cross
 * product k x v times sin a -- plus the along-axis component k (k.v) held
 * fixed through the 1 - cos a term.  The components are computed into locals
 * before the record is written, so out may alias vec without the rotation
 * reading a half-written input; the frozen draw table the ROM rotates per
 * frame is handed over as vec and the result as a caller-provided out, never
 * rewritten in place.
 *
 * The sense of the angle is the one the header names and the frame says why:
 * the (north, east, up) storage order is a left-handed frame -- north cross
 * east is minus up -- so the componentwise cross product below is the negative
 * of the true physical cross product, and a positive angle_degrees is a
 * right-handed rotation by minus angle_degrees about the axis.  For the north
 * celestial pole axis that is the direction the sky turns (stars sweep
 * counterclockwise about the pole as seen facing north as their hour angle
 * grows, checked against this project's own alt/az reference), so the
 * per-frame sidereal rotation feeds the positive sidereal angle accrued since
 * the freeze straight in; a caller that wants the opposite sense negates the
 * angle or the axis. */
void starfield_rotate_around_axis(const struct star_unit_vector *vec,
                                  const struct star_unit_vector *axis,
                                  float angle_degrees,
                                  struct star_unit_vector *out)
{
    const float angle_radians = sky_deg_to_rad(angle_degrees);
    const float cos_angle = sky_cosf(angle_radians);
    const float sin_angle = sky_sinf(angle_radians);
    const float one_minus_cos = 1.0f - cos_angle;
    float axis_dot_vec;
    enu cross;
    enu rotated;

    assert(vec != NULL);
    assert(axis != NULL);
    assert(out != NULL);

    axis_dot_vec = enu_dot(axis, vec);

    /* k x v, componentwise in the (north, east, up) storage order -- the
     * left-handed frame -- so this is the negative of the true physical cross
     * product and the rotation below carries a positive angle the way the sky
     * turns (the convention the function comment and the header name). */
    cross.north = axis->east * vec->up - axis->up * vec->east;
    cross.east = axis->up * vec->north - axis->north * vec->up;
    cross.up = axis->north * vec->east - axis->east * vec->north;

    /* v cos a + (k x v) sin a + k (k.v)(1 - cos a), component by component. */
    rotated.north = vec->north * cos_angle + cross.north * sin_angle
                    + axis->north * axis_dot_vec * one_minus_cos;
    rotated.east = vec->east * cos_angle + cross.east * sin_angle
                    + axis->east * axis_dot_vec * one_minus_cos;
    rotated.up = vec->up * cos_angle + cross.up * sin_angle
                 + axis->up * axis_dot_vec * one_minus_cos;

    *out = rotated;
}

/* ---------------------------------------------------------------------------
 * The twilight background ramp (src/render/starfield.h "Twilight background
 * ramp", docs/specs/N64P-8-prd.yaml EPIC-3).
 * ------------------------------------------------------------------------- */

/* The four rung limits of the ramp, in degrees of geometric Sun altitude: the
 * same four numbers src/sky/twilight.c's ladder decides its classes at,
 * restated here as float32 literals because this file holds no double (the
 * gate in tests/test_render_starfield_c.py checks that).  A class boundary
 * that must not move at all lives in src/sky/twilight.c's double thresholds,
 * not here: the float32 rounding of -0.8333 shifts the colour knot by about
 * 2e-8 degrees, which moves every channel it touches by a millionth of a
 * byte, far under the half the byte rounding spends.  The sky-twilight class
 * decisions and their thresholds are untouched by this file.
 *
 * The night limit is the bottom of the band: the night colour sits at it and
 * is clamped below it.  The astronomical and nautical limits are the knots
 * the two middle rungs sit at.  The day limit is the top of the band: the
 * civil colour is approached up to it from below, and at or above it the day
 * colour takes over -- the clamp the PRD's error handling rule names. */
#define STARFIELD_TWILIGHT_NIGHT_LIMIT_DEGREES (-18.0f)
#define STARFIELD_TWILIGHT_ASTRONOMICAL_LIMIT_DEGREES (-12.0f)
#define STARFIELD_TWILIGHT_NAUTICAL_LIMIT_DEGREES (-6.0f)
#define STARFIELD_TWILIGHT_DAY_LIMIT_DEGREES (-0.8333f)

/* The five rung colours of the ramp, in red, green, blue order, the same
 * order starfield_bv_to_rgb writes.  Night is pure black by the PRD's
 * Decision, so the fixed deep-night smoke frame's background is unchanged
 * (docs/specs/N64P-8-interview.yaml Q03); the other four are the sky's
 * darkening-to-brightening blues along the ladder, each channel rising
 * monotonically from rung to rung -- a ramp that dimmed as the Sun climbed
 * would read backwards on screen.  These are the constants README.md's
 * twilight section documents (docs/specs/N64P-8-prd.yaml EPIC-6). */
static const uint8_t starfield_twilight_night_rgb[3] = { 0u, 0u, 0u };
static const uint8_t starfield_twilight_astronomical_rgb[3] = { 2u, 4u, 12u };
static const uint8_t starfield_twilight_nautical_rgb[3] = { 6u, 12u, 32u };
static const uint8_t starfield_twilight_civil_rgb[3] = { 24u, 52u, 104u };
static const uint8_t starfield_twilight_day_rgb[3] = { 96u, 152u, 216u };

void starfield_twilight_rgb(float sun_altitude_degrees, uint8_t out[3])
{
    const uint8_t *low_rung;
    const uint8_t *high_rung;
    float low_limit_degrees;
    float high_limit_degrees;
    float fraction;

    assert(out != NULL);

    /* Below the band: the night colour, clamped -- and a NaN altitude, which
     * fails every comparison it touches, lands here too through the negated
     * test rather than reaching the interpolation with a NaN fraction: the
     * PRD's rule is that no NaN can reach a fill colour, and black is the
     * fill the deep-night sky already has.  Under the console build's
     * -ffast-math the negated comparison is free to become the plain
     * one, because that build assumes no NaN exists at all; on the host the
     * negated form is what makes the answer deterministic.  At exactly the
     * night limit the test is false and the ramp runs, at t = 0, on the night
     * colour -- so -18 degrees and below are exactly (0, 0, 0). */
    if (!(sun_altitude_degrees >= STARFIELD_TWILIGHT_NIGHT_LIMIT_DEGREES)) {
        out[0] = starfield_twilight_night_rgb[0];
        out[1] = starfield_twilight_night_rgb[1];
        out[2] = starfield_twilight_night_rgb[2];
        return;
    }

    /* At or above the day limit: the day colour, clamped.  The class the
     * ladder owns the boundary for is the brighter one, and so is the colour
     * here: -0.8333 degrees itself is already day. */
    if (sun_altitude_degrees >= STARFIELD_TWILIGHT_DAY_LIMIT_DEGREES) {
        out[0] = starfield_twilight_day_rgb[0];
        out[1] = starfield_twilight_day_rgb[1];
        out[2] = starfield_twilight_day_rgb[2];
        return;
    }

    /* The band the altitude sits in: the two rungs it interpolates between
     * and their limits.  A NaN cannot reach here -- the clamp above took it
     * -- so the three comparisons decide a finite altitude inside the band
     * unambiguously, and each band's limits are a positive span. */
    if (sun_altitude_degrees < STARFIELD_TWILIGHT_ASTRONOMICAL_LIMIT_DEGREES) {
        low_rung = starfield_twilight_night_rgb;
        high_rung = starfield_twilight_astronomical_rgb;
        low_limit_degrees = STARFIELD_TWILIGHT_NIGHT_LIMIT_DEGREES;
        high_limit_degrees = STARFIELD_TWILIGHT_ASTRONOMICAL_LIMIT_DEGREES;
    } else if (sun_altitude_degrees < STARFIELD_TWILIGHT_NAUTICAL_LIMIT_DEGREES) {
        low_rung = starfield_twilight_astronomical_rgb;
        high_rung = starfield_twilight_nautical_rgb;
        low_limit_degrees = STARFIELD_TWILIGHT_ASTRONOMICAL_LIMIT_DEGREES;
        high_limit_degrees = STARFIELD_TWILIGHT_NAUTICAL_LIMIT_DEGREES;
    } else {
        low_rung = starfield_twilight_nautical_rgb;
        high_rung = starfield_twilight_civil_rgb;
        low_limit_degrees = STARFIELD_TWILIGHT_NAUTICAL_LIMIT_DEGREES;
        high_limit_degrees = STARFIELD_TWILIGHT_DAY_LIMIT_DEGREES;
    }

    /* The piecewise-linear walk: the fraction of the band the altitude has
     * climbed, then each channel from the lower rung's value towards the
     * upper rung's by that fraction.  The fraction is within [0, 1) inside
     * the band and the rungs are bytes, so every channel stays within
     * [0, 255] before the byte conversion, which rounds to nearest and
     * clamps -- the clamp a no-op here, kept because the conversion is the
     * one the tint uses and its contract is the one the header states.  At
     * the band's lower limit the fraction is exactly 0 and the channel is
     * exactly the lower rung's byte, so every rung colour is reached exactly
     * at its limit. */
    fraction = (sun_altitude_degrees - low_limit_degrees)
               / (high_limit_degrees - low_limit_degrees);

    out[0] = starfield_channel_byte(
        (float)low_rung[0] + fraction * ((float)high_rung[0] - (float)low_rung[0]));
    out[1] = starfield_channel_byte(
        (float)low_rung[1] + fraction * ((float)high_rung[1] - (float)low_rung[1]));
    out[2] = starfield_channel_byte(
        (float)low_rung[2] + fraction * ((float)high_rung[2] - (float)low_rung[2]));
}

/* ---------------------------------------------------------------------------
 * The per-star fade factor (src/render/starfield.h "The per-star fade
 * factor", docs/specs/N64P-8-prd.yaml EPIC-3).
 * ------------------------------------------------------------------------- */

/* The four limits the fade window's edges run between, in degrees of
 * geometric Sun altitude: the same four numbers as the twilight ramp's rung
 * limits above, referenced through them so the band is stated once.  The
 * window's lower edge runs from the night limit at the faint end of the
 * packed magnitude range (vmag 6.5, astronomical twilight) to the nautical
 * limit at the bright end (vmag 0); the upper edge runs from the
 * astronomical limit at the faint end to the day limit at the bright end.
 * The faintest packed star therefore fades over [-18, -12] and the
 * brightest over [-6, -0.8333] -- the two windows the PRD's Decision names,
 * faint stars vanishing first. */
#define STARFIELD_FADE_LOWER_FAINTEST_DEGREES STARFIELD_TWILIGHT_NIGHT_LIMIT_DEGREES
#define STARFIELD_FADE_LOWER_BRIGHTEST_DEGREES STARFIELD_TWILIGHT_NAUTICAL_LIMIT_DEGREES
#define STARFIELD_FADE_UPPER_FAINTEST_DEGREES STARFIELD_TWILIGHT_ASTRONOMICAL_LIMIT_DEGREES
#define STARFIELD_FADE_UPPER_BRIGHTEST_DEGREES STARFIELD_TWILIGHT_DAY_LIMIT_DEGREES

float starfield_star_fade(float sun_altitude_degrees, float vmag)
{
    float clamped_vmag;
    float faint_fraction;
    float lower_edge_degrees;
    float upper_edge_degrees;
    float factor;

    /* The same magnitude axis starfield_magnitude_scale walks: the vmag is
     * clamped onto the packed range [STARFIELD_MAG_DIM, STARFIELD_MAG_BRIGHT]
     * first, so a magnitude outside it takes the window of the end it is past
     * and the faintness fraction stays inside [0, 1].  The fraction runs from
     * 0 at the bright end to 1 at the faint end -- the direction the two
     * window edges below are mapped in -- and is exactly 0 and exactly 1 at
     * the two ends, a float32 zero over the span and a number divided by
     * itself, so the endpoint windows are reached exactly. */
    clamped_vmag = vmag;
    if (clamped_vmag < STARFIELD_MAG_DIM) {
        clamped_vmag = STARFIELD_MAG_DIM;
    }
    if (clamped_vmag > STARFIELD_MAG_BRIGHT) {
        clamped_vmag = STARFIELD_MAG_BRIGHT;
    }
    faint_fraction = (clamped_vmag - STARFIELD_MAG_DIM)
                     / (STARFIELD_MAG_BRIGHT - STARFIELD_MAG_DIM);

    /* The star's own window: each edge linear in the faintness fraction
     * between its faint-end and bright-end limit.  The lower span is 12
     * degrees and the upper span 11.1667, both positive, so the window is
     * never degenerate and the division below is safe. */
    lower_edge_degrees = STARFIELD_FADE_LOWER_BRIGHTEST_DEGREES
        + faint_fraction
          * (STARFIELD_FADE_LOWER_FAINTEST_DEGREES
             - STARFIELD_FADE_LOWER_BRIGHTEST_DEGREES);
    upper_edge_degrees = STARFIELD_FADE_UPPER_BRIGHTEST_DEGREES
        + faint_fraction
          * (STARFIELD_FADE_UPPER_FAINTEST_DEGREES
             - STARFIELD_FADE_UPPER_BRIGHTEST_DEGREES);

    /* Below the window -- and a NaN altitude, which fails every comparison it
     * touches, lands here too through the negated test rather than reaching
     * the interpolation with a NaN factor, the same arrangement the twilight
     * ramp's night clamp uses: no NaN can reach a drawn channel.  At exactly
     * the lower edge the test is false and the walk runs, at t = 0, on the
     * undimmed star -- so the lower edge itself is factor exactly 1. */
    if (!(sun_altitude_degrees >= lower_edge_degrees)) {
        return 1.0f;
    }

    /* At or above the window's upper edge the star has vanished; the upper
     * edge itself is factor exactly 0. */
    if (sun_altitude_degrees >= upper_edge_degrees) {
        return 0.0f;
    }

    /* Inside the window: the linear 1-to-0 walk.  The altitude is above the
     * lower edge and below the upper one, so the fraction is inside (0, 1)
     * and the factor inside (0, 1) before the clamp; the clamp is the
     * [0, 1] bound the header states, kept as the guarantee rather than left
     * to the argument -- a factor the float32 walk rounds a hair past either
     * end is written back onto it. */
    factor = 1.0f - (sun_altitude_degrees - lower_edge_degrees)
                    / (upper_edge_degrees - lower_edge_degrees);
    if (factor < 0.0f) {
        factor = 0.0f;
    }
    if (factor > 1.0f) {
        factor = 1.0f;
    }
    return factor;
}

/* ---------------------------------------------------------------------------
 * The moon phase lit rows (src/render/starfield.h "The moon phase lit
 * rows", docs/specs/N64P-8-prd.yaml EPIC-4).
 * ------------------------------------------------------------------------- */

void starfield_moon_lit_rows(float illuminated_fraction, int bright_side,
                             int radius_px, struct moon_lit_rows *out)
{
    float fraction;
    int radius;
    int lit_right;
    int count;
    int row;

    assert(out != NULL);

    /* The fraction clamp the header states, in the order that lands a NaN on
     * the dark end: a fraction at or below 0 (and a NaN, which fails the
     * negated test below rather than reaching the chord maths with it) takes
     * the dark end, a fraction above 1 the full chord.  The clamp is kept
     * here rather than left to the caller so no out-of-range fraction can
     * ever reach a span the draw stage fills. */
    fraction = illuminated_fraction;
    if (!(fraction > 0.0f)) {
        fraction = 0.0f;
    }
    if (fraction > 1.0f) {
        fraction = 1.0f;
    }

    /* The radius clamp: the disc is built at least 1 px across, and never
     * larger than the radius whose 2*r px grid still fits the 320x240 screen
     * (STARFIELD_MOON_MAX_RADIUS_PX in the header), so the dark disc the
     * caller draws around these spans is always on screen too. */
    radius = radius_px;
    if (radius < 1) {
        radius = 1;
    }
    if (radius > STARFIELD_MOON_MAX_RADIUS_PX) {
        radius = STARFIELD_MOON_MAX_RADIUS_PX;
    }

    lit_right = (bright_side != 0);
    count = 0;
    out->radius_px = radius;

    /* The half-ellipse terminator, row by row.  The disc's centre sits on a
     * grid corner and a pixel is a unit square, so the row at offset row
     * covers [row, row + 1) and its centre line sits at row + 0.5: the rows
     * run over [-radius, radius - 1], the 2*radius rows the disc covers, and
     * every sample below is taken at a pixel centre rather than at a grid
     * line.  On each row the disc's chord is symmetric about the centre
     * column and half as wide as the terminator's semi-minor axis needs: the
     * chord half-width is sqrt(r^2 - (row + 0.5)^2), and the terminator --
     * the half-ellipse whose semi-major axis is r vertically and whose
     * semi-minor axis is r*|2f - 1| horizontally, signed towards the dark
     * half -- crosses the row's centre line at (1 - 2f) times that
     * half-width.  A pixel is lit when its centre is strictly on the lit
     * side of that crossing, so the lit columns of the row run from the
     * first column whose centre (column + 0.5) is past the terminator to the
     * last whose centre is inside the chord; the floor of (edge - 0.5) turns
     * each "centre past the edge" test into the first and last such column.
     * A row whose lit interval holds no pixel centre emits no span, which is
     * what empties the disc near f = 0 and leaves the full chord near f = 1. */
    for (row = -radius; row < radius; ++row) {
        const float row_centre = (float)row + 0.5f;
        const float chord_square = (float)(radius * radius)
                                   - row_centre * row_centre;
        float chord_half_width;
        float terminator_offset;
        int first_column;
        int last_column;

        /* Unreachable for a radius of at least 1 -- the outermost row's
         * centre line still sits half a pixel inside the limb -- but kept so
         * the square root can never be asked for a negative chord. */
        if (!(chord_square > 0.0f)) {
            continue;
        }
        chord_half_width = sky_sqrtf(chord_square);
        terminator_offset = (1.0f - 2.0f * fraction) * chord_half_width;

        first_column = (int)floorf(terminator_offset - 0.5f) + 1;
        last_column = (int)floorf(chord_half_width - 0.5f);
        if (first_column > last_column) {
            continue;
        }

        /* The right-lit span is [first, last].  The left-lit disc is its
         * mirror about the centre column -- but the mirror of a pixel is not
         * the pixel of the negated offset: a pixel covers [i, i + 1) and the
         * disc's centre sits on the grid corner, so the pixel mirroring pixel
         * i is pixel -i - 1, its centre -i - 0.5 the mirror of i + 0.5.  The
         * waning rows therefore negate both ends, take one away and swap
         * them, which keeps every span at least 1 px wide and inside the same
         * box, and lands the lit side exactly on the mirrored limb. */
        out->rows[count].row = row;
        if (lit_right) {
            out->rows[count].x0 = first_column;
            out->rows[count].x1 = last_column;
        } else {
            out->rows[count].x0 = -last_column - 1;
            out->rows[count].x1 = -first_column - 1;
        }
        ++count;
    }

    out->count = count;
}
