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
 *   within [1, 3] pixels (STARFIELD_SIZE_MIN/MAX bounds: 1 and 3).  The
 *   magnitude limit is vmag 6.5 at every rung: the faintest star drawn is the
 *   packed stars.bin cutoff (tools/pack_catalog.py DEFAULT_LIMIT_MAG 6.5, the
 *   loader cap unchanged); BSC5 does hold fainter stars, but they are not
 *   packed and so never reach the screen.  The 1..3 px band is rung-
 *   independent: zooming changes which stars are visible, not a star's size,
 *   so no per-rung magnitude rule is needed.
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
 * RANGE view altitude: altitude_degrees is within [0, 90].
 *
 * fov_degrees is the horizontal field of view the zoom ladder steps through
 * (docs/specs/N64P-12-prd.yaml EPIC-1): the vertical field is 0.75x the
 * horizontal at every rung, the 4:3 ratio of the 320x240 screen.  A zero or
 * non-finite fov_degrees -- the zero-initialised case of a caller that does
 * not set the field -- is not an error but the rung-0 default: the basis and
 * the reference projection fall back to STARFIELD_FOV_X_DEGREES, 90 degrees,
 * so such a view projects exactly the fixed 90 x 67.5 degree view the layer
 * shipped with. */
struct star_view {
    float azimuth_degrees; /* look azimuth, [0, 360) degrees */
    float altitude_degrees; /* look altitude, [0, 90] degrees */
    float fov_degrees; /* horizontal field of view, degrees; the vertical
                        * field is 0.75x it; zero or non-finite falls back
                        * to the rung-0 default STARFIELD_FOV_X_DEGREES */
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
 * view of the view the basis was built from -- its fov_degrees field across
 * and 0.75x it up, the fixed 90 x 67.5 degree view when that field is zero
 * or non-finite -- the two numbers the tangent-plane mapping divides by,
 * stored so the per-star path does no trig. */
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
 * view onto the view's field of view -- the horizontal fov_degrees and 0.75x
 * it vertically, the fixed 90 x 67.5 degree view when fov_degrees is zero or
 * non-finite -- and the 320x240 screen, writing the result into out_screen.
 * A star at the look direction maps to (160, 120); a star higher above the
 * horizon than the look direction maps to a row above the centre (y < 120);
 * a star more than 90 degrees from the look direction, or landing off-screen,
 * is reported with out_screen->visible == 0.  out_screen is caller-provided;
 * nothing is allocated.
 * RANGE finite angles: star->altitude_degrees and star->azimuth_degrees must
 * be finite; RANGE view azimuth / RANGE view altitude: view obeys the struct
 * star_view ranges, and a zero or non-finite view->fov_degrees takes the
 * rung-0 default instead of being an error. */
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
 * The zoom ladder (src/render/starfield.c).
 *
 * The five-rung field-of-view ladder of docs/specs/N64P-12-prd.yaml EPIC-1:
 * rungs 0..STARFIELD_ZOOM_STEP_COUNT-1 with horizontal fields of view 90, 60,
 * 40, 25 and 10 degrees and the vertical field 0.75x the horizontal at every
 * rung -- the 4:3 ratio of the 320x240 screen.  The ladder lives here, in the
 * render layer, so no caller restates the rungs: starfield_fov_degrees
 * answers a rung's field, starfield_zoom steps a view one rung with both ends
 * clamped silently, and starfield_pan_scale turns a field into the pan-rate
 * factor rom/main.c multiplies the stick rate by.
 * ------------------------------------------------------------------------- */

/* The number of rungs the zoom ladder holds: rungs
 * 0..STARFIELD_ZOOM_STEP_COUNT-1, rung 0 the widest -- STARFIELD_FOV_X_DEGREES,
 * 90 degrees, the rung-0 default the projection path falls back to -- and the
 * last rung the narrowest, 10 degrees. */
#define STARFIELD_ZOOM_STEP_COUNT 5

/* The horizontal field of view in degrees of ladder rung step: 90 at rung 0,
 * 60 at rung 1, 40 at rung 2, 25 at rung 3 and 10 at rung 4.  A step outside
 * [0, STARFIELD_ZOOM_STEP_COUNT - 1] is clamped silently onto the end it is
 * past -- the same silent clamp starfield_zoom keeps at both ends of the
 * ladder -- so no caller can read past the ladder table.  The vertical field
 * is 0.75x this at every rung, which is what keeps the 4:3 screen's shape at
 * every zoom. */
float starfield_fov_degrees(int step);

/* Steps the field of view of view by delta_steps rungs and writes the new
 * rung back into view->fov_degrees: +1 moves one rung narrower (zoom in) and
 * -1 one rung wider (zoom out).  The rung the view sits at is the ladder rung
 * nearest its current fov_degrees -- a zero or non-finite field, the
 * zero-initialised case of a caller that does not set it, sits at rung 0, the
 * same fallback the projection path takes -- and the target rung is clamped
 * silently into [0, STARFIELD_ZOOM_STEP_COUNT - 1], so a step past either end
 * is a no-op that leaves the view untouched.  Returns 1 when the rung changed
 * and 0 when the clamped target was the rung the view was already at (a no-op
 * press at an end), so the caller can skip its cache rebuild on the no-op.
 * view is caller-provided; nothing is allocated. */
int starfield_zoom(struct star_view *view, int delta_steps);

/* The pan-rate factor of a field of view: fov_degrees / 90.0f, exactly 1.0 at
 * rung 0 -- the field the pinned pan behaviour was measured at -- and about
 * 0.111 at rung 4, the narrowest rung's fraction of the widest, so the stick
 * pans at a constant fraction of the visible field at every rung.  The factor
 * is float32 and nothing is allocated.
 * RANGE finite angles: fov_degrees must be a usable field of view -- a rung
 * value or any positive angle; a zero or non-finite field is outside the
 * documented range. */
float starfield_pan_scale(float fov_degrees);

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
 * The panel's direction line (src/render/starfield.c).
 *
 * The view readout docs/specs/N64P-11-prd.yaml EPIC-4 / US-8 prints: the
 * panel's direction line, the compass point the look azimuth names, the
 * azimuth as three digits and the altitude as a whole number, in the ticket's
 * 'S 180 / 30' form.  The formatter lives here, in the portable render layer,
 * so the panel's string is host-testable instead of formatted only in the
 * ROM's printf: it writes into a caller-provided buffer with no allocation
 * and no printf-family call of its own -- the harness prints the result --
 * and a buffer too small for the line is left untouched rather than
 * overflowed.
 * ------------------------------------------------------------------------- */

/* The buffer size the direction line needs at its longest: a two-character
 * compass point, a space, the three azimuth digits, " / " and the altitude's
 * sign and two digits -- "SW 359 / -90" is the longest line -- twelve
 * characters plus the NUL terminator.  A caller's buffer is this many bytes
 * or more, or the write does not happen at all (starfield_view_readout's
 * guard below). */
#define STARFIELD_READOUT_MAX_BYTES 13

/* Writes the panel's direction line of the look direction in view into out:
 * the compass point starfield_compass_direction names for the azimuth, a
 * space, the azimuth wrapped into [0, 360) with skytime_normalize_deg and
 * printed as three digits (000-359), " / " and the altitude as a whole
 * number -- truncated towards zero the way the tonight panel prints its
 * altitudes, after being clamped into the [-90, 90] display band, printed
 * zero-padded to two digits when positive and as sign plus magnitude when
 * negative, the panel's %02d -- and the NUL terminator.  The line is built
 * in a local buffer and copied out only when out can hold the longest
 * possible line: when out is NULL or out_size is under
 * STARFIELD_READOUT_MAX_BYTES nothing is written and out is left untouched,
 * so a too-small buffer is never overflowed and never truncated mid-glyph.
 * out is caller-provided; nothing is allocated.
 *
 * The formatter is total in the view's two fields, the exception the RANGE
 * finite angles rule leaves for it: a finite azimuth outside [0, 360) is
 * wrapped and a finite altitude outside [-90, 90] is clamped, so the line
 * always carries a wrapped three-digit azimuth and an in-band altitude.  A
 * non-finite field is undefined behaviour, as the header's rule states for
 * every entry point. */
void starfield_view_readout(const struct star_view *view, char *out,
                            size_t out_size);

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
 * tangents of the view's half fields of view: the horizontal fov_degrees and
 * 0.75x it vertically, the fixed 90 x 67.5 degree tangents when fov_degrees
 * is zero or non-finite.  Built once per view; out is caller-provided and
 * nothing is allocated.
 * RANGE view azimuth / RANGE view altitude: view obeys the struct star_view
 * ranges.  fov_degrees is the exception the RANGE finite angles rule leaves
 * for it: a zero or non-finite value takes the rung-0 default instead of
 * being an error. */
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
 * The altitude-0 horizon line (src/render/starfield.c).
 *
 * The flat horizon of docs/specs/N64P-11-prd.yaml EPIC-1: the gnomonic image
 * of the altitude-0 great circle through a view basis.  A great circle
 * projects to a straight line, and the line is computed from the basis alone
 * -- the site-up direction's components in basis coordinates -- so the
 * horizon pass costs one rebuild per view, not per frame, and needs no star
 * table.  The line is clipped to the 320x240 frame, and a view that leaves
 * the horizon off the screen (wholly above or below it, straight up or
 * straight down, or a near-zenith view whose line runs past the guard band
 * below) is reported not visible with every coordinate at 0, the zeroed
 * record a culled star or a skipped segment leaves, so no caller can hand a
 * near-asymptote coordinate to the rasteriser's fixed point.
 * ------------------------------------------------------------------------- */

/* The altitude-0 horizon line after clipping to the 320x240 frame: the
 * endpoints (x0, y0) and (x1, y1) in the same screen pixels struct
 * star_screen holds -- x a column within [0, 320], y a row from the top
 * within [0, 240] -- and visible, which is 1 when the line crosses the frame
 * and 0 when it does not (the horizon behind the view or wholly outside the
 * field of view, a straight-up or straight-down view, or endpoints past the
 * STARFIELD_GUARD_BAND bounds), in which case all four coordinates are 0. */
struct star_horizon {
    float x0; /* screen column of the first endpoint */
    float y0; /* screen row of the first endpoint */
    float x1; /* screen column of the second endpoint */
    float y1; /* screen row of the second endpoint */
    int visible; /* 1 when the clipped line crosses the frame */
};

/* Computes the altitude-0 horizon line of the view basis in basis and writes
 * it into out: the site-up direction is reconstructed with
 * starfield_unit_vector, taken in basis coordinates, and the directions with
 * a zero site-up component -- the horizon -- are the set the line collects,
 * intersected with the frame borders 0..320 x 0..240.  float32 throughout,
 * allocation-free, and never a NaN or an infinity: a view straight up or
 * straight down, one that leaves the horizon wholly off the screen, or one
 * whose endpoints would pass STARFIELD_GUARD_BAND_MIN_X/MAX_X and the Y pair
 * is reported with visible == 0 and all four coordinates at 0.  out is
 * caller-provided.
 * RANGE finite angles: every field of basis must be finite, and basis must be
 * a basis starfield_build_basis produced. */
void starfield_horizon_line(const struct star_basis *basis,
                            struct star_horizon *out);

/* ---------------------------------------------------------------------------
 * Sidereal rotation around an axis (src/render/starfield.c).
 *
 * The per-frame transform the time-flow ticket turns the precomputed star
 * vectors with (docs/specs/N64P-8-prd.yaml EPIC-2): while the speed ladder
 * runs, each kept star unit vector is rotated around the north celestial pole
 * axis -- the direction the ROM builds once from the observer latitude, at
 * altitude = observer latitude and azimuth north, the direction
 * starfield_unit_vector(latitude, 0) writes -- by the sidereal angle accrued
 * since the vectors were frozen, and the rotated vector is then projected
 * through the cached basis above.  The frozen draw table is never rewritten:
 * the helper writes into a caller-provided out.
 * ------------------------------------------------------------------------- */

/* Rotates the site-frame unit direction vec around the unit axis axis by
 * angle_degrees and writes the result into out: the Rodrigues rotation
 *     v' = v cos a + (k x v) sin a + k (k.v) (1 - cos a)
 * in float32 throughout -- the angle goes through sky_deg_to_rad and the two
 * trig values are sky_sinf and sky_cosf, so no double and no bare libc trig
 * appears here.  A vector on the axis is unchanged by any angle (its cross
 * product with the axis vanishes and its dot with it is 1), the rotation by 0
 * is the identity, and a unit input rotates to a unit output: the formula
 * keeps the component of v along the axis untouched and spins the component
 * perpendicular to it by the angle in the plane normal to the axis.  out is
 * caller-provided; nothing is allocated, and out may alias vec -- the three
 * components are computed into locals before the record is written.
 *
 * The angle's sense is the one the sky turns, and the frame says why: struct
 * star_unit_vector stores (north, east, up), which is a left-handed frame --
 * north cross east is minus up -- so the componentwise cross product in
 * storage order is the negative of the true physical cross product, and a
 * positive angle_degrees is a right-handed rotation by minus angle_degrees
 * about the axis.  For the north celestial pole axis that is exactly the
 * direction the sky turns: a star's hour angle grows with time and it sweeps
 * counterclockwise about the pole as seen facing north (checked against this
 * project's own alt/az reference), so the per-frame sidereal rotation feeds
 * the positive sidereal angle accrued since the freeze straight in and the
 * frozen vectors advance the way the sky does.  A caller that wants the
 * opposite sense negates the angle or the axis.
 * RANGE finite angles: angle_degrees must be finite, and vec and axis must be
 * unit-length site-frame directions -- the ranges struct star_unit_vector
 * states.  An axis that is not unit length scales the rotation instead of
 * spinning it, which no caller of the frozen-vector path does. */
void starfield_rotate_around_axis(const struct star_unit_vector *vec,
                                  const struct star_unit_vector *axis,
                                  float angle_degrees,
                                  struct star_unit_vector *out);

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

/* The reserved readout rectangle: the band of the screen the always-on
 * readouts own.  A label whose anchor lands at x < STARFIELD_LABEL_RESERVED_MAX_X
 * and y < STARFIELD_LABEL_RESERVED_MAX_Y is skipped, so no label text is ever
 * drawn over the readout.  docs/specs/N64P-11-prd.yaml US-6 moved the two
 * readout lines to STARS_PANEL_FONT_ID at x = STARFIELD_TITLE_SAFE_MARGIN_X,
 * baselines STARFIELD_TITLE_SAFE_MARGIN_Y + one and two glyph heights -- (32, 38)
 * and (32, 52) at the committed margins and the loaded font's 14 px bbox -- and
 * the rectangle moves with them (the PRD's data_model Decision: the reserved
 * readout rectangle and the readout position always move together).  Its bounds
 * name the readout box the label gate's witnesses leave room for: the frame-time
 * line's own box, 32 + 9 characters at the loaded 10 px advance = 122 across and
 * the frame-time baseline 52 plus one pixel down, the smallest pair that culls an
 * anchor printed on the readout and keeps the placement gate's x- and y-clear
 * witnesses (columns 122.99, row 59.97) visible; the fail() lines at (8, 12) and
 * (8, 28) stay inside it.  The date line's tail past column 122 is the same
 * unlabelled corner the old rectangle left past its own bound, and the two bounds
 * are float32 literals as every other bound here. */
#define STARFIELD_LABEL_RESERVED_MAX_X 122.0f
#define STARFIELD_LABEL_RESERVED_MAX_Y 53.0f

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
 * Title-safe text bounds (src/render/starfield.c).
 *
 * The TV title-safe area of docs/specs/N64P-11-prd.yaml: the band of the
 * 320x240 screen a consumer CRT is guaranteed to show, entered as the one
 * margin each side keeps clear.  The title-safe rectangle is the 320x240
 * screen minus that margin on every side -- columns
 * [STARFIELD_TITLE_SAFE_MARGIN_X, 320 - STARFIELD_TITLE_SAFE_MARGIN_X] and
 * rows [STARFIELD_TITLE_SAFE_MARGIN_Y, 240 - STARFIELD_TITLE_SAFE_MARGIN_Y],
 * the 32..288 x 24..216 band at the committed margins -- and it is the single
 * source of truth for the placement of the text this ticket adds or moves:
 * the compass labels of EPIC-2 and the status readouts of EPIC-3 are both
 * held inside it by starfield_text_inside_bounds below, so no caller
 * restates the safe-area coordinates.  The pre-existing body, star and
 * constellation labels of docs/specs/N64P-6-prd.yaml are not re-gated by
 * this rule; they stay where their own PRD pinned them.
 * ------------------------------------------------------------------------- */

/* The width of the title-safe border band one side of the 320x240 screen
 * keeps clear of text, in pixels: the horizontal inset of
 * docs/specs/N64P-11-prd.yaml's "about 32 px in horizontally" and the
 * vertical inset of its "24 px vertically", the two numbers the PRD's
 * Decision states.  Every title-safe bound is this margin measured off a
 * screen edge -- never a restated 288 or 216 -- so the rectangle follows the
 * margins and the margins are the one knob.  float32 literals, as every
 * other bound here. */
#define STARFIELD_TITLE_SAFE_MARGIN_X 32.0f
#define STARFIELD_TITLE_SAFE_MARGIN_Y 24.0f

/* 1 when the text rectangle of a label of chars characters printed with its
 * baseline at (x, y) lies inside the title-safe rectangle the two margins
 * above name, 0 when any part of it reaches past a bound.  The rectangle is
 * [x, x + chars * advance] x [y - height, y], in the baseline sense
 * STARFIELD_GLYPH_ADVANCE_PX and STARFIELD_GLYPH_HEIGHT_PX document: the
 * text grows to the right of the baseline column x and above the baseline row
 * y, one advance per character and one glyph height tall.  A rectangle whose
 * edge sits exactly on a bound is inside -- the boundary belongs to the safe
 * side -- so the check is the four inclusive comparisons of the rectangle's
 * two corners against the margin measured off each screen edge.  A non-finite
 * coordinate fails every comparison it touches and is reported outside, the
 * same arrangement starfield_segment_in_guard_band keeps, so an unusable
 * placement is never drawn.  This is the shared primitive the compass
 * placement (EPIC-2 US-3) and the moved readout (EPIC-3 US-6) both call;
 * nothing is allocated.
 * RANGE finite angles: x, y, advance and height must be finite; chars is the
 * label's character count and is at least 0. */
int starfield_text_inside_bounds(float x, float y, int chars,
                                 float advance, float height);

/* ---------------------------------------------------------------------------
 * The compass-point placements (src/render/starfield.c).
 *
 * The eight horizon labels of docs/specs/N64P-11-prd.yaml EPIC-2 / US-3:
 * N, NE, E, SE, S, SW, W and NW at their projected horizon positions, hidden
 * when off screen.  The point an azimuth names stays starfield_compass_direction's
 * 45-degree bucket -- no second name table exists here or anywhere -- and the
 * placement below is the maths the label pass needs: one horizon direction per
 * azimuth, projected through the cached basis the stars use, with the label
 * rules layered on top.  The pass is eight projections per rebuilt view cache,
 * not per frame: no trig beyond the one unit vector build, and nothing
 * allocated.
 * ------------------------------------------------------------------------- */

/* Places the compass label of one azimuth through a basis built from the same
 * look direction and writes the placement into out.  The label's place is the
 * horizon point of the azimuth -- altitude 0 at azimuth_degrees, one of the
 * eight 45-degree buckets starfield_compass_direction names -- built with
 * starfield_unit_vector and projected with starfield_project_vector, so the
 * placement lands bit for bit where a star of the same direction is drawn and
 * the behind-view and off-screen culls are the star path's own.  On top of
 * that projection the placement carries, in this order:
 *
 *   - the anchor offset: the baseline is lifted STARFIELD_GLYPH_HEIGHT_PX off
 *     the horizon point (out->y minus one glyph height), so the label sits
 *     above the horizon line instead of on it;
 *   - the reserved readout rectangle, the rule starfield_label_place adds,
 *     applied to the offset placement -- the position the text is drawn at,
 *     not the horizon point under it;
 *   - the title-safe rectangle: the text rectangle of a label of chars
 *     characters -- chars * STARFIELD_GLYPH_ADVANCE_PX wide by
 *     STARFIELD_GLYPH_HEIGHT_PX tall above the baseline, the rectangle
 *     STARFIELD_GLYPH_ADVANCE_PX and STARFIELD_GLYPH_HEIGHT_PX document --
 *     must lie inside the bounds starfield_text_inside_bounds checks, or the
 *     placement is reported not visible.
 *
 * Every not-visible record leaves with x and y at 0, the zeroed record a
 * culled star or a skipped label leaves, so no caller can hand a culled label
 * a coordinate to draw at, and no record ever carries a NaN or an infinity: a
 * non-finite coordinate fails the screen-bound comparisons on its way out and
 * is zeroed like every other culled placement.  out->size is left at the
 * point size starfield_project_vector leaves it at.  out is caller-provided;
 * nothing is allocated.
 * RANGE finite angles: azimuth_degrees and every field of basis must be
 * finite, and basis must be a basis starfield_build_basis produced; chars is
 * the label's character count and is at least 0. */
void starfield_compass_place(float azimuth_degrees, int chars,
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
 * Twilight background ramp (src/render/starfield.c).
 *
 * The background colour the frame loop clears the sky with
 * (docs/specs/N64P-8-prd.yaml EPIC-3): the Sun's geometric altitude walked
 * through the five twilight rung colours -- night, astronomical, nautical,
 * civil and day -- at the four altitude limits src/sky/twilight.c's ladder
 * decides its classes at, -18, -12, -6 and -0.8333 degrees.  The ramp
 * interpolates piecewise-linearly between the rung colours across the bands
 * their limits bound; the class decisions themselves live in
 * src/sky/twilight.c and are untouched here -- this is the colour the
 * renderer fills with, not a second ladder.
 *
 * The ramp clamps at both ends of the band: below -18 degrees the night
 * colour -- pure black, so the fixed deep-night smoke frame's background is
 * unchanged (docs/specs/N64P-8-interview.yaml Q03) -- and at or above
 * -0.8333 degrees the day colour.  The entry point is total in its angle,
 * the one exception to this header's finite-angle rule: the clamps are
 * decided by comparisons a NaN altitude fails, written so the NaN lands on
 * the night side instead of reaching the interpolation, so neither a NaN nor
 * an out-of-range channel can escape into out (docs/specs/N64P-8-prd.yaml
 * error_handling_rules: "no NaN can reach a fill colour").
 * ------------------------------------------------------------------------- */

/* Writes the twilight background colour of the Sun's geometric altitude
 * sun_altitude_degrees into out[0], out[1] and out[2] -- red, green and
 * blue, the same order starfield_bv_to_rgb writes -- each within [0, 255]:
 * the night colour below -18 degrees (and for a NaN altitude, which takes
 * the night side of the clamp), the rung colour the ramp interpolates to
 * between the limits inside the band, and the day colour at or above
 * -0.8333 degrees.  out is caller-provided; nothing is allocated. */
void starfield_twilight_rgb(float sun_altitude_degrees, uint8_t out[3]);

/* ---------------------------------------------------------------------------
 * The per-star fade factor (src/render/starfield.c).
 *
 * The fade curve of docs/specs/N64P-8-prd.yaml EPIC-3: as the Sun climbs
 * through the twilight band the stars vanish faint-first.  Each star's fade
 * window is its own slice of the band, mapped linearly onto vmag along the
 * same magnitude axis starfield_magnitude_scale walks -- the packed range
 * [STARFIELD_MAG_DIM, STARFIELD_MAG_BRIGHT] (0.0 .. 6.5) clamped at both
 * ends -- so the ordering the magnitude layer produces decides who fades
 * first: the window's lower edge runs from -18 degrees at the faint end
 * (vmag 6.5, the astronomical limit) to -6 degrees at the bright end (vmag
 * 0, the nautical limit), and the upper edge from -12 degrees at the faint
 * end to -0.8333 degrees at the bright end (the day limit).  The faintest
 * packed star therefore fades over [-18, -12] and the brightest over
 * [-6, -0.8333], the two windows the PRD's Decision names, and every
 * intermediate magnitude fades over the window its own vmag lands on.
 * ------------------------------------------------------------------------- */

/* The draw factor of a star of visual magnitude vmag at a Sun altitude of
 * sun_altitude_degrees: 1 when the Sun is at or below the star's window
 * lower edge (the star is undimmed), 0 when the Sun is at or above the
 * window upper edge (the star has vanished), and linear from 1 to 0 between
 * them.  The result is clamped onto [0, 1] and is always within that band;
 * the Sun altitude is clamped the same way the twilight ramp clamps it --
 * below the whole band every star is undimmed, at or above -0.8333 degrees
 * every star has vanished, and a NaN altitude takes the undimmed side
 * through the negated lower-edge test, so no NaN can reach a drawn channel
 * (docs/specs/N64P-8-prd.yaml error_handling_rules).  The draw stage
 * multiplies this factor into the star's grey and tint channels and skips
 * the star at factor 0; constellation lines do not fade.
 * RANGE finite angles / RANGE magnitude: sun_altitude_degrees and vmag must
 * be finite; a vmag outside the packed range takes the window of the end it
 * is past, the same clamp starfield_magnitude_scale applies.  A NaN vmag --
 * outside the caller-valid range -- is still deterministic: its clamp
 * comparisons fail, its window edges come out NaN, and the negated
 * lower-edge test returns 1, so a star of NaN magnitude can only ever be
 * drawn undimmed, never with a NaN factor. */
float starfield_star_fade(float sun_altitude_degrees, float vmag);

/* ---------------------------------------------------------------------------
 * The moon phase lit rows (src/render/starfield.c).
 *
 * The phase geometry of docs/specs/N64P-8-prd.yaml EPIC-4: the Moon is drawn
 * as a dark disc plus the strips of its lit part, and the helper here turns
 * the Moon's phase state -- the illuminated fraction
 * sky_moon_illuminated_fraction reports and the bright-limb side the phase
 * angle names -- into the screen-space integer spans the draw stage feeds
 * straight into rdpq fill rectangles.  No astronomy happens here: the helper
 * consumes those two phase outputs and nothing else, and the phase is never
 * drawn with a sprite or a texture -- the lit part is computed strips.
 *
 * The model is the half-ellipse terminator: the lit region of the disc is
 * bounded by the limb on the bright side and by the terminator, a
 * half-ellipse whose semi-major axis is the disc's radius along the vertical
 * and whose semi-minor axis is the radius times |2f - 1| horizontally -- a
 * diameter at the quarters (f = 1/2), bulging away from the bright limb into
 * the dark half as f grows to 1, and into the bright half as f shrinks to
 * 0.  The lit area that model gives is pi * r^2 * f at every f, which is the
 * number the host harness holds the summed spans against.
 *
 * The pixelisation samples each pixel at its centre: a pixel is a unit square
 * of the screen grid, the disc's centre sits at a grid corner, and a pixel is
 * lit when its centre lies inside the disc and strictly on the lit side of
 * the terminator.  Two rules follow from the PRD's error handling and are
 * held here rather than left to the caller: the illuminated fraction is
 * clamped onto [0, 1] -- a fraction outside it takes the end it is past, and
 * a NaN fraction takes 0 through the negated test, so no NaN can reach a
 * span -- and every emitted span is at least 1 px wide, so no subpixel
 * rectangle is dropped; a row whose lit interval holds no pixel centre emits
 * no span at all, which is what makes f near 0 draw only the dark disc and f
 * near 1 the full chord.
 * ------------------------------------------------------------------------- */

/* The largest disc radius the helper builds: a disc of radius r covers 2*r
 * rows and 2*r columns of the pixel grid, so r = 120 is the largest radius
 * whose disc still fits the 320x240 screen in either axis.  A radius_px
 * above this is clamped to it. */
#define STARFIELD_MOON_MAX_RADIUS_PX 120

/* One row of the lit disc: the row offset row from the disc's centre (rows
 * run over [-radius_px, radius_px - 1], the disc's centre sitting on the grid
 * corner above it) and the lit x-extent of that row, x0 through x1 inclusive,
 * as column offsets from the same centre.  x1 is never below x0: every span
 * holds at least one pixel centre, so the draw stage can hand each one
 * straight to a fill rectangle without a width test. */
struct moon_row_span {
    int row;
    int x0;
    int x1;
};

/* The lit rows of one disc, as starfield_moon_lit_rows writes them: the
 * spans of the lit rows only, in row order, count of them, and the clamped
 * radius they were built for.  count is within
 * [0, 2 * STARFIELD_MOON_MAX_RADIUS_PX] -- zero for an illuminated fraction
 * at or near 0, where the Moon is only the dark disc -- and the caller needs
 * radius_px back to draw the dark disc at the radius the spans were cut for.
 * out is caller-provided; nothing is allocated. */
struct moon_lit_rows {
    struct moon_row_span rows[2 * STARFIELD_MOON_MAX_RADIUS_PX];
    int count;
    int radius_px;
};

/* Writes the lit rows of a disc of radius radius_px whose illuminated
 * fraction is illuminated_fraction and whose bright limb is the side
 * bright_side names, into out.  bright_side is the side the position angle
 * puts the lit limb on: 0 is the left limb (a waning Moon), anything else is
 * the right limb (a waxing Moon); the left-lit rows are the exact mirror of
 * the right-lit ones.  The illuminated fraction is clamped onto [0, 1] --
 * below 0 it takes the dark end and emits no spans at all, above 1 the full
 * chord -- and radius_px is clamped onto
 * [1, STARFIELD_MOON_MAX_RADIUS_PX]; a NaN illuminated fraction takes 0
 * through the negated clamp test, so no NaN can reach a span.  RANGE
 * fraction is the output of sky_moon_illuminated_fraction, side is the side
 * derived from sky_moon_phase_angle_degrees, and radius_px is the marker's
 * own radius (the ROM's moon marker, 6 px, keeps the disc on screen); out
 * must be a struct moon_lit_rows, never NULL. */
void starfield_moon_lit_rows(float illuminated_fraction, int bright_side,
                             int radius_px, struct moon_lit_rows *out);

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
