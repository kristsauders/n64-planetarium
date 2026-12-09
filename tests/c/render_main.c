/* tests/c/render_main.c -- a standalone host check of src/render/starfield.c.
 *
 * Built and run standalone with the library's own host flags, compiling each unit
 * with `-std=c99 -Wall -Wextra -Werror -O2 -I .` and linking against src/render/
 * starfield.c, the src/sky/ units it reaches (coords.c for the trig wrappers,
 * time.c for the skytime_normalize_deg that starfield_apply_view wraps azimuth
 * through, and observer.c to resolve the link) and the three src/sky/ units the
 * body placement rows call (sun.c, moon.c and planets.c), then `-lm`.  It uses no
 * test framework, allocates nothing, and holds the projection to the geometry it
 * is documented to produce, printing a pass/fail line per assertion and exiting 0
 * only when every one holds (exit 1 on any failure).
 *
 * Argument-free it prints the fixed sections below, in order, each with its
 * declared rows.  With an argv it is a mode runner: each of the 24 section
 * modes (centre, fov-span, zoom-ladder, zoom-rows, zoom-edge, cull, off-screen,
 * magnitude, tint, bv-oracle, luma-order, apply-view, bodies, labels, tonight,
 * rotation, sidereal-parity, twilight, fade, moon, title-safe, horizon, compass,
 * readout) prints only that section's rows, then the checks tally and a
 * `result PASS|FAIL` line.  Six further modes are the folded final-acceptance
 * emitter modes -- rotate, parity, phase and moon-rows from N64P-8, and sweep
 * and guard from N64P-11 -- which take their workload on the command line
 * after the mode name and print the acceptance rows in their original formats;
 * a malformed workload or a size mismatch names the mode on stderr and exits 2,
 * the emitter convention, and an unknown mode names itself on stderr and exits
 * 1, the harness's failure status.
 *
 * What it checks, matching the build-order step 3 part 1 spec:
 *
 *   1. the view centre: a star at exactly the look direction (az 180, alt 30)
 *      lands at (160, 120) within half a pixel and is visible;
 *   2. the fixed 90 x 67.5 degree FOV span: a star at the tangent-plane edge of
 *      the 90 degree horizontal field lands at the x edge (column 320, just past
 *      the last drawn column 319, reported invisible) and its mirror at the left
 *      edge (column 0), the horizon staying level at row 120; the pure 33.75
 *      degree vertical edges land at row 0 (the high edge, visible) and at row
 *      240 (just past 239, invisible).  The bead's literal 45 degree *azimuth*
 *      offsets at altitude 30 are also checked: at constant altitude a 45 degree
 *      azimuth offset is only a ~38.7 degree tangent-plane offset, so it lands
 *      inside the field (near columns 285 and 34), which is the geometry the
 *      gnomonic projection actually defines; the true tangent-plane edge is the
 *      pure case.
 *   3. the vertical direction: screen rows grow downward from row 0 at the top,
 *      so a star at altitude 45 (15 degrees above the look direction) is drawn
 *      above the centre row and one at altitude 15 below it, mirrored about
 *      row 120 -- a sky flipped upside down fails here and not only at the
 *      clipped edges.
 *   4. the > 90 degree cull: a star 91 degrees from the look direction is
 *      invisible with finite, small coordinates.
 *   5. the off-screen rule: a star that projects outside the screen is invisible.
 *   6. the magnitude map: a 0.0 .. 6.5 sweep in 0.1 steps is non-increasing and
 *      stays in [1, 3] px, and the packed breakpoints and everything past them
 *      clamp to the size bound of that end.
 *   7. the look-direction delta: azimuth wraps into [0, 360) and altitude clamps
 *      into [0, 90] for wraps past 360 and below 0 and for altitude past the bounds.
 *   8. the B-V tint (starfield_bv_to_rgb): every channel of a printed case sits inside
 *      0..255, and the colours the layer is meant to produce hold at the cases it
 *      prints -- blue above red at B-V -0.4 and red above blue at B-V 2.0, a gap of at
 *      least 100 channels at both ends of the colour sweep (the saturation the boost is
 *      there for), red non-decreasing and blue non-increasing along each side of the
 *      fit's 6600 K branch join, every channel of a colour up to B-V 2.0 clear of the
 *      0 and 255 bounds, channels within 8 of each other at the near-neutral B-V 0.47,
 *      black at grey 0 for every colour, a Rec. 601 luma that never rises more than a
 *      unit above the grey it was given, stays within a unit of it whenever no channel
 *      of it was clamped at 255, and stays non-decreasing along the grey ramp at a fixed
 *      colour (the clamped-at-255 drops under it are the ones the mapping documents, and
 *      are held to 50), three channels equal
 *      to grey for the NaN colour index, the colour of the end it is past for a
 *      colour index outside the packed range, and black or grey 255 for a grey outside
 *      the 8-bit range.  Each case is also printed as a `tint
 *      case=... bv=... grey=... r=... g=... b=...` data row, which the render gate
 *      compares against the same mapping implemented in double.
 *   9. a fixed set of B-V colour cases -- a finite blue-white, a finite orange-red, both
 *      ends of the packed range where the boost saturates, both out-of-range clamped
 *      colour indices and the NaN sentinel -- printed as `bvcase name=... bv=... grey=...
 *      r=... g=... b=...` data rows for the host oracle gate
 *      (tests/test_render_starfield_c.py) to compare byte for byte against its reference.
 *      These rows carry no check() call, so they do not move the check counter above.
 *  10. the cross-colour luma order (starfield_luma_order_pass): a 27-record draw array
 *      built the way the draw table builds it -- magnitudes 0.0 .. 6.5 in 0.25 steps
 *      through starfield_magnitude_scale and rom/main.c's grey ramp, coloured by a cycle
 *      over the ends of the packed B-V range, the near-neutral point and both saturating
 *      warm colours -- has its luma measured before and after the pass, and the pass
 *      leaves no pair, adjacent or not, with the fainter record brighter than the brighter
 *      one; the point sizes along that array never rise either, so the size order the
 *      magnitude layer produced still matches the luma order the pass produced; a blue-white
 *      record at grey 255 next to a near-neutral record at grey 248 starts out dimmer than
 *      its fainter neighbour and ends up at or above it; three records of one grey whose
 *      every neighbour dip sits inside STARFIELD_LUMA_ORDER_TOLERANCE, while their outer
 *      pair does not, show that the guarantee is measured against every fainter record
 *      rather than against the neighbour alone; every record the pass did change kept its
 *      grey, moved each of its channels toward that grey without passing it, shrank its
 *      chroma and raised its luma; and an array that is already ordered (the sweep's
 *      faintest six magnitudes) and a one-record array come out byte for byte as
 *      starfield_bv_to_rgb wrote them.  Each case is also printed as a `lumaorder
 *      kind=... case=... vmag=... bv=... size=... grey=... before=... after=...
 *      luma_before=... luma_after=...` data row, which the render gate compares against
 *      the same pass implemented in double.
 *
 *  11. the seven body places at the fixed instant: the Sun, the Moon and the
 *      five visible planets are computed at 2026-11-29 03:00:00 UTC over
 *      Beacon -- the one instant rom/main.c fixes -- through the same three
 *      src/sky/sky.h entry points bodies_precompute uses, each place held to
 *      the [-90, 90] altitude and [0, 360) azimuth bands and printed as a
 *      `body name=... alt=... az=...` data row the render gate compares
 *      against its own Skyfield reference within the tolerance it states next
 *      to that test.
 *  12. label placement and culling (starfield_label_anchor and
 *      starfield_label_place): seven hand-picked anchor places -- at the look
 *      direction, 180 degrees behind it, past a screen edge, inside the
 *      reserved readout rectangle, clear of each of its two bounds, and below
 *      the horizon but in front of the view -- are placed through the opening
 *      view's basis at the fixed instant, each held to its rule and printed as
 *      a `label case=... alt=... az=... x=... y=... visible=...` data row; the
 *      anchors of all 25 committed name-table stars are held to be the unit
 *      vector of their precessed alt/az -- the frame rom/main.c's
 *      endpoint_precompute builds -- and are placed and printed as
 *      `labelstar index=... hr=... alt=... az=... x=... y=... visible=...`
 *      data rows the label oracle (tests/test_label_harness_c.py) recomputes
 *      from the committed table.
 *  13. the tonight list (starfield_tonight_build) at three committed instants
 *      over Beacon -- the fixed instant 2026-11-29 03:00 UTC, a 2026 DST-window
 *      night instant (2026-08-01 04:00 UTC) and a daytime instant (2026-11-29
 *      15:00 UTC, which also witnesses that no daytime filter drops the bodies
 *      above the gate): every listed entry clears the strict 10-degree gate,
 *      the altitudes are non-increasing, at most 10 entries carry a committed
 *      star name, no body is listed twice, every name is a committed body or
 *      star name, the count fits the fixed capacity, every entry's compass
 *      direction matches its azimuth, and the reason contract holds (NULL when
 *      the list is non-empty; the Sun-matching string when it is empty).  Each
 *      listed entry is also printed as a `tonight inst=... entry=...
 *      alt=... az=... dir=... name=...` data row.  With the committed
 *      sixteen-body set the list is never empty at any latitude or instant (a
 *      2026 scan over every whole-degree latitude and every ten-minute instant
 *      finds the highest body never below 24.09 degrees), so the empty-build
 *      reason rows are the defensive contract the PRD's "never a blank panel"
 *      rule asks for, held conditionally.
 *  14. the sidereal rotation (starfield_rotate_around_axis): the north
 *      celestial pole axis of the project's observer -- altitude = latitude,
 *      azimuth north, the PRD's Decision -- built with starfield_unit_vector
 *      at SKY_OBSERVER_BEACON's latitude and held to be a unit vector north
 *      and up; the rotation by 0 reproduces its input vector; a vector on the
 *      axis is unchanged by a 15 degree rotation; the 15 and 90 degree
 *      rotations of the opening-view direction move it off its input and keep
 *      its length at 1 within 1e-6, as do the identity and the axis rows.
 *      Each case is also printed as a `rotate index=... kind=... vn=... ve=...
 *      vu=... an=... ae=... au=... angle=... on=... oe=... ou=... norm=...`
 *      data row, which the rotation oracle in tests/test_render_starfield_c.py
 *      compares against the Rodrigues formula implemented independently in
 *      double within 1e-5 per component.
 *  15. the sidereal projection parity (docs/specs/N64P-8-prd.yaml EPIC-2 /
 *      US-2): for three J2000 equatorial places near the opening view, the
 *      vector frozen at 2026-11-29 03:00 UTC, rotated around the pole axis by
 *      the sidereal angle accrued to 04:00 UTC and projected through the
 *      opening view's basis lands on the same pixel as the place recomputed
 *      directly at 04:00 UTC, within the 0.05 px pairing band; the delta also
 *      moves each place tens of pixels off where the frozen vector projects,
 *      so a missing or sign-flipped rotation cannot hide.  Each case is also
 *      printed as a `siderealpar case=... ra=... dec=... dx=... dy=...
 *      moved=... frozenvis=... rotvis=... dirvis=...` data row.
 *  16. the twilight background ramp (starfield_twilight_rgb,
 *      docs/specs/N64P-8-prd.yaml EPIC-3): ten fixed altitudes -- the two
 *      clamp rows the PRD's error handling rule names (-30 below the rung
 *      band, +20 above it) and the rung, band-centre and in-band rows (-20,
 *      -18, -15, -12, -9, -6, -4, 0) -- are printed as `twilight index=...
 *      alt=... r=... g=... b=...` data rows, and the harness holds what it
 *      can without an oracle: -18 degrees and below exactly the night colour
 *      (0, 0, 0), the day clamp flat above the day limit, every channel
 *      non-decreasing as the altitude climbs, the ramp leaving the night
 *      colour inside the band, and a NaN altitude taking the night branch so
 *      no NaN can reach a fill colour.  The per-row colours are the twilight
 *      oracle in tests/test_render_starfield_c.py to pin against its
 *      independently written Python ramp, within one per channel.
  *      17. the per-star fade factor (starfield_star_fade,
 *      docs/specs/N64P-8-prd.yaml EPIC-3): four magnitudes -- the packed
 *      range ends 0.0 and 6.5 and the intermediates 2.5 and 4.5 -- at nine
 *      altitudes (-30 below the band, the -18/-14/-12/-9 window rows, the
 *      -6 bright-star lower edge, -4 and -0.8333 inside the bright window
 *      and 0 above the band) are printed as `fade index=... alt=...
 *      vmag=... factor=...` data rows, and the harness holds what it can
 *      without an oracle: every factor within [0, 1], the factor
 *      non-increasing in vmag at every altitude, the faint-first -14 row
 *      (the vmag 6.5 star more faded than the undimmed vmag 0 star), the
 *      four window-endpoint rows exact (vmag 6.5: 1 at -18, 0 at -12; vmag
 *      0: 1 at -6, 0 at -0.8333), the band clamps (below -18 every vmag
 *      undimmed, at or above -0.8333 every vmag gone), vmags outside the
 *      packed range taking the endpoint's window, and a NaN altitude taking
 *      the undimmed side so no NaN can reach a drawn channel.  The per-row
 *      factors are the fade oracle in tests/test_render_starfield_c.py to
 *      pin against its independently written Python window walk, within
 *      1e-4.
 *  18. the moon phase lit rows (starfield_moon_lit_rows,
 *      docs/specs/N64P-8-prd.yaml EPIC-4): the disc at the ROM's 6 px moon
 *      marker radius is lit row by row at five illuminated fractions (0,
 *      0.25, 0.5, 0.75, 1) -- printed as `moonarea index=... fraction=...
 *      radius=... area=...` data rows -- and the summed lit area is held to
 *      the analytic pi*r^2*f within 5 percent, the dark end emitting no span
 *      at all.  Three out-of-band or near-dark fractions (-0.2, 1.2, 0.02)
 *      are printed as `moonedge index=... fraction=... count=... area=...`
 *      data rows and held to the clamp contract: below 0 the dark end, above
 *      1 the full chord exactly, and a fraction near 0 still only the dark
 *      disc.  A 0.05-step sweep holds every emitted span at least 1 px wide
 *      and inside the disc's box, and the two bright sides as exact mirrors.
 *      At the three committed phase instants -- the fixed instant, the
 *      2026-11-17 11:47 UTC waxing quarter and the 2026-12-01 06:08 UTC
 *      waning quarter -- the rows are built at the fraction
 *      sky_moon_illuminated_fraction reports and the side
 *      sky_moon_phase_angle_degrees names (waxing right, waning left),
 *      printed as `moonphase inst=... fraction=... phase=... side=...
 *      area=... radius=...` plus per-row `moonspan inst=... row=... x0=...
 *      x1=...` data rows, and held to the analytic area within the same 5
 *      percent and to the waxing-right / waning-left sides.  The phase state
 *      at those instants is the phase oracle in tests/test_render_starfield_c.py
 *      to pin against skymodel.moon, within the committed vector bands.
 *  19. the title-safe text bounds (starfield_text_inside_bounds,
 *      docs/specs/N64P-11-prd.yaml EPIC-2 US-3 / EPIC-3 US-6): eight fixed
 *      placements -- inside, flush against the bounds and one pixel past
 *      each bound, for single-char and multi-char labels alike -- are held
 *      against the 32..288 x 24..216 rectangle the header's two margins
 *      name, at the debug font's own STARFIELD_GLYPH_ADVANCE_PX and
 *      STARFIELD_GLYPH_HEIGHT_PX, and printed as `titlesafe case=... x=...
 *      y=... chars=... advance=... height=... inside=...` data rows the
 *      render gate recomputes from the header's margins.
 *  20. the altitude-0 horizon line (starfield_horizon_line,
 *      docs/specs/N64P-11-prd.yaml EPIC-1 / US-1): seven fixed views -- the
 *      below-horizon -20, the level 0 and the opening altitude 30 (at az 90,
 *      witnessing the line's levelness against azimuth), the 70 that leaves
 *      the horizon wholly below the screen, the near-zenith 85 whose line
 *      row passes the guard band, and the degenerate 90 and -90 -- are each
 *      held to the verdict its geometry gives and printed as a
 *      `horizon case=... alt=... az=... x0=... y0=... x1=... y1=...
 *      visible=...` data row; every visible line is held level with its
 *      endpoints inside the 0..320 x 0..240 frame, the not-visible records
 *      zeroed, no endpoint a NaN or an infinity, and the three crossing rows
 *      held to the row the nearest horizon point projects to through the
  *      same basis within 0.01 px.
  *  21. the compass-point placements (starfield_compass_place,
  *      docs/specs/N64P-11-prd.yaml EPIC-2 / US-3): the eight 45-degree
  *      compass points at altitude 0 through the four named views -- az 180
  *      alt 30, az 90 alt 0, az 0 alt 60 and az 270 alt -15 -- plus four
  *      witness placements (one in the reserved readout rectangle and one
  *      past each of the four title-safe bounds), each held to its expected
  *      visible verdict and printed as a
  *      `compass case=... az=... alt=... x=... y=... visible=...` data row.
  *      The row's az and alt name the VIEW (the same sense the horizon rows
  *      use); the compass point is the case's bucket: cases 0..31 are the
  *      four view groups of eight, case 8*g + b is view g's bucket b (azimuth
  *      45*b, the bucket order starfield_compass_direction names: 0 is N, 2
  *      is E, 4 is S and 6 is W), and cases 32..36 are the witnesses the case
  *      table below documents.  A visible placement is held to land at its
  *      horizon point's column and one glyph height above its row, the
  *      title-safe and reserved-rectangle witnesses are held to be culled
  *      with x and y at 0 while their horizon points are on screen and clear
  *      of the other rules, and no record carries a NaN or an infinity.
  *  22. the panel's direction line (starfield_view_readout,
  *      docs/specs/N64P-11-prd.yaml EPIC-4 / US-8): the ten named views of
  *      the committed case table -- the panel's own example az 180 alt 30,
  *      the two axis views az 0 alt 0 and az 359 alt -1, the high east
  *      az 100 alt 89, the compass gate's west view az 270 alt -15, the two
  *      azimuth-wrap witnesses (az -22 and az 382.5), the S/SW bucket
  *      boundary az 202.5 and the two altitude-clamp rows (alt 95 and
  *      alt -95) -- are each fed through the formatter into a buffer of
  *      exactly STARFIELD_READOUT_MAX_BYTES and held to the direction line
  *      the case table names, printed as a
  *      `readout case=... az=... alt=... text=...` data row the label
  *      oracle recomputes at exact string equality; the wrap is also held
  *      here -- the three-digit field of an out-of-range azimuth is the
  *      wrapped azimuth's own -- and the buffer guard is held with a
  *      buffer one byte short of the maximum (left untouched) and the
  *      maximum-sized buffer (receives the full line).
  *  23. the zoom ladder (starfield_fov_degrees, starfield_zoom and
  *      starfield_pan_scale, docs/specs/N64P-12-prd.yaml EPIC-1): every rung's
  *      horizontal field of view is held to the ladder the PRD names (90, 60,
  *      40, 25 and 10 degrees, rung 0 the fixed default), a +1 step from rung
  *      0 lands on 60 degrees and reports a change, a -1 step at rung 0 and a
  *      +1 step at rung 4 clamp silently and report no change with the field
  *      left untouched, and the pan-rate factor is exactly 1.0 at rung 0 and
  *      about 0.111 at rung 4.
  *  24. the per-rung projection rows (docs/specs/N64P-12-prd.yaml EPIC-4 /
  *      US-5): one row set per rung of the zoom ladder -- the centre star,
  *      the rung-edge star, the beyond-cull star, the horizon row and the
  *      compass row -- driven by starfield_fov_degrees so the harness never
  *      restates the ladder: the centre star lands at (160, 120) at every
  *      rung, the direction half the rung's horizontal field from the look
  *      direction lands on the screen-edge column (the boundary one past the
  *      last drawn column 319, reported invisible) at every rung, a direction
  *      91 degrees from the look direction is invisible and zeroed at every
  *      rung (the cull bound is angular separation and the field of view
  *      never reaches it), the horizon row moves strictly down and off the
  *      bottom of the screen as the rung narrows, and the S compass point is
  *      visible one glyph height above the horizon row at rung 0 and culled
  *      at the narrower rungs.  The rung-4-subset-of-rung-0 relation is the
  *      visibility pair: a direction a quarter of the two end rungs' fields
  *      added off the look direction -- inside the 90 degree field, outside
  *      the 10 degree one -- is visible at rung 0 and invisible at rung 4.
   *      Each row is printed as a `zoomrow case=... rung=... az=... alt=...
   *      x=... y=... visible=...` data row the render gate parses.
   *  25. the narrow-rung edge rows (docs/specs/N64P-12-prd.yaml EPIC-3 /
   *      US-4): the edge rules the narrow rungs put under test, held at every
   *      rung -- a segment with both endpoints inside the field is drawable at
   *      every rung, while a segment with a below-horizon endpoint, a
   *      behind-view endpoint or an endpoint the narrowest rung pushes past the
   *      unwidened guard band is skipped whole with every coordinate zeroed
   *      (nothing is partially clipped, and an off-screen endpoint inside the
   *      band is kept at its projected column for the RDP scissor to clip);
   *      a label anchor that lands inside the reserved readout rectangle at a
   *      narrow rung is skipped with the zeroed record and placed at the wider
   *      rungs, a compass mark whose text rectangle crosses the title-safe
   *      bottom bound at the narrowest rung is skipped there and placed at the
   *      rungs above it, and the near-zenith alt 85 horizon is rejected with
   *      zeroed coordinates at every rung.  The segment rows print as
   *      `segrow rung=... kind=... aaz=... aalt=... baz=... balt=... sx=...
   *      sy=... ex=... ey=... drawable=...`, the label rows as `labrow
   *      rung=... anchor=... az=... alt=... x=... y=... visible=...` and the
   *      compass rows as `cmprow rung=... az=... x=... y=... visible=...`
   *      data rows the render gate parses.
   *
   * Everything but the body, labelstar, tonight, siderealpar and moonphase
   * rows is pure geometry; the body, labelstar, tonight, siderealpar and
   * moonphase rows are the places that call sky_time_build (and sky_precess
   * for the body and labelstar places), and they build committed instants
   * rather than advancing a clock. The readout rows are pure string
   * formatting: no place is computed for them. The six folded emitter modes
   * (rotate, parity, phase, moon-rows, sweep, guard) follow the same rule:
   * the parity and phase rows build the instant they are given through
   * sky_time_build (and sky_precess for the parity places), and the rotate,
   * moon-rows, sweep and guard rows are pure geometry or string formatting
   * over their workload -- the sweep builds its view bases from the azimuth
   * and altitude it is given, and no place or instant is computed.
   */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"
#include "src/sky/sky.h"

/* Float32 comparison helpers with explicit epsilon bands. */
static int float_close(float got, float want, float epsilon)
{
    return isfinite(got) && fabsf(got - want) <= epsilon;
}

static int float_band(float got, float low, float high)
{
    return isfinite(got) && got >= low && got <= high;
}

static int failures;
static int checks;

static void check(const char *name, int ok, const char *detail)
{
    ++checks;
    if (ok) {
        printf("PASS %s\n", name);
    } else {
        ++failures;
        printf("FAIL %s %s\n", name, detail);
    }
}

/* Projects one star (star_az, star_alt) against the view (view_az, view_alt). */
static void project(float view_az, float view_alt, float star_az, float star_alt,
                    struct star_screen *out)
{
    struct sky_altaz star;
    struct star_view view = {0};

    star.altitude_degrees = star_alt;
    star.azimuth_degrees = star_az;
    view.altitude_degrees = view_alt;
    view.azimuth_degrees = view_az;
    starfield_project(&star, &view, out);
}

/* Centre tolerance: half a pixel, well above the float32 rounding of the basis
 * dot products (~1e-7 of a unit vector scaled by 160 px) and well below a wrong
 * centre. */
#define CENTRE_EPS 0.5f
/* Edge tolerance: how close a FOV-edge star must land to the bound it is meant
 * to reach, in pixels.  The tangent-plane edge lands at 320 / 240, one past the
 * last drawn column and row, so the band spans that landing. */
#define FOV_EDGE_EPS 1.0f
/* Span tolerance for the mid-field azimuth-offset landing points. */
#define SPAN_EPS 0.5f
/* Symmetry band on the left/right mirror of a horizontal span. */
#define SYM_EPS 0.05f
/* Tolerance on a wrapped azimuth and a clamped altitude, in degrees. */
#define WRAP_EPS 1e-3f
/* Size tolerance on a magnitude clamp landing, in pixels. */
#define MAG_CLAMP_EPS 1e-5f

static void test_centre(void)
{
    struct star_screen screen;
    char detail[192];

    project(180.0f, 30.0f, 180.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("centre: look direction projects to (160, 120)",
          screen.visible == 1 && float_close(screen.x, 160.0f, CENTRE_EPS)
              && float_close(screen.y, 120.0f, CENTRE_EPS),
          detail);
}

static void test_fov_span(void)
{
    struct star_screen screen;
    char detail[256];
    float right_mid_x;
    float left_mid_x;
    float high_alt_y;
    float low_alt_y;

    /* Mid-field horizontal span at the bead's literal 45 degree azimuth offsets
     * (altitude 30).  At constant altitude this is only a ~38.7 degree tangent
     * plane offset, so both stars land inside the field, mirrored about column
     * 160. */
    project(180.0f, 30.0f, 225.0f, 30.0f, &screen);
    right_mid_x = screen.x;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov span: az +45 at alt 30 lands on the right half, visible",
          screen.visible == 1 && float_close(screen.x, 285.5617f, SPAN_EPS)
              && screen.x > 200.0f,
          detail);

    project(180.0f, 30.0f, 135.0f, 30.0f, &screen);
    left_mid_x = screen.x;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov span: az -45 at alt 30 lands on the left half, visible",
          screen.visible == 1 && float_close(screen.x, 34.4383f, SPAN_EPS)
              && screen.x < 120.0f,
          detail);

    snprintf(detail, sizeof(detail), "right offset=%.6f left offset=%.6f",
             (double)(right_mid_x - 160.0f), (double)(160.0f - left_mid_x));
    check("fov span: horizontal span is symmetric about column 160",
          float_close(right_mid_x - 160.0f, 160.0f - left_mid_x, SYM_EPS),
          detail);

    /* The true tangent-plane horizontal FOV edge: the star 45 degrees from the
     * look direction in the screen x plane (up component zero).  It lands at
     * column 320, just past the last drawn column 319, reported invisible, and
     * its mirror at column 0, with the horizon level at row 120. */
    project(180.0f, 30.0f, 229.1066f, 20.7048f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: +45 deg tangent-plane horizontal edge lands near x=319/320",
          screen.visible == 0 && float_close(screen.x, 320.0f, FOV_EDGE_EPS)
              && float_close(screen.y, 120.0f, FOV_EDGE_EPS),
          detail);

    project(180.0f, 30.0f, 130.8934f, 20.7048f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: -45 deg tangent-plane horizontal edge lands near x=0",
          screen.visible == 0 && float_close(screen.x, 0.0f, FOV_EDGE_EPS)
              && float_close(screen.y, 120.0f, FOV_EDGE_EPS),
          detail);

    /* Crossing at the bead's altitude 30: the last visible column just inside
     * 319, and the next azimuth past it reported invisible. */
    project(180.0f, 30.0f, 233.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f visible=%d",
             (double)screen.x, screen.visible);
    check("fov edge: az 233 at alt 30 is the last visible column (x <= 319)",
          screen.visible == 1 && float_band(screen.x, 300.0f, 319.0f),
          detail);

    project(180.0f, 30.0f, 234.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f visible=%d",
             (double)screen.x, screen.visible);
    check("fov edge: az 234 at alt 30 projects past column 319, invisible",
          screen.visible == 0 && screen.x > 319.0f,
          detail);

    project(180.0f, 30.0f, 126.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f visible=%d",
             (double)screen.x, screen.visible);
    check("fov edge: az 126 at alt 30 projects past column 0, invisible",
          screen.visible == 0 && screen.x < 0.0f,
          detail);

    /* Vertical FOV edges at the bead's pure 33.75 degree offsets (azimuth 180).
     * Rows grow downward, so the +33.75 offset (the high edge) is the *top* of
     * the screen and the -33.75 offset (the low edge) is the bottom: the high
     * edge lands on row 0, i.e. the first drawn row, and the low edge at row
     * 240, one past the last drawn row 239, reported invisible. */
    project(180.0f, 30.0f, 180.0f, 63.75f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: alt +33.75 vertical edge lands near y=0, visible",
          screen.visible == 1 && float_close(screen.y, 0.0f, FOV_EDGE_EPS)
              && float_close(screen.x, 160.0f, FOV_EDGE_EPS),
          detail);

    project(180.0f, 30.0f, 180.0f, -3.75f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov edge: alt -33.75 vertical edge lands near y=239/240",
          screen.visible == 0 && float_close(screen.y, 240.0f, FOV_EDGE_EPS)
              && float_close(screen.x, 160.0f, FOV_EDGE_EPS),
          detail);

    /* The vertical direction itself: a star higher in the sky than the look
     * direction is drawn at a *smaller* row, because row 0 is the top of the
     * screen.  Mid-field so the landing is well clear of the row bounds and
     * cannot be satisfied by a mirrored sky that happens to clip an edge. */
    project(180.0f, 30.0f, 180.0f, 45.0f, &screen);
    high_alt_y = screen.y;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov direction: alt 45 at az 180 is drawn above the centre row",
          screen.visible == 1 && float_close(screen.y, 71.8517f, SPAN_EPS)
              && screen.y < 120.0f,
          detail);

    project(180.0f, 30.0f, 180.0f, 15.0f, &screen);
    low_alt_y = screen.y;
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("fov direction: alt 15 at az 180 is drawn below the centre row",
          screen.visible == 1 && float_close(screen.y, 168.1483f, SPAN_EPS)
              && screen.y > 120.0f,
          detail);

    snprintf(detail, sizeof(detail), "alt 45 y=%.6f alt 15 y=%.6f",
             (double)high_alt_y, (double)low_alt_y);
    check("fov direction: higher altitude means a smaller screen row",
          high_alt_y < low_alt_y
              && float_close(high_alt_y - 120.0f, 120.0f - low_alt_y, SYM_EPS),
          detail);
}

/* The zoom ladder of docs/specs/N64P-12-prd.yaml EPIC-1: the five rungs, the
 * one-rung step with both ends clamped silently, and the pan-rate factor.  The
 * projection rows of the ladder are driven by starfield_fov_degrees so the
 * harness never restates the rungs there; this group holds the ladder's own
 * contract -- every rung's field, the real step from rung 0, the two no-op
 * clamps at the ends, and the factor the stick rate is scaled by. */
static void test_zoom_ladder(void)
{
    struct star_view view = {0};
    char detail[256];
    static const float want_fov[STARFIELD_ZOOM_STEP_COUNT] = {
        90.0f, 60.0f, 40.0f, 25.0f, 10.0f,
    };
    int step;
    int rung;
    int ladder_ok = 1;
    float pan_at_rung_0;
    float pan_at_rung_4;

    /* The ladder itself: each rung's horizontal field of view, rung 0 the
     * fixed 90-degree default the projection path falls back to. */
    for (step = 0; step < STARFIELD_ZOOM_STEP_COUNT; ++step) {
        if (starfield_fov_degrees(step) != want_fov[step]) {
            ladder_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail), "ladder_ok=%d over the %d rungs",
             ladder_ok, STARFIELD_ZOOM_STEP_COUNT);
    check("zoom: starfield_fov_degrees returns every ladder value",
          ladder_ok == 1, detail);

    /* A real step: from rung 0, +1 moves one rung narrower -- 60 degrees --
     * and reports the change. */
    view.fov_degrees = starfield_fov_degrees(0);
    rung = starfield_zoom(&view, +1);
    snprintf(detail, sizeof(detail), "got fov=%.6f return=%d",
             (double)view.fov_degrees, rung);
    check("zoom: a step from rung 0 moves to 60 degrees and reports a change",
          rung == 1 && view.fov_degrees == want_fov[1], detail);

    /* The no-op at the wide end: from rung 0, -1 would step past the ladder,
     * clamps back onto rung 0, leaves the field untouched and reports no
     * change. */
    view.fov_degrees = starfield_fov_degrees(0);
    rung = starfield_zoom(&view, -1);
    snprintf(detail, sizeof(detail), "got fov=%.6f return=%d",
             (double)view.fov_degrees, rung);
    check("zoom: a step past rung 0 is a no-op that leaves the field unchanged",
          rung == 0 && view.fov_degrees == starfield_fov_degrees(0), detail);

    /* The no-op at the narrow end: from rung 4, +1 clamps back onto rung 4
     * and reports no change. */
    view.fov_degrees = starfield_fov_degrees(STARFIELD_ZOOM_STEP_COUNT - 1);
    rung = starfield_zoom(&view, +1);
    snprintf(detail, sizeof(detail), "got fov=%.6f return=%d",
             (double)view.fov_degrees, rung);
    check("zoom: a step past rung 4 clamps and is a no-op",
          rung == 0
              && view.fov_degrees
                     == starfield_fov_degrees(STARFIELD_ZOOM_STEP_COUNT - 1),
          detail);

    /* The pan-rate factor: exactly 1.0 at rung 0, the field the pinned pan
     * behaviour was measured at. */
    pan_at_rung_0 = starfield_pan_scale(starfield_fov_degrees(0));
    snprintf(detail, sizeof(detail), "got %.6f", (double)pan_at_rung_0);
    check("zoom: pan scale is exactly 1.0 at rung 0",
          pan_at_rung_0 == 1.0f, detail);

    /* ... and about 0.111 at rung 4, the narrowest rung's fraction of the
     * widest: 10 / 90. */
    pan_at_rung_4 =
        starfield_pan_scale(starfield_fov_degrees(STARFIELD_ZOOM_STEP_COUNT - 1));
    snprintf(detail, sizeof(detail), "got %.6f", (double)pan_at_rung_4);
    check("zoom: pan scale is about 0.111 at rung 4",
          float_close(pan_at_rung_4, 10.0f / 90.0f, 1e-4f), detail);
}

/* ---- the per-rung projection rows (docs/specs/N64P-12-prd.yaml EPIC-4) ------- */

/* The view every rung row projects through: the opening view az 180 alt 30 the
 * projection rows of step 3 part 1 use.  The rung's own horizontal field is
 * read from starfield_fov_degrees per rung, so the harness never restates the
 * ladder; the five rows of one rung, in row order, are the centre star, the
 * rung-edge star, the beyond-cull star, the horizon point nearest the view and
 * the S compass point. */
#define ZOOM_ROW_VIEW_AZIMUTH_DEGREES 180.0f
#define ZOOM_ROW_VIEW_ALTITUDE_DEGREES 30.0f

/* The beyond-cull direction: 91 degrees from the look direction, straight
 * below it -- past the 90 degree cull bound (STARFIELD_CULL_DEGREES inside
 * src/render/starfield.c) at every rung, the cull being angular separation and
 * never reached by the field of view. */
#define ZOOM_ROW_CULL_SEPARATION_DEGREES 91.0f

/* The compass point the rung's compass row places: S at azimuth 180, the one
 * compass point the opening view's horizon shows, one character of text. */
#define ZOOM_ROW_COMPASS_AZIMUTH_DEGREES 180.0f
#define ZOOM_ROW_COMPASS_CHARS 1

static int zoom_row_case_index;

/* Prints one `zoomrow case=... rung=... az=... alt=... x=... y=...
 * visible=...` data row: the rung the row was projected at, the direction fed
 * to the projection and the screen placement it landed at. */
static void print_zoom_row(int rung, float azimuth, float altitude,
                           const struct star_screen *screen)
{
    printf("zoomrow case=%d rung=%d az=%.6f alt=%.6f x=%.6f y=%.6f visible=%d\n",
           zoom_row_case_index, rung, (double)azimuth, (double)altitude,
           (double)screen->x, (double)screen->y, screen->visible);
    ++zoom_row_case_index;
}

/* The unit vector `offset_degrees` away from the look direction towards screen
 * right in the screen x plane: forward turned towards right by the offset.
 * The gnomonic mapping divides the right component by the forward one, so this
 * direction's tangent-plane offset is exactly the offset itself at any field
 * of view -- an offset of half the rung's field lands on the screen-edge
 * column, and the subset pair's offset lands inside the wide rungs' field and
 * outside the narrow ones'. */
static struct star_unit_vector zoom_row_direction(const struct star_basis *basis,
                                                  float offset_degrees)
{
    const float offset_radians = sky_deg_to_rad(offset_degrees);
    const float cos_offset = sky_cosf(offset_radians);
    const float sin_offset = sky_sinf(offset_radians);
    struct star_unit_vector direction;

    direction.north = basis->forward.north * cos_offset
                    + basis->right.north * sin_offset;
    direction.east = basis->forward.east * cos_offset
                   + basis->right.east * sin_offset;
    direction.up = basis->forward.up * cos_offset
                 + basis->right.up * sin_offset;
    return direction;
}

/* The alt/az of a site-frame direction -- the round trip back through the
 * horizon convention starfield_unit_vector builds the direction in, the same
 * one the labelstar rows print their anchors' at -- so the row can carry the
 * direction it projected and the reference path can take it back. */
static void zoom_row_altaz(const struct star_unit_vector *direction,
                           float *altitude_degrees, float *azimuth_degrees)
{
    *altitude_degrees = sky_rad_to_deg(sky_asinf(direction->up));
    *azimuth_degrees = skytime_normalize_deg(
        sky_rad_to_deg(sky_atan2f(direction->east, direction->north)));
}

static void test_zoom_rows(void)
{
    struct star_screen centre[STARFIELD_ZOOM_STEP_COUNT];
    struct star_screen edge[STARFIELD_ZOOM_STEP_COUNT];
    struct star_screen cull[STARFIELD_ZOOM_STEP_COUNT];
    struct star_screen horizon[STARFIELD_ZOOM_STEP_COUNT];
    struct star_screen compass[STARFIELD_ZOOM_STEP_COUNT];
    struct star_screen pair_wide;
    struct star_screen pair_narrow;
    char detail[256];
    int rung;
    int bad;
    int centre_ok;
    int edge_ok;
    int cull_ok;
    int horizon_ok;
    int compass_ok;
    int pair_ok;

    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        struct star_view view = {0};
        struct star_basis basis;
        struct star_unit_vector direction;
        struct sky_altaz star;
        const float fov = starfield_fov_degrees(rung);

        view.azimuth_degrees = ZOOM_ROW_VIEW_AZIMUTH_DEGREES;
        view.altitude_degrees = ZOOM_ROW_VIEW_ALTITUDE_DEGREES;
        view.fov_degrees = fov;
        starfield_build_basis(&view, &basis);

        /* The centre star: the look direction itself, which the projection
         * lands at the screen centre at every field of view. */
        star.altitude_degrees = ZOOM_ROW_VIEW_ALTITUDE_DEGREES;
        star.azimuth_degrees = ZOOM_ROW_VIEW_AZIMUTH_DEGREES;
        starfield_project(&star, &view, &centre[rung]);
        print_zoom_row(rung, star.azimuth_degrees, star.altitude_degrees,
                       &centre[rung]);

        /* The rung-edge star: the direction half the rung's horizontal field
         * from the look direction in the screen x plane, which the gnomonic
         * mapping puts on the screen-edge column -- the boundary one past the
         * last drawn column 319, reported invisible -- at every rung. */
        direction = zoom_row_direction(&basis, fov * 0.5f);
        zoom_row_altaz(&direction, &star.altitude_degrees, &star.azimuth_degrees);
        starfield_project(&star, &view, &edge[rung]);
        print_zoom_row(rung, star.azimuth_degrees, star.altitude_degrees,
                       &edge[rung]);

        /* The beyond-cull star: past the cull bound at every rung, the cull
         * being angular separation and never the field of view. */
        star.altitude_degrees =
            ZOOM_ROW_VIEW_ALTITUDE_DEGREES - ZOOM_ROW_CULL_SEPARATION_DEGREES;
        star.azimuth_degrees = ZOOM_ROW_VIEW_AZIMUTH_DEGREES;
        starfield_project(&star, &view, &cull[rung]);
        print_zoom_row(rung, star.azimuth_degrees, star.altitude_degrees,
                       &cull[rung]);

        /* The horizon row: the horizon point nearest the view -- altitude 0
         * at the view's own azimuth -- the point whose row the horizon line
         * passes at this rung, projected through the rung's own field. */
        star.altitude_degrees = 0.0f;
        star.azimuth_degrees = ZOOM_ROW_VIEW_AZIMUTH_DEGREES;
        starfield_project(&star, &view, &horizon[rung]);
        print_zoom_row(rung, star.azimuth_degrees, star.altitude_degrees,
                       &horizon[rung]);

        /* The compass row: the S point placed through the rung's basis, at
         * the horizon point's column and one glyph height above its row. */
        starfield_compass_place(ZOOM_ROW_COMPASS_AZIMUTH_DEGREES,
                                ZOOM_ROW_COMPASS_CHARS, &basis, &compass[rung]);
        print_zoom_row(rung, ZOOM_ROW_COMPASS_AZIMUTH_DEGREES, 0.0f,
                       &compass[rung]);
    }

    /* The rung-4-subset-of-rung-0 pair: one direction a quarter of the two
     * end rungs' fields added off the look direction in the screen x plane --
     * halfway between the two half-fields, inside the widest rung's field and
     * outside the narrowest one's, derived from the ladder rather than
     * restated against it -- projected at both ends of the ladder. */
    {
        struct star_view view = {0};
        struct star_basis basis;
        struct star_unit_vector direction;
        struct sky_altaz star;

        view.azimuth_degrees = ZOOM_ROW_VIEW_AZIMUTH_DEGREES;
        view.altitude_degrees = ZOOM_ROW_VIEW_ALTITUDE_DEGREES;
        view.fov_degrees = starfield_fov_degrees(0);
        starfield_build_basis(&view, &basis);
        direction = zoom_row_direction(
            &basis,
            0.25f * (starfield_fov_degrees(0)
                     + starfield_fov_degrees(STARFIELD_ZOOM_STEP_COUNT - 1)));
        zoom_row_altaz(&direction, &star.altitude_degrees, &star.azimuth_degrees);
        starfield_project(&star, &view, &pair_wide);
        print_zoom_row(0, star.azimuth_degrees, star.altitude_degrees,
                       &pair_wide);
        view.fov_degrees = starfield_fov_degrees(STARFIELD_ZOOM_STEP_COUNT - 1);
        starfield_project(&star, &view, &pair_narrow);
        print_zoom_row(STARFIELD_ZOOM_STEP_COUNT - 1, star.azimuth_degrees,
                       star.altitude_degrees, &pair_narrow);
    }

    /* The centre star: (160, 120), visible, at every rung. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        if (bad < 0
            && !(centre[rung].visible == 1
                 && float_close(centre[rung].x, 160.0f, CENTRE_EPS)
                 && float_close(centre[rung].y, 120.0f, CENTRE_EPS))) {
            bad = rung;
        }
    }
    centre_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got x=%.6f y=%.6f visible=%d", bad,
                 (double)centre[bad].x, (double)centre[bad].y,
                 centre[bad].visible);
    } else {
        snprintf(detail, sizeof(detail), "all %d rungs land at the centre",
                 STARFIELD_ZOOM_STEP_COUNT);
    }
    check("zoom rows: the centre star lands at (160, 120) at every rung",
          centre_ok, detail);

    /* The rung-edge star: the screen-edge column at every rung -- x one past
     * the last drawn column 319, the band the fixed-FOV edge rows are held
     * in -- reported invisible, on the centre row. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        if (bad < 0
            && !(edge[rung].visible == 0
                 && float_close(edge[rung].x, 320.0f, FOV_EDGE_EPS)
                 && float_close(edge[rung].y, 120.0f, FOV_EDGE_EPS))) {
            bad = rung;
        }
    }
    edge_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got x=%.6f y=%.6f visible=%d", bad,
                 (double)edge[bad].x, (double)edge[bad].y, edge[bad].visible);
    } else {
        snprintf(detail, sizeof(detail),
                 "all %d rungs land on the screen-edge column",
                 STARFIELD_ZOOM_STEP_COUNT);
    }
    check("zoom rows: the rung-edge star lands on the screen-edge column at "
          "every rung", edge_ok, detail);

    /* The beyond-cull star: invisible and zeroed at every rung -- the cull
     * bound is angular separation and the field of view never reaches it. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        if (bad < 0
            && !(cull[rung].visible == 0 && cull[rung].x == 0.0f
                 && cull[rung].y == 0.0f)) {
            bad = rung;
        }
    }
    cull_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got x=%.6f y=%.6f visible=%d", bad,
                 (double)cull[bad].x, (double)cull[bad].y, cull[bad].visible);
    } else {
        snprintf(detail, sizeof(detail),
                 "all %d rungs cull the direction past the bound",
                 STARFIELD_ZOOM_STEP_COUNT);
    }
    check("zoom rows: a direction past the 90 degree cull is invisible at "
          "every rung", cull_ok, detail);

    /* The horizon row: the point's row moves down as the rung narrows -- the
     * vertical field shrinks while the point's tangent-plane offset stays --
     * on the screen below the centre at rung 0 and past the bottom edge at
     * every narrower rung, strictly moving down across the ladder. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        int ok;

        if (rung == 0) {
            ok = horizon[0].visible == 1 && horizon[0].y > 120.0f
                 && horizon[0].y <= 239.0f;
        } else {
            ok = horizon[rung].visible == 0 && horizon[rung].y > 239.0f
                 && horizon[rung].y > horizon[rung - 1].y;
        }
        if (bad < 0 && !ok) {
            bad = rung;
        }
    }
    horizon_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got y=%.6f visible=%d", bad,
                 (double)horizon[bad].y, horizon[bad].visible);
    } else {
        snprintf(detail, sizeof(detail),
                 "the row moves down from %.3f at rung 0 to %.3f at rung %d",
                 (double)horizon[0].y,
                 (double)horizon[STARFIELD_ZOOM_STEP_COUNT - 1].y,
                 STARFIELD_ZOOM_STEP_COUNT - 1);
    }
    check("zoom rows: the horizon row moves down and off the screen as the "
          "rung narrows", horizon_ok, detail);

    /* The compass row: S visible at rung 0 at the horizon point's column and
     * one glyph height above its row -- the anchor offset the placement
     * carries -- and culled with x and y at 0 at every narrower rung, where
     * the horizon point falls off the screen. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        int ok;

        if (rung == 0) {
            ok = compass[0].visible == 1
                 && float_close(compass[0].x, 160.0f, 0.01f)
                 && float_close(compass[0].y,
                                horizon[0].y - STARFIELD_GLYPH_HEIGHT_PX,
                                0.01f);
        } else {
            ok = compass[rung].visible == 0 && compass[rung].x == 0.0f
                 && compass[rung].y == 0.0f;
        }
        if (bad < 0 && !ok) {
            bad = rung;
        }
    }
    compass_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got x=%.6f y=%.6f visible=%d", bad,
                 (double)compass[bad].x, (double)compass[bad].y,
                 compass[bad].visible);
    } else {
        snprintf(detail, sizeof(detail),
                 "S is visible at rung 0 and culled at the %d narrower rungs",
                 STARFIELD_ZOOM_STEP_COUNT - 1);
    }
    check("zoom rows: the S compass point is visible at rung 0 and culled at "
          "the narrower rungs", compass_ok, detail);

    /* The subset pair: the direction is inside the widest rung's field and
     * outside the narrowest one's, so it is visible at rung 0 -- on screen,
     * right of centre on the centre row -- and invisible at rung 4, past the
     * right edge: the rung-4-subset-of-rung-0 relation the PRD's US-4 names. */
    pair_ok = pair_wide.visible == 1
              && float_band(pair_wide.x, 160.0f, 319.0f)
              && float_close(pair_wide.y, 120.0f, CENTRE_EPS)
              && pair_narrow.visible == 0 && pair_narrow.x > 319.0f;
    snprintf(detail, sizeof(detail),
             "rung 0 got x=%.6f y=%.6f visible=%d, rung %d got x=%.6f"
             " visible=%d",
             (double)pair_wide.x, (double)pair_wide.y, pair_wide.visible,
             STARFIELD_ZOOM_STEP_COUNT - 1, (double)pair_narrow.x,
             pair_narrow.visible);
    check("zoom rows: a direction inside the 90 degree field but outside the "
          "10 degree field is visible at rung 0 and culled at rung 4",
          pair_ok, detail);
}

/* ---- the narrow-rung edge rows (docs/specs/N64P-12-prd.yaml EPIC-3 / US-4) --- */

/* The edge rules the narrow rungs put under test, held at every rung of the
 * ladder: the whole-segment skip of the constellation lines (an endpoint culled
 * behind the view, below the horizon or past the guard band skips the whole
 * segment, nothing is partially clipped, and the band is not widened for a
 * narrow rung), the label and compass skips at the bounds (a placement the
 * reserved readout rectangle or the title-safe text rectangle rejects is
 * skipped with the zeroed record, never clipped onto a bound), and the
 * near-zenith horizon rejection.  The segment and label rows project through
 * the opening view az 180 alt 30 the per-rung projection rows use; the compass
 * rows project through the near-horizon view below, whose horizon point is
 * still on screen at the narrowest rung -- the one placement where a compass
 * mark's text rectangle, not the horizon point itself, is what fails the
 * title-safe bound. */

/* The near-horizon view the compass edge rows place through: the same azimuth
 * as the opening view, altitude 3.5 degrees -- low enough that the view's own
 * horizon point (S, one character of text one glyph height above it) is still
 * on screen inside the narrowest rung's 7.5 degree vertical field, high enough
 * that the text rectangle drawn over it crosses the title-safe bottom bound
 * there and the mark is skipped at that rung alone. */
#define ZOOM_EDGE_COMPASS_VIEW_AZIMUTH_DEGREES 180.0f
#define ZOOM_EDGE_COMPASS_VIEW_ALTITUDE_DEGREES 3.5f

/* The compass point the edge rows place: S at azimuth 180, one character of
 * text -- the same point the per-rung compass rows place. */
#define ZOOM_EDGE_COMPASS_AZIMUTH_DEGREES 180.0f
#define ZOOM_EDGE_COMPASS_CHARS 1

/* The two label anchors the reserved-rectangle edge rows place, as
 * tangent-plane weights: the direction forward + right_weight * right +
 * up_weight * up, normalized, has right/forward = right_weight and
 * up/forward = up_weight exactly, so its placement is
 * 160 + right_weight * (160 / tan_half_fov_x) by
 * 120 - up_weight * (120 / tan_half_fov_y) at every field of view.  Anchor A
 * (weights -0.05, +0.05) is placed at every rung wider than the narrowest and
 * lands inside the reserved readout rectangle at rung 4; anchor B (weights
 * -0.10, +0.12) is placed at every rung wider than rung 3, lands inside the
 * reserved rectangle at rung 3 and off the screen's left edge at rung 4, so
 * the two anchors witness the reserved-rectangle skip at both narrow rungs. */
#define ZOOM_EDGE_ANCHOR_A_RIGHT_WEIGHT (-0.05f)
#define ZOOM_EDGE_ANCHOR_A_UP_WEIGHT 0.05f
#define ZOOM_EDGE_ANCHOR_B_RIGHT_WEIGHT (-0.10f)
#define ZOOM_EDGE_ANCHOR_B_UP_WEIGHT 0.12f

/* The segment endpoint offsets, in degrees from the look direction: the
 * in-field pair sits +/-2 degrees off the look direction in the screen x
 * plane, inside every rung's field; the below-horizon endpoint 60 degrees
 * below it, in front of the view but under the horizon; the behind-view
 * endpoint 95 degrees off it, past the 90 degree cull; and the off-band
 * endpoint 35 degrees off it in the screen x plane -- in front and above the
 * horizon at every rung, but pushed past the guard band's right bound at the
 * narrowest rung, where the 10 degree field's tangent mapping scales the
 * offset by 160 / tan(5 degrees) and the unwidened band (STARFIELD_GUARD_BAND_*
 * in src/render/starfield.h) ends at column 1320. */
#define ZOOM_EDGE_SEG_IN_FIELD_OFFSET_DEGREES 2.0f
#define ZOOM_EDGE_SEG_BELOW_HORIZON_OFFSET_DEGREES 60.0f
#define ZOOM_EDGE_SEG_BEHIND_VIEW_OFFSET_DEGREES 95.0f
#define ZOOM_EDGE_SEG_OFF_BAND_OFFSET_DEGREES 35.0f

/* The near-zenith view the horizon rejection is held at: altitude 85 degrees,
 * the same near-zenith witness the fixed-FOV horizon rows use, at every rung
 * of the ladder -- the rejection is the guard band on the line's row, and the
 * row only moves further out as the rung narrows. */
#define ZOOM_EDGE_NEAR_ZENITH_ALTITUDE_DEGREES 85.0f

/* The number of segment kinds the rows hold: both endpoints inside the field,
 * one endpoint below the horizon, one endpoint behind the view, and one
 * endpoint the narrow rungs push past the guard band. */
#define ZOOM_EDGE_SEG_KIND_COUNT 4

/* The unit direction the look direction turned `offset_degrees` towards
 * `axis`, `sign` +1 towards the axis and -1 away from it: forward rotated in
 * the plane it spans with `axis`, the construction zoom_row_direction builds
 * the rung-edge rows with for the right axis.  The up axis with sign -1 is
 * the below-horizon endpoint, straight down from the look direction; an
 * offset past 90 degrees puts the direction behind the view. */
static struct star_unit_vector zoom_edge_rotated(const struct star_unit_vector *forward,
                                                 const struct star_unit_vector *axis,
                                                 float offset_degrees, float sign)
{
    const float offset_radians = sky_deg_to_rad(offset_degrees);
    const float cos_offset = sky_cosf(offset_radians);
    const float sin_offset = sign * sky_sinf(offset_radians);
    struct star_unit_vector direction;

    direction.north = forward->north * cos_offset + axis->north * sin_offset;
    direction.east = forward->east * cos_offset + axis->east * sin_offset;
    direction.up = forward->up * cos_offset + axis->up * sin_offset;
    return direction;
}

/* The unit direction with the tangent-plane weights right_weight and
 * up_weight: forward + right_weight * right + up_weight * up, normalized --
 * the inverse of the gnomonic mapping the label anchors are placed through,
 * so the direction's placement is set by its weights alone and not by the
 * rung's field. */
static struct star_unit_vector zoom_edge_anchor(const struct star_basis *basis,
                                                float right_weight, float up_weight)
{
    const float norm = sky_sqrtf(1.0f + right_weight * right_weight
                                 + up_weight * up_weight);
    struct star_unit_vector direction;

    direction.north = (basis->forward.north + right_weight * basis->right.north
                       + up_weight * basis->up.north) / norm;
    direction.east = (basis->forward.east + right_weight * basis->right.east
                      + up_weight * basis->up.east) / norm;
    direction.up = (basis->forward.up + right_weight * basis->right.up
                    + up_weight * basis->up.up) / norm;
    return direction;
}

/* Prints one `segrow rung=... kind=... aaz=... aalt=... baz=... balt=...
 * sx=... sy=... ex=... ey=... drawable=...` data row: the rung and kind the
 * segment was projected at, the two endpoint directions as alt/az pairs the
 * oracle can recompute from, and the four endpoint coordinates and drawable
 * flag starfield_project_segment_vector wrote. */
static void print_seg_row(int rung, int kind,
                          const struct star_unit_vector *start,
                          const struct star_unit_vector *end,
                          const struct star_segment_screen *segment)
{
    float start_altitude;
    float start_azimuth;
    float end_altitude;
    float end_azimuth;

    zoom_row_altaz(start, &start_altitude, &start_azimuth);
    zoom_row_altaz(end, &end_altitude, &end_azimuth);
    printf("segrow rung=%d kind=%d aaz=%.6f aalt=%.6f baz=%.6f balt=%.6f"
           " sx=%.6f sy=%.6f ex=%.6f ey=%.6f drawable=%d\n",
           rung, kind, (double)start_azimuth, (double)start_altitude,
           (double)end_azimuth, (double)end_altitude,
           (double)segment->start_x, (double)segment->start_y,
           (double)segment->end_x, (double)segment->end_y,
           segment->drawable);
}

/* Prints one `labrow rung=... anchor=... az=... alt=... x=... y=...
 * visible=...` data row: the rung and anchor the placement was made at, the
 * anchor direction as an alt/az pair, and the placement starfield_label_place
 * wrote. */
static void print_lab_row(int rung, int anchor,
                          const struct star_unit_vector *direction,
                          const struct star_screen *place)
{
    float altitude;
    float azimuth;

    zoom_row_altaz(direction, &altitude, &azimuth);
    printf("labrow rung=%d anchor=%d az=%.6f alt=%.6f x=%.6f y=%.6f"
           " visible=%d\n",
           rung, anchor, (double)azimuth, (double)altitude,
           (double)place->x, (double)place->y, place->visible);
}

/* Prints one `cmprow rung=... az=... x=... y=... visible=...` data row: the
 * rung the placement was made at, the compass point's azimuth, and the
 * placement starfield_compass_place wrote -- the offset baseline the draw
 * stage reads, not the horizon point under it. */
static void print_cmp_row(int rung, float azimuth, const struct star_screen *place)
{
    printf("cmprow rung=%d az=%.6f x=%.6f y=%.6f visible=%d\n",
           rung, (double)azimuth, (double)place->x, (double)place->y,
           place->visible);
}

/* 1 when every coordinate of the segment record is exactly 0: the zeroed
 * record a skipped segment leaves, so no caller can hand the rasteriser a
 * coordinate the whole-segment rule never kept. */
static int segment_zeroed(const struct star_segment_screen *segment)
{
    return segment->start_x == 0.0f && segment->start_y == 0.0f
           && segment->end_x == 0.0f && segment->end_y == 0.0f;
}

static void test_zoom_edge_rows(void)
{
    struct star_segment_screen
        segments[ZOOM_EDGE_SEG_KIND_COUNT][STARFIELD_ZOOM_STEP_COUNT];
    struct star_screen labels[2][STARFIELD_ZOOM_STEP_COUNT];
    struct star_screen compass[STARFIELD_ZOOM_STEP_COUNT];
    struct star_horizon zenith_horizons[STARFIELD_ZOOM_STEP_COUNT];
    char detail[256];
    int rung;
    int bad;
    int in_field_ok;
    int below_horizon_ok;
    int behind_view_ok;
    int off_band_ok;
    int anchor_ok;
    int compass_ok;
    int zenith_ok;

    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        struct star_view view = {0};
        struct star_view edge_view = {0};
        struct star_view zenith_view = {0};
        struct star_basis basis;
        struct star_basis edge_basis;
        struct star_basis zenith_basis;
        struct star_unit_vector start;
        struct star_unit_vector end;
        struct star_unit_vector anchor;
        const float fov = starfield_fov_degrees(rung);

        view.azimuth_degrees = ZOOM_ROW_VIEW_AZIMUTH_DEGREES;
        view.altitude_degrees = ZOOM_ROW_VIEW_ALTITUDE_DEGREES;
        view.fov_degrees = fov;
        starfield_build_basis(&view, &basis);

        /* The in-field segment: both endpoints +/-2 degrees off the look
         * direction in the screen x plane, inside every rung's field, above
         * the horizon and in front of the view at every rung. */
        start = zoom_edge_rotated(&basis.forward, &basis.right,
                                  ZOOM_EDGE_SEG_IN_FIELD_OFFSET_DEGREES, 1.0f);
        end = zoom_edge_rotated(&basis.forward, &basis.right,
                                ZOOM_EDGE_SEG_IN_FIELD_OFFSET_DEGREES, -1.0f);
        starfield_project_segment_vector(&start, &end, &basis, &segments[0][rung]);
        print_seg_row(rung, 0, &start, &end, &segments[0][rung]);

        /* The below-horizon segment: the start endpoint the in-field one,
         * the end endpoint 60 degrees straight down from the look direction --
         * in front of the view (its forward component is cos(60 degrees)) but
         * under the horizon (its site-up component is negative), the one
         * endpoint the whole-segment rule rejects at every rung. */
        start = zoom_edge_rotated(&basis.forward, &basis.right,
                                  ZOOM_EDGE_SEG_IN_FIELD_OFFSET_DEGREES, 1.0f);
        end = zoom_edge_rotated(&basis.forward, &basis.up,
                                ZOOM_EDGE_SEG_BELOW_HORIZON_OFFSET_DEGREES, -1.0f);
        starfield_project_segment_vector(&start, &end, &basis, &segments[1][rung]);
        print_seg_row(rung, 1, &start, &end, &segments[1][rung]);

        /* The behind-view segment: the end endpoint 95 degrees off the look
         * direction, past the 90 degree cull -- its forward component is
         * cos(95 degrees), not clearly positive, at every rung. */
        start = zoom_edge_rotated(&basis.forward, &basis.right,
                                  ZOOM_EDGE_SEG_IN_FIELD_OFFSET_DEGREES, 1.0f);
        end = zoom_edge_rotated(&basis.forward, &basis.right,
                                ZOOM_EDGE_SEG_BEHIND_VIEW_OFFSET_DEGREES, 1.0f);
        starfield_project_segment_vector(&start, &end, &basis, &segments[2][rung]);
        print_seg_row(rung, 2, &start, &end, &segments[2][rung]);

        /* The off-band segment: the start endpoint 2 degrees left of the look
         * direction, the end endpoint 35 degrees right of it -- in front and
         * above the horizon at every rung, on screen at rung 0, off screen but
         * inside the guard band at the rungs in between, and past the band's
         * right bound at the narrowest rung, where the tangent mapping scales
         * the offset past column 1320. */
        start = zoom_edge_rotated(&basis.forward, &basis.right,
                                  ZOOM_EDGE_SEG_IN_FIELD_OFFSET_DEGREES, -1.0f);
        end = zoom_edge_rotated(&basis.forward, &basis.right,
                                ZOOM_EDGE_SEG_OFF_BAND_OFFSET_DEGREES, 1.0f);
        starfield_project_segment_vector(&start, &end, &basis, &segments[3][rung]);
        print_seg_row(rung, 3, &start, &end, &segments[3][rung]);

        /* The two label anchors through the rung's own placement: anchor A
         * lands inside the reserved readout rectangle at the narrowest rung,
         * anchor B at rung 3 (and off the screen's left edge at the
         * narrowest), each placed at every wider rung. */
        anchor = zoom_edge_anchor(&basis, ZOOM_EDGE_ANCHOR_A_RIGHT_WEIGHT,
                                  ZOOM_EDGE_ANCHOR_A_UP_WEIGHT);
        starfield_label_place(&anchor, &basis, &labels[0][rung]);
        print_lab_row(rung, 0, &anchor, &labels[0][rung]);

        anchor = zoom_edge_anchor(&basis, ZOOM_EDGE_ANCHOR_B_RIGHT_WEIGHT,
                                  ZOOM_EDGE_ANCHOR_B_UP_WEIGHT);
        starfield_label_place(&anchor, &basis, &labels[1][rung]);
        print_lab_row(rung, 1, &anchor, &labels[1][rung]);

        /* The S compass point through the near-horizon view: on screen at
         * every rung, but its text rectangle crosses the title-safe bottom
         * bound at the narrowest rung, where the mark is skipped there alone. */
        edge_view.azimuth_degrees = ZOOM_EDGE_COMPASS_VIEW_AZIMUTH_DEGREES;
        edge_view.altitude_degrees = ZOOM_EDGE_COMPASS_VIEW_ALTITUDE_DEGREES;
        edge_view.fov_degrees = fov;
        starfield_build_basis(&edge_view, &edge_basis);
        starfield_compass_place(ZOOM_EDGE_COMPASS_AZIMUTH_DEGREES,
                                ZOOM_EDGE_COMPASS_CHARS, &edge_basis, &compass[rung]);
        print_cmp_row(rung, ZOOM_EDGE_COMPASS_AZIMUTH_DEGREES, &compass[rung]);

        /* The near-zenith horizon at this rung: the alt 85 view whose line
         * row passes the guard band, at every field of view. */
        zenith_view.azimuth_degrees = ZOOM_ROW_VIEW_AZIMUTH_DEGREES;
        zenith_view.altitude_degrees = ZOOM_EDGE_NEAR_ZENITH_ALTITUDE_DEGREES;
        zenith_view.fov_degrees = fov;
        starfield_build_basis(&zenith_view, &zenith_basis);
        starfield_horizon_line(&zenith_basis, &zenith_horizons[rung]);
    }

    /* The in-field segment: drawable at every rung -- the control the three
     * skipped kinds are read against. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        if (bad < 0 && segments[0][rung].drawable != 1) {
            bad = rung;
        }
    }
    in_field_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail), "rung %d got drawable=%d",
                 bad, segments[0][bad].drawable);
    } else {
        snprintf(detail, sizeof(detail), "drawable at all %d rungs",
                 STARFIELD_ZOOM_STEP_COUNT);
    }
    check("zoom edge rows: a segment with both endpoints inside the field is "
          "drawable at every rung", in_field_ok, detail);

    /* The below-horizon segment: skipped whole and zeroed at every rung --
     * the in-front endpoint under the horizon rejects the whole segment, and
     * no coordinate of it survives. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        if (bad < 0
            && !(segments[1][rung].drawable == 0 && segment_zeroed(&segments[1][rung]))) {
            bad = rung;
        }
    }
    below_horizon_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got drawable=%d ex=%.6f ey=%.6f", bad,
                 segments[1][bad].drawable, (double)segments[1][bad].end_x,
                 (double)segments[1][bad].end_y);
    } else {
        snprintf(detail, sizeof(detail),
                 "skipped whole and zeroed at all %d rungs",
                 STARFIELD_ZOOM_STEP_COUNT);
    }
    check("zoom edge rows: a segment with a below-horizon endpoint is skipped "
          "whole and zeroed at every rung", below_horizon_ok, detail);

    /* The behind-view segment: skipped whole and zeroed at every rung -- the
     * endpoint past the cull rejects the whole segment. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        if (bad < 0
            && !(segments[2][rung].drawable == 0 && segment_zeroed(&segments[2][rung]))) {
            bad = rung;
        }
    }
    behind_view_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got drawable=%d ex=%.6f ey=%.6f", bad,
                 segments[2][bad].drawable, (double)segments[2][bad].end_x,
                 (double)segments[2][bad].end_y);
    } else {
        snprintf(detail, sizeof(detail),
                 "skipped whole and zeroed at all %d rungs",
                 STARFIELD_ZOOM_STEP_COUNT);
    }
    check("zoom edge rows: a segment with a behind-view endpoint is skipped "
          "whole and zeroed at every rung", behind_view_ok, detail);

    /* The off-band segment: drawable at rung 0 with both endpoints on screen;
     * drawable at the rungs in between with the off-screen end endpoint kept
     * at its projected column past 319 -- the RDP scissor clips the line at
     * the screen edge, the render layer does not clip it away; and skipped
     * whole and zeroed at the narrowest rung, where the endpoint is past the
     * unwidened guard band's right bound. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        int ok;

        if (rung == STARFIELD_ZOOM_STEP_COUNT - 1) {
            ok = segments[3][rung].drawable == 0
                 && segment_zeroed(&segments[3][rung]);
        } else if (rung == 0) {
            ok = segments[3][rung].drawable == 1;
        } else {
            ok = segments[3][rung].drawable == 1
                 && segments[3][rung].end_x > 319.0f;
        }
        if (bad < 0 && !ok) {
            bad = rung;
        }
    }
    off_band_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got drawable=%d ex=%.6f", bad,
                 segments[3][bad].drawable, (double)segments[3][bad].end_x);
    } else {
        snprintf(detail, sizeof(detail),
                 "drawable at rungs 0..%d, skipped at rung %d",
                 STARFIELD_ZOOM_STEP_COUNT - 2,
                 STARFIELD_ZOOM_STEP_COUNT - 1);
    }
    check("zoom edge rows: a segment endpoint past the guard band skips the "
          "whole segment at the narrow rung and keeps its off-screen endpoints "
          "at the rungs in between", off_band_ok, detail);

    /* The label anchors: anchor A placed at every rung wider than the
     * narrowest and skipped with the zeroed record at the narrowest, where it
     * lands inside the reserved readout rectangle; anchor B placed at every
     * rung wider than rung 3 and skipped at rungs 3 and 4 -- the reserved
     * rectangle at rung 3, the off-screen cull at rung 4.  A skipped record
     * is zeroed, never clamped onto a rectangle bound: the skip is whole. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        int anchor_a_ok;
        int anchor_b_ok;

        if (rung <= STARFIELD_ZOOM_STEP_COUNT - 2) {
            anchor_a_ok = labels[0][rung].visible == 1;
        } else {
            anchor_a_ok = labels[0][rung].visible == 0
                          && labels[0][rung].x == 0.0f
                          && labels[0][rung].y == 0.0f;
        }
        if (rung <= STARFIELD_ZOOM_STEP_COUNT - 3) {
            anchor_b_ok = labels[1][rung].visible == 1;
        } else {
            anchor_b_ok = labels[1][rung].visible == 0
                          && labels[1][rung].x == 0.0f
                          && labels[1][rung].y == 0.0f;
        }
        if (bad < 0 && !(anchor_a_ok && anchor_b_ok)) {
            bad = rung;
        }
    }
    anchor_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got A visible=%d x=%.6f y=%.6f, B visible=%d"
                 " x=%.6f y=%.6f", bad, labels[0][bad].visible,
                 (double)labels[0][bad].x, (double)labels[0][bad].y,
                 labels[1][bad].visible, (double)labels[1][bad].x,
                 (double)labels[1][bad].y);
    } else {
        snprintf(detail, sizeof(detail),
                 "A placed at rungs 0..%d and skipped at rung %d, B placed at "
                 "rungs 0..%d and skipped at rungs %d..%d",
                 STARFIELD_ZOOM_STEP_COUNT - 2, STARFIELD_ZOOM_STEP_COUNT - 1,
                 STARFIELD_ZOOM_STEP_COUNT - 3, STARFIELD_ZOOM_STEP_COUNT - 2,
                 STARFIELD_ZOOM_STEP_COUNT - 1);
    }
    check("zoom edge rows: an anchor inside the reserved readout rectangle is "
          "skipped with a zeroed record at the narrow rung and placed at rung "
          "0", anchor_ok, detail);

    /* The compass mark: placed at every rung wider than the narrowest, one
     * glyph height above its horizon point, and skipped with the zeroed
     * record at the narrowest rung, where its text rectangle crosses the
     * title-safe bottom bound. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        int ok;

        if (rung == STARFIELD_ZOOM_STEP_COUNT - 1) {
            ok = compass[rung].visible == 0
                 && compass[rung].x == 0.0f && compass[rung].y == 0.0f;
        } else {
            ok = compass[rung].visible == 1;
        }
        if (bad < 0 && !ok) {
            bad = rung;
        }
    }
    compass_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail), "rung %d got visible=%d x=%.6f y=%.6f",
                 bad, compass[bad].visible, (double)compass[bad].x,
                 (double)compass[bad].y);
    } else {
        snprintf(detail, sizeof(detail),
                 "placed at rungs 0..%d, skipped at rung %d",
                 STARFIELD_ZOOM_STEP_COUNT - 2, STARFIELD_ZOOM_STEP_COUNT - 1);
    }
    check("zoom edge rows: a compass mark past a title-safe bound is skipped "
          "at the narrow rung and placed at the wide rungs", compass_ok, detail);

    /* The near-zenith horizon: visible 0 with every coordinate zeroed at
     * every rung -- the alt 85 view's line row passes the guard band at the
     * widest rung and only moves further out as the rung narrows, so the
     * rejection holds at all five fields of view. */
    bad = -1;
    for (rung = 0; rung < STARFIELD_ZOOM_STEP_COUNT; ++rung) {
        if (bad < 0
            && !(zenith_horizons[rung].visible == 0
                 && zenith_horizons[rung].x0 == 0.0f
                 && zenith_horizons[rung].y0 == 0.0f
                 && zenith_horizons[rung].x1 == 0.0f
                 && zenith_horizons[rung].y1 == 0.0f)) {
            bad = rung;
        }
    }
    zenith_ok = bad < 0;
    if (bad >= 0) {
        snprintf(detail, sizeof(detail),
                 "rung %d got visible=%d y0=%.6f y1=%.6f", bad,
                 zenith_horizons[bad].visible,
                 (double)zenith_horizons[bad].y0,
                 (double)zenith_horizons[bad].y1);
    } else {
        snprintf(detail, sizeof(detail),
                 "rejected at all %d rungs", STARFIELD_ZOOM_STEP_COUNT);
    }
    check("zoom edge rows: the near-zenith horizon rejection holds at every "
          "rung", zenith_ok, detail);
}

static void test_cull(void)
{
    struct star_screen screen;
    char detail[192];

    /* A star 91 degrees from the look direction, straight below it. */
    project(180.0f, 30.0f, 180.0f, -61.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("cull: 91 deg from look direction is culled (visible 0)",
          screen.visible == 0 && float_close(screen.x, 0.0f, FOV_EDGE_EPS)
              && float_close(screen.y, 0.0f, FOV_EDGE_EPS),
          detail);

    /* Cull is by angular separation, not by screen position: the same 91 degrees
     * off the look direction along the horizon is culled too. */
    project(0.0f, 30.0f, 91.0f, 30.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("cull: 91 deg across the horizon is culled (visible 0)",
          screen.visible == 0,
          detail);
}

static void test_off_screen(void)
{
    struct star_screen screen;
    char detail[192];

    project(180.0f, 30.0f, 0.0f, 0.0f, &screen);
    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screen.x, (double)screen.y, screen.visible);
    check("off-screen: az 0 alt 0 against look az 180 alt 30 is invisible",
          screen.visible == 0,
          detail);
}

static void test_magnitude(void)
{
    char detail[192];
    int step;
    int monotone = 1;
    int in_band = 1;
    int have_previous = 0;
    float previous_size = 0.0f;
    float previous_vmag = 0.0f;

    /* The 0.0 .. 6.5 sweep in 0.1 steps: non-increasing size, always in [1, 3]. */
    for (step = 0; step <= 65; ++step) {
        float vmag = (float)step * 0.1f;
        float size = starfield_magnitude_scale(vmag);

        if (!float_band(size, 1.0f, 3.0f)) {
            in_band = 0;
            snprintf(detail, sizeof(detail), "vmag=%.1f size=%.6f out of [1,3]",
                     vmag, (double)size);
            check("magnitude: sweep stays within [1, 3] px", 0, detail);
        }
        if (have_previous && size > previous_size) {
            monotone = 0;
            snprintf(detail, sizeof(detail), "vmag=%.1f size=%.6f > prev vmag=%.1f size=%.6f",
                     vmag, (double)size, previous_vmag, (double)previous_size);
            check("magnitude: sweep is non-increasing in vmag", 0, detail);
        }
        previous_vmag = vmag;
        previous_size = size;
        have_previous = 1;
    }
    if (in_band) {
        check("magnitude: sweep stays within [1, 3] px", 1, "66 samples in band");
    }
    if (monotone) {
        check("magnitude: sweep is non-increasing in vmag", 1, "65 steps non-increasing");
    }

    /* Endpoint clamps: the packed breakpoints land exactly on the size bounds, and
     * magnitudes past them clamp to the bound of that end. */
    snprintf(detail, sizeof(detail), "vmag=0.0 size=%.6f", (double)starfield_magnitude_scale(0.0f));
    check("magnitude: vmag 0.0 clamps to 3 px",
          float_close(starfield_magnitude_scale(0.0f), 3.0f, 1e-6f), detail);

    snprintf(detail, sizeof(detail), "vmag=6.5 size=%.6f", (double)starfield_magnitude_scale(6.5f));
    check("magnitude: vmag 6.5 clamps to 1 px",
          float_close(starfield_magnitude_scale(6.5f), 1.0f, 1e-6f), detail);

    snprintf(detail, sizeof(detail), "vmag=-1.46 size=%.6f", (double)starfield_magnitude_scale(-1.46f));
    check("magnitude: vmag below 0 clamps to 3 px",
          float_close(starfield_magnitude_scale(-1.46f), 3.0f, MAG_CLAMP_EPS), detail);

    snprintf(detail, sizeof(detail), "vmag=9.9 size=%.6f", (double)starfield_magnitude_scale(9.9f));
    check("magnitude: vmag above 6.5 clamps to 1 px",
          float_close(starfield_magnitude_scale(9.9f), 1.0f, MAG_CLAMP_EPS), detail);
}

/* ---- tint (starfield_bv_to_rgb) ------------------------------------------------- */

/* Bands on the tint, all of them read off the reference the render gate implements in
 * double (tests/test_render_harness_c.py): the gap a colour must open between its two
 * end channels to survive a dot, the luma band a tint that fits its grey is held to,
 * the worst drop a clamped tint is allowed, and the channel spread of the near-neutral
 * colour. */
#define TINT_GREY_TOP 255.0f
#define TINT_GREY_MID 160.0f
#define TINT_GREY_BLACK 0.0f
#define TINT_BV_RANGE_MIN (-0.4f)
#define TINT_BV_RANGE_MAX 4.0f
#define TINT_NEUTRAL_BV 0.47f
#define TINT_COOL_EDGE 2.0f
#define TINT_CHROMA_GAP_MIN 100.0f
#define TINT_LUMA_EPS 1.0f
#define TINT_LUMA_DROP_MAX 50.0f
#define TINT_NEUTRAL_SPREAD_MAX 8.0f

/* The colour sweep at one grey.  It stops at B-V 0.4 and restarts at 0.5 because
 * Helland's fit joins its two branches at 6600 K (B-V of about 0.455), where its green
 * and blue formulas meet a few channels apart: monotonicity is what the fit does on
 * each side of that join, not across it. */
static const float TINT_COOL_SWEEP[] = {
    -0.4f, -0.3f, -0.2f, -0.1f, 0.0f, 0.1f, 0.2f, 0.3f, 0.4f,
};
static const float TINT_WARM_SWEEP[] = {
    0.5f, 0.65f, 0.8f, 1.0f, 1.25f, 1.5f, 1.75f, 2.0f, 2.5f, 3.0f, 3.86f, 4.0f,
};
/* The grey ramp of the magnitude layer (rom/main.c's STARS_GREY_MIN .. STARS_GREY_MAX)
 * with its endpoints and the black end added, at colours that exercise each corner of
 * the mapping: blue-white, near-neutral, mid-warm, cool, and the clamp edge. */
static const float TINT_GREY_RAMP[] = {
    0.0f, 96.0f, 112.0f, 128.0f, 144.0f, 160.0f, 176.0f, 192.0f, 208.0f, 224.0f, 240.0f, 255.0f,
};
static const float TINT_RAMP_COLOURS[] = { -0.4f, 0.47f, 1.5f, 2.0f, 4.0f };

static int tint_case_index;

/* Prints one tint case as a data row the render gate parses and compares with its own
 * double reference: a NaN colour index prints bv=nan because %.6f of a NaN is not a
 * number the gate could read back. */
static void print_tint_case(float bv, float grey, const uint8_t rgb[3])
{
    if (isnan(bv)) {
        printf("tint case=%d bv=nan grey=%.6f r=%u g=%u b=%u\n", tint_case_index,
               (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    } else {
        printf("tint case=%d bv=%.6f grey=%.6f r=%u g=%u b=%u\n", tint_case_index,
               (double)bv, (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    }
    ++tint_case_index;
}

/* Rec. 601 luma of a printed triple, in float32, with the weights the render layer
 * documents.  The render layer's own luma helper is internal to it, so the harness
 * measures the output the way tools/check_screenshot.py measures a screenshot. */
static float tint_luma(const uint8_t rgb[3])
{
    return 0.299f * (float)rgb[0] + 0.587f * (float)rgb[1] + 0.114f * (float)rgb[2];
}

static int tint_on_bound(const uint8_t rgb[3])
{
    return rgb[0] == 0u || rgb[1] == 0u || rgb[2] == 0u
        || rgb[0] == 255u || rgb[1] == 255u || rgb[2] == 255u;
}

static int tint_clamped_at_top(const uint8_t rgb[3])
{
    return rgb[0] == 255u || rgb[1] == 255u || rgb[2] == 255u;
}

static int tint_channels_equal(const uint8_t rgb[3])
{
    return rgb[0] == rgb[1] && rgb[1] == rgb[2];
}

static void test_tint(void)
{
    uint8_t rgb[3];
    char detail[256];
    size_t i;
    size_t j;
    int monotone = 1;
    int fits_bounds = 1;
    int black_ok = 1;
    int luma_band = 1;
    int fitted_band = 1;
    int drop_band = 1;
    int ramp_luma_monotone = 1;
    float previous_luma;
    float gap_cool;
    float gap_blue_white;
    float spread;
    float min_channel;
    float luma;
    uint8_t low_end[3];
    uint8_t high_end[3];
    uint8_t white_end[3];

    starfield_bv_to_rgb(TINT_NEUTRAL_BV, TINT_GREY_MID, rgb);
    print_tint_case(TINT_NEUTRAL_BV, TINT_GREY_MID, rgb);
    min_channel = (float)rgb[0];
    spread = (float)rgb[0];
    for (i = 1; i < 3; ++i) {
        if ((float)rgb[i] > spread) {
            spread = (float)rgb[i];
        }
    }
    for (i = 0; i < 3; ++i) {
        if ((float)rgb[i] < min_channel) {
            min_channel = (float)rgb[i];
        }
    }
    spread -= min_channel;
    snprintf(detail, sizeof(detail), "B-V 0.47 at grey 160: r=%u g=%u b=%u spread=%.1f",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2], (double)spread);
    check("tint: near-neutral colour B-V 0.47 keeps its channels within 8 of each other",
          spread <= TINT_NEUTRAL_SPREAD_MAX, detail);

    starfield_bv_to_rgb(-0.4f, TINT_GREY_MID, rgb);
    print_tint_case(-0.4f, TINT_GREY_MID, rgb);
    gap_blue_white = (float)rgb[2] - (float)rgb[0];
    snprintf(detail, sizeof(detail), "B-V -0.4 at grey 160: r=%u g=%u b=%u gap=%.1f",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2], (double)gap_blue_white);
    check("tint: blue-white colour has blue above red at grey 160",
          rgb[2] > rgb[0] && rgb[2] > rgb[1], detail);
    snprintf(detail, sizeof(detail), "gap=%.1f, want at least %.1f",
             (double)gap_blue_white, (double)TINT_CHROMA_GAP_MIN);
    check("tint: chroma gap at the blue-white end of the colour sweep is at least 100 channels",
          gap_blue_white >= TINT_CHROMA_GAP_MIN, detail);

    starfield_bv_to_rgb(TINT_COOL_EDGE, TINT_GREY_MID, rgb);
    print_tint_case(TINT_COOL_EDGE, TINT_GREY_MID, rgb);
    gap_cool = (float)rgb[0] - (float)rgb[2];
    snprintf(detail, sizeof(detail), "B-V 2.0 at grey 160: r=%u g=%u b=%u gap=%.1f",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2], (double)gap_cool);
    check("tint: cool colour has red above blue at grey 160",
          rgb[0] > rgb[2] && rgb[0] > rgb[1], detail);
    snprintf(detail, sizeof(detail), "B-V -0.4 gap=%.1f B-V 2.0 gap=%.1f",
             (double)gap_blue_white, (double)gap_cool);
    check("tint: chroma gap at the cool end of the colour sweep is at least 100 channels",
          gap_cool >= TINT_CHROMA_GAP_MIN, detail);

    /* The two sides of the fit's branch join, at one grey: red non-decreasing and blue
     * non-increasing as the colour index warms, and every channel of the colours up to
     * B-V 2.0 clear of the 0 and 255 bounds it has no reason to reach. */
    for (i = 0; i < 2; ++i) {
        const float *sweep = (i == 0) ? TINT_COOL_SWEEP : TINT_WARM_SWEEP;
        const size_t count = (i == 0) ? sizeof(TINT_COOL_SWEEP) / sizeof(TINT_COOL_SWEEP[0])
                                      : sizeof(TINT_WARM_SWEEP) / sizeof(TINT_WARM_SWEEP[0]);
        uint8_t previous[3];
        int have_previous = 0;

        for (j = 0; j < count; ++j) {
            starfield_bv_to_rgb(sweep[j], TINT_GREY_MID, rgb);
            print_tint_case(sweep[j], TINT_GREY_MID, rgb);
            if (have_previous && (rgb[0] < previous[0] || rgb[2] > previous[2])) {
                monotone = 0;
                snprintf(detail, sizeof(detail),
                         "B-V %.2f r=%u b=%u after B-V %.2f r=%u b=%u",
                         (double)sweep[j], (unsigned)rgb[0], (unsigned)rgb[2],
                         (double)sweep[j - 1], (unsigned)previous[0], (unsigned)previous[2]);
                check("tint: red is non-decreasing and blue non-increasing along each side of the colour sweep",
                      0, detail);
            }
            if (fabsf(sweep[j]) <= TINT_COOL_EDGE && tint_on_bound(rgb)) {
                fits_bounds = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f at grey 160 hits a bound: r=%u g=%u b=%u",
                         (double)sweep[j], (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
                check("tint: colours up to B-V 2.0 at grey 160 keep every channel off the 0 and 255 bounds",
                      0, detail);
            }
            previous[0] = rgb[0];
            previous[1] = rgb[1];
            previous[2] = rgb[2];
            have_previous = 1;
        }
    }
    if (monotone) {
        snprintf(detail, sizeof(detail), "%d samples on the cool side, %d on the warm side",
                 (int)(sizeof(TINT_COOL_SWEEP) / sizeof(TINT_COOL_SWEEP[0])),
                 (int)(sizeof(TINT_WARM_SWEEP) / sizeof(TINT_WARM_SWEEP[0])));
        check("tint: red is non-decreasing and blue non-increasing along each side of the colour sweep",
              1, detail);
    }
    if (fits_bounds) {
        snprintf(detail, sizeof(detail),
                 "every B-V from -2.0 to 2.0 of the sweep sits strictly inside 0..255 at grey 160");
        check("tint: colours up to B-V 2.0 at grey 160 keep every channel off the 0 and 255 bounds",
              1, detail);
    }

    /* The grey ramp at fixed colours: the luma never rises past the grey it was given,
     * stays within a unit of it whenever the tint fits, drops below it only where a
     * channel had to be clamped at 255, and never goes backwards along the ramp. */
    for (i = 0; i < sizeof(TINT_RAMP_COLOURS) / sizeof(TINT_RAMP_COLOURS[0]); ++i) {
        previous_luma = -1.0f;
        for (j = 0; j < sizeof(TINT_GREY_RAMP) / sizeof(TINT_GREY_RAMP[0]); ++j) {
            float grey = TINT_GREY_RAMP[j];

            starfield_bv_to_rgb(TINT_RAMP_COLOURS[i], grey, rgb);
            print_tint_case(TINT_RAMP_COLOURS[i], grey, rgb);
            luma = tint_luma(rgb);
            if (grey == TINT_GREY_BLACK && (rgb[0] != 0u || rgb[1] != 0u || rgb[2] != 0u)) {
                black_ok = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f at grey 0: r=%u g=%u b=%u",
                         (double)TINT_RAMP_COLOURS[i], (unsigned)rgb[0], (unsigned)rgb[1],
                         (unsigned)rgb[2]);
                check("tint: a star at grey 0 is black at every colour", 0, detail);
            }
            if (luma > grey + TINT_LUMA_EPS) {
                luma_band = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f grey=%.1f luma=%.3f",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma);
                check("tint: luma never rises more than 1 above the grey the star is drawn at",
                      0, detail);
            }
            if (!tint_clamped_at_top(rgb) && fabsf(luma - grey) > TINT_LUMA_EPS) {
                fitted_band = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f grey=%.1f luma=%.3f r=%u g=%u b=%u",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma,
                         (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
                check("tint: a tint that fits its grey keeps luma within 1 of grey", 0, detail);
            }
            if (tint_clamped_at_top(rgb) && (luma > grey + TINT_LUMA_EPS
                                             || grey - luma > TINT_LUMA_DROP_MAX)) {
                drop_band = 0;
                snprintf(detail, sizeof(detail), "B-V %.2f grey=%.1f luma=%.3f r=%u g=%u b=%u",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma,
                         (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
                check("tint: a tint clamped at 255 stays at most 50 under its grey", 0, detail);
            }
            if (j > 0 && luma < previous_luma) {
                ramp_luma_monotone = 0;
                snprintf(detail, sizeof(detail),
                         "B-V %.2f grey=%.1f luma=%.3f below grey=%.1f luma=%.3f",
                         (double)TINT_RAMP_COLOURS[i], (double)grey, (double)luma,
                         (double)TINT_GREY_RAMP[j - 1], (double)previous_luma);
                check("tint: luma is non-decreasing along the grey ramp at a fixed colour", 0, detail);
            }
            previous_luma = luma;
        }
    }
    if (black_ok) {
        snprintf(detail, sizeof(detail), "all %d ramp colours print 0 0 0 at grey 0",
                 (int)(sizeof(TINT_RAMP_COLOURS) / sizeof(TINT_RAMP_COLOURS[0])));
        check("tint: a star at grey 0 is black at every colour", 1, detail);
    }
    if (luma_band) {
        check("tint: luma never rises more than 1 above the grey the star is drawn at", 1,
              "60 ramp samples measured against their grey");
    }
    if (fitted_band) {
        check("tint: a tint that fits its grey keeps luma within 1 of grey", 1,
              "every ramp sample with no channel at 255");
    }
    if (drop_band) {
        check("tint: a tint clamped at 255 stays at most 50 under its grey", 1,
              "every ramp sample with a channel at 255");
    }
    if (ramp_luma_monotone) {
        check("tint: luma is non-decreasing along the grey ramp at a fixed colour", 1,
              "11 steps per colour, 5 colours");
    }

    /* Out of the packed range: a colour index past either end takes the colour of that
     * end exactly -- the same rule the magnitude layer applies to magnitudes -- and the
     * colour it takes is still the colour of that end, not a grey or the other end's. */
    starfield_bv_to_rgb(TINT_BV_RANGE_MIN, TINT_GREY_TOP, low_end);
    starfield_bv_to_rgb(-5.0f, TINT_GREY_TOP, rgb);
    print_tint_case(-5.0f, TINT_GREY_TOP, rgb);
    snprintf(detail, sizeof(detail), "B-V -5: r=%u g=%u b=%u, B-V -0.4: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2],
             (unsigned)low_end[0], (unsigned)low_end[1], (unsigned)low_end[2]);
    check("tint: a colour index below the packed range gives the colour of the low end",
          rgb[0] == low_end[0] && rgb[1] == low_end[1] && rgb[2] == low_end[2]
              && low_end[2] > low_end[0], detail);

    starfield_bv_to_rgb(TINT_BV_RANGE_MAX, TINT_GREY_TOP, high_end);
    starfield_bv_to_rgb(9.0f, TINT_GREY_TOP, rgb);
    print_tint_case(9.0f, TINT_GREY_TOP, rgb);
    snprintf(detail, sizeof(detail), "B-V 9: r=%u g=%u b=%u, B-V 4: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2],
             (unsigned)high_end[0], (unsigned)high_end[1], (unsigned)high_end[2]);
    check("tint: a colour index above the packed range gives the colour of the high end",
          rgb[0] == high_end[0] && rgb[1] == high_end[1] && rgb[2] == high_end[2]
              && high_end[0] > high_end[2], detail);

    /* The NaN sentinel of a star BSC5 gives no colour index for. */
    starfield_bv_to_rgb(NAN, TINT_GREY_MID, rgb);
    print_tint_case(NAN, TINT_GREY_MID, rgb);
    snprintf(detail, sizeof(detail), "NaN at grey 160: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    check("tint: a NaN colour index gives three channels equal to grey",
          tint_channels_equal(rgb) && rgb[0] == (uint8_t)TINT_GREY_MID, detail);

    /* Out of the 8-bit range a grey has to be inside.  Both ends take the value of the
     * end they are past, as the two clamps above do: a grey below 0 has no brightness
     * for the black-floor cap to divide by, and a grey above 255 is not a star the
     * frame buffer can hold -- it gets the colour grey 255 gets, byte for byte. */
    starfield_bv_to_rgb(TINT_RAMP_COLOURS[2], -20.0f, rgb);
    print_tint_case(TINT_RAMP_COLOURS[2], -20.0f, rgb);
    snprintf(detail, sizeof(detail), "B-V 1.5 at grey -20: r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    check("tint: a grey below the 8-bit range is clamped to black",
          rgb[0] == 0u && rgb[1] == 0u && rgb[2] == 0u, detail);

    starfield_bv_to_rgb(TINT_RAMP_COLOURS[2], 300.0f, rgb);
    print_tint_case(TINT_RAMP_COLOURS[2], 300.0f, rgb);
    starfield_bv_to_rgb(TINT_RAMP_COLOURS[2], TINT_GREY_TOP, white_end);
    snprintf(detail, sizeof(detail), "B-V 1.5 at grey 300: r=%u g=%u b=%u, at grey 255: "
             "r=%u g=%u b=%u",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2],
             (unsigned)white_end[0], (unsigned)white_end[1], (unsigned)white_end[2]);
    check("tint: a grey above the 8-bit range is clamped to the colour of grey 255",
          rgb[0] == white_end[0] && rgb[1] == white_end[1] && rgb[2] == white_end[2]
              && tint_clamped_at_top(white_end), detail);
}

/* Prints one fixed B-V colour case as a `bvcase` data row the host oracle gate parses: a
 * NaN colour index prints bv=nan because %.6f of a NaN is not a number a gate can read
 * back.  This row carries no check() call, so the render gate's check counter is unmoved. */
static void print_bv_case(const char *name, float bv, float grey, const uint8_t rgb[3])
{
    if (isnan(bv)) {
        printf("bvcase name=%s bv=nan grey=%.6f r=%u g=%u b=%u\n", name,
               (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    } else {
        printf("bvcase name=%s bv=%.6f grey=%.6f r=%u g=%u b=%u\n", name,
               (double)bv, (double)grey, (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    }
}

/* The fixed set the host oracle gate compares against its own double reference: a finite
 * blue-white and a finite orange-red at a mid grey, the two ends of the packed B-V range
 * at the top grey (where the fixed chroma boost saturates a channel), two colour indices
 * past either end of the range (which take the colour of the end they are past), and the
 * NaN sentinel at the top grey (which gives white). */
static void test_bv_oracle_rows(void)
{
    uint8_t rgb[3];

    starfield_bv_to_rgb(TINT_BV_RANGE_MIN, TINT_GREY_MID, rgb);
    print_bv_case("blue_white", TINT_BV_RANGE_MIN, TINT_GREY_MID, rgb);

    starfield_bv_to_rgb(TINT_COOL_EDGE, TINT_GREY_MID, rgb);
    print_bv_case("orange_red", TINT_COOL_EDGE, TINT_GREY_MID, rgb);

    starfield_bv_to_rgb(TINT_BV_RANGE_MIN, TINT_GREY_TOP, rgb);
    print_bv_case("bv_low", TINT_BV_RANGE_MIN, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(TINT_BV_RANGE_MAX, TINT_GREY_TOP, rgb);
    print_bv_case("bv_high", TINT_BV_RANGE_MAX, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(-5.0f, TINT_GREY_TOP, rgb);
    print_bv_case("clamp_low", -5.0f, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(9.0f, TINT_GREY_TOP, rgb);
    print_bv_case("clamp_high", 9.0f, TINT_GREY_TOP, rgb);

    starfield_bv_to_rgb(NAN, TINT_GREY_TOP, rgb);
    print_bv_case("nan", NAN, TINT_GREY_TOP, rgb);
}

/* ---- luma order (starfield_luma_order_pass) ------------------------------------- */

/* The magnitude sweep the draw table would be built from, and the colours it is walked
 * with: the sweep steps over the whole packed magnitude range in 0.25 steps, and the
 * colours cycle through the ends of the packed B-V range, the near-neutral point, both
 * saturating warm colours and the clamp edge, so that a pair of adjacent records is a
 * pair of different colours at almost every step. */
#define LUMA_ORDER_SWEEP_COUNT 27
#define LUMA_ORDER_SWEEP_STEP 0.25f
static const float LUMA_ORDER_SWEEP_BVS[10] = {
    -0.4f, 0.47f, 1.5f, 2.0f, 4.0f, -0.2f, 0.1f, 1.0f, 2.5f, 3.86f,
};
/* The tail of the sweep -- the faintest six magnitudes at colours whose tint fits its
 * grey -- as a draw array of its own: its lumas are already in the order its greys give
 * it, so the pass has no reason to touch it. */
#define LUMA_ORDER_ORDERED_COUNT 6
static const int LUMA_ORDER_ORDERED_GREYS[LUMA_ORDER_ORDERED_COUNT] = {
    132, 126, 120, 114, 108, 102,
};
static const float LUMA_ORDER_ORDERED_BVS[LUMA_ORDER_ORDERED_COUNT] = {
    -0.4f, 0.47f, 1.5f, 2.0f, 4.0f, -0.2f,
};
/* The grey ramp of the magnitude layer, restated from rom/main.c's grey_level so the
 * harness can build the records that table builds. */
#define LUMA_ORDER_GREY_MIN 96
#define LUMA_ORDER_GREY_MAX 255
/* Three stars the magnitude layer sized alike -- one grey, as two stars of the same point
 * size share it in the draw table -- at B-V values a twentieth of a colour index apart, all
 * three clamped at 255.  Each sits under the one a step fainter by *less* than
 * STARFIELD_LUMA_ORDER_TOLERANCE, so a walk that compares a record only with its immediate
 * fainter neighbour has nothing to repair, while the brightest of the three sits more than one
 * LSB under the faintest: the pair docs/specs/N64P-10-prd.yaml "Brightness ordering" also
 * names, and the accumulation of neighbour-band dips that a neighbour-only repair misses. */
#define LUMA_ORDER_CHAIN_COUNT 3
#define LUMA_ORDER_CHAIN_GREY 250
static const float LUMA_ORDER_CHAIN_BVS[LUMA_ORDER_CHAIN_COUNT] = {1.65f, 1.6f, 1.55f};

static int luma_order_case_index;

/* Prints one luma-order case as a `lumaorder` data row the render gate parses and
 * compares with its own double pass over the same records.  The before channels are the
 * ones starfield_bv_to_rgb wrote, the after channels the ones the pass left. */
static void print_luma_order_case(const char *kind, float vmag, float bv, float size,
                                  const struct star_colour_record *before,
                                  const struct star_colour_record *after)
{
    printf("lumaorder kind=%s case=%d vmag=%.6f bv=%.6f size=%.6f grey=%d "
           "before=%u,%u,%u after=%u,%u,%u luma_before=%.6f luma_after=%.6f\n",
           kind, luma_order_case_index, (double)vmag, (double)bv, (double)size, after->grey,
           (unsigned)before->rgb[0], (unsigned)before->rgb[1], (unsigned)before->rgb[2],
           (unsigned)after->rgb[0], (unsigned)after->rgb[1], (unsigned)after->rgb[2],
           (double)tint_luma(before->rgb), (double)tint_luma(after->rgb));
    ++luma_order_case_index;
}

/* The grey rom/main.c's grey_level gives a drawn star, from the size
 * starfield_magnitude_scale gave it. */
static int luma_order_grey(float size)
{
    float fraction = (size - 1.0f) * 0.5f;

    if (fraction < 0.0f) {
        fraction = 0.0f;
    }
    if (fraction > 1.0f) {
        fraction = 1.0f;
    }
    return (int)((float)LUMA_ORDER_GREY_MIN
                 + fraction * (float)(LUMA_ORDER_GREY_MAX - LUMA_ORDER_GREY_MIN));
}

static int luma_order_channels_equal(const struct star_colour_record *a,
                                     const struct star_colour_record *b)
{
    return a->rgb[0] == b->rgb[0] && a->rgb[1] == b->rgb[1] && a->rgb[2] == b->rgb[2];
}

static int luma_order_channel_difference(int channel, int grey)
{
    int deviation = channel - grey;

    return deviation < 0 ? -deviation : deviation;
}

/* How far a record's furthest channel sits from its grey, in channels: the size of its
 * chroma, which a repair has to make strictly smaller. */
static int luma_order_chroma(const struct star_colour_record *record)
{
    int spread = luma_order_channel_difference((int)record->rgb[0], record->grey);
    int green = luma_order_channel_difference((int)record->rgb[1], record->grey);
    int blue = luma_order_channel_difference((int)record->rgb[2], record->grey);

    if (green > spread) {
        spread = green;
    }
    if (blue > spread) {
        spread = blue;
    }
    return spread;
}

/* Whether a repaired channel moved toward the record's grey and stopped there: it stays
 * between the colour it started at and the grey, which is the same as saying the repair
 * shrank that channel's deviation from grey and never carried it past the grey to the
 * other side. */
static int luma_order_channel_towards_grey(int before, int grey, int after)
{
    if (before > grey) {
        return after >= grey && after <= before;
    }
    if (before < grey) {
        return after <= grey && after >= before;
    }
    return after == grey;
}

static void test_luma_order(void)
{
    struct star_colour_record sweep[LUMA_ORDER_SWEEP_COUNT];
    struct star_colour_record started[LUMA_ORDER_SWEEP_COUNT];
    float sizes[LUMA_ORDER_SWEEP_COUNT];
    float bv[LUMA_ORDER_SWEEP_COUNT];
    struct star_colour_record ordered[LUMA_ORDER_ORDERED_COUNT];
    struct star_colour_record ordered_start[LUMA_ORDER_ORDERED_COUNT];
    struct star_colour_record pair[2];
    struct star_colour_record pair_start[2];
    struct star_colour_record single[1];
    struct star_colour_record single_start[1];
    struct star_colour_record chain[LUMA_ORDER_CHAIN_COUNT];
    struct star_colour_record chain_start[LUMA_ORDER_CHAIN_COUNT];
    char detail[400];
    char repair_detail[160];
    char rising_detail[160];
    char pair_detail[160];
    char unchanged_detail[160];
    char chain_detail[240];
    char chain_fix_detail[240];
    int changed = 0;
    int nudged = 0;
    int repair_local = 1;
    int rising = 0;
    int size_rising = 0;
    int pair_fixed = 1;
    int unchanged_local = 1;
    int chain_witness = 1;
    int chain_fixed = 1;
    int a;
    int b;
    int i;

    for (i = 0; i < LUMA_ORDER_SWEEP_COUNT; ++i) {
        float vmag = LUMA_ORDER_SWEEP_STEP * (float)i;
        int j = i % 10;

        bv[i] = LUMA_ORDER_SWEEP_BVS[j];
        sizes[i] = starfield_magnitude_scale(vmag);
        sweep[i].grey = luma_order_grey(sizes[i]);
        starfield_bv_to_rgb(bv[i], (float)sweep[i].grey, sweep[i].rgb);
        started[i] = sweep[i];
    }

    starfield_luma_order_pass(LUMA_ORDER_SWEEP_COUNT, sweep);

    for (i = 0; i < LUMA_ORDER_SWEEP_COUNT; ++i) {
        print_luma_order_case("sweep", LUMA_ORDER_SWEEP_STEP * (float)i, bv[i], sizes[i],
                              &started[i], &sweep[i]);

        if (!luma_order_channels_equal(&started[i], &sweep[i])) {
            float before_luma = tint_luma(started[i].rgb);
            float after_luma = tint_luma(sweep[i].rgb);

            ++changed;
            ++nudged;
            /* A repair may only move channels toward the grey the record keeps, and the
             * luma it raises has to stay at or under that grey. */
            if (sweep[i].grey != started[i].grey
                || !luma_order_channel_towards_grey(started[i].rgb[0], started[i].grey,
                                                    sweep[i].rgb[0])
                || !luma_order_channel_towards_grey(started[i].rgb[1], started[i].grey,
                                                    sweep[i].rgb[1])
                || !luma_order_channel_towards_grey(started[i].rgb[2], started[i].grey,
                                                    sweep[i].rgb[2])
                || luma_order_chroma(&sweep[i]) >= luma_order_chroma(&started[i])
                || after_luma <= before_luma
                || after_luma > (float)started[i].grey + STARFIELD_LUMA_ORDER_TOLERANCE) {
                repair_local = 0;
                snprintf(repair_detail, sizeof(repair_detail),
                         "case %d grey %d: %u,%u,%u -> %u,%u,%u luma %.6f -> %.6f chroma %d -> %d",
                         i, started[i].grey,
                         (unsigned)started[i].rgb[0], (unsigned)started[i].rgb[1],
                         (unsigned)started[i].rgb[2],
                         (unsigned)sweep[i].rgb[0], (unsigned)sweep[i].rgb[1],
                         (unsigned)sweep[i].rgb[2],
                         (double)before_luma, (double)after_luma,
                         luma_order_chroma(&started[i]), luma_order_chroma(&sweep[i]));
            }
        }
    }

    /* Held to no rise at all, which is stricter than the STARFIELD_LUMA_ORDER_TOLERANCE band
     * the pass is allowed to leave a pair inside: this sweep's pairs are nowhere near that
     * band, so a dip of even one luma here means the pass stopped repairing early. */
    for (i = 0; i + 1 < LUMA_ORDER_SWEEP_COUNT; ++i) {
        float brighter = tint_luma(sweep[i].rgb);
        float fainter = tint_luma(sweep[i + 1].rgb);

        if (fainter > brighter) {
            rising = 1;
            snprintf(rising_detail, sizeof(rising_detail),
                     "case %d (B-V %.6f, grey %d) luma %.6f under case %d (B-V %.6f, grey %d) "
                     "luma %.6f",
                     i, (double)bv[i], sweep[i].grey, (double)brighter, i + 1, (double)bv[i + 1],
                     sweep[i + 1].grey, (double)fainter);
        }
        if (sizes[i + 1] > sizes[i]) {
            size_rising = 1;
        }
    }

    /* A tail of the draw table that needs no repair at all: the faintest six magnitudes
     * of the sweep at colours whose tint fits its grey, whose lumas are already in the
     * order their greys give them.  The pass has to leave every one of them byte for
     * byte as starfield_bv_to_rgb wrote it, and a one-record array is nothing to walk. */
    for (i = 0; i < LUMA_ORDER_ORDERED_COUNT; ++i) {
        ordered[i].grey = LUMA_ORDER_ORDERED_GREYS[i];
        starfield_bv_to_rgb(LUMA_ORDER_ORDERED_BVS[i], (float)LUMA_ORDER_ORDERED_GREYS[i],
                            ordered[i].rgb);
        ordered_start[i] = ordered[i];
    }
    for (i = 0; i + 1 < LUMA_ORDER_ORDERED_COUNT; ++i) {
        if (tint_luma(ordered[i + 1].rgb) > tint_luma(ordered[i].rgb)
            + STARFIELD_LUMA_ORDER_TOLERANCE) {
            unchanged_local = 0;
            snprintf(unchanged_detail, sizeof(unchanged_detail),
                     "the test array was not already ordered at case %d", i);
        }
    }
    single[0].grey = 240;
    starfield_bv_to_rgb(2.5f, 240.0f, single[0].rgb);
    single_start[0] = single[0];

    starfield_luma_order_pass(LUMA_ORDER_ORDERED_COUNT, ordered);
    starfield_luma_order_pass(1, single);

    for (i = 0; i < LUMA_ORDER_ORDERED_COUNT; ++i) {
        print_luma_order_case("ordered", 0.0f, LUMA_ORDER_ORDERED_BVS[i], 0.0f,
                              &ordered_start[i], &ordered[i]);
        if (!luma_order_channels_equal(&ordered_start[i], &ordered[i])) {
            unchanged_local = 0;
            snprintf(unchanged_detail, sizeof(unchanged_detail),
                     "case %d grey %d: %u,%u,%u -> %u,%u,%u",
                     i, ordered[i].grey,
                     (unsigned)ordered_start[i].rgb[0], (unsigned)ordered_start[i].rgb[1],
                     (unsigned)ordered_start[i].rgb[2],
                     (unsigned)ordered[i].rgb[0], (unsigned)ordered[i].rgb[1],
                     (unsigned)ordered[i].rgb[2]);
        }
    }
    if (!luma_order_channels_equal(&single_start[0], &single[0])) {
        unchanged_local = 0;
        snprintf(unchanged_detail, sizeof(unchanged_detail), "a one-record array was rewritten");
    }
    print_luma_order_case("single", 0.0f, 2.5f, 0.0f, &single_start[0], &single[0]);

    /* The case the luma ordering exists for, taken on its own: a blue-white star at the
     * top of the grey ramp, whose blue channel cannot fit 255, next to the near-neutral
     * star one step fainter.  Before the pass the brighter of the two is the dimmer one;
     * after it the order holds and the blue-white star kept its grey. */
    pair[0].grey = LUMA_ORDER_GREY_MAX;
    starfield_bv_to_rgb(-0.4f, (float)LUMA_ORDER_GREY_MAX, pair[0].rgb);
    pair[1].grey = 248;
    starfield_bv_to_rgb(0.47f, 248.0f, pair[1].rgb);
    pair_start[0] = pair[0];
    pair_start[1] = pair[1];
    starfield_luma_order_pass(2, pair);
    print_luma_order_case("blue", 0.0f, -0.4f, 0.0f, &pair_start[0], &pair[0]);
    print_luma_order_case("neighbour", 0.0f, 0.47f, 0.0f, &pair_start[1], &pair[1]);
    {
        float before = tint_luma(pair_start[0].rgb);
        float neighbour = tint_luma(pair_start[1].rgb);
        float after = tint_luma(pair[0].rgb);

        snprintf(pair_detail, sizeof(pair_detail),
                 "blue-white %u,%u,%u luma %.6f -> %u,%u,%u luma %.6f against neighbour "
                 "%u,%u,%u luma %.6f",
                 (unsigned)pair_start[0].rgb[0], (unsigned)pair_start[0].rgb[1],
                 (unsigned)pair_start[0].rgb[2], (double)before,
                 (unsigned)pair[0].rgb[0], (unsigned)pair[0].rgb[1], (unsigned)pair[0].rgb[2],
                 (double)after,
                 (unsigned)pair[1].rgb[0], (unsigned)pair[1].rgb[1], (unsigned)pair[1].rgb[2],
                 (double)neighbour);
        if (!(before + STARFIELD_LUMA_ORDER_TOLERANCE < neighbour
              && after >= neighbour - STARFIELD_LUMA_ORDER_TOLERANCE
              && !luma_order_channels_equal(&pair_start[0], &pair[0])
              && luma_order_channel_towards_grey(pair_start[0].rgb[0], pair[0].grey,
                                                 pair[0].rgb[0])
              && luma_order_channel_towards_grey(pair_start[0].rgb[1], pair[0].grey,
                                                 pair[0].rgb[1])
              && luma_order_channel_towards_grey(pair_start[0].rgb[2], pair[0].grey,
                                                 pair[0].rgb[2])
              && luma_order_channels_equal(&pair_start[1], &pair[1]))) {
            pair_fixed = 0;
        }
    }

    /* The accumulation witness: the three records of one grey whose every neighbour pair sits
     * inside the rounding band -- so a repair that looks only at the immediate neighbour is
     * never asked to run on them -- and whose outer pair does not. */
    for (i = 0; i < LUMA_ORDER_CHAIN_COUNT; ++i) {
        chain[i].grey = LUMA_ORDER_CHAIN_GREY;
        starfield_bv_to_rgb(LUMA_ORDER_CHAIN_BVS[i], (float)LUMA_ORDER_CHAIN_GREY, chain[i].rgb);
        chain_start[i] = chain[i];
    }
    snprintf(chain_detail, sizeof(chain_detail), "%d records at grey %d, B-V 1.65 / 1.60 / 1.55",
             LUMA_ORDER_CHAIN_COUNT, LUMA_ORDER_CHAIN_GREY);
    snprintf(chain_fix_detail, sizeof(chain_fix_detail),
             "%d records at grey %d, B-V 1.65 / 1.60 / 1.55",
             LUMA_ORDER_CHAIN_COUNT, LUMA_ORDER_CHAIN_GREY);
    for (i = 0; i + 1 < LUMA_ORDER_CHAIN_COUNT; ++i) {
        float rise = tint_luma(chain_start[i + 1].rgb) - tint_luma(chain_start[i].rgb);

        if (!(rise > 0.0f && rise < STARFIELD_LUMA_ORDER_TOLERANCE)) {
            chain_witness = 0;
            snprintf(chain_detail, sizeof(chain_detail),
                     "chain case %d -> %d rises %.6f, which is not inside the neighbour band",
                     i, i + 1, (double)rise);
        }
    }
    {
        float outer = tint_luma(chain_start[LUMA_ORDER_CHAIN_COUNT - 1].rgb)
                    - tint_luma(chain_start[0].rgb);

        if (outer <= STARFIELD_LUMA_ORDER_TOLERANCE) {
            chain_witness = 0;
            snprintf(chain_detail, sizeof(chain_detail),
                     "chain outer pair rises %.6f, which is not past the neighbour band",
                     (double)outer);
        }
    }

    starfield_luma_order_pass(LUMA_ORDER_CHAIN_COUNT, chain);

    for (i = 0; i < LUMA_ORDER_CHAIN_COUNT; ++i) {
        print_luma_order_case("chain", 0.0f, LUMA_ORDER_CHAIN_BVS[i], 0.0f,
                              &chain_start[i], &chain[i]);
    }
    for (a = 0; a < LUMA_ORDER_CHAIN_COUNT; ++a) {
        for (b = a + 1; b < LUMA_ORDER_CHAIN_COUNT; ++b) {
            float brighter = tint_luma(chain[a].rgb);
            float fainter = tint_luma(chain[b].rgb);

            if (fainter > brighter + STARFIELD_LUMA_ORDER_TOLERANCE) {
                chain_fixed = 0;
                snprintf(chain_fix_detail, sizeof(chain_fix_detail),
                         "case %d (B-V %.2f) luma %.6f is under case %d (B-V %.2f) luma %.6f at"
                         " grey %d: the pair is %.6f apart, past the %.6f band",
                         a, (double)LUMA_ORDER_CHAIN_BVS[a], (double)brighter,
                         b, (double)LUMA_ORDER_CHAIN_BVS[b], (double)fainter,
                         LUMA_ORDER_CHAIN_GREY, (double)(fainter - brighter),
                         (double)STARFIELD_LUMA_ORDER_TOLERANCE);
            }
        }
    }

    check("luma order: luma never rises from a brighter record to its fainter neighbour",
          !rising, rising_detail);
    snprintf(detail, sizeof(detail), "27 sizes from starfield_magnitude_scale over 0.0 .. 6.5");
    check("luma order: the point sizes of the sweep never rise along it", !size_rising, detail);
    snprintf(detail, sizeof(detail), "%d of %d records nudged", nudged, LUMA_ORDER_SWEEP_COUNT);
    check("luma order: a clamped blue-white record is nudged up to its neighbour's luma",
          pair_fixed && nudged > 0, detail);
    check("luma order: a repaired record keeps its grey and only moves its channels toward it",
          repair_local, repair_detail);
    snprintf(detail, sizeof(detail), "%d of %d sweep records left byte for byte unchanged: %s",
             LUMA_ORDER_SWEEP_COUNT - changed, LUMA_ORDER_SWEEP_COUNT, unchanged_detail);
    check("luma order: records that need no repair come out byte for byte unchanged",
          unchanged_local, detail);
    check("luma order: a run of neighbour-band dips at one grey is a witness to accumulation",
          chain_witness, chain_detail);
    check("luma order: no brighter record is dimmer than any fainter record by a LSB or more",
          chain_fixed, chain_fix_detail);
}

static void test_apply_view(void)

{
    struct star_view view = {0};
    char detail[192];

    /* Wrapping azimuth past 360: 350 + 20 = 370 -> 10, altitude untouched. */
    view.azimuth_degrees = 350.0f;
    view.altitude_degrees = 45.0f;
    starfield_apply_view(20.0f, 0.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: azimuth wraps past 360",
          float_close(view.azimuth_degrees, 10.0f, WRAP_EPS)
              && float_close(view.altitude_degrees, 45.0f, WRAP_EPS),
          detail);

    /* Wrapping azimuth below 0: 10 - 20 = -10 -> 350. */
    view.azimuth_degrees = 10.0f;
    view.altitude_degrees = 45.0f;
    starfield_apply_view(-20.0f, 0.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: azimuth wraps below 0",
          float_close(view.azimuth_degrees, 350.0f, WRAP_EPS)
              && float_close(view.altitude_degrees, 45.0f, WRAP_EPS),
          detail);

    /* A whole turn leaves the azimuth where it was. */
    view.azimuth_degrees = 180.0f;
    view.altitude_degrees = 30.0f;
    starfield_apply_view(360.0f, 0.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f", (double)view.azimuth_degrees);
    check("apply_view: a whole turn wraps back to the same azimuth",
          float_close(view.azimuth_degrees, 180.0f, WRAP_EPS),
          detail);

    /* Clamping altitude above 90: 80 + 20 = 100 -> 90. */
    view.azimuth_degrees = 180.0f;
    view.altitude_degrees = 80.0f;
    starfield_apply_view(0.0f, 20.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: altitude clamps above 90",
          float_close(view.altitude_degrees, 90.0f, WRAP_EPS),
          detail);

    /* Clamping altitude below 0: 10 - 20 = -10 -> 0. */
    view.azimuth_degrees = 180.0f;
    view.altitude_degrees = 10.0f;
    starfield_apply_view(0.0f, -20.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: altitude clamps below 0",
          float_close(view.altitude_degrees, 0.0f, WRAP_EPS),
          detail);

    /* Both at once: azimuth wraps and altitude clamps. */
    view.azimuth_degrees = 350.0f;
    view.altitude_degrees = 85.0f;
    starfield_apply_view(20.0f, 10.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: wraps azimuth and clamps altitude together",
          float_close(view.azimuth_degrees, 10.0f, WRAP_EPS)
              && float_close(view.altitude_degrees, 90.0f, WRAP_EPS),
          detail);

    /* The resulting view always sits inside the documented ranges. */
    view.azimuth_degrees = 355.0f;
    view.altitude_degrees = 88.0f;
    starfield_apply_view(10.0f, 10.0f, &view);
    snprintf(detail, sizeof(detail), "got az=%.6f alt=%.6f",
             (double)view.azimuth_degrees, (double)view.altitude_degrees);
    check("apply_view: result azimuth in [0, 360) and altitude in [0, 90]",
          float_band(view.azimuth_degrees, 0.0f, 359.999f)
              && float_band(view.altitude_degrees, 0.0f, 90.0f),
          detail);
}

/* ---- the seven bodies at the fixed instant --------------------------------- */

/* The seven bodies in the draw order rom/main.c's g_bodies table holds them:
 * the Sun and the Moon, which have entry points of their own, then the five
 * visible planets by the names src/sky/sky.h accepts.  The instant is the one
 * rom/main.c fixes -- 2026-11-29 03:00:00 UTC over Beacon -- and the rows this
 * prints are the places the render gate compares against its Skyfield
 * reference. */
static const char *const BODY_NAMES[7] = {
    "sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn",
};

static void test_body_placement(void)
{
    struct sky_time time;

    sky_time_build(2026, 11, 29, 3, 0, 0, &SKY_OBSERVER_BEACON, &time);

    for (int i = 0; i < 7; i++) {
        struct sky_altaz horizon;
        char name[64];
        char detail[128];

        if (i == 0) {
            /* The Sun: the apparent place through the one horizon conversion
             * every other body of the table goes through, exactly as
             * rom/main.c's bodies_precompute does it. */
            struct sky_radec apparent = sky_sun_apparent_position(&time);

            horizon = sky_altaz_from_equatorial(apparent.ra_hours,
                                                apparent.dec_degrees, &time,
                                                &SKY_OBSERVER_BEACON);
        } else if (i == 1) {
            /* The Moon: the geocentric place; the parallax a Beacon observer
             * sees is up to a degree away and no row here applies it. */
            horizon = sky_moon_altaz(&time, &SKY_OBSERVER_BEACON);
        } else {
            horizon = sky_planet_altaz(BODY_NAMES[i], &time,
                                       &SKY_OBSERVER_BEACON);
        }

        snprintf(name, sizeof(name), "bodies: %s alt/az in range", BODY_NAMES[i]);
        snprintf(detail, sizeof(detail), "got alt=%.6f az=%.6f",
                 (double)horizon.altitude_degrees,
                 (double)horizon.azimuth_degrees);
        check(name,
              float_band(horizon.altitude_degrees, -90.0f, 90.0f)
                  && float_band(horizon.azimuth_degrees, 0.0f, 360.0f),
              detail);

        printf("body name=%s alt=%.6f az=%.6f\n", BODY_NAMES[i],
               (double)horizon.altitude_degrees, (double)horizon.azimuth_degrees);
    }
}

/* ---- label placement and culling ------------------------------------------ */

/* The view the label rows are placed through: the opening view rom/main.c
 * fixes (azimuth 180, altitude 30), the same view the projection rows project
 * through and the one the label pass of a frame builds its basis from. */
#define LABEL_VIEW_AZIMUTH_DEGREES 180.0f
#define LABEL_VIEW_ALTITUDE_DEGREES 30.0f

/* The band the committed-star anchor frame check compares in: both sides of
 * the comparison run the same three calls in the same order, so the vectors
 * are bit for bit equal on the committed source, and the band is the float32
 * rounding of one component -- far below any wrong frame, a skipped
 * precession or a swapped axis. */
#define LABEL_FRAME_EPS 1e-6f

/* One hand-picked placement case: the anchor's alt/az place, turned into the
 * site-frame direction the label pass projects.  The seven cases are the
 * rules' witnesses -- at the look direction, 180 degrees from it (behind the
 * view), past a screen edge, inside the reserved readout rectangle, clear of
 * each of its two bounds, and below the horizon but in front of the view. */
struct label_case {
    float altitude_degrees;
    float azimuth_degrees;
};

static const struct label_case LABEL_CASES[7] = {
    { 30.0f, 180.0f },   /* 0: at the look direction -- the screen centre */
    { -30.0f, 0.0f },    /* 1: 180 degrees from it -- behind the view */
    { 30.0f, 234.0f },   /* 2: in front, but past column 319 -- off-screen */
    { 48.87f, 133.2f },  /* 3: upper left -- inside the reserved rectangle */
    { 57.3f, 158.5f },   /* 4: x clear of the reserved rectangle */
    { 40.1f, 138.2f },   /* 5: y clear of the reserved rectangle */
    { -3.0f, 180.0f },   /* 6: below the horizon, in front of the view */
};

/* Turns one case's anchor into its site-frame direction, places it through the
 * basis and prints its `label case=...` data row, returning the placement the
 * checks read. */
static struct star_screen place_label_case(int case_index,
                                           const struct label_case *case_,
                                           const struct star_basis *basis)
{
    struct star_unit_vector anchor;
    struct star_screen screen;

    starfield_unit_vector(case_->altitude_degrees, case_->azimuth_degrees,
                          &anchor);
    starfield_label_place(&anchor, basis, &screen);
    printf("label case=%d alt=%.6f az=%.6f x=%.6f y=%.6f visible=%d\n",
           case_index, (double)case_->altitude_degrees,
           (double)case_->azimuth_degrees, (double)screen.x, (double)screen.y,
           screen.visible);
    return screen;
}

static void test_label_placement(void)
{
    struct sky_time time;
    struct star_view view = {0};
    struct star_basis basis;
    struct star_screen screens[7];
    char detail[192];
    char frame_detail[192];
    int frame_ok;
    int i;

    /* The one instant rom/main.c fixes -- the same one the body rows build --
     * and the opening view's basis: the label pass of a frame projects the
     * anchors through exactly this. */
    sky_time_build(2026, 11, 29, 3, 0, 0, &SKY_OBSERVER_BEACON, &time);
    view.azimuth_degrees = LABEL_VIEW_AZIMUTH_DEGREES;
    view.altitude_degrees = LABEL_VIEW_ALTITUDE_DEGREES;
    starfield_build_basis(&view, &basis);

    for (i = 0; i < 7; i++) {
        screens[i] = place_label_case(i, &LABEL_CASES[i], &basis);
    }

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[0].x, (double)screens[0].y, screens[0].visible);
    check("label: an anchor at the look direction is visible at the screen centre",
          screens[0].visible == 1
              && float_close(screens[0].x, 160.0f, CENTRE_EPS)
              && float_close(screens[0].y, 120.0f, CENTRE_EPS),
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[1].x, (double)screens[1].y, screens[1].visible);
    check("label: an anchor behind the view is culled (visible 0, x and y at 0)",
          screens[1].visible == 0 && screens[1].x == 0.0f
              && screens[1].y == 0.0f,
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[2].x, (double)screens[2].y, screens[2].visible);
    check("label: an anchor off the 320x240 screen is culled (visible 0, x and y at 0)",
          screens[2].visible == 0 && screens[2].x == 0.0f
              && screens[2].y == 0.0f,
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[3].x, (double)screens[3].y, screens[3].visible);
    check("label: an anchor in the reserved readout rectangle is culled"
          " (visible 0, x and y at 0)",
          screens[3].visible == 0 && screens[3].x == 0.0f
              && screens[3].y == 0.0f,
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[4].x, (double)screens[4].y, screens[4].visible);
    check("label: an anchor clear of the reserved rectangle in x is visible",
          screens[4].visible == 1
              && float_band(screens[4].x, 0.0f, 319.0f)
              && float_band(screens[4].y, 0.0f, 239.0f),
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[5].x, (double)screens[5].y, screens[5].visible);
    check("label: an anchor clear of the reserved rectangle in y is visible",
          screens[5].visible == 1
              && float_band(screens[5].x, 0.0f, 319.0f)
              && float_band(screens[5].y, 0.0f, 239.0f),
          detail);

    snprintf(detail, sizeof(detail), "got x=%.6f y=%.6f visible=%d",
             (double)screens[6].x, (double)screens[6].y, screens[6].visible);
    check("label: a below-horizon anchor in front of the view is visible",
          screens[6].visible == 1
              && float_band(screens[6].x, 0.0f, 319.0f)
              && float_band(screens[6].y, 0.0f, 239.0f),
          detail);

    /* The committed name table's own anchors: the helper under check against
     * the composition it must be -- the same three calls rom/main.c's
     * endpoint_precompute runs, in the same order -- and every anchor placed
     * and printed as a data row the label oracle recomputes from the committed
     * table. */
    frame_ok = 1;
    snprintf(frame_detail, sizeof(frame_detail),
             "all %d committed star anchors equal the precessed alt/az unit vector",
             STARFIELD_STAR_NAME_COUNT);
    for (i = 0; i < STARFIELD_STAR_NAME_COUNT; i++) {
        struct star_unit_vector anchor;
        struct star_unit_vector composition;
        struct sky_radec of_date;
        struct sky_altaz horizon;
        struct star_screen screen;
        float anchor_altitude;
        float anchor_azimuth;

        starfield_label_anchor(starfield_star_names[i].ra_hours,
                               starfield_star_names[i].dec_degrees,
                               &time, &anchor);
        sky_precess(starfield_star_names[i].ra_hours,
                    starfield_star_names[i].dec_degrees, &time, &of_date);
        horizon = sky_altaz_from_equatorial(of_date.ra_hours,
                                            of_date.dec_degrees, &time,
                                            &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon.altitude_degrees,
                              horizon.azimuth_degrees, &composition);

        if (!float_close(anchor.north, composition.north, LABEL_FRAME_EPS)
            || !float_close(anchor.east, composition.east, LABEL_FRAME_EPS)
            || !float_close(anchor.up, composition.up, LABEL_FRAME_EPS)) {
            frame_ok = 0;
            snprintf(frame_detail, sizeof(frame_detail),
                     "HR %d: anchor %.6f %.6f %.6f vs composition %.6f %.6f %.6f",
                     starfield_star_names[i].hr, (double)anchor.north,
                     (double)anchor.east, (double)anchor.up,
                     (double)composition.north, (double)composition.east,
                     (double)composition.up);
        }

        /* The anchor's own alt/az -- the site-frame vector's round trip back
         * through the horizon convention the anchor was built in -- printed
         * with the placement so the oracle can hold the anchor chain and the
         * pixels apart. */
        anchor_altitude = sky_rad_to_deg(sky_asinf(anchor.up));
        anchor_azimuth = skytime_normalize_deg(
            sky_rad_to_deg(sky_atan2f(anchor.east, anchor.north)));

        starfield_label_place(&anchor, &basis, &screen);
        printf("labelstar index=%d hr=%d alt=%.6f az=%.6f x=%.6f y=%.6f"
               " visible=%d\n",
               i, starfield_star_names[i].hr, (double)anchor_altitude,
               (double)anchor_azimuth, (double)screen.x, (double)screen.y,
               screen.visible);
    }

    check("label: every committed star anchor is the unit vector of its"
          " precessed alt/az",
          frame_ok, frame_detail);
}

/* ---- the tonight list ------------------------------------------------------ */

/* The committed body labels the tonight list may name outside the star table:
 * the Moon and the five committed planets, in the order rom/main.c's body
 * table draws them. */
static const char *const TONIGHT_BODY_LABELS[6] = {
    "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn",
};

/* 1 when name is one of the committed star table's proper names, 0 otherwise;
 * a NULL name is not one. */
static int tonight_name_is_star(const char *name)
{
    int i;

    if (name == NULL) {
        return 0;
    }
    for (i = 0; i < STARFIELD_STAR_NAME_COUNT; i++) {
        if (strcmp(name, starfield_star_names[i].name) == 0) {
            return 1;
        }
    }
    return 0;
}

/* 1 when name is one of the committed body labels or one of the committed
 * star names, 0 otherwise: the only names the builder may carry. */
static int tonight_name_committed(const char *name)
{
    int i;

    if (name == NULL) {
        return 0;
    }
    for (i = 0; i < 6; i++) {
        if (strcmp(name, TONIGHT_BODY_LABELS[i]) == 0) {
            return 1;
        }
    }
    return tonight_name_is_star(name);
}

/* Builds the tonight list at one instant over Beacon and holds it to the
 * properties the tonight rows claim, printing one `tonight inst=... entry=...`
 * data row per listed entry.  prefix names the check group ("tonight fixed",
 * "tonight dst" or "tonight day"), inst tags the data rows, and
 * sun_up_expected says which side of the horizon the Sun stands at that
 * instant: the scenario row holds the builder's instant to it, and the reason
 * rows read it -- an empty build over a Sun-up instant would report "Sun is
 * up", one over a Sun-down instant "nothing above 10 deg".
 *
 * The empty-build reason rows are conditional on purpose.  With the committed
 * sixteen-body set (the Moon, the five committed planets and the first ten
 * star rows) the list is never empty at any latitude or instant: a 2026 scan
 * over every whole-degree latitude (-90 through +90) and every ten-minute
 * instant finds the highest of the sixteen bodies never below 24.09 degrees
 * (Vega, at latitude -23), far above the 10-degree gate.  The reason path is
 * the defensive one docs/specs/N64P-7-prd.yaml's "never a blank panel" rule
 * asks for, so these rows hold the contract an empty build would have to
 * meet; the non-empty rows below are what the committed sky actually
 * exercises at every instant. */
static void tonight_check_build(const char *prefix, const char *inst,
                                int sun_up_expected, int year, int month,
                                int day, int hour, int minute)
{
    const struct sky_observer *observer = &SKY_OBSERVER_BEACON;
    struct sky_time time;
    struct star_tonight_list list;
    char name[192];
    char detail[256];
    char direction_pair[160];
    float sun_altitude;
    int i;
    int j;
    int star_entries;
    int gate_ok;
    int ordered_ok;
    int unique_ok;
    int names_ok;
    int directions_ok;
    int capacity_ok;
    int non_empty_ok;
    int no_reason_ok;
    int empty_reason_ok;
    int gate_bad_index;
    int ordered_bad_index;
    int unique_bad_index;
    int names_bad_index;
    int directions_bad_index;
    float gate_bad_altitude;

    sky_time_build(year, month, day, hour, minute, 0, observer, &time);
    starfield_tonight_build(&time, observer, &list);
    sun_altitude = sky_sun_altitude(&time, observer);

    /* The scenario row: the Sun's side of the horizon at this instant, the
     * input the reason contract reads. */
    snprintf(name, sizeof(name), "%s: the Sun is %s the horizon", prefix,
             sun_up_expected ? "above" : "below");
    snprintf(detail, sizeof(detail), "got sun altitude=%.6f",
             (double)sun_altitude);
    check(name, (sun_altitude > 0.0f) == (sun_up_expected != 0), detail);

    /* The capacity row: the count stays inside the fixed slots. */
    snprintf(name, sizeof(name), "%s: the count fits the fixed capacity",
             prefix);
    snprintf(detail, sizeof(detail), "got count=%d capacity=%d", list.count,
             STARFIELD_TONIGHT_CAPACITY);
    capacity_ok = (list.count >= 0)
                  && (list.count <= STARFIELD_TONIGHT_CAPACITY);
    check(name, capacity_ok, detail);

    /* The non-empty row: at these three committed instants the sky always
     * lists something, so the property rows below are not vacuous. */
    snprintf(name, sizeof(name), "%s: the list is non-empty", prefix);
    snprintf(detail, sizeof(detail), "got count=%d", list.count);
    non_empty_ok = list.count > 0;
    check(name, non_empty_ok, detail);

    gate_ok = 1;
    ordered_ok = 1;
    unique_ok = 1;
    names_ok = 1;
    directions_ok = 1;
    star_entries = 0;
    gate_bad_index = -1;
    ordered_bad_index = -1;
    unique_bad_index = -1;
    names_bad_index = -1;
    directions_bad_index = -1;
    gate_bad_altitude = 0.0f;

    for (i = 0; i < list.count; i++) {
        const struct star_tonight_entry *entry = &list.entries[i];

        /* The uniform gate: strictly above 10 degrees, restated here as the
         * rule the bead documents rather than read from the builder. */
        if (!(entry->altitude_degrees > 10.0f)) {
            gate_ok = 0;
            if (gate_bad_index < 0) {
                gate_bad_index = i;
                gate_bad_altitude = entry->altitude_degrees;
            }
        }

        /* The compass direction matches the entry's own azimuth. */
        if (entry->direction == NULL
            || strcmp(entry->direction,
                      starfield_compass_direction(
                          entry->azimuth_degrees)) != 0) {
            directions_ok = 0;
            if (directions_bad_index < 0) {
                directions_bad_index = i;
            }
        }

        /* The name is one the builder may carry. */
        if (!tonight_name_committed(entry->name)) {
            names_ok = 0;
            if (names_bad_index < 0) {
                names_bad_index = i;
            }
        }

        /* At most one entry per body: no name twice. */
        if (entry->name != NULL) {
            for (j = 0; j < i; j++) {
                if (list.entries[j].name != NULL
                    && strcmp(entry->name, list.entries[j].name) == 0) {
                    unique_ok = 0;
                    if (unique_bad_index < 0) {
                        unique_bad_index = i;
                    }
                }
            }
        }

        if (tonight_name_is_star(entry->name)) {
            star_entries++;
        }

        printf("tonight inst=%s entry=%d alt=%.6f az=%.6f dir=%s name=%s\n",
               inst, i, (double)entry->altitude_degrees,
               (double)entry->azimuth_degrees,
               entry->direction != NULL ? entry->direction : "(null)",
               entry->name != NULL ? entry->name : "(null)");
    }

    /* The order row: altitudes non-increasing along the list. */
    for (i = 1; i < list.count; i++) {
        if (list.entries[i].altitude_degrees
            > list.entries[i - 1].altitude_degrees) {
            ordered_ok = 0;
            if (ordered_bad_index < 0) {
                ordered_bad_index = i;
            }
        }
    }

    snprintf(name, sizeof(name), "%s: every entry clears the 10 degree gate",
             prefix);
    if (gate_bad_index >= 0) {
        snprintf(detail, sizeof(detail),
                 "entry %d has altitude=%.6f, not above 10.0", gate_bad_index,
                 (double)gate_bad_altitude);
    } else {
        snprintf(detail, sizeof(detail), "all %d entries above 10.0",
                 list.count);
    }
    check(name, gate_ok, detail);

    snprintf(name, sizeof(name), "%s: altitudes are non-increasing", prefix);
    if (ordered_bad_index >= 0) {
        snprintf(detail, sizeof(detail),
                 "entry %d rises above entry %d: %.6f > %.6f",
                 ordered_bad_index, ordered_bad_index - 1,
                 (double)list.entries[ordered_bad_index].altitude_degrees,
                 (double)list.entries[ordered_bad_index - 1]
                     .altitude_degrees);
    } else {
        snprintf(detail, sizeof(detail), "all %d entries non-increasing",
                 list.count);
    }
    check(name, ordered_ok, detail);

    snprintf(name, sizeof(name),
             "%s: at most 10 entries carry a committed star name", prefix);
    snprintf(detail, sizeof(detail), "got %d star entries", star_entries);
    check(name, star_entries <= 10, detail);

    snprintf(name, sizeof(name),
             "%s: every compass direction matches its azimuth", prefix);
    if (directions_bad_index >= 0) {
        snprintf(direction_pair, sizeof(direction_pair),
                 "entry %d has direction '%s', its azimuth names '%s'",
                 directions_bad_index,
                 list.entries[directions_bad_index].direction != NULL
                     ? list.entries[directions_bad_index].direction : "(null)",
                 starfield_compass_direction(
                     list.entries[directions_bad_index].azimuth_degrees));
        snprintf(detail, sizeof(detail), "%s", direction_pair);
    } else {
        snprintf(detail, sizeof(detail),
                 "all %d directions match their azimuths", list.count);
    }
    check(name, directions_ok, detail);

    snprintf(name, sizeof(name), "%s: no body is listed twice", prefix);
    if (unique_bad_index >= 0) {
        snprintf(detail, sizeof(detail),
                 "entry %d repeats the name of an earlier entry",
                 unique_bad_index);
    } else {
        snprintf(detail, sizeof(detail), "all %d names distinct", list.count);
    }
    check(name, unique_ok, detail);

    snprintf(name, sizeof(name),
             "%s: every name is a committed body or star name", prefix);
    if (names_bad_index >= 0) {
        snprintf(detail, sizeof(detail), "entry %d carries an uncommitted name",
                 names_bad_index);
    } else {
        snprintf(detail, sizeof(detail), "all %d names committed", list.count);
    }
    check(name, names_ok, detail);

    /* The reason contract: a non-empty build carries no reason. */
    snprintf(name, sizeof(name),
             "%s: a non-empty build carries no reason", prefix);
    no_reason_ok = (list.count == 0) || (list.reason == NULL);
    snprintf(detail, sizeof(detail), "got count=%d reason=%s", list.count,
             list.reason != NULL ? list.reason : "(null)");
    check(name, no_reason_ok, detail);

    /* The empty-build reason row: conditional, see the block comment above.
     * At these instants the list is non-empty, so the row passes on its
     * first clause; were the builder ever to come back empty, the reason it
     * carries would have to be the Sun-matching string. */
    snprintf(name, sizeof(name),
             "%s: an empty build would carry the %s reason", prefix,
             sun_up_expected ? "Sun-up" : "below-horizon");
    if (list.count == 0) {
        empty_reason_ok = (list.reason != NULL)
                          && ((sun_altitude > 0.0f
                               && strcmp(list.reason, "Sun is up") == 0)
                              || (sun_altitude <= 0.0f
                                  && strcmp(list.reason,
                                            "nothing above 10 deg") == 0));
    } else {
        empty_reason_ok = 1;
    }
    snprintf(detail, sizeof(detail), "got count=%d reason=%s sun=%.6f",
             list.count, list.reason != NULL ? list.reason : "(null)",
             (double)sun_altitude);
    check(name, empty_reason_ok, detail);
}

static void test_tonight_list(void)
{
    /* The fixed instant rom/main.c uses: 2026-11-29 03:00 UTC over Beacon,
     * a Sun-down night (the Sun sits 60 degrees below the horizon). */
    tonight_check_build("tonight fixed", "fixed", 0, 2026, 11, 29, 3, 0);

    /* A 2026 DST-window night instant: 2026-08-01 04:00 UTC is 00:00 EDT on
     * August 1, inside the 2026 window (02:00 local on the second Sunday of
     * March through 02:00 local on the first Sunday of November), and the Sun
     * is down there too. */
    tonight_check_build("tonight dst", "dst", 0, 2026, 8, 1, 4, 0);

    /* A daytime instant: 2026-11-29 15:00 UTC over Beacon, the Sun 22 degrees
     * above the horizon.  The list is still full there -- the gate is the only
     * filter (docs/specs/N64P-7-interview.yaml Q03b: no solar-elongation or
     * daytime filtering) -- which is what this instant witnesses. */
    tonight_check_build("tonight day", "day", 1, 2026, 11, 29, 15, 0);
}

/* ---- the sidereal rotation (starfield_rotate_around_axis) ------------------ */

/* The band on a component the identity and axis rows reproduce, in units of one
 * vector.  The zero-degree rotation is exactly the input -- cos 0 is 1 and sin
 * 0 is 0, so the cross and along-axis terms both vanish -- and the axis row's
 * residual is the float32 rounding of the axis dotted with itself (enu_dot of a
 * unit axis with itself is 1 to a few ulp, and the rotation carries that ulp
 * into the output), so 1e-6 covers both and stays five orders below the 0.2475
 * the 15 degree rotation actually moves the input vector. */
#define ROTATION_IDENTITY_EPS 1e-6f

/* The band on a rotated vector's length, in units of one vector: a Rodrigues
 * rotation of a unit vector is a unit vector up to the float32 rounding of the
 * three terms and of the square root, a few ulp at most, and 1e-6 covers that
 * while staying two orders below the chord a wrong axis or a doubled angle
 * would cost the length. */
#define ROTATION_NORM_EPS 1e-6f

/* The band that separates "the rotation moved the vector" from "it did not", in
 * units of one vector.  The input vector stands 108.51 degrees from the pole
 * axis, so the 15 degree rotation moves it 2 sin(7.5 deg) sin(108.51 deg) =
 * 0.2475 and the 90 degree one 2 sin(45 deg) sin(108.51 deg) = 1.3411; a
 * rotation that did nothing moves it 0, and 0.05 separates the two by four
 * orders while staying well under both chords. */
#define ROTATION_MOVED_EPS 0.05f

static int rotation_row_index;

/* Prints one rotation case as a `rotate` data row the rotation oracle in
 * tests/test_render_starfield_c.py parses: the input vector, the axis and the
 * angle the case was asked at, the vector starfield_rotate_around_axis wrote
 * and the length of that output. */
static void print_rotate_case(const char *kind,
                              const struct star_unit_vector *vec,
                              const struct star_unit_vector *axis,
                              float angle_degrees,
                              const struct star_unit_vector *out)
{
    const float norm = sky_sqrtf(out->north * out->north + out->east * out->east
                                 + out->up * out->up);

    printf("rotate index=%d kind=%s vn=%.6f ve=%.6f vu=%.6f an=%.6f ae=%.6f "
           "au=%.6f angle=%.6f on=%.6f oe=%.6f ou=%.6f norm=%.6f\n",
           rotation_row_index, kind,
           (double)vec->north, (double)vec->east, (double)vec->up,
           (double)axis->north, (double)axis->east, (double)axis->up,
           (double)angle_degrees,
           (double)out->north, (double)out->east, (double)out->up,
           (double)norm);
    ++rotation_row_index;
}

/* The length of a vector, through the same wrapper the render layer uses. */
static float vector_norm(const struct star_unit_vector *vec)
{
    return sky_sqrtf(vec->north * vec->north + vec->east * vec->east
                     + vec->up * vec->up);
}

/* How far two directions sit from each other, in units of one vector. */
static float vector_chord(const struct star_unit_vector *a,
                          const struct star_unit_vector *b)
{
    const float dn = a->north - b->north;
    const float de = a->east - b->east;
    const float du = a->up - b->up;

    return sky_sqrtf(dn * dn + de * de + du * du);
}

static void test_rotation(void)
{
    /* The north celestial pole axis of the project's observer: the PRD's
     * Decision (docs/specs/N64P-8-prd.yaml EPIC-2) fixes it at altitude =
     * observer latitude, azimuth north, which in the site frame is (cos
     * latitude, 0, sin latitude) -- the direction starfield_unit_vector
     * writes, and the direction the ROM builds the axis with once at startup.
     * The helper itself is axis-agnostic; this is the axis the frozen star
     * vectors will be rotated around while the speed ladder runs. */
    struct star_unit_vector axis;
    struct star_unit_vector vec;
    struct star_unit_vector identity;
    struct star_unit_vector on_axis;
    struct star_unit_vector pole15;
    struct star_unit_vector pole90;
    char detail[192];

    starfield_unit_vector(SKY_OBSERVER_BEACON.latitude_degrees, 0.0f, &axis);
    /* The rotated vector: the opening view's direction, alt 30 az 180 -- a
     * direction 108.51 degrees from the pole axis, so both a 15 and a 90
     * degree rotation move it clearly and neither lands it on the axis. */
    starfield_unit_vector(30.0f, 180.0f, &vec);

    /* The axis sanity row: unit length, no east component and north-and-up --
     * the pole stands above the northern horizon at the site latitude.  The
     * exact direction is the rotation oracle's to pin: it recomputes (cos
     * latitude, 0, sin latitude) in double from the printed rows. */
    snprintf(detail, sizeof(detail), "got north=%.6f east=%.6f up=%.6f",
             (double)axis.north, (double)axis.east, (double)axis.up);
    check("rotation: the pole axis is a unit vector north and up",
          float_close(vector_norm(&axis), 1.0f, ROTATION_NORM_EPS)
              && fabsf(axis.east) <= ROTATION_IDENTITY_EPS
              && axis.north > 0.0f && axis.up > 0.0f,
          detail);

    /* The identity row: a zero-degree rotation reproduces the input vector,
     * and keeps its length. */
    starfield_rotate_around_axis(&vec, &axis, 0.0f, &identity);
    print_rotate_case("identity", &vec, &axis, 0.0f, &identity);
    snprintf(detail, sizeof(detail),
             "got on=%.6f oe=%.6f ou=%.6f want vn=%.6f ve=%.6f vu=%.6f",
             (double)identity.north, (double)identity.east, (double)identity.up,
             (double)vec.north, (double)vec.east, (double)vec.up);
    check("rotation: angle 0 reproduces the input vector",
          float_close(identity.north, vec.north, ROTATION_IDENTITY_EPS)
              && float_close(identity.east, vec.east, ROTATION_IDENTITY_EPS)
              && float_close(identity.up, vec.up, ROTATION_IDENTITY_EPS),
          detail);
    snprintf(detail, sizeof(detail), "got norm=%.6f",
             (double)vector_norm(&identity));
    check("rotation: the identity rotation keeps unit length",
          float_close(vector_norm(&identity), 1.0f, ROTATION_NORM_EPS),
          detail);

    /* The axis row: a vector on the axis is unchanged by the rotation -- its
     * cross product with the axis vanishes and its dot with the axis is 1, so
     * both spun terms drop out -- at the 15 degree angle the pole rows use. */
    starfield_rotate_around_axis(&axis, &axis, 15.0f, &on_axis);
    print_rotate_case("axis", &axis, &axis, 15.0f, &on_axis);
    snprintf(detail, sizeof(detail),
             "got on=%.6f oe=%.6f ou=%.6f want an=%.6f ae=%.6f au=%.6f",
             (double)on_axis.north, (double)on_axis.east, (double)on_axis.up,
             (double)axis.north, (double)axis.east, (double)axis.up);
    check("rotation: a vector on the axis is unchanged",
          float_close(on_axis.north, axis.north, ROTATION_IDENTITY_EPS)
              && float_close(on_axis.east, axis.east, ROTATION_IDENTITY_EPS)
              && float_close(on_axis.up, axis.up, ROTATION_IDENTITY_EPS),
          detail);
    snprintf(detail, sizeof(detail), "got norm=%.6f",
             (double)vector_norm(&on_axis));
    check("rotation: the axis rotation keeps unit length",
          float_close(vector_norm(&on_axis), 1.0f, ROTATION_NORM_EPS),
          detail);

    /* The 15 degree pole row: the rotation moves the vector off its input by
     * the chord the geometry names, and keeps its length.  The per-component
     * comparison against the Rodrigues formula is the oracle's. */
    starfield_rotate_around_axis(&vec, &axis, 15.0f, &pole15);
    print_rotate_case("pole15", &vec, &axis, 15.0f, &pole15);
    snprintf(detail, sizeof(detail), "got chord=%.6f",
             (double)vector_chord(&pole15, &vec));
    check("rotation: the 15 degree rotation moves the vector",
          vector_chord(&pole15, &vec) >= ROTATION_MOVED_EPS,
          detail);
    /* The direction pin: the sky turns counterclockwise about the pole as seen
     * facing north -- a star's hour angle grows with time, checked against this
     * project's own alt/az reference -- and the (north, east, up) storage frame
     * is left-handed, so the helper's positive angle carries the vector that
     * way: the 15 degree rotation of the opening view's direction lands it with
     * a negative east component.  The mirrored rotation would print +0.245
     * where the correct one prints -0.245, and -0.2 separates the two senses;
     * the exact components are the oracle's to pin. */
    snprintf(detail, sizeof(detail), "got oe=%.6f",
             (double)pole15.east);
    check("rotation: the 15 degree pole rotation turns with the sky",
          pole15.east < -0.2f,
          detail);
    snprintf(detail, sizeof(detail), "got norm=%.6f",
             (double)vector_norm(&pole15));
    check("rotation: the 15 degree rotation keeps unit length",
          float_close(vector_norm(&pole15), 1.0f, ROTATION_NORM_EPS),
          detail);

    /* The 90 degree pole row: the same three rules at the quarter turn. */
    starfield_rotate_around_axis(&vec, &axis, 90.0f, &pole90);
    print_rotate_case("pole90", &vec, &axis, 90.0f, &pole90);
    snprintf(detail, sizeof(detail), "got chord=%.6f",
             (double)vector_chord(&pole90, &vec));
    check("rotation: the 90 degree rotation moves the vector",
          vector_chord(&pole90, &vec) >= ROTATION_MOVED_EPS,
          detail);
    /* The direction pin at the quarter turn: the correct sense prints east
     * -0.948, the mirrored one +0.948, and -0.9 separates the two. */
    snprintf(detail, sizeof(detail), "got oe=%.6f",
             (double)pole90.east);
    check("rotation: the 90 degree pole rotation turns with the sky",
          pole90.east < -0.9f,
          detail);
    snprintf(detail, sizeof(detail), "got norm=%.6f",
             (double)vector_norm(&pole90));
    check("rotation: the 90 degree rotation keeps unit length",
          float_close(vector_norm(&pole90), 1.0f, ROTATION_NORM_EPS),
          detail);
}

/* ---- the sidereal projection parity (docs/specs/N64P-8-prd.yaml EPIC-2 / US-2) -- */

/* The parity band, in pixels: the same 0.05 px pairing band the catalog parity
 * rows are held to.  The float32 Rodrigues rotation and the two unit-vector
 * builds each differ from the other by a few ulps per component, and the
 * projection amplifies that by at most the screen scale (160 px per unit
 * vector), which stays far below the band; the accrued 15.04 degree sidereal
 * delta, meanwhile, moves each place by tens of pixels, so a wrong angle, a
 * flipped sign or a missing rotation cannot hide inside the band. */
#define SIDEREAL_PARITY_TOL_PX 0.05f

/* The floor on how far the rotated place must sit from where the frozen vector
 * projects, in pixels: the delta moves each case by tens of pixels, and the
 * floor catches a zero or near-zero delta, which would make the parity true at
 * the frozen place for the wrong reason. */
#define SIDEREAL_PARITY_MOVED_PX 10.0f

/* One J2000 equatorial place of the parity rows.  All three land inside the
 * opening view's 90 x 67.5 degree field at both the freeze instant and the
 * later instant, so the parity is measured on places that are actually drawn,
 * not on culled ones. */
struct sidereal_parity_case {
    float ra_hours;
    float dec_degrees;
};

static const struct sidereal_parity_case SIDEREAL_PARITY_CASES[3] = {
    { 2.50f, -20.0f },
    { 2.75f, -15.0f },
    { 2.50f, -10.0f },
};

static void test_sidereal_projection_parity(void)
{
    struct sky_time time0;
    struct sky_time time1;
    struct star_view view = {0};
    struct star_basis basis;
    struct star_unit_vector pole;
    float delta_hours;
    float delta_degrees;
    float worst_dx;
    float worst_dy;
    float smallest_moved;
    int all_visible;
    char detail[256];
    int i;

    /* The two committed instants: the freeze -- 2026-11-29 03:00 UTC, the same
     * instant the body and label rows are built at -- and one sidereal hour
     * later, 04:00 UTC. */
    sky_time_build(2026, 11, 29, 3, 0, 0, &SKY_OBSERVER_BEACON, &time0);
    sky_time_build(2026, 11, 29, 4, 0, 0, &SKY_OBSERVER_BEACON, &time1);

    /* The opening view's basis -- the same basis the projection pass caches and
     * the label and body rows project through. */
    view.azimuth_degrees = 180.0f;
    view.altitude_degrees = 30.0f;
    starfield_build_basis(&view, &basis);

    /* The pole axis, built the way main() builds it: altitude = observer
     * latitude, azimuth north -- the PRD's Decision. */
    starfield_unit_vector(SKY_OBSERVER_BEACON.latitude_degrees, 0.0f, &pole);

    /* The accrued sidereal angle, wrapped into the half-open sidereal day the
     * way view_cache_refresh wraps it.  Over the one hour between the instants
     * this is about 1.0027 hours, 15.04 degrees. */
    delta_hours = time1.lst_hours - time0.lst_hours;
    if (delta_hours >= 12.0f) {
        delta_hours -= 24.0f;
    } else if (delta_hours < -12.0f) {
        delta_hours += 24.0f;
    }
    delta_degrees = delta_hours * 15.0f;

    worst_dx = 0.0f;
    worst_dy = 0.0f;
    smallest_moved = 1000.0f;
    all_visible = 1;

    for (i = 0; i < 3; i++) {
        struct sky_radec ofdate0;
        struct sky_radec ofdate1;
        struct sky_altaz horizon0;
        struct sky_altaz horizon1;
        struct star_unit_vector frozen;
        struct star_unit_vector rotated;
        struct star_unit_vector direct;
        struct star_screen frozen_screen;
        struct star_screen rot_screen;
        struct star_screen dir_screen;
        float dx;
        float dy;
        float moved_px;

        /* Precess the J2000 place to each instant, the way sky_precompute
         * freezes the table and the way a direct recomputation refreshes it. */
        sky_precess(SIDEREAL_PARITY_CASES[i].ra_hours,
                    SIDEREAL_PARITY_CASES[i].dec_degrees, &time0, &ofdate0);
        sky_precess(SIDEREAL_PARITY_CASES[i].ra_hours,
                    SIDEREAL_PARITY_CASES[i].dec_degrees, &time1, &ofdate1);

        /* The frozen vector: the site-frame direction of the place at the
         * freeze instant -- the vector the table holds -- and where it projects
         * with no rotation at all. */
        horizon0 = sky_altaz_from_equatorial(ofdate0.ra_hours, ofdate0.dec_degrees,
                                             &time0, &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon0.altitude_degrees, horizon0.azimuth_degrees,
                              &frozen);
        starfield_project_vector(&frozen, &basis, &frozen_screen);

        /* The rotated vector: the frozen vector turned around the pole by the
         * accrued sidereal angle -- the per-frame path rom/main.c runs. */
        starfield_rotate_around_axis(&frozen, &pole, delta_degrees, &rotated);
        starfield_project_vector(&rotated, &basis, &rot_screen);

        /* The direct vector: the site-frame direction of the place recomputed
         * at the later instant -- the place the rotation has to reproduce. */
        horizon1 = sky_altaz_from_equatorial(ofdate1.ra_hours, ofdate1.dec_degrees,
                                             &time1, &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon1.altitude_degrees, horizon1.azimuth_degrees,
                              &direct);
        starfield_project_vector(&direct, &basis, &dir_screen);

        dx = rot_screen.x - dir_screen.x;
        dy = rot_screen.y - dir_screen.y;
        moved_px = sky_sqrtf((rot_screen.x - frozen_screen.x)
                                 * (rot_screen.x - frozen_screen.x)
                             + (rot_screen.y - frozen_screen.y)
                                 * (rot_screen.y - frozen_screen.y));

        if (fabsf(dx) > worst_dx) {
            worst_dx = fabsf(dx);
        }
        if (fabsf(dy) > worst_dy) {
            worst_dy = fabsf(dy);
        }
        if (moved_px < smallest_moved) {
            smallest_moved = moved_px;
        }
        if (frozen_screen.visible != 1 || rot_screen.visible != 1
            || dir_screen.visible != 1) {
            all_visible = 0;
        }

        printf("siderealpar case=%d ra=%.2f dec=%.1f dx=%.6f dy=%.6f moved=%.6f"
               " frozenvis=%d rotvis=%d dirvis=%d\n",
               i, (double)SIDEREAL_PARITY_CASES[i].ra_hours,
               (double)SIDEREAL_PARITY_CASES[i].dec_degrees, (double)dx,
               (double)dy, (double)moved_px, frozen_screen.visible,
               rot_screen.visible, dir_screen.visible);
    }

    snprintf(detail, sizeof(detail), "got worst dx=%.6f dy=%.6f all visible=%d",
             (double)worst_dx, (double)worst_dy, all_visible);
    check("sidereal parity: the rotated vector projects onto the place the"
          " later instant computes",
          all_visible == 1 && worst_dx <= SIDEREAL_PARITY_TOL_PX
              && worst_dy <= SIDEREAL_PARITY_TOL_PX,
          detail);

    snprintf(detail, sizeof(detail), "got smallest moved=%.6f px",
             (double)smallest_moved);
    check("sidereal parity: the accrued delta moves each place off the vector"
          " the freeze holds",
          smallest_moved >= SIDEREAL_PARITY_MOVED_PX,
          detail);
}

/* ---- the twilight background ramp (starfield_twilight_rgb) ------------------ */

/* The altitudes the ramp rows are printed at, ascending: the two clamp rows
 * the PRD's error handling rule names (-30 below the rung band, +20 above
 * it), then the rung and band rows the ticket's gate asks for -- -20 and -18
 * on and below the night limit, -15 and -9 the centres of the first two
 * bands, -12 and -6 the astronomical and nautical knots, -4 a point inside
 * the last band, and 0 above the day limit.  The rows carry no expected
 * colour of their own: the per-row colours are the twilight oracle in
 * tests/test_render_starfield_c.py to pin against its independently written
 * Python ramp, within one per channel. */
#define TWILIGHT_ROW_COUNT 10

static void test_twilight_ramp(void)
{
    static const float altitudes[TWILIGHT_ROW_COUNT] = {
        -30.0f, -20.0f, -18.0f, -15.0f, -12.0f, -9.0f, -6.0f, -4.0f, 0.0f, 20.0f,
    };
    uint8_t rgb[3];
    uint8_t previous[3];
    uint8_t below_band[3];
    uint8_t above_band[3];
    int night_exact;
    int day_flat;
    int monotonic;
    int leaves_night;
    int have_previous;
    int i;
    int channel;
    char detail[192];

    night_exact = 1;
    day_flat = 1;
    monotonic = 1;
    have_previous = 0;

    for (i = 0; i < TWILIGHT_ROW_COUNT; i++) {
        starfield_twilight_rgb(altitudes[i], rgb);
        printf("twilight index=%d alt=%.4f r=%u g=%u b=%u\n",
               i, (double)altitudes[i], (unsigned)rgb[0], (unsigned)rgb[1],
               (unsigned)rgb[2]);

        /* The night rows: -18 degrees and below are exactly (0, 0, 0), the
         * pure-black rung the PRD's Decision fixes and the smoke frame's
         * background depends on.  The clamp below the band and the limit
         * itself are both in this set (-30, -20, -18). */
        if (altitudes[i] <= -18.0f
            && (rgb[0] != 0u || rgb[1] != 0u || rgb[2] != 0u)) {
            night_exact = 0;
        }

        /* The ramp may never dim as the Sun climbs: every channel
         * non-decreasing along the ascending rows. */
        if (have_previous) {
            for (channel = 0; channel < 3; channel++) {
                if (rgb[channel] < previous[channel]) {
                    monotonic = 0;
                }
            }
        }
        previous[0] = rgb[0];
        previous[1] = rgb[1];
        previous[2] = rgb[2];
        have_previous = 1;

        if (i == 0) {
            below_band[0] = rgb[0];
            below_band[1] = rgb[1];
            below_band[2] = rgb[2];
        }
        if (i == TWILIGHT_ROW_COUNT - 1) {
            above_band[0] = rgb[0];
            above_band[1] = rgb[1];
            above_band[2] = rgb[2];
        }
    }

    snprintf(detail, sizeof(detail), "got below band (%u,%u,%u)",
             (unsigned)below_band[0], (unsigned)below_band[1],
             (unsigned)below_band[2]);
    check("twilight: -18 degrees and below are exactly the night colour",
          night_exact, detail);

    /* The day clamp is flat: 0 and +20 sit above the day limit, so both take
     * the day colour itself -- a ramp that kept interpolating past the limit
     * would print two different triples here. */
    starfield_twilight_rgb(0.0f, rgb);
    day_flat = rgb[0] == above_band[0] && rgb[1] == above_band[1]
               && rgb[2] == above_band[2];
    snprintf(detail, sizeof(detail), "got (%u,%u,%u) at 0 and (%u,%u,%u) at +20",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2],
             (unsigned)above_band[0], (unsigned)above_band[1],
             (unsigned)above_band[2]);
    check("twilight: the day clamp is flat above the day limit", day_flat, detail);

    /* The degeneracy guard: the ramp must leave the night colour inside the
     * band, or every row above could be black and the checks above would
     * still pass.  The -12 row is the astronomical knot. */
    starfield_twilight_rgb(-12.0f, rgb);
    snprintf(detail, sizeof(detail), "got (%u,%u,%u) at -12",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    leaves_night = rgb[0] != 0u || rgb[1] != 0u || rgb[2] != 0u;
    check("twilight: the ramp leaves the night colour inside the band",
          leaves_night, detail);

    snprintf(detail, sizeof(detail), "got monotonic=%d", monotonic);
    check("twilight: every channel is non-decreasing as the altitude climbs",
          monotonic, detail);

    /* The NaN rule: a NaN altitude -- comparisons false for it -- takes the
     * night branch through the negated clamp test, so no NaN can reach a
     * fill colour (docs/specs/N64P-8-prd.yaml error_handling_rules). */
    starfield_twilight_rgb(NAN, rgb);
    snprintf(detail, sizeof(detail), "got (%u,%u,%u) at NaN",
             (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
    check("twilight: a NaN altitude takes the night branch",
          rgb[0] == 0u && rgb[1] == 0u && rgb[2] == 0u, detail);
}

/* ---- the per-star fade factor (starfield_star_fade) ------------------------- */

/* The four magnitudes the fade rows are printed at, ascending: the two packed
 * range ends (0.0 and 6.5, the windows the PRD's Decision names) and the two
 * intermediate magnitudes whose windows sit between them.  The nine altitudes
 * each magnitude is printed at, ascending: -30 below the whole fade band, the
 * four window-relevant knots and band rows (-18, -14, -12, -9), the bright
 * star's lower edge (-6), two rows inside the bright window (-4, -0.8333) and
 * 0 above the band.  The rows carry no expected factor of their own: the
 * per-row factors are the fade oracle in tests/test_render_starfield_c.py to
 * pin against its independently written Python window walk, within 1e-4. */
#define FADE_ROW_VMAG_COUNT 4
#define FADE_ROW_ALT_COUNT 9

static void test_star_fade(void)
{
    static const float vmags[FADE_ROW_VMAG_COUNT] = { 0.0f, 2.5f, 4.5f, 6.5f };
    static const float altitudes[FADE_ROW_ALT_COUNT] = {
        -30.0f, -18.0f, -14.0f, -12.0f, -9.0f, -6.0f, -4.0f, -0.8333f, 0.0f,
    };
    float factors[FADE_ROW_ALT_COUNT][FADE_ROW_VMAG_COUNT];
    int in_band;
    int faint_first;
    int monotone_in_vmag;
    int below_band_undimmed;
    int above_band_gone;
    int nan_undimmed;
    int clamp_matches;
    char detail[192];
    int altitude_index;
    int vmag_index;
    int index;

    index = 0;
    in_band = 1;
    for (altitude_index = 0; altitude_index < FADE_ROW_ALT_COUNT; altitude_index++) {
        for (vmag_index = 0; vmag_index < FADE_ROW_VMAG_COUNT; vmag_index++) {
            float factor = starfield_star_fade(altitudes[altitude_index],
                                               vmags[vmag_index]);
            factors[altitude_index][vmag_index] = factor;
            printf("fade index=%d alt=%.4f vmag=%.4f factor=%.6f\n",
                   index, (double)altitudes[altitude_index],
                   (double)vmags[vmag_index], (double)factor);
            if (!float_band(factor, 0.0f, 1.0f)) {
                in_band = 0;
            }
            index++;
        }
    }

    snprintf(detail, sizeof(detail), "in_band=%d over %d rows", in_band, index);
    check("fade: every factor is within [0, 1]", in_band == 1, detail);

    /* The faint-first ordering at a fixed altitude: along the ascending
     * vmag columns the factor never grows -- a fainter star is never drawn
     * brighter than the star above it in magnitude. */
    monotone_in_vmag = 1;
    for (altitude_index = 0; altitude_index < FADE_ROW_ALT_COUNT; altitude_index++) {
        for (vmag_index = 1; vmag_index < FADE_ROW_VMAG_COUNT; vmag_index++) {
            if (factors[altitude_index][vmag_index]
                > factors[altitude_index][vmag_index - 1]) {
                monotone_in_vmag = 0;
            }
        }
    }
    snprintf(detail, sizeof(detail), "monotone_in_vmag=%d", monotone_in_vmag);
    check("fade: the factor is non-increasing in vmag at every altitude",
          monotone_in_vmag == 1, detail);

    /* The faint-first row the ticket names: at -14 degrees -- inside the
     * faintest star's window and below the brightest star's -- the vmag 6.5
     * star is the more faded of the two and the vmag 0 star is undimmed. */
    faint_first = factors[2][FADE_ROW_VMAG_COUNT - 1] < factors[2][0]
                  && factors[2][0] == 1.0f;
    snprintf(detail, sizeof(detail),
             "at -14: vmag 6.5 factor=%.6f, vmag 0 factor=%.6f",
             (double)factors[2][FADE_ROW_VMAG_COUNT - 1],
             (double)factors[2][0]);
    check("fade: at -14 degrees the faint star is faded and the bright one is not",
          faint_first == 1, detail);

    /* The two window-endpoint rows the PRD's Decision fixes: the vmag 6.5
     * star is undimmed at its lower edge -18 and gone at its upper edge -12;
     * the vmag 0 star is undimmed at -6 and gone at -0.8333.  Exact: the
     * edges are factor 1 and 0 by construction, the clamps writing the
     * bounds straight. */
    check("fade: vmag 6.5 is 1 at -18 and 0 at -12",
          factors[1][FADE_ROW_VMAG_COUNT - 1] == 1.0f
              && factors[3][FADE_ROW_VMAG_COUNT - 1] == 0.0f,
          "the faintest star's window edges");
    check("fade: vmag 0 is 1 at -6 and 0 at -0.8333",
          factors[5][0] == 1.0f && factors[7][0] == 0.0f,
          "the brightest star's window edges");

    /* The band clamps: below -18 degrees -- below every star's window --
     * every magnitude is undimmed, and at or above -0.8333 degrees -- above
     * every window -- every magnitude has vanished. */
    below_band_undimmed = 1;
    above_band_gone = 1;
    for (vmag_index = 0; vmag_index < FADE_ROW_VMAG_COUNT; vmag_index++) {
        if (factors[0][vmag_index] != 1.0f) {
            below_band_undimmed = 0;
        }
        if (factors[7][vmag_index] != 0.0f || factors[8][vmag_index] != 0.0f) {
            above_band_gone = 0;
        }
    }
    snprintf(detail, sizeof(detail), "undimmed=%d gone=%d",
             below_band_undimmed, above_band_gone);
    check("fade: below -18 every vmag is undimmed and at or above -0.8333 every "
          "vmag is gone",
          below_band_undimmed == 1 && above_band_gone == 1, detail);

    /* The magnitude clamp: a vmag outside the packed range takes the window
     * of the end it is past, the same axis starfield_magnitude_scale clamps
     * on, so the factor equals the endpoint's factor at every row altitude. */
    clamp_matches = 1;
    for (altitude_index = 0; altitude_index < FADE_ROW_ALT_COUNT; altitude_index++) {
        if (starfield_star_fade(altitudes[altitude_index], 9.9f)
            != factors[altitude_index][FADE_ROW_VMAG_COUNT - 1]
            || starfield_star_fade(altitudes[altitude_index], -1.46f)
               != factors[altitude_index][0]) {
            clamp_matches = 0;
        }
    }
    snprintf(detail, sizeof(detail), "clamp_matches=%d", clamp_matches);
    check("fade: vmags outside the packed range take the endpoint's window",
          clamp_matches == 1, detail);

    /* The NaN rule: a NaN altitude -- comparisons false for it -- takes the
     * undimmed side through the negated lower-edge test, so no NaN can reach
     * a drawn channel (docs/specs/N64P-8-prd.yaml error_handling_rules). */
    nan_undimmed = 1;
    for (vmag_index = 0; vmag_index < FADE_ROW_VMAG_COUNT; vmag_index++) {
        if (starfield_star_fade(NAN, vmags[vmag_index]) != 1.0f) {
            nan_undimmed = 0;
        }
    }
    snprintf(detail, sizeof(detail), "nan_undimmed=%d", nan_undimmed);
    check("fade: a NaN altitude takes the undimmed side", nan_undimmed == 1, detail);
}

/* ---- the moon phase lit rows (starfield_moon_lit_rows) --------------------- */

/* The disc radius the moon rows are built at: the ROM's moon marker size,
 * BODY_MOON_MARKER_SIZE in rom/main.c, which the draw stage keeps as the
 * disc's radius (docs/specs/N64P-8-prd.yaml EPIC-4). */
#define MOON_ROW_RADIUS_PX 6

/* The band the summed lit area is held to against the analytic pi*r^2*f, as
 * a fraction of the analytic area: the pixel-centre sampling of a 6 px disc
 * misses the curved limb by around one percent at every fraction, so 5
 * percent is slack for the sampling, not for a terminator that is off --
 * moving the terminator a whole row changes the area by a sixth or more,
 * far outside the band. */
#define MOON_AREA_TOL_FRACTION 0.05f

/* The five illuminated fractions the area rows run at: the dark end, the
 * quarter crescent and gibbous rows either side of the halves, and the full
 * chord. */
#define MOON_AREA_FRACTION_COUNT 5
static const float MOON_AREA_FRACTIONS[MOON_AREA_FRACTION_COUNT] = {
    0.0f, 0.25f, 0.5f, 0.75f, 1.0f,
};

/* The three out-of-band and near-dark fractions the clamp rows run at: below
 * the dark end, above the full end, and a crescent thin enough that no pixel
 * centre falls on the lit side of the terminator. */
#define MOON_EDGE_FRACTION_COUNT 3
static const float MOON_EDGE_FRACTIONS[MOON_EDGE_FRACTION_COUNT] = {
    -0.2f, 1.2f, 0.02f,
};

/* The screen placement the on-screen row holds: the moon marker sits at the
 * view's centre, the same (160, 120) the projection puts the look direction
 * on. */
#define MOON_MARKER_X 160
#define MOON_MARKER_Y 120

/* One committed phase instant: the tag the data rows carry, the UTC calendar
 * parts it is built from, and the bright-limb side the Sun-Moon position
 * angle puts the lit limb on -- a Sun west of the Moon lights the right limb,
 * a Sun east of it the left, which at a waxing quarter is the right and at a
 * waning quarter the left.  The parts are held as data and fed to
 * sky_time_build through variables, the way the tonight rows do, so the
 * harness keeps its one parameterised sky_time_build call site. */
struct moon_phase_instant {
    const char *inst;
    int year;
    int month;
    int day;
    int hour;
    int minute;
    int expected_side;
};

/* The three instants the phase rows run at, in the order the rows print:
 * the fixed instant rom/main.c builds every frame at -- a waning gibbous,
 * lit on the left -- and the two committed principal-phase instants of
 * tests/test_oracle_sun_moon.py, the 2026 waxing quarter (11-17 11:47 UTC,
 * lit on the right) and the 2026 waning quarter (12-01 06:08 UTC, lit on the
 * left).  The two quarters stand a half phase apart, so the right/left pair
 * witnesses the side derivation against the position angle, not against
 * itself. */
#define MOON_PHASE_INSTANT_COUNT 3
static const struct moon_phase_instant MOON_PHASE_INSTANTS[MOON_PHASE_INSTANT_COUNT] = {
    { "fixed", 2026, 11, 29, 3, 0, 0 },
    { "waxquarter", 2026, 11, 17, 11, 47, 1 },
    { "wanquarter", 2026, 12, 1, 6, 8, 0 },
};

/* The summed lit area of a row set: the widths of its spans added up, the
 * number the analytic pi*r^2*f comparison reads. */
static int moon_lit_area(const struct moon_lit_rows *rows)
{
    int area = 0;
    int i;
    for (i = 0; i < rows->count; i++) {
        area += rows->rows[i].x1 - rows->rows[i].x0 + 1;
    }
    return area;
}

/* Builds the sky_time of one committed phase instant over Beacon. */
static void moon_phase_time_build(const struct moon_phase_instant *instant,
                                  struct sky_time *time)
{
    const struct sky_observer *observer = &SKY_OBSERVER_BEACON;
    sky_time_build(instant->year, instant->month, instant->day,
                   instant->hour, instant->minute, 0, observer, time);
}

/* The bright-limb side from the Sun-Moon position angle, derived the way
 * rom/main.c's recompute chain derives the side it stores: the east component
 * of the unit Sun direction in the Moon's local north/east frame -- the Sun's
 * and the Moon's equatorial places of date through sky_unit_vector, the
 * Moon's components crossed with the Sun's, over the Moon's cosine of
 * declination that turns the Moon's (x, y) into the frame's unit east --
 * split at zero.  A Sun west of the Moon (east component negative) puts the
 * bright limb on the west limb, the right one, 1; a Sun east of it the left,
 * 0.  The bright limb is the limb facing the Sun (the PRD's Decision), so a
 * waxing quarter lights the right and a waning quarter the left. */
static int moon_phase_side(const struct sky_time *time)
{
    const struct sky_radec sun = sky_sun_apparent_position(time);
    const struct sky_radec moon = sky_moon_geocentric_position(time);
    struct sky_vector sun_vector;
    struct sky_vector moon_vector;
    float position_angle_east;

    sky_unit_vector(sun.ra_hours, sun.dec_degrees, &sun_vector);
    sky_unit_vector(moon.ra_hours, moon.dec_degrees, &moon_vector);
    position_angle_east =
        (moon_vector.x * sun_vector.y - moon_vector.y * sun_vector.x)
        / sky_cosf(sky_deg_to_rad(moon.dec_degrees));
    return position_angle_east < 0.0f ? 1 : 0;
}

static void test_moon_phase(void)
{
    struct moon_lit_rows rows;
    struct moon_lit_rows mirror_rows;
    struct moon_lit_rows full_rows;
    struct sky_time time;
    const struct moon_phase_instant *instant;
    float fraction;
    float phase;
    float side_fraction;
    float want_area;
    int area;
    int full_area;
    int side;
    int area_ok;
    int box_ok;
    int mirror_ok;
    int clamp_ok;
    int nan_ok;
    int side_ok;
    int instant_area_ok;
    int screen_ok;
    int edge_counts[MOON_EDGE_FRACTION_COUNT];
    int edge_areas[MOON_EDGE_FRACTION_COUNT];
    int i;
    int j;
    char detail[192];

    /* The five area rows: the disc lit at the right limb at the five
     * fractions, the summed area held to the analytic pi*r^2*f -- exactly 0
     * at the dark end, where no pixel centre falls on the lit side at all. */
    area_ok = 1;
    for (i = 0; i < MOON_AREA_FRACTION_COUNT; i++) {
        fraction = MOON_AREA_FRACTIONS[i];
        starfield_moon_lit_rows(fraction, 1, MOON_ROW_RADIUS_PX, &rows);
        area = moon_lit_area(&rows);
        printf("moonarea index=%d fraction=%.6f radius=%d area=%d\n",
               i, (double)fraction, MOON_ROW_RADIUS_PX, area);
        want_area = 3.1415927f * (float)(MOON_ROW_RADIUS_PX * MOON_ROW_RADIUS_PX)
                    * fraction;
        if (!(fabsf((float)area - want_area)
              <= MOON_AREA_TOL_FRACTION * want_area)) {
            area_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail), "area_ok=%d over %d fractions", area_ok,
             MOON_AREA_FRACTION_COUNT);
    check("moon phase: the lit area matches pi r^2 f at the five area "
          "fractions", area_ok == 1, detail);

    /* The span invariants and the mirror, over a 0.05-step sweep of the
     * fraction: every span at least 1 px wide (the rdpq subpixel rule drops
     * none) and inside the disc's box -- rows and columns both within
     * [-radius, radius - 1], the disc's centre on the grid corner above it
     * -- and the left-lit rows the exact pixel mirror of the right-lit ones:
     * the disc's centre sits on a grid corner, so the pixel mirroring pixel i
     * is pixel -i - 1, and a left-lit span [x0, x1] must come back as the
     * right-lit span [-x1 - 1, -x0 - 1]. */
    box_ok = 1;
    mirror_ok = 1;
    for (i = 0; i <= 20; i++) {
        fraction = (float)i * 0.05f;
        starfield_moon_lit_rows(fraction, 1, MOON_ROW_RADIUS_PX, &rows);
        starfield_moon_lit_rows(fraction, 0, MOON_ROW_RADIUS_PX, &mirror_rows);
        if (rows.count != mirror_rows.count) {
            mirror_ok = 0;
            continue;
        }
        for (j = 0; j < rows.count; j++) {
            if (rows.rows[j].row < -MOON_ROW_RADIUS_PX
                || rows.rows[j].row > MOON_ROW_RADIUS_PX - 1
                || rows.rows[j].x0 > rows.rows[j].x1
                || rows.rows[j].x1 - rows.rows[j].x0 + 1 < 1
                || rows.rows[j].x0 < -MOON_ROW_RADIUS_PX
                || rows.rows[j].x1 > MOON_ROW_RADIUS_PX - 1) {
                box_ok = 0;
            }
            if (mirror_rows.rows[j].row != rows.rows[j].row
                || mirror_rows.rows[j].x0 != -rows.rows[j].x1 - 1
                || mirror_rows.rows[j].x1 != -rows.rows[j].x0 - 1) {
                mirror_ok = 0;
            }
        }
    }
    snprintf(detail, sizeof(detail), "box_ok=%d mirror_ok=%d over the sweep",
             box_ok, mirror_ok);
    check("moon phase: every span is at least 1 px wide and inside the disc "
          "box", box_ok == 1, detail);
    check("moon phase: the two bright sides mirror each other",
          mirror_ok == 1, detail);

    /* The clamp rows: below 0 the fraction takes the dark end and emits no
     * span at all, above 1 it takes the full chord exactly -- the same rows
     * f = 1 builds -- and a fraction near 0 is still only the dark disc, its
     * crescent too thin for any pixel centre to fall on the lit side. */
    for (i = 0; i < MOON_EDGE_FRACTION_COUNT; i++) {
        fraction = MOON_EDGE_FRACTIONS[i];
        starfield_moon_lit_rows(fraction, 1, MOON_ROW_RADIUS_PX, &rows);
        edge_counts[i] = rows.count;
        edge_areas[i] = moon_lit_area(&rows);
        printf("moonedge index=%d fraction=%.6f count=%d area=%d\n",
               i, (double)fraction, edge_counts[i], edge_areas[i]);
    }
    starfield_moon_lit_rows(1.0f, 1, MOON_ROW_RADIUS_PX, &full_rows);
    full_area = moon_lit_area(&full_rows);
    clamp_ok = edge_counts[0] == 0 && edge_areas[0] == 0
               && edge_counts[1] == full_rows.count
               && edge_areas[1] == full_area
               && edge_counts[2] == 0 && edge_areas[2] == 0;
    snprintf(detail, sizeof(detail),
             "dark count=%d area=%d, full count=%d area=%d, near-dark "
             "count=%d area=%d", edge_counts[0], edge_areas[0],
             full_rows.count, full_area, edge_counts[2], edge_areas[2]);
    check("moon phase: a fraction outside [0, 1] clamps to the end it is "
          "past", clamp_ok == 1, detail);

    /* The NaN rule: a NaN fraction fails the negated clamp test and takes the
     * dark end, so no NaN can reach a span the draw stage fills. */
    starfield_moon_lit_rows(NAN, 1, MOON_ROW_RADIUS_PX, &rows);
    nan_ok = rows.count == 0;
    snprintf(detail, sizeof(detail), "nan count=%d", rows.count);
    check("moon phase: a NaN fraction takes the dark end", nan_ok == 1, detail);

    /* The three committed phase instants: the fraction and the phase angle
     * the two sky.h phase entry points report, the side moon_phase_side
     * derives from the Sun-Moon position angle the way rom/main.c's recompute
     * chain derives the side it stores, the rows built at them, and the
     * summed area held to the analytic pi*r^2*f within the same band.  The
     * waxing quarter lights the right limb and the waning quarter and the
     * fixed waning gibbous the left -- the sides the position angle names,
     * opposite across the two quarters. */
    side_ok = 1;
    instant_area_ok = 1;
    for (i = 0; i < MOON_PHASE_INSTANT_COUNT; i++) {
        instant = &MOON_PHASE_INSTANTS[i];
        moon_phase_time_build(instant, &time);
        phase = sky_moon_phase_angle_degrees(&time);
        side_fraction = sky_moon_illuminated_fraction(&time);
        side = moon_phase_side(&time);
        starfield_moon_lit_rows(side_fraction, side, MOON_ROW_RADIUS_PX, &rows);
        area = moon_lit_area(&rows);
        printf("moonphase inst=%s fraction=%.6f phase=%.6f side=%d area=%d "
               "radius=%d\n", instant->inst, (double)side_fraction,
               (double)phase, side, area, MOON_ROW_RADIUS_PX);
        for (j = 0; j < rows.count; j++) {
            printf("moonspan inst=%s row=%d x0=%d x1=%d\n", instant->inst,
                   rows.rows[j].row, rows.rows[j].x0, rows.rows[j].x1);
        }
        want_area = 3.1415927f * (float)(MOON_ROW_RADIUS_PX * MOON_ROW_RADIUS_PX)
                    * side_fraction;
        if (!(fabsf((float)area - want_area)
              <= MOON_AREA_TOL_FRACTION * want_area)) {
            instant_area_ok = 0;
        }
        if (side != instant->expected_side) {
            side_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail), "side_ok=%d", side_ok);
    check("moon phase: the waxing quarter lights the right limb, the waning "
          "quarter and the fixed instant the left", side_ok == 1, detail);
    snprintf(detail, sizeof(detail), "instant_area_ok=%d at %d instants",
             instant_area_ok, MOON_PHASE_INSTANT_COUNT);
    check("moon phase: the lit area at the three committed instants matches "
          "pi r^2 f", instant_area_ok == 1, detail);

    /* The on-screen row: the marker placement puts the disc's centre at
     * (160, 120), and the full chord is the widest the rows ever get, so if
     * it fits the screen every phase fits -- the dark disc the caller draws
     * around the spans stays on screen with them. */
    starfield_moon_lit_rows(1.0f, 1, MOON_ROW_RADIUS_PX, &rows);
    screen_ok = 1;
    for (j = 0; j < rows.count; j++) {
        int screen_row = MOON_MARKER_Y + rows.rows[j].row;
        int screen_x0 = MOON_MARKER_X + rows.rows[j].x0;
        int screen_x1 = MOON_MARKER_X + rows.rows[j].x1;
        if (screen_row < 0 || screen_row > 239
            || screen_x0 < 0 || screen_x1 > 319) {
            screen_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail), "screen_ok=%d at (%d, %d)", screen_ok,
             MOON_MARKER_X, MOON_MARKER_Y);
    check("moon phase: the disc stays on the 320x240 screen at the marker "
          "placement", screen_ok == 1, detail);
}

/* ---- the title-safe text bounds (starfield_text_inside_bounds) ------------- */

/* The eight fixed placements the title-safe rows are printed at, in the order
 * the checks below read them: two well inside (one single-char, one
 * multi-char), two flush against the bounds (the single-char label on the
 * left and bottom bounds at the same time, the multi-char one on the right
 * and top), and four one pixel past a single bound each -- left, right,
 * bottom and top -- so every side of the rectangle is witnessed on both the
 * safe and the unsafe side of its edge.  The expected verdict is the entry's
 * last field; the advance and the height are the debug font's own glyph
 * metrics the header declares, the arguments the compass labels and the
 * readout are placed with. */
#define TITLE_SAFE_CASE_COUNT 8

struct title_safe_case {
    float x;      /* baseline column of the label */
    float y;      /* baseline row of the label */
    int chars;    /* character count of the label */
    int inside;   /* the expected verdict: 1 inside, 0 outside */
};

static void test_title_safe(void)
{
    static const struct title_safe_case cases[TITLE_SAFE_CASE_COUNT] = {
        { 160.0f, 120.0f, 1, 1 }, /* single char, well inside */
        { 100.0f, 200.0f, 2, 1 }, /* multi char, well inside */
        {  32.0f,  32.0f, 1, 1 }, /* single char, flush left and bottom */
        { 276.0f, 216.0f, 2, 1 }, /* multi char, flush right and top */
        {  31.0f, 120.0f, 1, 0 }, /* single char, one px past the left bound */
        { 277.0f, 120.0f, 2, 0 }, /* multi char, one px past the right bound */
        { 160.0f,  31.0f, 1, 0 }, /* single char, one px past the bottom bound */
        { 160.0f, 217.0f, 2, 0 }, /* multi char, one px past the top bound */
    };
    int inside[TITLE_SAFE_CASE_COUNT];
    char detail[192];
    int i;

    for (i = 0; i < TITLE_SAFE_CASE_COUNT; i++) {
        inside[i] = starfield_text_inside_bounds(cases[i].x, cases[i].y,
                                                 cases[i].chars,
                                                 STARFIELD_GLYPH_ADVANCE_PX,
                                                 STARFIELD_GLYPH_HEIGHT_PX);
        printf("titlesafe case=%d x=%.1f y=%.1f chars=%d advance=%.1f height=%.1f inside=%d\n",
               i, (double)cases[i].x, (double)cases[i].y, cases[i].chars,
               (double)STARFIELD_GLYPH_ADVANCE_PX,
               (double)STARFIELD_GLYPH_HEIGHT_PX, inside[i]);
    }

    /* Each check reads its expected verdict from the case table's own field,
     * so the table stays the one place a case and its verdict are written. */
    snprintf(detail, sizeof(detail), "case 0 got inside=%d want %d",
             inside[0], cases[0].inside);
    check("title-safe: a single-char label inside the rectangle is inside",
          inside[0] == cases[0].inside, detail);
    snprintf(detail, sizeof(detail), "case 1 got inside=%d want %d",
             inside[1], cases[1].inside);
    check("title-safe: a multi-char label inside the rectangle is inside",
          inside[1] == cases[1].inside, detail);
    snprintf(detail, sizeof(detail), "case 2 got inside=%d want %d",
             inside[2], cases[2].inside);
    check("title-safe: a single-char label flush against the left and bottom "
          "bounds is inside", inside[2] == cases[2].inside, detail);
    snprintf(detail, sizeof(detail), "case 3 got inside=%d want %d",
             inside[3], cases[3].inside);
    check("title-safe: a multi-char label flush against the right and top "
          "bounds is inside", inside[3] == cases[3].inside, detail);
    snprintf(detail, sizeof(detail), "case 4 got inside=%d want %d",
             inside[4], cases[4].inside);
    check("title-safe: a single-char label one pixel past the left bound is "
          "outside", inside[4] == cases[4].inside, detail);
    snprintf(detail, sizeof(detail), "case 5 got inside=%d want %d",
             inside[5], cases[5].inside);
    check("title-safe: a multi-char label one pixel past the right bound is "
          "outside", inside[5] == cases[5].inside, detail);
    snprintf(detail, sizeof(detail), "case 6 got inside=%d want %d",
             inside[6], cases[6].inside);
    check("title-safe: a single-char label one pixel past the bottom bound is "
          "outside", inside[6] == cases[6].inside, detail);
    snprintf(detail, sizeof(detail), "case 7 got inside=%d want %d",
             inside[7], cases[7].inside);
    check("title-safe: a multi-char label one pixel past the top bound is "
          "outside", inside[7] == cases[7].inside, detail);
}

/* ---- the altitude-0 horizon line (starfield_horizon_line) ------------------ */

/* The seven fixed views the horizon rows are computed at, in the order the
 * checks below read them: three views that leave the horizon crossing the
 * screen (one looking below it, one level, and one at the opening view's
 * altitude but facing east, which also witnesses the line's levelness being
 * independent of the look azimuth), one looking high enough that the horizon
 * falls wholly below the bottom of the screen while its line row stays inside
 * the guard band, one near-zenith view whose line row passes the guard band,
 * and the two degenerate views straight up and straight down.  The expected
 * verdict is the entry's last field. */
#define HORIZON_CASE_COUNT 7

struct horizon_case {
    float alt;         /* the view's look altitude, degrees */
    float az;          /* the view's look azimuth, degrees */
    int want_visible;  /* the expected verdict: 1 crossing the frame, 0 not */
};

/* 1 when every coordinate of the horizon record is exactly 0: the zeroed
 * record a not-visible horizon leaves, so no caller can draw at a coordinate
 * the line never reached. */
static int horizon_zeroed(const struct star_horizon *horizon)
{
    return horizon->x0 == 0.0f && horizon->y0 == 0.0f
           && horizon->x1 == 0.0f && horizon->y1 == 0.0f;
}

/* 1 when both endpoints of a visible horizon lie inside the 0..320 x 0..240
 * frame the entry point clips to. */
static int horizon_inside_frame(const struct star_horizon *horizon)
{
    return float_band(horizon->x0, 0.0f, 320.0f)
           && float_band(horizon->y0, 0.0f, 240.0f)
           && float_band(horizon->x1, 0.0f, 320.0f)
           && float_band(horizon->y1, 0.0f, 240.0f);
}

static void test_horizon(void)
{
    static const struct horizon_case cases[HORIZON_CASE_COUNT] = {
        { -20.0f,   0.0f, 1 }, /* below-horizon view: the line above centre */
        {   0.0f,   0.0f, 1 }, /* level view: the line at the centre row */
        {  30.0f,  90.0f, 1 }, /* the opening altitude, facing east */
        {  70.0f,   0.0f, 0 }, /* the horizon wholly below the screen */
        {  85.0f,   0.0f, 0 }, /* the line row past the guard band */
        {  90.0f,   0.0f, 0 }, /* straight up */
        { -90.0f,   0.0f, 0 }, /* straight down */
    };
    struct star_horizon horizons[HORIZON_CASE_COUNT];
    struct star_screen places[HORIZON_CASE_COUNT];
    char detail[192];
    int i;
    int finite_ok = 1;
    int frame_ok = 1;
    int level_ok = 1;

    for (i = 0; i < HORIZON_CASE_COUNT; i++) {
        struct star_view view = {0};
        struct star_basis basis;
        struct star_unit_vector horizon_place;

        view.azimuth_degrees = cases[i].az;
        view.altitude_degrees = cases[i].alt;
        starfield_build_basis(&view, &basis);
        starfield_horizon_line(&basis, &horizons[i]);

        /* The nearest horizon point to the view -- altitude 0 at the view's
         * own azimuth -- projected through the same basis: its row is a row
         * the horizon line passes, so the line and the star projection are
         * two computations of one geometry and must land on the same row. */
        starfield_unit_vector(0.0f, cases[i].az, &horizon_place);
        starfield_project_vector(&horizon_place, &basis, &places[i]);

        printf("horizon case=%d alt=%.6f az=%.6f x0=%.6f y0=%.6f x1=%.6f y1=%.6f"
               " visible=%d\n",
               i, (double)cases[i].alt, (double)cases[i].az,
               (double)horizons[i].x0, (double)horizons[i].y0,
               (double)horizons[i].x1, (double)horizons[i].y1,
               horizons[i].visible);
    }

    /* The per-case verdicts, each read from the case table's own field, so
     * the table stays the one place a case and its verdict are written. */
    snprintf(detail, sizeof(detail),
             "case 0 got visible=%d y0=%.6f place_y=%.6f",
             horizons[0].visible, (double)horizons[0].y0,
             (double)places[0].y);
    check("horizon: a below-horizon view (alt -20) shows the level line above "
          "the centre, inside the frame",
          horizons[0].visible == cases[0].want_visible
          && horizon_inside_frame(&horizons[0])
          && horizons[0].y0 < 120.0f
          && float_close(horizons[0].y0, places[0].y, 0.01f),
          detail);

    snprintf(detail, sizeof(detail),
             "case 1 got visible=%d y0=%.6f",
             horizons[1].visible, (double)horizons[1].y0);
    check("horizon: a level view (alt 0) puts the line at the centre row",
          horizons[1].visible == cases[1].want_visible
          && horizon_inside_frame(&horizons[1])
          && float_close(horizons[1].y0, 120.0f, 0.01f)
          && float_close(horizons[1].y0, places[1].y, 0.01f),
          detail);

    snprintf(detail, sizeof(detail),
             "case 2 got visible=%d y0=%.6f place_y=%.6f",
             horizons[2].visible, (double)horizons[2].y0,
             (double)places[2].y);
    check("horizon: a 30 degree view at az 90 shows the line below the centre, "
          "inside the frame",
          horizons[2].visible == cases[2].want_visible
          && horizon_inside_frame(&horizons[2])
          && horizons[2].y0 > 120.0f
          && float_close(horizons[2].y0, places[2].y, 0.01f),
          detail);

    /* The alt 70 view leaves the horizon wholly below the bottom of the
     * screen: the nearest horizon point projects to a row past 240 but still
     * inside the guard band, so this case witnesses the off-screen rule and
     * not the guard-band rule -- the two rejections stay told apart. */
    snprintf(detail, sizeof(detail),
             "case 3 got visible=%d zeroed=%d place_y=%.6f",
             horizons[3].visible, horizon_zeroed(&horizons[3]),
             (double)places[3].y);
    check("horizon: a 70 degree view leaves the horizon wholly below the "
          "screen (visible 0, zeroed)",
          horizons[3].visible == cases[3].want_visible
          && horizon_zeroed(&horizons[3])
          && places[3].y > 240.0f
          && places[3].y <= STARFIELD_GUARD_BAND_MAX_Y,
          detail);

    /* The near-zenith view is the guard-band case: the line's row is past
     * STARFIELD_GUARD_BAND_MAX_Y, so the record must come back not visible
     * and zeroed rather than carrying a coordinate the rasteriser's fixed
     * point cannot hold. */
    snprintf(detail, sizeof(detail),
             "case 4 got visible=%d zeroed=%d place_y=%.6f band_max=%.1f",
             horizons[4].visible, horizon_zeroed(&horizons[4]),
             (double)places[4].y, (double)STARFIELD_GUARD_BAND_MAX_Y);
    check("horizon: a near-zenith view whose line passes the guard band "
          "reports visible 0 with zeroed coordinates",
          horizons[4].visible == cases[4].want_visible
          && horizon_zeroed(&horizons[4])
          && places[4].y > STARFIELD_GUARD_BAND_MAX_Y,
          detail);

    snprintf(detail, sizeof(detail),
             "cases 5/6 got visible=%d/%d zeroed=%d/%d",
             horizons[5].visible, horizons[6].visible,
             horizon_zeroed(&horizons[5]), horizon_zeroed(&horizons[6]));
    check("horizon: straight up and straight down report visible 0 with "
          "zeroed coordinates",
          horizons[5].visible == cases[5].want_visible
          && horizons[6].visible == cases[6].want_visible
          && horizon_zeroed(&horizons[5])
          && horizon_zeroed(&horizons[6]),
          detail);

    /* The two whole-set rows: every visible line is level (the basis' right
     * vector is horizontal, so the horizon never tilts) with both endpoints
     * inside the frame, and no record -- visible or not -- ever carries a
     * NaN or an infinity. */
    for (i = 0; i < HORIZON_CASE_COUNT; i++) {
        const struct star_horizon *horizon = &horizons[i];
        float row_gap;

        if (!isfinite(horizon->x0) || !isfinite(horizon->y0)
            || !isfinite(horizon->x1) || !isfinite(horizon->y1)) {
            finite_ok = 0;
        }
        if (horizon->visible == 1) {
            if (!horizon_inside_frame(horizon)) {
                frame_ok = 0;
            }
            row_gap = horizon->y0 - horizon->y1;
            if (row_gap < -0.001f || row_gap > 0.001f) {
                level_ok = 0;
            }
        }
    }
    snprintf(detail, sizeof(detail), "frame_ok=%d level_ok=%d over %d cases",
             frame_ok, level_ok, HORIZON_CASE_COUNT);
    check("horizon: every visible line is level and its endpoints lie inside "
          "0..320 x 0..240", frame_ok == 1 && level_ok == 1, detail);
    snprintf(detail, sizeof(detail), "finite_ok=%d over %d cases", finite_ok,
             HORIZON_CASE_COUNT);
    check("horizon: no printed endpoint is a NaN or an infinity",
          finite_ok == 1, detail);
}

/* ---- the compass-point placements (starfield_compass_place) ---------------- */

/* The 37 fixed placements the compass rows are printed at, in row order: the
 * four named views of docs/specs/N64P-11-prd.yaml EPIC-2 / US-3 -- az 180 alt
 * 30, az 90 alt 0, az 0 alt 60 and az 270 alt -15 -- each with all eight
 * 45-degree compass points at altitude 0 (cases 0..31, case 8*g + b the bth
 * bucket of view g, the bucket order starfield_compass_direction names: 0 is
 * N, 1 NE, 2 E, 3 SE, 4 S, 5 SW, 6 W and 7 NW), and then the five witness
 * placements the cull rules need that the four views do not reach:
 *
 *   case 32, the reserved readout rectangle: the view az 345 alt -21 puts the
 *     NW point's horizon at about (61, 51), inside the reserved rectangle the
 *     header names, so the placement is culled there -- on screen, in front of
 *     the view and title-safe inside, so the reserved rectangle is the only
 *     rule that can cull it;
 *   case 33, the title-safe right bound: the view az 277 alt 0 puts the NW
 *     point's horizon at about (285, 120), on screen and clear of the
 *     reserved rectangle, but its two-character text rectangle reaches past
 *     column 288, so the title-safe check culls it;
 *   case 34, the title-safe top bound: the view az 0 alt -25 puts the N
 *     point's horizon at about (160, 36), on screen and clear of the
 *     reserved rectangle in x, but the baseline one glyph height up leaves a
 *     text rectangle whose top reaches above row 24;
 *   case 35, the title-safe bottom bound: the view az 180 alt 31 puts the S
 *     point's horizon at about (160, 228), on screen and clear of the
 *     reserved rectangle, but the baseline one glyph height up leaves a text
 *     rectangle whose bottom reaches below row 216;
 *   case 36, the title-safe left bound: the view az 85 alt 0 puts the NE
 *     point's horizon at about (26, 120), on screen and clear of the reserved
 *     rectangle, but its two-character text rectangle reaches left past
 *     column 32.  The witness sits at its own view rather than on case 9 --
 *     the NE point of the az 90 alt 0 view lands on column 0 itself, where
 *     the float32 rounding of the dot products decides the side -- so the
 *     anchor is unambiguously on screen and the title-safe check is the rule
 *     that culls it.
 *
 * The expected verdict is the entry's last field; the character count is the
 * bucket name's length, the count the draw stage passes for the point's name. */
#define COMPASS_CASE_COUNT 37

struct compass_case {
    float view_az;    /* the view's look azimuth, degrees */
    float view_alt;   /* the view's look altitude, degrees */
    int bucket;       /* the compass point's 45-degree bucket, 0 is N */
    int chars;        /* the label's character count, the name's length */
    int want_visible; /* the expected verdict: 1 drawn, 0 culled */
};

static void test_compass(void)
{
    static const struct compass_case cases[COMPASS_CASE_COUNT] = {
        /* view az 180 alt 30: the horizon sits about 104 px below the centre
         * row, so only the S point at the view's own azimuth is on screen. */
        { 180.0f, 30.0f, 0, 1, 0 }, /* N: behind the view */
        { 180.0f, 30.0f, 1, 2, 0 }, /* NE: behind the view */
        { 180.0f, 30.0f, 2, 1, 0 }, /* E: on the 90 degree asymptote */
        { 180.0f, 30.0f, 3, 2, 0 }, /* SE: off the left screen edge */
        { 180.0f, 30.0f, 4, 1, 1 }, /* S: at the view's azimuth */
        { 180.0f, 30.0f, 5, 2, 0 }, /* SW: off the right screen edge */
        { 180.0f, 30.0f, 6, 1, 0 }, /* W: on the 90 degree asymptote */
        { 180.0f, 30.0f, 7, 2, 0 }, /* NW: behind the view */
        /* view az 90 alt 0: the level view, the horizon at the centre row;
         * E at the centre, NE on the left screen edge itself (which side of
         * column 0 the float32 rounding lands it on decides its cull; the
         * title-safe left bound is witnessed by case 36), SE one column past
         * the right edge. */
        {  90.0f,  0.0f, 0, 1, 0 }, /* N: on the 90 degree asymptote */
        {  90.0f,  0.0f, 1, 2, 0 }, /* NE: at column 0, the left screen edge */
        {  90.0f,  0.0f, 2, 1, 1 }, /* E: at the view's azimuth */
        {  90.0f,  0.0f, 3, 2, 0 }, /* SE: off the right screen edge */
        {  90.0f,  0.0f, 4, 1, 0 }, /* S: on the 90 degree asymptote */
        {  90.0f,  0.0f, 5, 2, 0 }, /* SW: behind the view */
        {  90.0f,  0.0f, 6, 1, 0 }, /* W: behind the view */
        {  90.0f,  0.0f, 7, 2, 0 }, /* NW: behind the view */
        /* view az 0 alt 60: the horizon falls wholly below the screen, so
         * every point is culled -- the near ones off the bottom edge, the
         * far ones behind the view. */
        {   0.0f, 60.0f, 0, 1, 0 }, /* N: off the bottom edge */
        {   0.0f, 60.0f, 1, 2, 0 }, /* NE: off the bottom edge */
        {   0.0f, 60.0f, 2, 1, 0 }, /* E: on the 90 degree asymptote */
        {   0.0f, 60.0f, 3, 2, 0 }, /* SE: behind the view */
        {   0.0f, 60.0f, 4, 1, 0 }, /* S: behind the view */
        {   0.0f, 60.0f, 5, 2, 0 }, /* SW: behind the view */
        {   0.0f, 60.0f, 6, 1, 0 }, /* W: on the 90 degree asymptote */
        {   0.0f, 60.0f, 7, 2, 0 }, /* NW: off the bottom edge */
        /* view az 270 alt -15: the horizon sits about 48 px above the centre
         * row; only the W point at the view's own azimuth is on screen. */
        { 270.0f, -15.0f, 0, 1, 0 }, /* N: on the 90 degree asymptote */
        { 270.0f, -15.0f, 1, 2, 0 }, /* NE: behind the view */
        { 270.0f, -15.0f, 2, 1, 0 }, /* E: behind the view */
        { 270.0f, -15.0f, 3, 2, 0 }, /* SE: behind the view */
        { 270.0f, -15.0f, 4, 1, 0 }, /* S: on the 90 degree asymptote */
        { 270.0f, -15.0f, 5, 2, 0 }, /* SW: off the left screen edge */
        { 270.0f, -15.0f, 6, 1, 1 }, /* W: at the view's azimuth */
        { 270.0f, -15.0f, 7, 2, 0 }, /* NW: off the right screen edge */
        /* the four witness placements the case table's comment documents. */
        { 345.0f, -21.0f, 7, 2, 0 }, /* case 32: reserved readout rectangle */
        { 277.0f,   0.0f, 7, 2, 0 }, /* case 33: title-safe right bound */
        {   0.0f, -25.0f, 0, 1, 0 }, /* case 34: title-safe top bound */
        { 180.0f,  31.0f, 4, 1, 0 }, /* case 35: title-safe bottom bound */
        {  85.0f,   0.0f, 1, 2, 0 }, /* case 36: title-safe left bound */
    };
    struct star_screen places[COMPASS_CASE_COUNT];
    struct star_screen anchors[COMPASS_CASE_COUNT];
    char detail[192];
    int i;
    int flags_ok;
    int offset_ok;
    int finite_ok = 1;
    int zero_ok = 1;

    for (i = 0; i < COMPASS_CASE_COUNT; i++) {
        struct star_view view = {0};
        struct star_basis basis;
        struct star_unit_vector direction;
        float azimuth = (float)(45 * cases[i].bucket);

        view.azimuth_degrees = cases[i].view_az;
        view.altitude_degrees = cases[i].view_alt;
        starfield_build_basis(&view, &basis);
        starfield_unit_vector(0.0f, azimuth, &direction);
        /* The horizon point under the label, projected through the same
         * basis: the row the placement's y is held against. */
        starfield_project_vector(&direction, &basis, &anchors[i]);
        starfield_compass_place(azimuth, cases[i].chars, &basis, &places[i]);

        printf("compass case=%d az=%.6f alt=%.6f x=%.6f y=%.6f visible=%d\n",
               i, (double)cases[i].view_az, (double)cases[i].view_alt,
               (double)places[i].x, (double)places[i].y, places[i].visible);
    }

    /* The four per-view checks: every visible flag of the group matches the
     * table, and every visible placement sits at its horizon point's column
     * and one glyph height above its row -- the anchor offset, so a placement
     * that forgot it (or doubled it) fails here and not only in the oracle. */
    flags_ok = 1;
    offset_ok = 1;
    for (i = 0; i < 8; i++) {
        const struct star_screen *place = &places[i];
        const struct star_screen *anchor = &anchors[i];
        if (place->visible != cases[i].want_visible) {
            flags_ok = 0;
        } else if (place->visible == 1
                   && !(float_close(place->x, anchor->x, 0.01f)
                        && float_close(place->y,
                                       anchor->y - STARFIELD_GLYPH_HEIGHT_PX,
                                       0.01f))) {
            offset_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail),
             "flags_ok=%d offset_ok=%d S visible=%d y=%.6f",
             flags_ok, offset_ok, places[4].visible, (double)places[4].y);
    check("compass: view az 180 alt 30 shows S one glyph height above the "
          "horizon", flags_ok == 1 && offset_ok == 1, detail);

    flags_ok = 1;
    offset_ok = 1;
    for (i = 8; i < 16; i++) {
        const struct star_screen *place = &places[i];
        const struct star_screen *anchor = &anchors[i];
        if (place->visible != cases[i].want_visible) {
            flags_ok = 0;
        } else if (place->visible == 1
                   && !(float_close(place->x, anchor->x, 0.01f)
                        && float_close(place->y,
                                       anchor->y - STARFIELD_GLYPH_HEIGHT_PX,
                                       0.01f))) {
            offset_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail),
             "flags_ok=%d offset_ok=%d E visible=%d y=%.6f",
             flags_ok, offset_ok, places[10].visible, (double)places[10].y);
    check("compass: view az 90 alt 0 shows E one glyph height above the "
          "horizon", flags_ok == 1 && offset_ok == 1, detail);

    flags_ok = 1;
    for (i = 16; i < 24; i++) {
        if (places[i].visible != 0) {
            flags_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail), "flags_ok=%d over 8 cases", flags_ok);
    check("compass: view az 0 alt 60 culls all eight compass points",
          flags_ok == 1, detail);

    flags_ok = 1;
    offset_ok = 1;
    for (i = 24; i < 32; i++) {
        const struct star_screen *place = &places[i];
        const struct star_screen *anchor = &anchors[i];
        if (place->visible != cases[i].want_visible) {
            flags_ok = 0;
        } else if (place->visible == 1
                   && !(float_close(place->x, anchor->x, 0.01f)
                        && float_close(place->y,
                                       anchor->y - STARFIELD_GLYPH_HEIGHT_PX,
                                       0.01f))) {
            offset_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail),
             "flags_ok=%d offset_ok=%d W visible=%d y=%.6f",
             flags_ok, offset_ok, places[30].visible, (double)places[30].y);
    check("compass: view az 270 alt -15 shows W one glyph height above the "
          "horizon", flags_ok == 1 && offset_ok == 1, detail);

    /* The title-safe bound witnesses: the four rows past the left, right,
     * top and bottom bounds (cases 33 to 36).  Each is held to be culled
     * with x and y at 0 while its horizon point is on screen, in front of
     * the view and clear of the reserved rectangle -- so the title-safe
     * check is the only rule left that can cull it, and a build that dropped
     * the check fails here. */
    {
        static const int bound_cases[4] = { 33, 34, 35, 36 };
        int bounds_ok = 1;
        int j;
        for (j = 0; j < 4; j++) {
            i = bound_cases[j];
            if (!(places[i].visible == 0 && places[i].x == 0.0f
                  && places[i].y == 0.0f
                  && anchors[i].visible == 1
                  && !(anchors[i].x < STARFIELD_LABEL_RESERVED_MAX_X
                       && anchors[i].y < STARFIELD_LABEL_RESERVED_MAX_Y))) {
                bounds_ok = 0;
            }
        }
        snprintf(detail, sizeof(detail), "bounds_ok=%d over cases 33/34/35/36",
                 bounds_ok);
        check("compass: a label rectangle crossing a title-safe bound reports "
              "visible 0", bounds_ok == 1, detail);
    }

    /* The reserved-rectangle witness: case 32's horizon point is on screen,
     * in front of the view and inside the reserved rectangle, and its offset
     * text rectangle is title-safe inside -- so the reserved rule is the only
     * rule left that can cull it, and the placement must come back not
     * visible with x and y at 0. */
    i = 32;
    snprintf(detail, sizeof(detail),
             "visible=%d x=%.6f y=%.6f anchor=(%.6f, %.6f)",
             places[i].visible, (double)places[i].x, (double)places[i].y,
             (double)anchors[i].x, (double)anchors[i].y);
    check("compass: a label in the reserved readout rectangle reports "
          "visible 0",
          places[i].visible == 0
          && places[i].x == 0.0f && places[i].y == 0.0f
          && anchors[i].visible == 1
          && anchors[i].x < STARFIELD_LABEL_RESERVED_MAX_X
          && anchors[i].y < STARFIELD_LABEL_RESERVED_MAX_Y
          && starfield_text_inside_bounds(anchors[i].x,
                                          anchors[i].y - STARFIELD_GLYPH_HEIGHT_PX,
                                          cases[i].chars,
                                          STARFIELD_GLYPH_ADVANCE_PX,
                                          STARFIELD_GLYPH_HEIGHT_PX) == 1,
          detail);

    /* The two whole-set rows: visible 0 implies x and y at 0 on every row,
     * and no record -- visible or not -- ever carries a NaN or an infinity. */
    for (i = 0; i < COMPASS_CASE_COUNT; i++) {
        if (!isfinite(places[i].x) || !isfinite(places[i].y)) {
            finite_ok = 0;
        }
        if (places[i].visible == 0
            && !(places[i].x == 0.0f && places[i].y == 0.0f)) {
            zero_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail), "zero_ok=%d over %d cases", zero_ok,
             COMPASS_CASE_COUNT);
    check("compass: visible 0 implies x and y at 0", zero_ok == 1, detail);
    snprintf(detail, sizeof(detail), "finite_ok=%d over %d cases", finite_ok,
             COMPASS_CASE_COUNT);
    check("compass: no printed compass placement is a NaN or an infinity",
          finite_ok == 1, detail);
}

/* ---- the panel's direction line (starfield_view_readout) ------------------ */

/* The ten named views the readout rows are printed at, in row order, and the
 * direction line each holds: the panel's own example (docs/specs/N64P-11-prd.yaml
 * "for example 'S 180 / 30'"), the two axis views, the high east, the
 * compass gate's west view (the same negative-altitude view the compass
 * rows use), the two azimuth-wrap witnesses -- one below 0, one past 360 --
 * the S/SW bucket boundary, which takes the point clockwise from it, and the
 * two rows whose altitude is past the [-90, 90] display band and clamps to
 * its end.  want_text is the line the harness holds the row against; the
 * oracle in tests/test_label_harness_c.py recomputes it independently from
 * the view and never reads this column. */
#define READOUT_CASE_COUNT 10

struct readout_case {
    float view_az;    /* the view's look azimuth, degrees, as fed */
    float view_alt;   /* the view's look altitude, degrees, as fed */
    const char *want_text; /* the direction line the case holds */
};

static const struct readout_case readout_cases[READOUT_CASE_COUNT] = {
    { 180.0f,  30.0f, "S 180 / 30" },   /* 0: the panel's own example */
    {   0.0f,   0.0f, "N 000 / 00" },   /* 1: north on the horizon */
    { 359.0f,  -1.0f, "N 359 / -1" },   /* 2: one degree below the horizon */
    { 100.0f,  89.0f, "E 100 / 89" },   /* 3: high in the east */
    { 270.0f, -15.0f, "W 270 / -15" },  /* 4: the compass gate's west view */
    { -22.0f,  10.0f, "N 338 / 10" },   /* 5: azimuth below 0 wraps to 338 */
    { 382.5f,  60.0f, "NE 022 / 60" },  /* 6: past 360 wraps to the NE
                                         *   boundary, which takes NE */
    { 202.5f,  45.0f, "SW 202 / 45" },  /* 7: the S/SW boundary takes SW */
    {  45.0f,  95.0f, "NE 045 / 90" },  /* 8: altitude past the band clamps */
    { 135.0f, -95.0f, "SE 135 / -90" }, /* 9: altitude below the band clamps */
};

static void test_readout(void)
{
    char detail[192];
    char exact[STARFIELD_READOUT_MAX_BYTES];
    char small[STARFIELD_READOUT_MAX_BYTES - 1];
    struct star_view view = {0};
    int i;
    int lines_ok = 1;
    int wrap_ok = 1;
    int guard_ok = 1;
    int exact_ok = 1;
    int mismatch_index = -1;
    char mismatch_text[STARFIELD_READOUT_MAX_BYTES];

    for (i = 0; i < READOUT_CASE_COUNT; i++) {
        char text[STARFIELD_READOUT_MAX_BYTES];

        view.azimuth_degrees = readout_cases[i].view_az;
        view.altitude_degrees = readout_cases[i].view_alt;
        starfield_view_readout(&view, text, sizeof(text));

        printf("readout case=%d az=%.6f alt=%.6f text=%s\n",
               i, (double)readout_cases[i].view_az,
               (double)readout_cases[i].view_alt, text);

        if (strcmp(text, readout_cases[i].want_text) != 0) {
            lines_ok = 0;
            if (mismatch_index < 0) {
                mismatch_index = i;
                memcpy(mismatch_text, text, sizeof(mismatch_text));
            }
        }
    }
    if (mismatch_index >= 0) {
        snprintf(detail, sizeof(detail),
                 "case %d printed \"%s\", wants \"%s\"", mismatch_index,
                 mismatch_text, readout_cases[mismatch_index].want_text);
    } else {
        snprintf(detail, sizeof(detail), "all %d cases", READOUT_CASE_COUNT);
    }
    check("readout: the named views print the panel's direction line",
          lines_ok == 1, detail);

    /* The wrap check: for a view azimuth outside [0, 360), the three-digit
     * field the line carries is the wrapped azimuth's own, read back out of
     * the printed text after the compass name and compared with what
     * skytime_normalize_deg wraps the azimuth to. */
    for (i = 0; i < READOUT_CASE_COUNT; i++) {
        char text[STARFIELD_READOUT_MAX_BYTES];
        const char *direction;
        int name_length;
        int got;

        if (readout_cases[i].view_az >= 0.0f
            && readout_cases[i].view_az < 360.0f) {
            continue;
        }
        view.azimuth_degrees = readout_cases[i].view_az;
        view.altitude_degrees = readout_cases[i].view_alt;
        starfield_view_readout(&view, text, sizeof(text));
        direction = starfield_compass_direction(view.azimuth_degrees);
        name_length = (int)strlen(direction);
        got = (text[name_length + 1] - '0') * 100
            + (text[name_length + 2] - '0') * 10
            + (text[name_length + 3] - '0');
        if (got != (int)skytime_normalize_deg(view.azimuth_degrees)) {
            wrap_ok = 0;
        }
    }
    snprintf(detail, sizeof(detail), "wrap_ok=%d over the out-of-range cases",
             wrap_ok);
    check("readout: an azimuth outside [0, 360) wraps into the three-digit "
          "field", wrap_ok == 1, detail);

    /* The buffer guard: a buffer one byte short of the maximum is left
     * untouched -- not one byte of it is written -- and a buffer of exactly
     * the maximum size receives the full line and its terminator, the
     * longest line the formatter can build. */
    view.azimuth_degrees = readout_cases[9].view_az;
    view.altitude_degrees = readout_cases[9].view_alt;
    memset(small, 'x', sizeof(small));
    starfield_view_readout(&view, small, sizeof(small));
    for (i = 0; i < (int)sizeof(small); i++) {
        if (small[i] != 'x') {
            guard_ok = 0;
        }
    }
    starfield_view_readout(&view, exact, sizeof(exact));
    exact_ok = strcmp(exact, readout_cases[9].want_text) == 0
        && exact[strlen(readout_cases[9].want_text)] == '\0';
    snprintf(detail, sizeof(detail), "guard_ok=%d exact_ok=%d over the two "
             "buffers", guard_ok, exact_ok);
    check("readout: a buffer too small for the direction line is left "
          "untouched", guard_ok == 1, detail);
    check("readout: a buffer of exactly the maximum size receives the full "
          "line", exact_ok == 1, detail);
}

/* ---------------------------------------------------------------------------
 * The folded final-acceptance emitter modes, from the N64P-8 and N64P-11
 * per-ticket emitters, so `make test-c` genuinely builds and runs them.  They
 * are workload-driven: the workload rides on the command line after the mode
 * name, each mode prints one deterministic row per input in the exact format
 * the emitter printed -- so the pytest oracles moved into the feature files
 * keep their parse shape -- the invariants the C side can state without the
 * model are checked, and the run ends through run_mode's checks tally and
 * result line like every other mode.  A malformed workload or a size mismatch
 * names the mode on stderr and exits 2, the emitter convention; an unknown
 * mode keeps this harness's own exit 1.
 *
 * The four N64P-8 modes are the render-side half of that ticket's fold: the
 * sidereal rotation rows (the rotation oracle in tests/test_render_starfield_c.py),
 * the frozen-vector parity chain (the same file), the Moon phase chain at
 * the committed instants (tests/test_sky_moon_c.py) and the lit-area moon
 * rows at a phase state (tests/test_render_starfield_c.py, beside the fixed
 * moonarea cases the code under test owns).  The two N64P-11 modes are the
 * 93-view horizon/compass/readout sweep and the readout buffer guard, judged
 * in tests/test_horizon_harness_c.py and tests/test_render_harness_c.py.
 * The link already reaches every unit they call -- starfield.c for the
 * rotation, the lit rows and the whole sweep chain, coords.c, time.c and
 * observer.c for the horizon chain, sun.c and moon.c for the places -- so no
 * Makefile source list changes.
 * ------------------------------------------------------------------------- */

/* One whole-number workload field: strtol over the whole token, rejecting
 * anything that is not a bare integer. */
static int mode_parse_long(const char *text, long *value)
{
    char *end = NULL;
    long parsed;

    if (text == NULL || *text == '\0') {
        return 0;
    }
    parsed = strtol(text, &end, 10);
    if (end == NULL || *end != '\0') {
        return 0;
    }
    *value = parsed;
    return 1;
}

/* One float workload field: strtof over the whole token. */
static int mode_parse_float(const char *text, float *value)
{
    char *end = NULL;
    float parsed;

    if (text == NULL || *text == '\0') {
        return 0;
    }
    parsed = strtof(text, &end);
    if (end == NULL || *end != '\0') {
        return 0;
    }
    *value = parsed;
    return 1;
}

/* A malformed workload or a size mismatch: name the mode and the problem on
 * stderr and exit 2, the emitter convention the folded modes keep. */
static int mode_malformed(const char *mode, const char *problem)
{
    fprintf(stderr, "render harness: %s %s\n", mode, problem);
    return 2;
}

/* One invariant the C side can state without the model: the row it belongs
 * to, and whether it holds.  A failed invariant prints a FAIL row naming the
 * input and feeds the checks tally run_mode ends with; a held one is silent,
 * so a mode run stays its data rows plus the summary. */
static void mode_check(const char *row, int ok)
{
    ++checks;
    if (!ok) {
        ++failures;
        printf("FAIL field %s invariant\n", row);
    }
}

/* The sidereal rotation rows: one row per (vector, axis, angle) septuple --
 * the north east up vector, the axis, the angle in degrees -- the rotated
 * vector and its length.  The C side holds what it can state without the
 * model: the rotation keeps the input's length to 1e-6 and never prints a
 * non-finite component; the per-component comparison against the Rodrigues
 * formula is the oracle's. */
static int run_rotate_mode(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !mode_parse_long(argv[2], &count) || count < 0) {
        return mode_malformed("rotate", "needs a count");
    }
    if ((long)(argc - 3) != count * 7) {
        return mode_malformed("rotate", "workload size mismatch");
    }

    position = 3;
    for (index = 0; index < count; ++index) {
        float values[7];
        struct star_unit_vector vec;
        struct star_unit_vector axis;
        struct star_unit_vector out;
        double length;
        double input_length;
        char row[48];
        char problem[64];
        int i;

        for (i = 0; i < 7; ++i) {
            if (!mode_parse_float(argv[position + i], &values[i])) {
                snprintf(problem, sizeof(problem), "row %ld malformed", index);
                return mode_malformed("rotate", problem);
            }
        }
        position += 7;

        vec.north = values[0];
        vec.east = values[1];
        vec.up = values[2];
        axis.north = values[3];
        axis.east = values[4];
        axis.up = values[5];

        starfield_rotate_around_axis(&vec, &axis, values[6], &out);

        length = sqrt((double)out.north * out.north
                      + (double)out.east * out.east
                      + (double)out.up * out.up);
        input_length = sqrt((double)vec.north * vec.north
                            + (double)vec.east * vec.east
                            + (double)vec.up * vec.up);
        printf("rot i=%ld n=%.9g e=%.9g u=%.9g len=%.9g\n",
               index, (double)out.north, (double)out.east, (double)out.up, length);
        snprintf(row, sizeof(row), "rotate row %ld", index);
        mode_check(row, isfinite(length) && fabs(length - input_length) <= 1e-6);
    }
    return 0;
}

/* The frozen-vector parity rows: one row per (ra, dec, instant, lst delta)
 * workload -- the equatorial place precessed at the instant, written as a
 * site-frame vector at the instant's LST, rotated around the
 * north-celestial-pole axis by the delta, and compared against the vector
 * the horizon conversion writes for the LST an hour-angle delta later: the
 * two paths the ROM's running frame takes.  The C side holds the parity
 * itself, the two vectors agreeing within 1e-4 per component; the Python
 * model's own places and the arc witness are the oracle's. */
static int run_parity_mode(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !mode_parse_long(argv[2], &count) || count < 0) {
        return mode_malformed("parity", "needs a count");
    }
    if ((long)(argc - 3) != count * 9) {
        return mode_malformed("parity", "workload size mismatch");
    }

    position = 3;
    for (index = 0; index < count; ++index) {
        float ra;
        float dec;
        float lst_delta;
        long fields[6];
        struct sky_time time;
        struct sky_time later;
        struct sky_radec of_date;
        struct sky_altaz horizon;
        struct star_unit_vector frozen;
        struct star_unit_vector direct;
        struct star_unit_vector rotated;
        struct star_unit_vector axis;
        char row[48];
        char problem[64];
        int i;
        int ok = 1;

        if (!mode_parse_float(argv[position], &ra)
            || !mode_parse_float(argv[position + 1], &dec)) {
            ok = 0;
        }
        for (i = 0; ok && i < 6; ++i) {
            if (!mode_parse_long(argv[position + 2 + i], &fields[i])) {
                ok = 0;
            }
        }
        if (ok && !mode_parse_float(argv[position + 8], &lst_delta)) {
            ok = 0;
        }
        if (!ok) {
            snprintf(problem, sizeof(problem), "row %ld malformed", index);
            return mode_malformed("parity", problem);
        }
        position += 9;

        sky_time_build((int)fields[0], (int)fields[1], (int)fields[2],
                       (int)fields[3], (int)fields[4], (int)fields[5],
                       &SKY_OBSERVER_BEACON, &time);
        sky_precess(ra, dec, &time, &of_date);

        horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                            &time, &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon.altitude_degrees, horizon.azimuth_degrees,
                              &frozen);

        later = time;
        later.lst_hours = time.lst_hours + lst_delta;
        horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                            &later, &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon.altitude_degrees, horizon.azimuth_degrees,
                              &direct);

        starfield_unit_vector(SKY_OBSERVER_BEACON.latitude_degrees, 0.0f, &axis);
        starfield_rotate_around_axis(&frozen, &axis, lst_delta * 15.0f, &rotated);

        printf("par i=%ld fn=%.9g fe=%.9g fu=%.9g rn=%.9g re=%.9g ru=%.9g "
               "dn=%.9g de=%.9g du=%.9g\n",
               index, (double)frozen.north, (double)frozen.east,
               (double)frozen.up, (double)rotated.north, (double)rotated.east,
               (double)rotated.up, (double)direct.north, (double)direct.east,
               (double)direct.up);
        snprintf(row, sizeof(row), "parity row %ld", index);
        mode_check(row,
                   isfinite(rotated.north) && isfinite(rotated.east)
                   && isfinite(rotated.up)
                   && fabsf(rotated.north - direct.north) <= 1e-4f
                   && fabsf(rotated.east - direct.east) <= 1e-4f
                   && fabsf(rotated.up - direct.up) <= 1e-4f);
    }
    return 0;
}

/* The Moon phase chain rows: one row per UTC instant sextuple -- the
 * illuminated fraction and the Sun and Moon places the C sky chain reports
 * at it.  The C side holds the bands the places live in -- the fraction in
 * [0, 1], the declinations in [-90, 90], the right ascensions wrapped into
 * [0, 24) --; the comparison against the Python moon model and the
 * bright-limb side derivation are the oracle's. */
static int run_phase_mode(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !mode_parse_long(argv[2], &count) || count < 0) {
        return mode_malformed("phase", "needs a count");
    }
    if ((long)(argc - 3) != count * 6) {
        return mode_malformed("phase", "workload size mismatch");
    }

    position = 3;
    for (index = 0; index < count; ++index) {
        long fields[6];
        struct sky_time time;
        struct sky_radec sun_place;
        struct sky_radec moon_place;
        char row[48];
        char problem[64];
        int i;
        int ok = 1;

        for (i = 0; i < 6; ++i) {
            if (!mode_parse_long(argv[position + i], &fields[i])) {
                ok = 0;
                break;
            }
        }
        if (!ok) {
            snprintf(problem, sizeof(problem), "row %ld malformed", index);
            return mode_malformed("phase", problem);
        }
        position += 6;

        sky_time_build((int)fields[0], (int)fields[1], (int)fields[2],
                       (int)fields[3], (int)fields[4], (int)fields[5],
                       &SKY_OBSERVER_BEACON, &time);
        sun_place = sky_sun_apparent_position(&time);
        moon_place = sky_moon_geocentric_position(&time);
        printf("ph i=%ld f=%.9g sun_ra=%.9g sun_dec=%.9g moon_ra=%.9g moon_dec=%.9g\n",
               index, (double)sky_moon_illuminated_fraction(&time),
               (double)sun_place.ra_hours, (double)sun_place.dec_degrees,
               (double)moon_place.ra_hours, (double)moon_place.dec_degrees);
        snprintf(row, sizeof(row), "phase row %ld", index);
        mode_check(row,
                   sky_moon_illuminated_fraction(&time) >= 0.0f
                   && sky_moon_illuminated_fraction(&time) <= 1.0f
                   && sun_place.dec_degrees >= -90.0f && sun_place.dec_degrees <= 90.0f
                   && moon_place.dec_degrees >= -90.0f && moon_place.dec_degrees <= 90.0f
                   && sun_place.ra_hours >= 0.0f && sun_place.ra_hours < 24.0f
                   && moon_place.ra_hours >= 0.0f && moon_place.ra_hours < 24.0f);
    }
    return 0;
}

/* The lit-area moon rows: one row per (fraction, side, radius) workload --
 * the summary row and one span row per lit span starfield_moon_lit_rows
 * emits at that phase state.  The C side holds what the rows emit and the
 * geometry guarantees: the summary's area is the sum of the emitted spans,
 * every span at least 1 px wide, and every span inside the disc's row and
 * column box at the radius it echoes.  The analytic area, the side the
 * position angle names and the clamp contract are the oracle's. */
static int run_moon_rows_mode(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !mode_parse_long(argv[2], &count) || count < 0) {
        return mode_malformed("moon-rows", "needs a count");
    }
    if ((long)(argc - 3) != count * 3) {
        return mode_malformed("moon-rows", "workload size mismatch");
    }

    position = 3;
    for (index = 0; index < count; ++index) {
        float fraction;
        long side;
        long radius;
        struct moon_lit_rows rows;
        char row[48];
        char problem[64];
        int area;
        int box_ok;
        int i;
        int ok = 1;

        if (!mode_parse_float(argv[position], &fraction)) {
            ok = 0;
        }
        if (ok && !mode_parse_long(argv[position + 1], &side)) {
            ok = 0;
        }
        if (ok && !mode_parse_long(argv[position + 2], &radius)) {
            ok = 0;
        }
        if (!ok) {
            snprintf(problem, sizeof(problem), "row %ld malformed", index);
            return mode_malformed("moon-rows", problem);
        }
        position += 3;

        starfield_moon_lit_rows(fraction, (int)side, (int)radius, &rows);

        area = 0;
        box_ok = 1;
        for (i = 0; i < rows.count; ++i) {
            area += rows.rows[i].x1 - rows.rows[i].x0 + 1;
            if (rows.rows[i].x1 < rows.rows[i].x0
                || rows.rows[i].row < -rows.radius_px
                || rows.rows[i].row > rows.radius_px - 1
                || rows.rows[i].x0 < -rows.radius_px
                || rows.rows[i].x1 > rows.radius_px - 1) {
                box_ok = 0;
            }
        }
        printf("mn i=%ld count=%d area=%d r=%d\n",
               index, rows.count, area, rows.radius_px);
        for (i = 0; i < rows.count; ++i) {
            printf("ms i=%ld row=%d x0=%d x1=%d\n",
                   index, rows.rows[i].row, rows.rows[i].x0, rows.rows[i].x1);
        }
        snprintf(row, sizeof(row), "moon-rows row %ld", index);
        mode_check(row, box_ok);
    }
    return 0;
}

/* ---- the N64P-11 final acceptance emitter modes: sweep and guard ----------- */

/* The eight compass-point buckets the sweep places per view, in the order
 * starfield_compass_direction names: 0 is N, 1 NE, 2 E, 3 SE, 4 S, 5 SW,
 * 6 W and 7 NW. */
#define SWEEP_COMPASS_BUCKET_COUNT 8

/* 1 when every coordinate of the horizon record is finite, and a not-visible
 * record leaves all four at 0 -- the two rules the header states and the
 * sweep's rows must never break. */
static int sweep_horizon_record_holds(const struct star_horizon *horizon)
{
    if (!isfinite(horizon->x0) || !isfinite(horizon->y0)
        || !isfinite(horizon->x1) || !isfinite(horizon->y1)) {
        return 0;
    }
    return horizon->visible != 0
        || (horizon->x0 == 0.0f && horizon->y0 == 0.0f
            && horizon->x1 == 0.0f && horizon->y1 == 0.0f);
}

/* The finite rule every printed coordinate record must hold. */
static int sweep_screen_record_is_finite(const struct star_screen *screen)
{
    return isfinite(screen->x) && isfinite(screen->y);
}

/* The placement record's zeroed rule: a not-visible placement leaves x and y
 * at 0.  The raw anchor does not carry it -- starfield_project_vector keeps
 * an off-screen anchor's projected coordinates and marks it not visible --
 * so the rule is held on the placement alone. */
static int sweep_placement_record_is_zeroed_when_hidden(const struct star_screen *screen)
{
    return screen->visible != 0 || (screen->x == 0.0f && screen->y == 0.0f);
}

/* The 93-view sweep: `sweep <n>` then n pairs of floats (azimuth altitude).
 * Per view the mode builds the basis with starfield_build_basis -- a
 * zero-initialised view carries no rung, so the basis falls back to the
 * rung-0 default field, the fixed 90 x 67.5 degree view every fixed section
 * projects through -- then prints the `fin view=...` row of
 * starfield_horizon_line, one `cmp view=...` row per compass bucket b = 0..7
 * (the b'th 45-degree bucket starfield_compass_direction names; ax/ay/av the
 * raw projected anchor the placement offsets, x/y the placement, the bucket's
 * own name and character count from the one name function the render layer
 * has -- no second table here), and the `rdo view=...` direction line of
 * starfield_view_readout.  The C side holds the two contract rules the rows
 * must never break -- no printed coordinate a NaN or an infinity, and a
 * not-visible horizon or placement leaving its coordinates at 0 -- through
 * the mode_check tally; the comparison against the double oracles is the
 * pytest side's. */
static int run_sweep_mode(int argc, char **argv)
{
    long count;
    long view_index;
    int position;

    if (argc < 3 || !mode_parse_long(argv[2], &count) || count < 0) {
        return mode_malformed("sweep", "needs a count");
    }
    if ((long)(argc - 3) != count * 2) {
        return mode_malformed("sweep", "workload size mismatch");
    }

    position = 3;
    for (view_index = 0; view_index < count; ++view_index) {
        struct star_view view = {0};
        struct star_basis basis;
        struct star_horizon horizon;
        char text[STARFIELD_READOUT_MAX_BYTES];
        char row[48];
        char problem[64];
        float azimuth;
        float altitude;
        int bucket;

        if (!mode_parse_float(argv[position], &azimuth)
            || !mode_parse_float(argv[position + 1], &altitude)) {
            snprintf(problem, sizeof(problem), "row %ld malformed", view_index);
            return mode_malformed("sweep", problem);
        }
        position += 2;

        view.azimuth_degrees = azimuth;
        view.altitude_degrees = altitude;
        starfield_build_basis(&view, &basis);

        starfield_horizon_line(&basis, &horizon);
        printf("fin view=%ld az=%.6f alt=%.6f x0=%.6f y0=%.6f x1=%.6f y1=%.6f"
               " visible=%d\n",
               view_index, (double)azimuth, (double)altitude,
               (double)horizon.x0, (double)horizon.y0,
               (double)horizon.x1, (double)horizon.y1, horizon.visible);
        snprintf(row, sizeof(row), "sweep view %ld horizon", view_index);
        mode_check(row, sweep_horizon_record_holds(&horizon));

        for (bucket = 0; bucket < SWEEP_COMPASS_BUCKET_COUNT; ++bucket) {
            struct star_unit_vector direction;
            struct star_screen anchor;
            struct star_screen place;
            const char *name;
            float point_azimuth = 45.0f * (float)bucket;
            int chars;

            name = starfield_compass_direction(point_azimuth);
            chars = (int)strlen(name);

            starfield_unit_vector(0.0f, point_azimuth, &direction);
            starfield_project_vector(&direction, &basis, &anchor);
            starfield_compass_place(point_azimuth, chars, &basis, &place);

            printf("cmp view=%ld az=%.6f alt=%.6f b=%d chars=%d"
                   " ax=%.6f ay=%.6f av=%d x=%.6f y=%.6f visible=%d\n",
                   view_index, (double)azimuth, (double)altitude, bucket,
                   chars,
                   (double)anchor.x, (double)anchor.y, anchor.visible,
                   (double)place.x, (double)place.y, place.visible);
            snprintf(row, sizeof(row), "sweep view %ld bucket %d",
                     view_index, bucket);
            mode_check(row,
                       sweep_screen_record_is_finite(&anchor)
                       && sweep_screen_record_is_finite(&place)
                       && sweep_placement_record_is_zeroed_when_hidden(&place));
        }

        starfield_view_readout(&view, text, sizeof(text));
        printf("rdo view=%ld az=%.6f alt=%.6f text=%s\n",
               view_index, (double)azimuth, (double)altitude, text);
    }
    return 0;
}

/* The readout buffer guard: `guard <az> <alt>` runs starfield_view_readout
 * into a buffer of STARFIELD_READOUT_MAX_BYTES - 1 bytes pre-filled with 'x'
 * -- which must be left untouched, not one byte of it -- and into a buffer of
 * exactly STARFIELD_READOUT_MAX_BYTES, and prints the
 * `guard small_untouched=... exact=...` row: the untouched verdict and the
 * full line the exact-size buffer received.  The C side holds the untouched
 * rule through the mode_check tally; the exact string against the readout
 * oracle is the pytest side's. */
static int run_guard_mode(int argc, char **argv)
{
    char small[STARFIELD_READOUT_MAX_BYTES - 1];
    char exact[STARFIELD_READOUT_MAX_BYTES];
    struct star_view view = {0};
    float azimuth;
    float altitude;
    int index;
    int untouched = 1;

    if (argc < 4 || !mode_parse_float(argv[2], &azimuth)
        || !mode_parse_float(argv[3], &altitude)) {
        return mode_malformed("guard", "needs an azimuth and an altitude");
    }

    view.azimuth_degrees = azimuth;
    view.altitude_degrees = altitude;

    /* The buffer one byte short of the maximum: the formatter must leave it
     * untouched, not one byte of it. */
    memset(small, 'x', sizeof(small));
    starfield_view_readout(&view, small, sizeof(small));
    for (index = 0; index < (int)sizeof(small); ++index) {
        if (small[index] != 'x') {
            untouched = 0;
        }
    }

    memset(exact, 'y', sizeof(exact));
    starfield_view_readout(&view, exact, sizeof(exact));

    printf("guard small_untouched=%d exact=%s\n", untouched, exact);
    mode_check("guard buffer", untouched == 1);
    return 0;
}

/* The fixed sections, in the order the argument-free run prints them. */
static void run_fixed_sections(void)
{
    test_centre();
    test_fov_span();
    test_zoom_ladder();
    test_zoom_rows();
    test_zoom_edge_rows();
    test_cull();
    test_off_screen();
    test_magnitude();
    test_tint();
    test_bv_oracle_rows();
    test_luma_order();
    test_apply_view();
    test_body_placement();
    test_label_placement();
    test_tonight_list();
    test_rotation();
    test_sidereal_projection_parity();
    test_twilight_ramp();
    test_star_fade();
    test_moon_phase();
    test_title_safe();
    test_horizon();
    test_compass();
    test_readout();
}

/* The summary rows every run ends with: the checks tally and the result line. */
static void print_summary(void)
{
    printf("render harness checks %d failures %d\n", checks, failures);
    printf("result %s\n", failures == 0 ? "PASS" : "FAIL");
}

/* One argv mode: print only that mode's rows, then the checks tally and the
 * result line.  The 24 section modes are the 24 fixed sections one apiece, so
 * together they partition the argument-free run's checks; the six folded
 * emitter modes take their workload on the command line and print the
 * acceptance rows in their original formats, a malformed workload exiting 2
 * without the tally, the emitter convention.  An unknown mode names itself on
 * stderr and exits 1, the harness's failure status. */
static int run_mode(int argc, char **argv)
{
    const char *mode = argv[1];
    int emitter_status = 0;
    if (strcmp(mode, "centre") == 0) {
        test_centre();
    } else if (strcmp(mode, "fov-span") == 0) {
        test_fov_span();
    } else if (strcmp(mode, "zoom-ladder") == 0) {
        test_zoom_ladder();
    } else if (strcmp(mode, "zoom-rows") == 0) {
        test_zoom_rows();
    } else if (strcmp(mode, "zoom-edge") == 0) {
        test_zoom_edge_rows();
    } else if (strcmp(mode, "cull") == 0) {
        test_cull();
    } else if (strcmp(mode, "off-screen") == 0) {
        test_off_screen();
    } else if (strcmp(mode, "magnitude") == 0) {
        test_magnitude();
    } else if (strcmp(mode, "tint") == 0) {
        test_tint();
    } else if (strcmp(mode, "bv-oracle") == 0) {
        test_bv_oracle_rows();
    } else if (strcmp(mode, "luma-order") == 0) {
        test_luma_order();
    } else if (strcmp(mode, "apply-view") == 0) {
        test_apply_view();
    } else if (strcmp(mode, "bodies") == 0) {
        test_body_placement();
    } else if (strcmp(mode, "labels") == 0) {
        test_label_placement();
    } else if (strcmp(mode, "tonight") == 0) {
        test_tonight_list();
    } else if (strcmp(mode, "rotation") == 0) {
        test_rotation();
    } else if (strcmp(mode, "sidereal-parity") == 0) {
        test_sidereal_projection_parity();
    } else if (strcmp(mode, "twilight") == 0) {
        test_twilight_ramp();
    } else if (strcmp(mode, "fade") == 0) {
        test_star_fade();
    } else if (strcmp(mode, "moon") == 0) {
        test_moon_phase();
    } else if (strcmp(mode, "title-safe") == 0) {
        test_title_safe();
    } else if (strcmp(mode, "horizon") == 0) {
        test_horizon();
    } else if (strcmp(mode, "compass") == 0) {
        test_compass();
    } else if (strcmp(mode, "readout") == 0) {
        test_readout();
    } else if (strcmp(mode, "rotate") == 0) {
        emitter_status = run_rotate_mode(argc, argv);
    } else if (strcmp(mode, "parity") == 0) {
        emitter_status = run_parity_mode(argc, argv);
    } else if (strcmp(mode, "phase") == 0) {
        emitter_status = run_phase_mode(argc, argv);
    } else if (strcmp(mode, "moon-rows") == 0) {
        emitter_status = run_moon_rows_mode(argc, argv);
    } else if (strcmp(mode, "sweep") == 0) {
        emitter_status = run_sweep_mode(argc, argv);
    } else if (strcmp(mode, "guard") == 0) {
        emitter_status = run_guard_mode(argc, argv);
    } else {
        fprintf(stderr, "render harness: unknown mode %s\n", mode);
        return 1;
    }
    if (emitter_status != 0) {
        return emitter_status;
    }
    print_summary();
    return failures == 0 ? 0 : 1;
}

int main(int argc, char **argv)
{
    if (argc > 1) {
        return run_mode(argc, argv);
    }
    run_fixed_sections();
    print_summary();
    return failures == 0 ? 0 : 1;
}
