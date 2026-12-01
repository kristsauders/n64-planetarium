/* src/sky/moon.c -- the truncated Meeus ch. 47 Moon: geocentric place, distance,
 * parallax and the phase bookkeeping the renderer draws.
 *
 * The call graph is the one src/skymodel/moon.py documents, transcribed call for
 * call:
 *
 *   T --> L' = mean longitude   D = mean elongation   F = argument of latitude
 *         |                       |                     |
 *         |             M = Sun's mean anomaly   M' = Moon's mean anomaly
 *         |                       |                     |
 *         v                       v                     v
 *   lambda = L' + sum(lon_row sin(arg))   beta = sum(lat_row sin(arg))
 *         |                       |                     |
 *         |                       v   pi = PI_MEAN + sum(par_row cos(arg))
 *         |                       |                     |
 *         v   ecliptic unit vector (cos lambda cos beta, sin lambda cos beta,
 *         |                       sin beta)
 *   sky_radec_from_vector (coords.c, mean obliquity of the date) --> (ra, dec)
 *         |
 *         v   sky_altaz_from_equatorial --> altitude, azimuth
 *
 *   pi --> distance = EARTH_EQUATORIAL_RADIUS_KM / sin(pi)
 *   lambda_moon - lambda_sun(apparent) --> phase angle --> illuminated fraction,
 *                                               age on SYNODIC_MONTH_DAYS, sector name
 *
 * The longitude is referred to the mean equinox of the date, like the Sun's, so the
 * ecliptic vector goes through coords.c's single ecliptic-to-equatorial rotation --
 * the same mean-obliquity path the Sun and the stars use -- and the result is the
 * place of date the committed vectors are written in.  No topocentric parallax is
 * applied: this is the place at the geocentre, up to the Moon's ~0.9 deg horizontal
 * parallax away from what Beacon actually sees.
 *
 * Phase follows the model's definition: the phase angle is the Sun-Moon elongation
 * as the geocentre sees it (lambda_moon - lambda_sun, 0 deg at new moon and 180 deg
 * at full), the illuminated fraction is (1 - cos phase) / 2, and the age is that
 * elongation carried onto SYNODIC_MONTH_DAYS.  The Moon's geometric longitude is
 * used against the Sun's *apparent* longitude, exactly as skymodel.moon does it; the
 * Sun's apparent longitude is recovered here from sky_sun_apparent_position, because
 * sun_apparent_longitude is a static of src/sky/sun.c and the phase angle is a
 * difference of longitudes, not of places (the lunar latitude is not part of it).
 *
 * Scale policy (docs/ACCURACY.md "The float32 / double porting contract"): the five
 * mean elements are evaluated in double, as skymodel.moon._horner folds them, because
 * at T = 0.5 the mean longitude is 2.4e5 degrees, which float32 resolves to 0.03 deg
 * of its own error, and because T is of order 1e-3 with 1e-12-level terms.  Each such
 * double declaration says which of the two reasons it is.  Every angle the elements
 * produce is wrapped in double and then stored as float32; from there every product,
 * sum, sine, cosine, the parallax, the distance and the phase are float32, through the
 * sky_ wrappers of coords.c -- this file calls no libc trig.  Rounding order is the
 * Python module's, term by term and sum by sum (skymodel.moon._term and ._total fold
 * left to right in float32), so this file agrees with the committed vectors by
 * construction rather than by tolerance.
 *
 * No allocation happens here: the ecliptic vector, the matrix-free rotations and the
 * intermediates are stack locals, and the 34-row term table is the file's only array.
 */

#include <math.h>

#include "sky.h"

/* ---------------------------------------------------------------------------
 * Constants, transcribed from src/skymodel/moon.py: the same digits the Python
 * module writes, never recomputed or rounded here.  Each names the Meeus
 * chapter-47 line it belongs to.
 * ------------------------------------------------------------------------- */

/* One full turn, the modulus every series angle is wrapped into. */
#define SKY_MOON_DEGREES_PER_TURN 360.0

/* Earth's equatorial radius in km (WGS84), the baseline the horizontal parallax
 * is measured against: the 1/sin(pi) in the distance formula is in these km. */
#define SKY_MOON_EARTH_EQUATORIAL_RADIUS_KM 6378.137

/* Mean horizontal parallax in degrees: the constant the parallax series builds on,
 * the value the term fit lands on (0.950735) rather than the measured DE421 mean
 * (0.950732), so the mean distance lands 1.2 km under DE421's 384,997 km. */
#define SKY_MOON_MEAN_PARALLAX_DEGREES 0.950735

/* Mean synodic month in days: 360 degrees of elongation over the mean elongation
 * rate 445267.1114034 deg/century of the elements below.  Derived, not remembered,
 * exactly as skymodel.moon writes SYNODIC_MONTH_DAYS. */
#define SKY_MOON_SYNODIC_MONTH_DAYS (360.0 / (445267.1114034 / 36525.0))

/* The phase sector width: eight names, each centred on a principal phase, so new
 * moon covers the 22.5 deg either side of conjunction. */
#define SKY_MOON_SECTOR_DEGREES 45.0

/* The eight phase names, indexed by 45-degree sector of the elongation.  A pointer
 * into this table is what sky_moon_phase_name returns; it is never freed. */
static const char *const SKY_MOON_PHASE_NAMES[8] = {
    "new moon", "waxing crescent", "first quarter", "waxing gibbous",
    "full moon", "waning gibbous", "last quarter", "waning crescent",
};

/* ---------------------------------------------------------------------------
 * The five mean elements' secular parts, degrees, in the Python module's
 * declaration order c0 + c1 T + c2 T^2 + c3 T^3 + c4 T^4 so horner_degrees folds
 * them the same way _horner does.  The T^3 and T^4 terms are Meeus' reciprocals,
 * written as their reciprocal denominators with a sign, exactly as skymodel.moon
 * stores them.
 * ------------------------------------------------------------------------- */

/* skymodel.moon._MEAN_LONGITUDE: L' = 218.3164477 + 481267.88123421 T
 * - 0.0015786 T^2 + T^3/538841 - T^4/65197400. */
static const double SKY_MOON_MEAN_LONGITUDE_DEGREES[5] = { /* double: T to 1e-12 */
    218.3164477, 481267.88123421, -0.0015786, 1.0 / 538841.0, -1.0 / 65197400.0,
};

/* skymodel.moon._MEAN_ELONGATION: D = 297.8501921 + 445267.1114034 T
 * - 0.0018819 T^2 + T^3/54586875 - T^4/113065000. */
static const double SKY_MOON_MEAN_ELONGATION_DEGREES[5] = { /* double: T to 1e-12 */
    297.8501921, 445267.1114034, -0.0018819, 1.0 / 54586875.0, -1.0 / 113065000.0,
};

/* skymodel.moon._ARGUMENT_OF_LATITUDE: F = 93.2720950 + 483202.0175233 T
 * - 0.0036539 T^2 - T^3/3532000 + T^4/11542785. */
static const double SKY_MOON_ARGUMENT_OF_LATITUDE_DEGREES[5] = { /* double: T to 1e-12 */
    93.2720950, 483202.0175233, -0.0036539, -1.0 / 3532000.0, 1.0 / 11542785.0,
};

/* skymodel.moon._SUN_MEAN_ANOMALY: M = 357.5291092 + 35999.0502909 T
 * - 0.0001536 T^2 + T^3/24490000. */
static const double SKY_MOON_SUN_MEAN_ANOMALY_DEGREES[5] = { /* double: T to 1e-12 */
    357.5291092, 35999.0502909, -0.0001536, 1.0 / 24490000.0, 0.0,
};

/* skymodel.moon._MOON_MEAN_ANOMALY: M' = 134.9633964 + 477198.8676599 T
 * + 0.0087414 T^2 - T^3/69699 - T^4/14718000. */
static const double SKY_MOON_MOON_MEAN_ANOMALY_DEGREES[5] = { /* double: T to 1e-12 */
    134.9633964, 477198.8676599, 0.0087414, -1.0 / 69699.0, -1.0 / 14718000.0,
};

/* ---------------------------------------------------------------------------
 * Meeus ch. 47 Table 47.A truncated to its 34 largest terms, in units of 1e-6
 * degrees, in skymodel.moon.LUNAR_TERMS' committed row order.  Each row is the
 * (D, M, M', F) exponents that build its argument and the three coefficients:
 * a 0 in a coefficient column means the term is not used in that series.
 * Longitude and latitude terms are applied as sines, parallax terms as cosines.
 * ------------------------------------------------------------------------- */
struct lunar_term {
    int d;
    int m;
    int mp;
    int f;
    int longitude;
    int latitude;
    int parallax;
};

static const struct lunar_term SKY_LUNAR_TERMS[34] = {
    {0, 0, 1, 0, 6288785, 0, 51822},
    {2, 0, -1, 0, 1274045, 0, 9533},
    {2, 0, 0, 0, 658307, 0, 7843},
    {0, 0, 2, 0, 213656, 0, 2825},
    {0, 1, 0, 0, -185078, 0, 0},
    {0, 0, 0, 2, -114333, 0, 0},
    {2, 0, -2, 0, 58817, 0, 0},
    {2, -1, -1, 0, 57058, 0, 400},
    {2, 0, 1, 0, 53309, 0, 857},
    {2, -1, 0, 0, 45710, 0, 531},
    {0, 1, -1, 0, -40959, 0, 314},
    {1, 0, 0, 0, -34723, 0, 0},
    {0, 1, 1, 0, -30376, 0, 0},
    {2, 0, 0, -2, 15359, 0, 0},
    {0, 0, 1, 2, -12520, 0, 0},
    {0, 0, 1, -2, 10986, 0, 0},
    {0, 0, 3, 0, 10039, 0, 0},
    {2, 1, -1, 0, -7929, 0, 0},
    {1, 0, -1, 0, -5137, 0, 0},
    {1, 1, 0, 0, 4985, 0, 0},
    {2, -1, 1, 0, 4002, 0, 0},
    {2, 0, -3, 0, 3677, 0, 0},
    {0, 0, 0, 1, 0, 5128073, 0},
    {0, 0, 1, 1, 0, 280608, 0},
    {0, 0, 1, -1, 0, 277698, 0},
    {2, 0, 0, -1, 0, 173237, 0},
    {2, 0, -1, 1, 0, 55413, 0},
    {2, 0, -1, -1, 0, 46273, 0},
    {2, 0, 0, 1, 0, 32572, 0},
    {0, 0, 2, 1, 0, 17200, 0},
    {2, 0, 1, -1, 0, 9266, 0},
    {0, 0, 2, -1, 0, 8821, 0},
    {2, -1, 0, -1, 0, 8213, 0},
    {2, 1, 0, -1, 0, -3343, 0},
};

/* ---------------------------------------------------------------------------
 * Internal helpers: the T series, the angles they produce, and the shared
 * lunar-series evaluator that turns one column of SKY_LUNAR_TERMS into a sum.
 * ------------------------------------------------------------------------- */

/* Wrap a series angle into [0, 360) and store it as float32, in the Python
 * module's order (skymodel.moon._angle_degrees): the wrap stays double because the
 * mean longitude reaches 2.4e5 degrees at T = 0.5, where a float32 wrap would round
 * the input to 0.03 deg of its own error before subtracting anything; the double
 * wrap costs 4e-12 deg instead.  The >= 360 guard is the Python module's, since a
 * float32 store can round a wrap that landed just under 360 up onto 360.0. */
static float angle_degrees(double degrees) { /* double: the series value to wrap */
    double wrapped = fmod(degrees, SKY_MOON_DEGREES_PER_TURN); /* double: wrap before the downcast */
    if (wrapped < 0.0) {
        wrapped += SKY_MOON_DEGREES_PER_TURN; /* double: wrap before the downcast */
    }
    if (wrapped >= SKY_MOON_DEGREES_PER_TURN) { /* float32 store can reach the bound */
        wrapped = 0.0;
    }
    return (float)wrapped; /* float32: the angle every per-frame angle computation uses */
}

/* Wrap a signed angle into [-180, 180) degrees as float32, as skymodel.moon
 * ._signed_angle_degrees does it: wrap into [0, 360) in double, then carry the half
 * that is past 180 onto the negative side before the store.  The lunar latitude
 * lives in the +-5.3 deg band the orbit's inclination allows, so it never needs the
 * full turn wrap for itself. */
static float signed_angle_degrees(double degrees) { /* double: the series value to wrap */
    double wrapped = fmod(degrees, SKY_MOON_DEGREES_PER_TURN); /* double: wrap before the downcast */
    if (wrapped < 0.0) {
        wrapped += SKY_MOON_DEGREES_PER_TURN; /* double: wrap before the downcast */
    }
    if (wrapped >= 180.0) {
        wrapped -= SKY_MOON_DEGREES_PER_TURN; /* double: carry the past-180 half negative */
    }
    return (float)wrapped; /* float32: the angle every per-frame angle computation uses */
}

/* Evaluate c0 + c1 T + c2 T^2 + ... by Horner from the smallest coefficient, as
 * skymodel.moon._horner folds it, in double: the elements stay double because the
 * mean longitude is 2.4e5 degrees at T = 0.5, which float32 resolves to 0.03 deg on
 * its own, and because T is of order 1e-3 with 1e-12-level terms. */
static double horner_degrees(double t_centuries, const double *coefficients, int count) { /* double: folds the mean elements' T series */
    double total = coefficients[count - 1]; /* double: the 2.4e5-degree series value */
    for (int index = count - 2; index >= 0; --index) {
        total = total * t_centuries + coefficients[index]; /* double: T to 1e-12 */
    }
    return total;
}

/* The five mean elements (L', D, F, M, M') of Meeus ch. 47, each wrapped into
 * [0, 360) as float32.  They are the arguments every periodic term is built from,
 * kept together so the three series and the console can share them.  Only the
 * Horner is double; each returned element is the float32 the console would hold. */
struct lunar_elements {
    float mean_longitude;   /* L', [0, 360) degrees */
    float elongation;       /* D, [0, 360) degrees */
    float argument_latitude;/* F, [0, 360) degrees */
    float sun_anomaly;      /* M, [0, 360) degrees */
    float moon_anomaly;     /* M', [0, 360) degrees */
};

/* Stays double: t_centuries is the Julian-century argument the fifth-degree
 * Horner polynomials of the mean elements are evaluated in, order 1e-3 with
 * terms near 1e-12. */
static void lunar_arguments(double t_centuries, struct lunar_elements *out_elements) {
    out_elements->mean_longitude = angle_degrees(horner_degrees(t_centuries, SKY_MOON_MEAN_LONGITUDE_DEGREES, 5));
    out_elements->elongation = angle_degrees(horner_degrees(t_centuries, SKY_MOON_MEAN_ELONGATION_DEGREES, 5));
    out_elements->argument_latitude = angle_degrees(horner_degrees(t_centuries, SKY_MOON_ARGUMENT_OF_LATITUDE_DEGREES, 5));
    out_elements->sun_anomaly = angle_degrees(horner_degrees(t_centuries, SKY_MOON_SUN_MEAN_ANOMALY_DEGREES, 5));
    out_elements->moon_anomaly = angle_degrees(horner_degrees(t_centuries, SKY_MOON_MOON_MEAN_ANOMALY_DEGREES, 5));
}

/* The argument of one row, D_row D + M_row M + M'_row M' + F_row F, in [0, 360)
 * float32 degrees, exactly as skymodel.moon._row_argument folds it: each product
 * and each partial sum in float32, left to right.  The exponents are small integers
 * and the elements are already float32, so a float multiply is the f32(exponent *
 * element) the module rounds, and adding a zero exponent's product is the identity
 * the module's "skip the zero exponent" leaves behind. */
static float row_argument(const struct lunar_term *row, const struct lunar_elements *elements) {
    const float argument = (float)row->d * elements->elongation
                         + (float)row->m * elements->sun_anomaly
                         + (float)row->mp * elements->moon_anomaly
                         + (float)row->f * elements->argument_latitude;
    return angle_degrees((double)argument); /* double wrap of a float32 sum, as _angle_degrees */
}

/* One column of SKY_LUNAR_TERMS summed over every row, in float32 degrees.  The
 * coefficients are integers in units of 1e-6 degrees, so each is scaled by 1e-6
 * (stored float32) before it multiplies its trig term, and every term is added into
 * a float32 running total left to right, as skymodel.moon._series and ._total fold
 * them.  Longitude and latitude series take sines; the parallax series takes cosines. */
enum lunar_column { LUNAR_LONGITUDE, LUNAR_LATITUDE, LUNAR_PARALLAX };

static float lunar_series(const struct lunar_elements *elements, enum lunar_column column, int cosine) {
    float total = 0.0f;
    const int row_count = (int)(sizeof(SKY_LUNAR_TERMS) / sizeof((SKY_LUNAR_TERMS)[0]));

    for (int index = 0; index < row_count; ++index) {
        const struct lunar_term *row = &SKY_LUNAR_TERMS[index];
        int coefficient;
        if (column == LUNAR_LONGITUDE) {
            coefficient = row->longitude;
        } else if (column == LUNAR_LATITUDE) {
            coefficient = row->latitude;
        } else {
            coefficient = row->parallax;
        }
        if (coefficient == 0) {
            continue; /* the term is not used in this series, as _series skips it */
        }

        const float argument_degrees = row_argument(row, elements);
        const float argument_radians = sky_deg_to_rad(argument_degrees);
        const float trigonometry = cosine ? sky_cosf(argument_radians) : sky_sinf(argument_radians);

        /* _term(coefficient * 1e-6, trig): the scaled coefficient is the float32 of
         * the double product coefficient * 1e-6, then one float32 multiply by trig. */
        const float scaled_coefficient = (float)((double)coefficient * 1e-6);
        total = total + scaled_coefficient * trigonometry; /* float32 sum, as _total folds */
    }
    return total;
}

/* The Moon's geometric ecliptic longitude, referred to the mean equinox of the date:
 * the mean longitude plus the longitude series, wrapped into [0, 360) as float32.
 * It is the longitude the phase angle is a difference of, so it is kept here rather
 * than recovered from the (ra, dec) the place entry point returns. */
static float moon_longitude_degrees(const struct lunar_elements *elements) {
    const float series = lunar_series(elements, LUNAR_LONGITUDE, 0);
    return angle_degrees((double)elements->mean_longitude + (double)series);
}

/* The Moon's ecliptic latitude: only the latitude series, whose whole argument set
 * carries F.  Wrapped into [-180, 180) as float32; it stays inside the +-5.3 deg
 * band the orbit's inclination allows. */
static float moon_latitude_degrees(const struct lunar_elements *elements) {
    return signed_angle_degrees((double)lunar_series(elements, LUNAR_LATITUDE, 0));
}

/* The Moon's geocentric horizontal parallax: MEAN_PARALLAX_DEGREES plus the cosine
 * series of the parallax column, in float32 degrees.  Runs 0.899-1.025 deg over the
 * anomalistic month, i.e. the size of the topocentric error this model leaves in. */
static float moon_parallax_degrees(const struct lunar_elements *elements) {
    const float mean = (float)SKY_MOON_MEAN_PARALLAX_DEGREES;
    return mean + lunar_series(elements, LUNAR_PARALLAX, 1);
}

/* The geocentric distance in km: R_E / sin(pi), always positive, since the series
 * never carries a parallax outside its 0.899-1.025 deg band.  The division is done
 * in double on the float32 sine and rounded once, as skymodel.moon's precision.f32. */
static float moon_distance_km(const struct lunar_elements *elements) {
    const float parallax_radians = sky_deg_to_rad(moon_parallax_degrees(elements));
    const float sine = sky_sinf(parallax_radians);
    return (float)((double)SKY_MOON_EARTH_EQUATORIAL_RADIUS_KM / (double)sine);
}

/* The ecliptic-frame unit vector of a longitude and latitude: x toward the vernal
 * equinox, y 90 degrees along the ecliptic, z toward the ecliptic pole.  Each
 * product is a float32 multiply, as skymodel.moon._ecliptic_unit_vector folds it. */
static void ecliptic_unit_vector(float longitude_degrees, float latitude_degrees,
                                 struct sky_vector *out_vector) {
    const float longitude_radians = sky_deg_to_rad(longitude_degrees);
    const float latitude_radians = sky_deg_to_rad(latitude_degrees);
    const float cos_latitude = sky_cosf(latitude_radians);

    out_vector->x = sky_cosf(longitude_radians) * cos_latitude;
    out_vector->y = sky_sinf(longitude_radians) * cos_latitude;
    out_vector->z = sky_sinf(latitude_radians);
}

/* The Sun's apparent ecliptic longitude, recovered from sky_sun_apparent_position by
 * undoing coords.c's ecliptic-to-equatorial rotation.  The Sun has no solar latitude,
 * so this recovers the longitude the phase angle is a difference of; sun.c's own
 * sun_apparent_longitude is a static and not callable from here.  Every step is a
 * float32 wrapper call: the recovered longitude matches sun.c's to float32 width. */
static float sun_apparent_longitude_degrees(const struct sky_time *time) {
    const struct sky_radec apparent = sky_sun_apparent_position(time);
    struct sky_vector equatorial;
    sky_unit_vector(apparent.ra_hours, apparent.dec_degrees, &equatorial);

    const float obliquity_radians = sky_deg_to_rad(sky_mean_obliquity_degrees(time));
    const float sin_eps = sky_sinf(obliquity_radians);
    const float cos_eps = sky_cosf(obliquity_radians);

    /* Inverse of sky_radec_from_vector's x-axis rotation: ecliptic = Rx(-eps) equatorial. */
    const float y_ecliptic = equatorial.y * cos_eps + equatorial.z * sin_eps;
    const float longitude_degrees = sky_rad_to_deg(sky_atan2f(y_ecliptic, equatorial.x));
    return skytime_normalize_deg(longitude_degrees); /* float32 wrap into [0, 360) */
}

/* The Sun-Moon elongation, [0, 360) as float32: the Moon's geometric longitude less
 * the Sun's apparent one, 0 deg at new moon and 180 deg at full.  Wrapped in double
 * before the store, as skymodel.moon._angle_degrees wraps it. */
static float moon_phase_angle_degrees(const struct lunar_elements *elements, const struct sky_time *time) {
    return angle_degrees((double)moon_longitude_degrees(elements)
                         - (double)sun_apparent_longitude_degrees(time));
}

/* ---------------------------------------------------------------------------
 * The eight Moon entry points of src/sky/sky.h.  Each rebuilds the five mean
 * elements once (the once-per-frame cost the series is chosen for) and reads only
 * the column it needs.
 * ------------------------------------------------------------------------- */

struct sky_radec sky_moon_geocentric_position(const struct sky_time *time) {
    struct lunar_elements elements;
    struct sky_vector ecliptic;
    struct sky_radec out_radec;

    lunar_arguments(time->t_centuries, &elements);
    ecliptic_unit_vector(moon_longitude_degrees(&elements), moon_latitude_degrees(&elements), &ecliptic);

    /* The model's single ecliptic-to-equatorial path: the mean obliquity of the date,
     * the same rotation the Sun and the stars are put on.  Geocentric only. */
    sky_radec_from_vector(&ecliptic, time, &out_radec);
    return out_radec;
}

float sky_moon_distance_km(const struct sky_time *time) {
    struct lunar_elements elements;
    lunar_arguments(time->t_centuries, &elements);
    return moon_distance_km(&elements);
}

float sky_moon_parallax_degrees(const struct sky_time *time) {
    struct lunar_elements elements;
    lunar_arguments(time->t_centuries, &elements);
    return moon_parallax_degrees(&elements);
}

struct sky_altaz sky_moon_altaz(const struct sky_time *time, const struct sky_observer *observer) {
    const struct sky_radec place = sky_moon_geocentric_position(time);
    return sky_altaz_from_equatorial(place.ra_hours, place.dec_degrees, time, observer);
}

float sky_moon_phase_angle_degrees(const struct sky_time *time) {
    struct lunar_elements elements;
    lunar_arguments(time->t_centuries, &elements);
    return moon_phase_angle_degrees(&elements, time);
}

float sky_moon_illuminated_fraction(const struct sky_time *time) {
    struct lunar_elements elements;
    lunar_arguments(time->t_centuries, &elements);

    /* (1 - cos phase) / 2, every product and sum float32 as skymodel.moon._term and
     * ._total fold it: 0 at new moon, 0.5 at either quarter, 1 at full. */
    const float cosine = sky_cosf(sky_deg_to_rad(moon_phase_angle_degrees(&elements, time)));
    const float one_minus_cosine = 1.0f - cosine;
    return 0.5f * one_minus_cosine;
}

float sky_moon_age_days(const struct sky_time *time) {
    struct lunar_elements elements;
    lunar_arguments(time->t_centuries, &elements);

    /* The elongation carried onto SYNODIC_MONTH_DAYS: the scale is the float32 of the
     * double ratio, then one float32 multiply, as _term(f32(SYN/360), phase) folds it. */
    const float scale = (float)(SKY_MOON_SYNODIC_MONTH_DAYS / 360.0);
    return scale * moon_phase_angle_degrees(&elements, time);
}

const char *sky_moon_phase_name(const struct sky_time *time) {
    struct lunar_elements elements;
    lunar_arguments(time->t_centuries, &elements);

    /* Sector of 45 deg of elongation, centred on the four principal phases, so each
     * quarter sits in the middle of its own name rather than on a boundary. */
    const float phase = moon_phase_angle_degrees(&elements, time);
    const int sector = (int)((phase + SKY_MOON_SECTOR_DEGREES / 2.0f) / SKY_MOON_SECTOR_DEGREES) % 8;
    return SKY_MOON_PHASE_NAMES[sector];
}
