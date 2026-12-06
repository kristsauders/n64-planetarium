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
 * Compass naming and aim-to-view (src/render/starfield.c).
 *
 * The two presentation helpers the tonight list of docs/specs/N64P-7-prd.yaml
 * EPIC-3 reads: the compass point an azimuth names, and the view an alt/az
 * place aims.  They sit beside starfield_apply_view because both keep the
 * struct star_view ranges and the azimuth convention it documents -- azimuth
 * measured north through east, the convention src/sky/sky.h's
 * sky_altaz_from_equatorial states -- so N is 0 degrees, E is 90, S is 180
 * and W is 270.  Both are float32 and allocate nothing.
 * ------------------------------------------------------------------------- */

/* Names the compass point an azimuth falls in: one of "N", "NE", "E", "SE",
 * "S", "SW", "W", "NW", the nearest of the eight 45-degree buckets measured
 * from north through east.  The bucket boundaries are 22.5 + 45*k degrees, so
 * an azimuth takes the point it is nearest to and a boundary itself takes the
 * point clockwise from it (22.5 is NE, 67.5 is E, and so on, and 337.5 is N
 * again).  The azimuth is normalised into [0, 360) with skytime_normalize_deg
 * before the bucket is picked, so a negative or over-360 input names the same
 * point as the value it wraps to.  The returned string is a literal of the
 * function; nothing is allocated.
 * RANGE finite angles: azimuth_degrees must be finite. */
const char *starfield_compass_direction(float azimuth_degrees);

/* Builds the look direction of an alt/az place into out: altitude_degrees is
 * clamped into [0, 90] and azimuth_degrees normalised into [0, 360) -- the
 * same two limits and the same two helpers starfield_apply_view keeps a view
 * within (RANGE view altitude, RANGE view azimuth) -- so a view aimed through
 * this helper stays inside the documented view limits however far past them
 * the place it is aimed at lies.  out is caller-provided; nothing is
 * allocated.
 * RANGE finite angles: altitude_degrees and azimuth_degrees must be finite. */
void starfield_view_aim(float altitude_degrees, float azimuth_degrees,
                        struct star_view *out);

/* ---------------------------------------------------------------------------
 * The tonight list (src/render/starfield.c).
 *
 * The "what's up tonight" gathering of docs/specs/N64P-7-prd.yaml EPIC-3: the
 * Moon, the five committed planets and the first ten rows of the committed
 * star name table, gathered at one instant and one site into a fixed list the
 * Z panel draws.  Plain float32 and no allocation: the list is a fixed-capacity
 * array, every name points into a committed table or a literal, and no
 * magnitude is read at runtime -- the star source is the committed table's own
 * order (already brightest first, by vmag then hr), so "the ten brightest" is
 * a row count, not a computation.
 *
 * The gate is uniform: an entry is kept only when its altitude is strictly
 * above ten degrees, for the Moon, the planets and the stars alike, with no
 * solar-elongation or daytime filtering (docs/specs/N64P-7-interview.yaml
 * Q03a and Q03b).  The order is descending altitude with ties broken by table
 * order then name: the builder gathers the Moon first, then the five committed
 * planets in the sky.h planet-name order, then the star table's rows, and the
 * ordered insert keeps equal altitudes in that gathered order (the name clause
 * is the final key of the documented rule; each body holds one table position,
 * so it never has to decide a pair).  At most one entry per body and at most
 * ten star entries hold because each body is gathered exactly once and the
 * star source is the first ten rows.
 * ------------------------------------------------------------------------- */

/* The tonight list's fixed capacity: one Moon, five committed planets and ten
 * star rows fill the slots exactly (docs/specs/N64P-7-prd.yaml "Capacity is
 * bounded at 16 entries"). */
#define STARFIELD_TONIGHT_CAPACITY 16

/* One row of the tonight list: the body's display name -- "Moon", a planet's
 * name, or a star's committed proper name from starfield_star_names -- its
 * geometric altitude and azimuth in degrees in the convention struct sky_altaz
 * documents (azimuth north through east, [0, 360)), and the eight-point
 * compass point starfield_compass_direction names for that azimuth. */
struct star_tonight_entry {
    const char *name;           /* display name, never NULL */
    float altitude_degrees;     /* geometric altitude, strictly above the gate */
    float azimuth_degrees;      /* [0, 360) degrees, north through east */
    const char *direction;      /* compass point of the azimuth, never NULL */
};

/* The gathered tonight list: count rows in entries[], ordered by descending
 * altitude, ties kept in the gathered (table) order.  The rows at index >=
 * count are untouched by a build.  reason is NULL whenever count > 0; when
 * count == 0 it is always set -- "Sun is up" when sky_sun_altitude is above
 * the horizon at the built instant and site, "nothing above 10 deg" otherwise
 * -- so an empty build never carries no reason (docs/specs/N64P-7-prd.yaml
 * US-4).  With the committed sixteen-body set the list is never actually
 * empty -- a 2026 scan over every whole-degree latitude and every ten-minute
 * instant finds the highest body never below 24.09 degrees (see
 * tests/c/render_main.c "the tonight list") -- so the reason path is the
 * defensive one the PRD's "never a blank panel" rule asks for. */
struct star_tonight_list {
    struct star_tonight_entry entries[STARFIELD_TONIGHT_CAPACITY];
    int count;              /* [0, STARFIELD_TONIGHT_CAPACITY] */
    const char *reason;     /* NULL unless count == 0 */
};

/* Gathers the tonight list for the instant in time and the site in observer:
 * the Moon through sky_moon_altaz, the five committed planet names (mercury,
 * venus, mars, jupiter, saturn -- the five the ROM draws, no Uranus, Neptune
 * or Pluto) through sky_planet_altaz, and the first ten rows of
 * starfield_star_names precessed to the equator and equinox of date and turned
 * into horizon places through sky_altaz_from_equatorial -- the same chain
 * starfield_label_anchor runs for a star's anchor.  Each gathered body is kept
 * only when its altitude is strictly above ten degrees, is inserted into
 * descending-altitude order (ties in the gathered order the struct documents),
 * and carries the compass point of its azimuth; when nothing is kept, out gets
 * the reason struct star_tonight_list documents.  out is caller-provided;
 * nothing is allocated.
 * RANGE finite angles: every field of time must be finite -- the struct
 * sky_time ranges src/sky/sky.h states for an instant apply -- and RANGE
 * latitude / RANGE longitude: observer obeys the struct sky_observer ranges. */
void starfield_tonight_build(const struct sky_time *time,
                             const struct sky_observer *observer,
                             struct star_tonight_list *out);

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
 * Label anchors, placement and culling (src/render/starfield.c).
 *
 * The text labels of docs/specs/N64P-6-prd.yaml EPIC-3 hang off a startup
 * anchor direction: a star's or a constellation's J2000 place precessed to the
 * equator and equinox of date and turned into the site-frame unit vector the
 * stars and the segment endpoints are held in, so a label is anchored in one
 * and the same frame as everything it is drawn over.  Each frame the anchor is
 * projected through the same cached basis the stars use (starfield_label_place
 * is starfield_project_vector plus the one rule the labels add), and a label
 * is drawn only where its anchor lands: behind the view, off the 320x240
 * screen or inside the reserved readout rectangle, the placement is reported
 * not visible with x and y at 0, the zeroed record a culled star or a skipped
 * segment leaves, so no caller can hand a culled label a coordinate to draw
 * at.
 * ------------------------------------------------------------------------- */

/* The reserved readout rectangle: the band of the screen the frame-time
 * readout owns.  A label whose anchor lands at x < STARFIELD_LABEL_RESERVED_MAX_X
 * and y < STARFIELD_LABEL_RESERVED_MAX_Y is skipped, so no label text is ever
 * drawn over the readout.  The rectangle covers the readout printed at (8, 12)
 * and both fail() lines at (8, 12) and (8, 28) of rom/main.c with the margin
 * their text needs; the two bounds are the PRD's decision
 * (docs/specs/N64P-6-prd.yaml EPIC-3), float32 literals as every other bound
 * here. */
#define STARFIELD_LABEL_RESERVED_MAX_X 120.0f
#define STARFIELD_LABEL_RESERVED_MAX_Y 42.0f

/* The glyph metrics the label-rectangle collision check of the draw stage
 * multiplies a label's character count by: the advance of the built-in debug
 * monospace font -- the font STARS_FONT_ID registers with
 * rdpq_font_load_builtin -- is 6 px per character (every glyph of the font's
 * own data carries that advance), and its glyph cell is 8 px tall (the font
 * bitmap is 8 rows).  rdpq_text_printf takes (x, y) as the text baseline and
 * the font's glyphs carry negative yoff, so the rectangle of a label of n
 * characters printed at baseline (x, y) is n * STARFIELD_GLYPH_ADVANCE_PX wide
 * and STARFIELD_GLYPH_HEIGHT_PX tall *above* the baseline -- y -
 * STARFIELD_GLYPH_HEIGHT_PX to y -- and the check that rectangle makes against
 * another is character-count multiplication alone -- host-testable without
 * libdragon because the metrics live here, in the render layer. */
#define STARFIELD_GLYPH_ADVANCE_PX 6.0f
#define STARFIELD_GLYPH_HEIGHT_PX 8.0f

/* Writes the startup label-anchor direction of the J2000 place
 * (ra_hours, dec_degrees) into out: it precesses the place to the equator and
 * equinox of date at time, converts the of-date place to the horizon frame of
 * the fixed Beacon site -- SKY_OBSERVER_BEACON, the site every packed star,
 * every segment endpoint and every body vector of this ROM is computed for --
 * and writes the site-frame unit vector of that horizon place, in the same
 * frame and the same convention starfield_unit_vector holds, so a label anchor
 * and the star or figure it names are computed once at startup and land in one
 * and the same frame.  out is caller-provided; nothing is allocated.
 * RANGE finite angles: ra_hours, dec_degrees and every field of time must be
 * finite, with dec_degrees within [-90, +90]; the ranges struct sky_radec and
 * struct sky_time state for an equatorial place and an instant apply here. */
void starfield_label_anchor(float ra_hours, float dec_degrees,
                            const struct sky_time *time,
                            struct star_unit_vector *out);

/* Places a label anchor through a basis built from the same look direction,
 * writing the same star_screen starfield_project_vector writes for the
 * direction the anchor points at -- the view centre lands at (160, 120) -- with
 * the one rule the labels add on top: a placement is reported with
 * visible == 0 and x and y at 0 when the anchor is behind the view (its
 * forward component is not clearly positive, the band starfield_project_vector
 * culls inside), when it lands off the 320x240 screen, or when it lands inside
 * the reserved readout rectangle (x < STARFIELD_LABEL_RESERVED_MAX_X and
 * y < STARFIELD_LABEL_RESERVED_MAX_Y).  The horizon is not a rule here: unlike
 * a segment endpoint, an anchor below the horizon is placed like any other --
 * the PRD's label culling names behind the view, off the screen and the
 * reserved rectangle only, and the startup tables keep what is drawn above
 * their own horizons.  out->size is left at the point size
 * starfield_project_vector leaves it at.  out is caller-provided; nothing is
 * allocated.
 * RANGE finite angles: every field of anchor and of basis must be finite, and
 * basis must be a basis starfield_build_basis produced. */
void starfield_label_place(const struct star_unit_vector *anchor,
                           const struct star_basis *basis,
                           struct star_screen *out);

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

/* ---------------------------------------------------------------------------
 * The committed bright-star name table (src/render/starfield.c).
 *
 * Twenty-five rows of HR number, proper name and J2000 position, generated by
 * tools/generate_star_names.py from data/bsc5.dat.gz through
 * src/skymodel/catalog.py and committed between the generated-block markers of
 * src/render/starfield.c.  The table and its row count are exposed here so
 * rom/main.c and the host harness link and read the same committed unit, and
 * so tests/test_star_names.py can hold the committed block against what the
 * generator gives.  Every row is inside the packer's 6.5 magnitude cut, so
 * every named star is in stars.bin and drawn (docs/specs/N64P-6-prd.yaml
 * US-3); the rows are ordered by (vmag, hr), brightest first.
 * ------------------------------------------------------------------------- */

/* One row of the table: the BSC5 / Harvard Revised number -- the catalog's own
 * primary key, unique among the kept records -- the curated proper name the
 * label pass draws for it (never empty), and the star's J2000 equatorial place
 * as the catalog record rounded to the nearest float32: right ascension in
 * [0, 24) hours and declination in [-90, +90] degrees. */
struct star_name_entry {
    int hr;            /* BSC5 / HR number, the catalog's primary key */
    const char *name;  /* curated proper name, e.g. "Sirius" */
    float ra_hours;    /* J2000 right ascension, [0, 24) hours */
    float dec_degrees; /* J2000 declination, [-90, +90] degrees */
};

/* The number of rows the table holds.  STARFIELD_STAR_NAME_COUNT and the
 * generated block's row count are one number stated twice: the array below is
 * declared with this bound, so a block that grows or shrinks without this
 * moving fails to compile, and tests/test_star_names.py refuses a committed
 * table that disagrees with the generator. */
#define STARFIELD_STAR_NAME_COUNT 25

/* The committed table itself: STARFIELD_STAR_NAME_COUNT rows, ordered by
 * (vmag, hr) from the brightest.  Defined in src/render/starfield.c between
 * the generated-block markers; nothing here allocates or mutates it, and a
 * reader walks it by index from 0 to STARFIELD_STAR_NAME_COUNT - 1. */
extern const struct star_name_entry starfield_star_names[STARFIELD_STAR_NAME_COUNT];

/* ---------------------------------------------------------------------------
 * The committed constellation full-name table (src/render/starfield.c).
 *
 * One row per distinct three-letter stick-figure feature id in
 * data/constellations/constellations.lines.json, each carrying the full IAU
 * constellation name the label pass draws -- never the three-letter id --
 * and the J2000 anchor at the normalised spherical mean of that id's
 * committed endpoint directions.  Where the JSON carries one id on more than
 * one feature, as it does for Serpens split into its head and tail line
 * groups, every committed endpoint direction of all of them is averaged into
 * that id's single anchor, so the table holds one row per id and not per
 * feature.
 *
 * The table is generated by tools/generate_constellation_names.py from the
 * committed JSON -- the anchors are derived from the file, never typed -- and
 * committed between the generated-block markers of src/render/starfield.c.
 * The table and its row count are exposed here so rom/main.c and the host
 * harness link and read the same committed unit, and so
 * tests/test_constellation_names.py can hold the committed block against the
 * JSON it is derived from (docs/specs/N64P-6-prd.yaml US-4).  The rows are in
 * first-appearance order of the ids in the JSON.
 * ------------------------------------------------------------------------- */

/* One row of the table: the three-letter stick-figure feature id exactly as
 * the committed JSON carries it (never empty), the full IAU constellation
 * name the label pass draws for it (never empty, and not the id itself), and
 * the anchor's J2000 equatorial place as the normalised spherical mean of
 * the feature's committed endpoint directions rounded to the nearest
 * float32: right ascension in [0, 24) hours and declination in [-90, +90]
 * degrees, the frame src/sky/sky.h states for an equatorial place. */
struct constellation_name_entry {
    const char *id;     /* three-letter feature id, e.g. "And" */
    const char *name;   /* full IAU constellation name, e.g. "Andromeda" */
    float ra_hours;     /* J2000 anchor right ascension, [0, 24) hours */
    float dec_degrees;  /* J2000 anchor declination, [-90, +90] degrees */
};

/* The number of rows the table holds: one per distinct feature id in
 * data/constellations/constellations.lines.json, the count the JSON's own ids
 * give.  STARFIELD_CONSTELLATION_NAME_COUNT and the generated block's row
 * count are one number stated twice: the array below is declared with this
 * bound, so a block that grows or shrinks without this moving fails to
 * compile, and tests/test_constellation_names.py derives the expected count
 * from the committed JSON and refuses a table or a macro that disagrees with
 * it -- the gate never hard-codes the number itself. */
#define STARFIELD_CONSTELLATION_NAME_COUNT 88

/* The committed table itself: STARFIELD_CONSTELLATION_NAME_COUNT rows, in
 * first-appearance order of the feature ids in the JSON.  Defined in
 * src/render/starfield.c between the generated-block markers; nothing here
 * allocates or mutates it, and a reader walks it by index from 0 to
 * STARFIELD_CONSTELLATION_NAME_COUNT - 1. */
extern const struct constellation_name_entry
starfield_constellation_names[STARFIELD_CONSTELLATION_NAME_COUNT];

#endif /* SKYFIELD_STARFIELD_H */
