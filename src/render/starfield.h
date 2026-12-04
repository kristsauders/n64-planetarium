/* src/render/starfield.h -- the public header of the portable render layer.
 *
 * Host-testable C99 that turns packed alt/az stars into screen positions for
 * the fixed 90 x 67.5 degree gnomonic view over a 320x240 screen, and maps
 * visual magnitude to point size.  It is plain C99: it includes no libdragon,
 * OS or other platform header, only "src/sky/sky.h", <stddef.h> and <stdint.h>,
 * allocates nothing, and returns no status code; entry points are declared here
 * so the .c files only implement.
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
#include <stdint.h>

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
 * RANGE B-V colour index: the packed B-V range is [-0.4, 4.0] -- the packed
 *   stars.bin values span -0.28 .. 3.86, plus the float32 NaN sentinel for a
 *   blank B-V (STARFIELD_BV_MIN/MAX bounds: -0.4 and 4.0).
 *   starfield_bv_to_rgb clamps at both ends, so a B-V past either end takes the
 *   colour of the end it is past.  The clamp also keeps the Ballesteros
 *   denominators positive: the nearer one, STARFIELD_BV_TEMP_FACTOR * bv +
 *   STARFIELD_BV_TEMP_OFFSET_FAR, vanishes at bv = -0.67, below STARFIELD_BV_MIN.
 * RANGE grey level: starfield_bv_to_rgb's grey is the untinted 8-bit grey the
 *   star would be drawn at.  It is clamped onto [0, 255] before any of the tint
 *   maths -- a grey below 0 is drawn black and a grey above 255 gets the colour
 *   grey 255 gets -- because the cap that keeps a tinted channel out of the
 *   negatives divides by a channel deviation, and a negative grey would make that
 *   limit negative.  Every channel of the RGB triple it writes is within [0, 255]
 *   too (STARFIELD_CHANNEL_MIN/MAX bounds: 0 and 255).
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

/* ---------------------------------------------------------------------------
 * Colour: the B-V colour index of a star to the RGB its dot is drawn in
 * (src/render/starfield.c).
 *
 * The mapping is two published fits of the Planckian locus, both stated as
 * float32 literals in src/render/starfield.c rather than derived per call:
 *
 *   1. Ballesteros 2012 (Astronomical Outreach note 1, "Color of a blackbody
 *      and temperature") turns a B-V colour index into the effective
 *      temperature of the blackbody that matches its colour, as two reciprocal
 *      terms in the B-V index: STARFIELD_BV_TEMP_SCALE times
 *      (1 / (FACTOR * bv + OFFSET_NEAR) + 1 / (FACTOR * bv + OFFSET_FAR)).
 *   2. Helland 2012 ("Color Temperature RGB conversion", the reference
 *      implementation of the piecewise fit on 100 K units) turns that
 *      temperature into the red, green and blue channel of an 8-bit colour.
 *
 * They are fits, not a colour-managed transform: they are what a 320x240 dot
 * can be tinted with on the N64, and their accuracy is the accuracy of a blackbody
 * approximation of a stellar photosphere -- good enough to put Betelgeuse on the
 * red side and Rigel on the blue side, not to reproduce a spectrum.  About
 * 6500 K (B-V of roughly 0.47, near the Sun's 0.65) comes out near-neutral, so a
 * solar-coloured star stays the grey the magnitude layer sized.
 * ------------------------------------------------------------------------- */

/* Writes the tinted 8-bit red, green and blue of the star of colour index bv
 * drawn at the untinted grey level grey into out[0], out[1] and out[2], in that
 * order.  out is caller-provided and nothing is allocated.
 *
 * What it does, in order: clamps bv onto the packed B-V range; turns the clamped
 * index into a blackbody temperature (Ballesteros) and that temperature into
 * three channels (Helland), each inside [0, 255]; scales each channel's deviation
 * from the luma of that triple by STARFIELD_CHROMA_BOOST -- the "gentle but
 * noticeable" saturation the PRD asks for, bounded by STARFIELD_CHROMA_BOOST_MIN
 * (no tint at all) and STARFIELD_CHROMA_BOOST_MAX (the widest tint the layer
 * produces), and capped below MAX for a star whose grey cannot pay for the full
 * tint at the dark end of the range; then puts that chroma on grey, and clamps and
 * rounds each channel to an 8-bit value.
 *
 * The deviations are taken from the luma rather than from the mean of the triple
 * because the luma-neutral set is what preserves brightness: the weights sum to 1,
 * so grey plus any scale of them has the luma grey, at every boost.  A star
 * therefore keeps the brightness the grey level says at every colour -- the tint
 * trades luma between channels rather than adding or removing it -- and its luma
 * is never above its grey, so a star cannot be made brighter by being coloured.
 *
 * One channel of an extreme colour can be pushed past 255 (a cool star at the top
 * of the grey ramp has a red channel far past it).  That channel is clamped, and a
 * clamped channel cannot carry its share of the luma: the star ends up under its
 * grey -- tens of units for the rarest colours at the very top of the ramp, nothing
 * for a star that fits, and never enough to invert the order the grey ramp gives
 * the stars (docs/specs/N64P-10-interview.yaml, luma ordering).  The 0 end is
 * capped rather than clamped for that reason.
 *
 * A NaN bv -- the packed sentinel of a star with no B-V in BSC5 -- is detected
 * before any of the maths, off the bits of the float32 rather than by comparing it
 * with itself so that the detection survives the console build's -ffast-math (see
 * src/render/starfield.c), and gives three channels equal to grey: the untinted
 * colour, i.e. white at the star's own brightness, which keeps its luma equal to
 * grey like every other star instead of brightening a star that has no colour.
 * Infinity is not a B-V the packer emits; it reaches the clamp and takes the
 * colour of the end it is past.
 * RANGE B-V colour index / RANGE grey level: bv is kept within the packed B-V
 * range or is the NaN sentinel -- an index outside it is clamped to the end it is
 * past -- and grey is clamped onto [0, 255]. */
void starfield_bv_to_rgb(float bv, float grey, uint8_t out[3]);

/* The Rec. 601 luma of a tinted triple, on the same weighting starfield_bv_to_rgb
 * keeps its luma at grey with and tools/check_screenshot.py compares a screenshot on
 * (src/render/starfield.c holds the three weights; they sum to 1).  It is public so
 * that a caller holding a table of tinted records can check each record's channels
 * against the grey it was tinted from -- the pairing starfield_bv_to_rgb promises and
 * starfield_luma_order_pass preserves -- without restating the weights. */
float starfield_luma(uint8_t red, uint8_t green, uint8_t blue);

/* ---------------------------------------------------------------------------
 * Cross-colour luma ordering (src/render/starfield.c).
 *
 * The tint is luma-neutral while it fits the grey it sits on, but a channel that
 * does not fit is clamped at 255 and stops carrying its share of the luma, so that
 * star ends up under its grey (see the "Colour" section above).  The size of that
 * drop is a property of the colour, not of the grey, and that is what the ordering
 * of the greys alone cannot catch: a blue-white star at the top of the grey ramp
 * clamps its blue channel and loses far more luma than the near-neutral star one
 * step fainter, which keeps its luma almost exactly at its own grey.  Ordered by
 * grey the two are in the right order; measured on luma the brighter one is the
 * dimmer dot.  This is the cross-colour inversion docs/specs/N64P-10-prd.yaml
 * EPIC-3 names, and per-B-V monotonicity (each colour's luma rising along its own
 * grey ramp, which starfield_bv_to_rgb does hold) cannot see it because the two
 * stars are different colours.
 *
 * The pass below is the guard: it walks the array from its faintest record back to
 * its brightest and, where a brighter record's Rec. 601 luma sits under its fainter
 * neighbour's, scales that brighter record's chroma toward its grey -- multiplying
 * each channel's deviation from grey by a factor in [0, 1] -- until the pair is
 * ordered again.  The luma clamping took away is paid for with tint, never with
 * brightness: the factor is never above 1 (no record is ever tinted harder or made
 * brighter than its grey), the record's grey is never touched, and a record whose
 * pair was already ordered is written back byte for byte unchanged, so the guard
 * is enforced only where clamping caused a dip.
 * ------------------------------------------------------------------------- */

/* The luma band the pass treats as rounding rather than as an inversion: a pair
 * whose lumas differ by less than this is left alone, because the byte rounding of
 * a triple moves its luma by up to half a channel weight sum.  It is the "1 LSB
 * within rounding" of docs/specs/N64P-10-prd.yaml "Brightness ordering", stated as
 * a float32 literal like every other bound here. */
#define STARFIELD_LUMA_ORDER_TOLERANCE (1.0f)

/* One star's drawn colour as the startup draw table holds it: the untinted 8-bit
 * grey level the magnitude layer gave the star (rom/main.c's grey_level of
 * starfield_magnitude_scale's size), and the tinted triple it is filled with, which
 * starfield_bv_to_rgb wrote from the star's B-V index and that grey.  The order of
 * the array of these the pass walks is the order of brightness, not of any star's
 * identity, so the grey is carried in the record: it is what the chroma is scaled
 * about, and it is the ceiling the luma of a repaired record can be raised to. */
struct star_colour_record {
    int grey;       /* untinted grey level, [0, 255] */
    uint8_t rgb[3]; /* the tinted channels, each within [0, 255] */
};

/* Repairs the luma ordering of a caller-provided array of draw records, in place
 * and allocating nothing.
 *
 * The array is ordered from brightest to faintest: for every i, records[i].grey is
 * within [0, 255] and is not below records[i + 1].grey -- the order the magnitude
 * layer produces, since grey_level is an increasing function of the point size and
 * starfield_magnitude_scale is a decreasing function of magnitude.  A record whose
 * grey is below its fainter neighbour's is outside that contract, and nothing here
 * promises anything about it.
 *
 * What it guarantees afterwards, for every pair (records[i], records[j]) with i < j -- the
 * pairs docs/specs/N64P-10-prd.yaml "Brightness ordering" speaks of, any two records and not
 * only neighbours -- with luma() the Rec. 601 luma of the record's channels as the pass left
 * it and max_fainter() the largest luma over the records fainter than the one named:
 *
 *   1. records[i] is unchanged, byte for byte, whenever
 *      luma(records[i]) + STARFIELD_LUMA_ORDER_TOLERANCE >= max_fainter(records[i]),
 *      i.e. wherever no clamping caused a dip;
 *   2. otherwise luma(records[i]) >= max_fainter(records[i]), or records[i] is left at its
 *      untinted grey -- the ceiling a chroma scale can reach -- when that grey is itself
 *      under max_fainter(records[i]), which happens only when a fainter record of the same
 *      grey has a byte rounding putting its luma above that grey.  The residual dip there is
 *      inside STARFIELD_LUMA_ORDER_TOLERANCE.
 *
 * The walk runs from the faintest record to the brightest, one record at a time, and measures
 * each repair against max_fainter -- the brightest luma among the records already settled --
 * rather than against the immediate neighbour: measuring against the neighbour alone leaves a
 * record whose every neighbour dip sits inside the rounding band where it is, while the dips
 * add up along the array into a pair that is not inside it.  Repairing a record raises its
 * luma and could otherwise break the pairs above it: taken this way, every repair is made
 * against records that will not move again, and no repair can undo a pair the pass already
 * settled.  One walk is therefore enough.  The pass neither reads nor writes any point size,
 * so the size ordering starfield_magnitude_scale produced is untouched by it.
 *
 * count 0 or 1 is nothing to do.  records is caller-provided.
 * RANGE grey level: every records[i].grey and every channel of records[i].rgb is
 * within [0, 255]. */
void starfield_luma_order_pass(size_t count, struct star_colour_record *records);

#endif /* SKYFIELD_STARFIELD_H */
