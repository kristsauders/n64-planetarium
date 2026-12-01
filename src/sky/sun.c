/* src/sky/sun.c -- the truncated Meeus ch. 25 Sun: apparent place, distance and
 * the altitude the twilight ladder reads.
 *
 * The call graph is the one src/skymodel/sun.py documents, transcribed call for
 * call:
 *
 *   T --> L0 = mean longitude          M = mean anomaly       e = eccentricity
 *         |                              |                       |
 *         |                              v                       |
 *         |                    C = equation of centre           |
 *         v                              v                       v
 *   lambda = L0 + C  --(nu = M + C)--------------------------->  R = a(1-e^2)/(1+e cos nu)
 *         |                              |
 *         |   Omega = 125.04 - 1934.136 T
 *         v                              v
 *   lambda_apparent = lambda - (0.00569 + 0.00479 sin Omega)
 *         |
 *         v   ecliptic unit vector (cos lambda, sin lambda, 0)
 *   sky_radec_from_vector (coords.c, mean obliquity of the date)
 *         |
 *         v            (ra, dec) of date --> sky_altaz_from_equatorial
 *
 * L0 and M are referred to the mean equinox of the date, so the ecliptic
 * rotation through sky_mean_obliquity_degrees -- the same 23.439291 - 0.0130042 T
 * every other body uses -- lands on the equator and equinox of date the committed
 * vectors are written in.  The apparent place is the geometric one plus the
 * folded correction -(0.00569 + 0.00479 sin Omega): the constant of aberration
 * (20.5 arcsec) and the largest term of the nutation series (the "-0.0047 deg"
 * term docs/PLAN.md names) are one correction, and dropping either of them makes
 * the place measurably worse against DE421 (34.6 arcsec for the pair, 51.3 for
 * the sin Omega term alone; docs/ACCURACY.md "Sun apparent ecliptic longitude").
 * Nothing else is added: no solar latitude (a truncated two-body ellipse has
 * none, identically 0.0), no planetary perturbation, no equation of time, no
 * semidiameter.
 *
 * Scale policy (docs/ACCURACY.md "The float32 / double porting contract"): the
 * four T series are evaluated in double exactly as skymodel.sun._horner does it,
 * because the mean longitude reaches 1.8e4 degrees at T = 0.5 where float32
 * resolves 0.002 deg = 7 arcsec of its own error, and because T itself is of
 * order 1e-3 with terms the model needs at 1e-12.  Every angle the series produce
 * is wrapped in double (a float32 wrap would round 1.8e4 degrees to 0.001 deg
 * before the wrap) and then stored as float32; from there on every product, sum,
 * sine, cosine and the distance is float32, through the sky_ wrappers of
 * coords.c -- this file calls no libc trig.  Each double declaration says which
 * of the two reasons it is.
 *
 * Rounding order is the Python module's, term by term and sum by sum
 * (skymodel.sun._term and ._total fold left to right in float32), so this file
 * agrees with the committed vectors by construction rather than by tolerance.
 * No allocation happens here: the ecliptic vector and the intermediates are stack
 * locals, and the coefficient tables are the file's only statics.
 */

#include <math.h>

#include "sky.h"

/* ---------------------------------------------------------------------------
 * Constants, transcribed from src/skymodel/sun.py: the same digits the Python
 * module writes, never recomputed or rounded here.  Each one names the Meeus
 * chapter-25 line it belongs to.
 * ------------------------------------------------------------------------- */

/* One full turn, the modulus every series angle is wrapped into. */
#define SKY_SUN_DEGREES_PER_TURN 360.0

/* Semi-major axis of the Sun's apparent orbit, AU (Meeus ch. 25): the 1e-6
 * correction that puts the mean distance on 1.000001 AU rather than 1.0. */
#define SKY_SUN_SEMI_MAJOR_AXIS_AU 1.000001018

/* Constant of aberration in degrees of ecliptic longitude: 20.5 arcsec, the
 * displacement the Earth's orbital motion makes of the whole sky.  Applied to the
 * Sun's longitude here and nowhere else in the library. */
#define SKY_ABERRATION_CONSTANT_DEGREES 0.00569

/* Amplitude of the -0.00479 sin(Omega) nutation-in-longitude term, in degrees:
 * the "-0.0047 deg" term docs/PLAN.md names, the largest of the nutation series. */
#define SKY_NUTATION_AMPLITUDE_DEGREES 0.00479

/* The Meeus ch. 25 series in degrees, in the Python module's declaration order
 * c0 + c1 T + c2 T^2, so horner_degrees folds them the same way _horner does. */

/* skymodel.sun._MEAN_LONGITUDE_DEGREES: L0 = 280.46646 + 36000.76983 T
 * + 0.0003032 T^2. */
static const double SKY_SUN_MEAN_LONGITUDE_DEGREES[3] = { /* double: T to 1e-12 */
    280.46646, 36000.76983, 0.0003032,
};

/* skymodel.sun._MEAN_ANOMALY_DEGREES: M = 357.52911 + 35999.05029 T
 * - 0.0001534 T^2. */
static const double SKY_SUN_MEAN_ANOMALY_DEGREES[3] = { /* double: T to 1e-12 */
    357.52911, 35999.05029, -0.0001534,
};

/* skymodel.sun._ECCENTRICITY: e = 0.016708634 - 0.000011512 T
 * - 0.0000000337 T^2, dimensionless rather than degrees. */
static const double SKY_SUN_ECCENTRICITY[3] = { /* double: T to 1e-12 */
    0.016708634, -0.000011512, -0.0000000337,
};

/* skymodel.sun._CENTRE_FIRST_DEGREES: the sin M coefficient of the equation of
 * centre, 1.914602 - 0.004817 T - 0.000014 T^2. */
static const double SKY_SUN_CENTRE_FIRST_DEGREES[3] = { /* double: T to 1e-12 */
    1.914602, -0.004817, -0.000014,
};

/* skymodel.sun._CENTRE_SECOND_DEGREES: the sin 2M coefficient, 0.019993
 * - 0.000101 T. */
static const double SKY_SUN_CENTRE_SECOND_DEGREES[2] = { /* double: T to 1e-12 */
    0.019993, -0.000101,
};

/* skymodel.sun._CENTRE_THIRD_DEGREES: the constant sin 3M coefficient. */
#define SKY_SUN_CENTRE_THIRD_DEGREES 0.000289

/* skymodel.sun._NODE_LONGITUDE_DEGREES: Omega = 125.04 - 1934.136 T, the Moon's
 * ascending node, which runs backwards through the zodiac in 18.6 years. */
static const double SKY_SUN_NODE_LONGITUDE_DEGREES[2] = { /* double: T to 1e-12 */
    125.04, -1934.136,
};

/* The multipliers of the anomaly in the three equation-of-centre sines. */
#define SKY_SUN_ANOMALY_DOUBLE 2.0f
#define SKY_SUN_ANOMALY_TRIPLE 3.0f

/* ---------------------------------------------------------------------------
 * Internal helpers: the T series, and the angles they produce.
 * ------------------------------------------------------------------------- */

/* Wrap a series angle into [0, 360) and store it as float32, in the Python
 * module's order: normalize_deg on the double series value, then the f32 store
 * (skymodel.sun._angle_degrees).  The wrap stays double because a float32 wrap of
 * a 1.8e4-degree L0 would round its input to 0.001 deg = 3.5 arcsec before
 * subtracting anything; the double wrap costs 4e-12 deg instead. */
static float angle_degrees(double degrees) { /* double: the series value to wrap */
    double wrapped = fmod(degrees, SKY_SUN_DEGREES_PER_TURN); /* double: wrap before the downcast */
    if (wrapped < 0.0) {
        wrapped += SKY_SUN_DEGREES_PER_TURN; /* double: wrap before the downcast */
    }
    return (float)wrapped; /* float32: the angle every per-frame angle computation uses */
}

/* The radians of a float32 degree angle, for the sky_ trig wrappers. */
static float angle_radians(float degrees) {
    return sky_deg_to_rad(degrees);
}

/* L0: the Sun's mean longitude, degrees in [0, 360), of the mean equinox of the
 * date (it already carries general precession), from the mean-longitude series.
 * Horner from the smallest coefficient as skymodel.sun._horner folds it, in double:
 * at T = 0.5 this returns 1.8e4 degrees, which a float32 accumulator would resolve
 * to 0.002 deg = 7 arcsec of its own error, on top of the 27 arcsec the truncation
 * already costs. */
static float sun_mean_longitude(double t_centuries) { /* double: T to 1e-12 */
    double total = SKY_SUN_MEAN_LONGITUDE_DEGREES[2]; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_SUN_MEAN_LONGITUDE_DEGREES[1]; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_SUN_MEAN_LONGITUDE_DEGREES[0]; /* double: the series value */
    return angle_degrees(total);
}

/* M: the Sun's mean anomaly, degrees in [0, 360) -- angle past perihelion in the
 * mean orbit.  Its rate is 1.72 deg/century slower than the mean longitude's,
 * which is the anomalistic precession of the line of apsides.  Same double
 * Horner, for the same 1.8e4-degree reason. */
static float sun_mean_anomaly(double t_centuries) { /* double: T to 1e-12 */
    double total = SKY_SUN_MEAN_ANOMALY_DEGREES[2]; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_SUN_MEAN_ANOMALY_DEGREES[1]; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_SUN_MEAN_ANOMALY_DEGREES[0]; /* double: the series value */
    return angle_degrees(total);
}

/* e: the eccentricity of the apparent orbit, slowly falling (0.016709 in 1950,
 * 0.016675 in 2050), which is why the distance series is written with T rather
 * than as a constant.  The Horner stays double for the T terms; the result comes
 * back float32, where 1e-2 is resolved to 1e-9. */
static float sun_orbit_eccentricity(double t_centuries) { /* double: T to 1e-12 */
    double total = SKY_SUN_ECCENTRICITY[2]; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_SUN_ECCENTRICITY[1]; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_SUN_ECCENTRICITY[0]; /* double: T to 1e-12 */
    return (float)total; /* float32: the number the distance formula multiplies */
}

/* C = nu - M, the equation of centre in degrees: the angle between the mean and
 * the true anomaly, up to +1.915 deg at perihelion and aphelion and 0 twice per
 * anomaly cycle.  Both the true longitude and the distance use it, and the
 * distance uses the sum M + C, so the anomaly arrives as a float32 argument from
 * the caller that already has it. */
static float sun_equation_of_centre(double t_centuries, float mean_anomaly_degrees) { /* double: T to 1e-12 */
    const float m_radians = angle_radians(mean_anomaly_degrees);

    double first_coefficient = SKY_SUN_CENTRE_FIRST_DEGREES[2]; /* double: T to 1e-12 */
    first_coefficient = first_coefficient * t_centuries + SKY_SUN_CENTRE_FIRST_DEGREES[1]; /* double: T to 1e-12 */
    first_coefficient = first_coefficient * t_centuries + SKY_SUN_CENTRE_FIRST_DEGREES[0]; /* double: T to 1e-12 */

    double second_coefficient = SKY_SUN_CENTRE_SECOND_DEGREES[1]; /* double: T to 1e-12 */
    second_coefficient = second_coefficient * t_centuries + SKY_SUN_CENTRE_SECOND_DEGREES[0]; /* double: T to 1e-12 */

    /* The three terms and their sum in float32, left to right as skymodel.sun._term
     * and ._total fold them: each coefficient is stored as float32 before it
     * multiplies its sine, and the sines come from the sky_ wrappers, which hand a
     * float32 argument to the same single-precision sine the console runs. */
    const float first = (float)first_coefficient * sky_sinf(m_radians);
    const float second = (float)second_coefficient * sky_sinf(SKY_SUN_ANOMALY_DOUBLE * m_radians);
    const float third = SKY_SUN_CENTRE_THIRD_DEGREES * sky_sinf(SKY_SUN_ANOMALY_TRIPLE * m_radians);

    return first + second + third;
}

/* Omega: the longitude of the Moon's ascending node in degrees, [0, 360), the
 * argument of the Sun's nutation term -- 1934.136 deg/century backwards, i.e. one
 * turn in 18.6 years. */
static float sun_lunar_node_longitude_degrees(double t_centuries) { /* double: T to 1e-12 */
    double total = SKY_SUN_NODE_LONGITUDE_DEGREES[1]; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_SUN_NODE_LONGITUDE_DEGREES[0]; /* double: the series value */
    return angle_degrees(total);
}

/* The signed degrees that turn the true longitude into the apparent one:
 * -(0.00569 + 0.00479 sin Omega), the constant of aberration plus the largest
 * nutation term.  Always negative -- the apparent Sun is ahead of the geometric
 * one in longitude -- with a magnitude of 0.0009 to 0.0105 deg over the node
 * cycle.  Both halves are float32 products and sums, as skymodel.sun writes them. */
static float sun_nutation_aberration_degrees(double t_centuries) {
    const float node_radians = angle_radians(sun_lunar_node_longitude_degrees(t_centuries));
    const float variable = (float)SKY_NUTATION_AMPLITUDE_DEGREES * sky_sinf(node_radians);

    return -(float)SKY_ABERRATION_CONSTANT_DEGREES - variable;
}

/* nu = M + C: angle past perihelion in the true orbit, which is what the distance
 * formula needs -- 0 at perihelion in early January, 180 at aphelion in early
 * July.  The sum is wrapped in double before the store, as _angle_degrees wraps it. */
static float sun_true_anomaly(double t_centuries) { /* double: T to 1e-12 */
    const float mean_anomaly = sun_mean_anomaly(t_centuries);

    return angle_degrees((double)mean_anomaly + (double)sun_equation_of_centre(t_centuries, mean_anomaly));
}

/* lambda = L0 + C: the true (geometric) ecliptic longitude of the mean equinox of
 * the date -- the place the Sun would be with no aberration and no nutation, and
 * therefore the longitude the model's geocentric Sun sits at. */
static float sun_true_longitude(double t_centuries) { /* double: T to 1e-12 */
    const float mean_anomaly = sun_mean_anomaly(t_centuries);
    const float mean_longitude = sun_mean_longitude(t_centuries);

    return angle_degrees((double)mean_longitude + (double)sun_equation_of_centre(t_centuries, mean_anomaly));
}

/* The apparent ecliptic longitude: the true longitude plus the nutation-aberration
 * correction, the longitude an observer actually sees and the one the twilight and
 * sunrise maths must use. */
static float sun_apparent_longitude(double t_centuries) { /* double: T to 1e-12 */
    return angle_degrees((double)sun_true_longitude(t_centuries)
                         + (double)sun_nutation_aberration_degrees(t_centuries));
}

/* The apparent orbit's radius vector in AU, the conic form a (1 - e^2) / (1 +
 * e cos nu) of the same ellipse as a (1 - e cos E) -- and, unlike the look-alike
 * a (1 - e cos C), one that reaches 0.9833 AU at perihelion and 1.0167 at aphelion
 * instead of sitting at perihelion all year.  Every product, sum and the final
 * division are float32, as skymodel.sun._term, ._total and precision.f32 do them. */
static float sun_distance(double t_centuries) { /* double: T to 1e-12 */
    const float eccentricity = sun_orbit_eccentricity(t_centuries);
    const float cos_anomaly = sky_cosf(angle_radians(sun_true_anomaly(t_centuries)));

    const float one_minus_eccentricity_squared = 1.0f - eccentricity * eccentricity;
    const float numerator = (float)SKY_SUN_SEMI_MAJOR_AXIS_AU * one_minus_eccentricity_squared;
    const float denominator = 1.0f + eccentricity * cos_anomaly;

    return numerator / denominator;
}

/* The ecliptic-frame unit vector of an ecliptic longitude: x toward the vernal
 * equinox, y 90 degrees along the ecliptic, z exactly 0.0 because a truncated
 * two-body ellipse lies in the ecliptic plane and the model has no solar latitude
 * to report (the real one is under 1 arcsec). */
static void ecliptic_unit_vector(float longitude_degrees, struct sky_vector *out_vector) {
    const float longitude_radians = angle_radians(longitude_degrees);

    out_vector->x = sky_cosf(longitude_radians);
    out_vector->y = sky_sinf(longitude_radians);
    out_vector->z = 0.0f;
}

/* ---------------------------------------------------------------------------
 * The three Sun entry points of src/sky/sky.h.
 * ------------------------------------------------------------------------- */

struct sky_radec sky_sun_apparent_position(const struct sky_time *time) {
    struct sky_radec out_radec;
    struct sky_vector ecliptic;

    /* The apparent longitude through coords.c's single ecliptic-to-equatorial
     * path, i.e. the mean obliquity of the date -- the same rotation every other
     * body in the library uses, so the Sun shares the frame the stars and planets
     * are drawn in. */
    ecliptic_unit_vector(sun_apparent_longitude(time->t_centuries), &ecliptic);
    sky_radec_from_vector(&ecliptic, time, &out_radec);

    return out_radec;
}

float sky_sun_distance_au(const struct sky_time *time) {
    return sun_distance(time->t_centuries);
}

float sky_sun_altitude(const struct sky_time *time, const struct sky_observer *observer) {
    const struct sky_radec apparent = sky_sun_apparent_position(time);
    struct sky_altaz altaz;

    /* The geometric (unrefracted) altitude of the apparent place -- the number the
     * twilight ladder in src/sky/twilight.c reads, and the one a sunrise search
     * must cross its -0.8333 deg limit with. */
    altaz = sky_altaz_from_equatorial(apparent.ra_hours, apparent.dec_degrees, time, observer);

    return altaz.altitude_degrees;
}
