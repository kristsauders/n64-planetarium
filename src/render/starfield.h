/* src/render/starfield.h -- the public header of the portable render layer.
 *
 * Host-testable C99 that turns packed alt/az stars into screen positions for
 * the fixed 90 x 67.5 degree gnomonic view over a 320x240 screen, and maps
 * visual magnitude to point size.  It is plain C99: it includes no libdragon,
 * OS or other platform header, only "src/sky/sky.h" and <stddef.h>, allocates
 * nothing, and returns no status code; entry points are declared here so the
 * .c files only implement.
 *
 * Math is single precision (float) everywhere; no double appears in these
 * types or entry points.
 *
 * Caller-valid input ranges (see the named range comments next to each
 * declaration below): the render layer does not validate its inputs.  Input
 * outside the documented ranges, or a non-finite angle, is undefined behaviour
 * rather than an error the layer reports; assert() inside the layer guards
 * internal invariants only.
 */
#ifndef SKYFIELD_STARFIELD_H
#define SKYFIELD_STARFIELD_H

#include <stddef.h>

#include "src/sky/sky.h"

/* ---------------------------------------------------------------------------
 * Caller-valid ranges, stated once here and restated next to the declaration
 * each one binds.  Out-of-range or non-finite caller input is undefined
 * behaviour.
 *
 * RANGE finite angles: every float angle, degree, coordinate, magnitude or
 *   size passed to or produced by any starfield_ entry point must be finite:
 *   no NaN, no positive or negative infinity.
 * RANGE view altitude: struct star_view field altitude_degrees (the look
 *   direction's altitude) is kept within [0, 90] degrees; starfield_apply_view
 *   clamps it there, it is not wrapped (STARFIELD_RANGE_ALTITUDE_DEGREES
 *   bound: 90).
 * RANGE view azimuth: struct star_view field azimuth_degrees (the look
 *   direction's azimuth, measured north through east) is kept within [0, 360)
 *   degrees; starfield_apply_view wraps it through skytime_normalize_deg
 *   (STARFIELD_RANGE_AZIMUTH_DEGREES bound: 360).
 * RANGE magnitude: starfield_magnitude_scale maps the packed vmag range onto
 *   1..3 px and clamps at both packed range endpoints; the returned size is
 *   within [1, 3] pixels (STARFIELD_SIZE_MIN/MAX bounds: 1 and 3).
 * ------------------------------------------------------------------------- */

/* One packed star record, mirroring the stars.bin little-endian layout byte
 * for byte: four consecutive float32 fields, 16 bytes, ordered as in the
 * header's record_size (16).  bv carries the float32 NaN sentinel for a blank
 * B-V; it is packed but not consulted by the part 1 projection or magnitude
 * mapping. */
struct star_entry {
    float ra_hours;     /* right ascension, [0, 24) hours */
    float dec_degrees;  /* declination, [-90, +90] degrees */
    float vmag;         /* visual magnitude, packed as vmag < 6.5 */
    float bv;           /* B-V colour index, or the float32 NaN sentinel */
};

/* The camera look direction at the centre of the gnomonic view.
 * RANGE view azimuth: azimuth_degrees is within [0, 360), north through east.
 * RANGE view altitude: altitude_degrees is within [0, 90]. */
struct star_view {
    float azimuth_degrees; /* look azimuth, [0, 360) degrees */
    float altitude_degrees; /* look altitude, [0, 90] degrees */
};

/* A star after projection onto the 320x240 screen.  x and y are screen pixels
 * (x within [0, 319], y within [0, 239] when visible); size is the drawn point
 * size in pixels; visible is 1 when the star is drawable and 0 when it is
 * culled (> 90 degrees from the look direction, or off-screen).  y is a row
 * counted from the top of the screen, so the top of the field of view (the high
 * altitudes) is at small y and the bottom (low altitudes) at large y. */
struct star_screen {
    float x;      /* screen column, [0, 319] pixels when visible */
    float y;      /* screen row from the top, [0, 239] pixels when visible */
    float size;   /* point size, [1, 3] pixels */
    int visible;  /* 1 when drawable, 0 when culled or off-screen */
};

/* A unit direction in the site's local frame: north along the meridian, east
 * along the horizon 90 degrees of azimuth from north, and up towards the
 * zenith.  It is the frame src/sky/coords.c produces the packed alt/az in, so
 * a star's direction can be computed once at startup and reused for every look
 * direction (starfield_unit_vector builds one from an alt/az pair).  The three
 * components are float32 and the vector is unit length. */
struct star_unit_vector {
    float north;
    float east;
    float up;
};

/* The look direction's screen basis plus the fixed view's half-extent
 * tangents, built once per view by starfield_build_basis and reused for every
 * star of that view.  forward/right/up are mutually perpendicular unit
 * directions in the site frame: forward along the look alt/az, right
 * horizontal 90 degrees of azimuth east of it (screen +x), and up 90 degrees
 * further along the vertical great circle (towards the smaller screen rows).
 * tan_half_fov_x and tan_half_fov_y are the tangents of the half fields of
 * view of the fixed 90 x 67.5 degree view, the two numbers the tangent-plane
 * mapping divides by, stored so the per-star path does no trig. */
struct star_basis {
    struct star_unit_vector forward;
    struct star_unit_vector right;
    struct star_unit_vector up;
    float tan_half_fov_x; /* tangent of half the horizontal field of view */
    float tan_half_fov_y; /* tangent of half the vertical field of view */
};

/* ---------------------------------------------------------------------------
 * Projection and view (src/render/starfield.c).
 * ------------------------------------------------------------------------- */

/* Gnomonically projects the alt/az place in star through the look direction in
 * view onto the fixed 90 x 67.5 degree view and the 320x240 screen, writing
 * the result into out_screen.  A star at the look direction maps to (160, 120);
 * a star higher above the horizon than the look direction maps to a row above
 * the centre (y < 120); a star more than 90 degrees from the look direction, or
 * landing off-screen, is reported with out_screen->visible == 0.  out_screen is
 * caller-provided; nothing is allocated.
 * RANGE finite angles: star->altitude_degrees, star->azimuth_degrees and every
 * field of view must be finite; RANGE view azimuth / RANGE view altitude: view
 * obeys the struct star_view ranges. */
void starfield_project(const struct sky_altaz *star,
                       const struct star_view *view, struct star_screen *out);

/* Maps a visual magnitude to a drawn point size: monotonic (non-increasing as
 * vmag increases), confined to 1..3 px over the packed magnitude range, and
 * clamped at both packed range endpoints.
 * RANGE finite angles / RANGE magnitude: vmag must be finite. */
float starfield_magnitude_scale(float vmag);

/* Applies a look-direction delta to view in place: adds daz to azimuth_degrees
 * and wraps the result into [0, 360) with skytime_normalize_deg; adds dalt to
 * altitude_degrees and clamps the result into [0, 90] (not wrapped).  view is
 * caller-provided; nothing is allocated.
 * RANGE finite angles: daz, dalt and the current fields of view must be finite. */
void starfield_apply_view(float daz, float dalt, struct star_view *view);

/* ---------------------------------------------------------------------------
 * Cached view basis and precomputed-vector projection (src/render/starfield.c).
 *
 * The same gnomonic maths as starfield_project, split so a ROM frame loop can
 * do the trig once instead of once per star: starfield_unit_vector turns an
 * alt/az pair into the site-frame direction, starfield_build_basis turns a
 * look direction into the screen basis and the two half-field tangents, and
 * starfield_project_vector maps a stored direction through that basis with
 * three dot products, one forward-component cull and two divisions.
 * ------------------------------------------------------------------------- */

/* Writes the unit vector of the alt/az place into out.  Same frame and same
 * convention as the vectors struct star_basis holds, so a startup table of
 * these and one basis per view reproduce starfield_project.
 * RANGE finite angles: altitude_degrees and azimuth_degrees must be finite;
 * the ranges struct star_view states for an alt/az pair apply here too. */
void starfield_unit_vector(float altitude_degrees, float azimuth_degrees,
                           struct star_unit_vector *out);

/* Fills out with the screen basis of the look direction in view and with the
 * tangents of the fixed 90 x 67.5 degree half fields of view.  Built once per
 * view; out is caller-provided and nothing is allocated.
 * RANGE finite angles: every field of view must be finite; RANGE view azimuth /
 * RANGE view altitude: view obeys the struct star_view ranges. */
void starfield_build_basis(const struct star_view *view, struct star_basis *out);

/* Projects a precomputed unit vector through a basis built from the same look
 * direction, writing the same star_screen starfield_project would write for the
 * star that vector points at: the view centre lands at (160, 120), a star
 * higher above the look direction lands at a smaller row, and a star at or past
 * the 90 degree asymptote (its forward component is not clearly positive, the
 * band being the float32 rounding of the dot product that computes it) or one
 * that lands off-screen is reported with visible == 0, x and y at 0 for the
 * culled case.  out->size is left at the same point size starfield_project
 * leaves it at, so starfield_magnitude_scale sizes it.
 * RANGE finite angles: every field of vec, of basis and of out must be finite,
 * and basis must be a basis starfield_build_basis produced. */
void starfield_project_vector(const struct star_unit_vector *vec,
                              const struct star_basis *basis,
                              struct star_screen *out);

/* ---------------------------------------------------------------------------
 * Segment (stick-figure line) projection and clipping (src/render/starfield.c).
 *
 * A constellation segment is a pair of site-frame directions -- the same struct
 * star_unit_vector a star's vector is held in, so a startup table of precessed
 * endpoint vectors and one struct star_basis per look direction projects the
 * lines with the same dot-product and division pass the stars use (PRD N64P-5
 * "the projection stage for lines must stay a dot-product and division pass").
 *
 * Whole-segment rule (PRD N64P-5 "Whole-segment skipping"): a segment is
 * drawable only when BOTH endpoints are in front of the look direction (not
 * culled by the 90 degree asymptote), above the horizon, and inside the guard
 * band below.  An endpoint that is culled, below the horizon or outside the
 * guard band makes the whole segment not drawable; nothing is partially
 * clipped, and a not-drawable segment is reported with all four coordinates at
 * 0 so no caller can hand a garbage coordinate to the rasteriser.
 *
 * An endpoint that is in front of the view and above the horizon but lands
 * outside the 320x240 screen stays drawable: the RDP scissor clips the line at
 * the screen edge, so a stick figure runs off the edge instead of vanishing
 * when one of its stars nears it.
 * ------------------------------------------------------------------------- */

/* The guard band the projected endpoints of a drawable segment must lie in.
 * It is the drawn screen rectangle grown by 1000 px on every side: a segment
 * is queued as fixed-point triangles, and a tangent-plane coordinate near the
 * 90 degree asymptote is far past what the rasteriser's fixed-point screen
 * coordinates can hold, so an endpoint outside this band is skipped rather
 * than drawn.  float32 literals, as every other bound here. */
#define STARFIELD_GUARD_BAND_MIN_X (-1000.0f)
#define STARFIELD_GUARD_BAND_MAX_X 1320.0f
#define STARFIELD_GUARD_BAND_MIN_Y (-1000.0f)
#define STARFIELD_GUARD_BAND_MAX_Y 1240.0f

/* A constellation segment after both endpoints are projected through the view
 * basis.  start_ and end_ are screen pixels in the same sense as struct
 * star_screen: x is a column, y is a row counted from the top of the screen,
 * and neither is confined to the 320x240 rectangle -- an endpoint past the
 * screen edge is kept at its projected position so the scissor can clip the
 * line.  drawable is 1 when the whole segment may be queued for the rasteriser
 * and 0 when it is skipped, in which case all four coordinates are 0. */
struct star_segment_screen {
    float start_x; /* screen column of the first endpoint */
    float start_y; /* screen row of the first endpoint */
    float end_x;   /* screen column of the second endpoint */
    float end_y;   /* screen row of the second endpoint */
    int drawable;  /* 1 when both endpoints pass the whole-segment rule */
};

/* Projects both precomputed endpoint directions through a basis built from the
 * same look direction -- the two endpoints land bit for bit where
 * starfield_project_vector puts them -- and sets out->drawable to 1 only when
 * both endpoints are in front of the view, above the horizon (the site-frame up
 * component of the endpoint vector is positive) and inside the guard band.
 * Otherwise out->drawable is 0 and all four coordinates are 0.  out is
 * caller-provided and nothing is allocated.
 * RANGE finite angles: every field of start, of end, of basis and of out must
 * be finite, and basis must be a basis starfield_build_basis produced. */
void starfield_project_segment_vector(const struct star_unit_vector *start,
                                      const struct star_unit_vector *end,
                                      const struct star_basis *basis,
                                      struct star_segment_screen *out);

/* 1 when every endpoint coordinate of segment lies within the guard band
 * [STARFIELD_GUARD_BAND_MIN_X, STARFIELD_GUARD_BAND_MAX_X] x
 * [STARFIELD_GUARD_BAND_MIN_Y, STARFIELD_GUARD_BAND_MAX_Y], 0 otherwise.  A
 * non-finite coordinate is not in the band.  The draw stage consults this on
 * the coordinates it is about to convert to fixed point.
 * RANGE finite angles: every float field of segment must be finite. */
int starfield_segment_in_guard_band(const struct star_segment_screen *segment);

#endif /* SKYFIELD_STARFIELD_H */
