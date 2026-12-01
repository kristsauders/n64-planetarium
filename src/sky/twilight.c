/* src/sky/twilight.c -- the Sun-altitude twilight ladder: five classes from one
 * geometric altitude.
 *
 * The renderer never asks what time it is, it asks how dark the sky is, and one
 * number answers that: the geometric (unrefracted) altitude of the apparent Sun at
 * the site, which src/sky/sun.c's sky_sun_altitude computes.  This file turns it
 * into one of the five rung names src/skymodel/twilight.py's LADDER commits::
 *
 *     night  ->  astronomical  ->  nautical  ->  civil  ->  day
 *       |            |               |            |         |
 *    alt < -18    -18..-12        -12..-6      -6..-0.8333  >= -0.8333
 *
 * Each class owns the half-open band that starts at its own limit and ends at the
 * next one up, so a Sun exactly on a limit belongs to the **brighter** class and no
 * altitude belongs to two classes.  That is what makes the ladder usable as a
 * once-per-frame decision: the answer is a rung index, and the boundary instants
 * docs/ACCURACY.md "Twilight boundary instants" measures are the points where the
 * altitude crosses one of the four numbers below.
 *
 * -0.8333 degrees is the USNO/Skyfield convention the almanacs use (docs/ACCURACY.md
 * "Formula sources", src/skymodel/twilight.py's docstring): 16' of solar semidiameter
 * plus 34' of average horizon refraction, i.e. 50 arcmin.  It is a **classification
 * threshold**, not a correction added to the altitude: this model has no atmosphere and
 * no solar disk, so its altitude stays geometric and the boundary is moved to where an
 * observer with both would see it.  The library applies no refraction and no
 * semidiameter anywhere, and this file is where that decision lives.
 *
 * Scale policy (docs/ACCURACY.md "The float32 / double porting contract"): the four
 * thresholds stay double, which that contract lists explicitly under "Stays double"
 * because "float32 moves -0.8333 deg by 1e-7 deg, and a class boundary must not move
 * at all".  The altitude handed in is float32 -- it is a per-frame horizon angle, and
 * float32 is what src/sky/sun.c and src/sky/coords.c produce -- so the comparison is
 * done by promoting that float32 to double and comparing against the double
 * thresholds, never by rounding a threshold down to float32.  A boundary compared in
 * float32 would be a boundary that moves with the compiler's choice of constant
 * representation; the committed 20 instants include altitudes 3.7e-5 deg from the
 * -0.8333 line, so that shift is testable rather than theoretical.
 *
 * What is deliberately not here: the boundary-crossing solver
 * (src/skymodel/twilight.py's twilight_boundaries) is not ported.  The console needs
 * the class, not the instants the class changes: the step-5 gradient ramps between
 * rungs by interpolating on the altitude it already has each frame, so a scan-and-bisect
 * day walk on the VR4300 would be a once-a-day cost for a number the renderer does not
 * read.  The Python module keeps it, and docs/ACCURACY.md measures it there.
 *
 * No allocation happens here, and nothing is cached: the only statics are the four
 * thresholds and the five rung names, and every returned pointer points into that
 * name table, so a caller may keep the pointer for as long as it likes.
 */

#include "sky.h"

/* ---------------------------------------------------------------------------
 * The four limits, in degrees of geometric Sun altitude.  Stays double per
 * docs/ACCURACY.md "The float32 / double porting contract": float32 moves -0.8333
 * by 1e-7 deg, and a class boundary must not move at all.  The digits are
 * src/skymodel/twilight.py's, transcribed rather than derived: -0.8333 is the
 * 50 arcmin of the USNO day line, and -6, -12, -18 are the almanac's rung limits.
 * ------------------------------------------------------------------------- */

/* Day/civil limit, degrees: 50' = the Sun's 16' semidiameter plus 34' of average
 * horizon refraction, applied as a threshold instead of as a refraction. */
static const double SKY_TWILIGHT_HORIZON_DEG = -0.8333; /* docs/ACCURACY.md: stays
    * double, because float32 moves -0.8333 by 1e-7 deg and a class boundary must not
    * move at all. */

/* Civil/nautical limit, degrees: the almanac's -6 deg rung limit. */
static const double SKY_TWILIGHT_CIVIL_LIMIT = -6.0; /* docs/ACCURACY.md: stays double,
    * because a float32 threshold here is a boundary that moved. */

/* Nautical/astronomical limit, degrees: the almanac's -12 deg rung limit. */
static const double SKY_TWILIGHT_NAUTICAL_LIMIT = -12.0; /* docs/ACCURACY.md: stays
    * double for the same reason as the other three -- the thresholds are the ladder's
    * fixed points. */

/* Astronomical/night limit, degrees: the almanac's -18 deg rung limit, below which
 * the ladder is open downwards and this is the last fixed point a class is decided
 * against. */
static const double SKY_TWILIGHT_ASTRONOMICAL_LIMIT = -18.0; /* docs/ACCURACY.md: the
    * twilight thresholds are listed under "Stays double". */

/* The five rung names in the order the Sun's altitude climbs through them, i.e.
 * src/skymodel/twilight.py's LADDER.  A class is returned as an index into this
 * table, so the strings are the library's only class names and every returned
 * pointer stays valid for the life of the program. */
static const char *const SKY_TWILIGHT_LADDER[5] = {
    "night", "astronomical", "nautical", "civil", "day"
};

/* The rung index of each limit, i.e. the class whose band starts there.  NIGHT is
 * index 0 and has no limit of its own: its band is open downwards, which is why the
 * ladder test ends in it rather than comparing against a fifth number. */
#define SKY_TWILIGHT_NIGHT 0
#define SKY_TWILIGHT_ASTRONOMICAL 1
#define SKY_TWILIGHT_NAUTICAL 2
#define SKY_TWILIGHT_CIVIL 3
#define SKY_TWILIGHT_DAY 4

const char *sky_twilight_class(float sun_altitude_degrees) {
    /* The altitude is float32 because it is a horizon angle; the thresholds stay
     * double, so the comparison is made in double by promoting the altitude rather
     * than by narrowing a threshold (docs/ACCURACY.md "Stays double"). */
    const double altitude_degrees = (double)sun_altitude_degrees;

    if (altitude_degrees >= SKY_TWILIGHT_HORIZON_DEG) {
        return SKY_TWILIGHT_LADDER[SKY_TWILIGHT_DAY];
    }
    if (altitude_degrees >= SKY_TWILIGHT_CIVIL_LIMIT) {
        return SKY_TWILIGHT_LADDER[SKY_TWILIGHT_CIVIL];
    }
    if (altitude_degrees >= SKY_TWILIGHT_NAUTICAL_LIMIT) {
        return SKY_TWILIGHT_LADDER[SKY_TWILIGHT_NAUTICAL];
    }
    if (altitude_degrees >= SKY_TWILIGHT_ASTRONOMICAL_LIMIT) {
        return SKY_TWILIGHT_LADDER[SKY_TWILIGHT_ASTRONOMICAL];
    }
    return SKY_TWILIGHT_LADDER[SKY_TWILIGHT_NIGHT];
}

const char *sky_twilight_class_at(const struct sky_time *time,
                                  const struct sky_observer *observer) {
    /* The same altitude the ladder is defined on: sky_sun_altitude's geometric
     * (unrefracted) Sun height at this site, i.e. sky_altaz_from_equatorial of
     * sky_sun_apparent_position -- not an altitude with refraction or semidiameter
     * folded into it, because the -0.8333 threshold already stands for both. */
    return sky_twilight_class(sky_sun_altitude(time, observer));
}
