/* src/sky/planets.c -- the eight planets from the committed Keplerian element
 * table, geometric (no light time, no aberration) place of date.
 *
 * The whole model is the one src/skymodel/planets.py documents: a straight-line
 * element table referred to the mean ecliptic and equinox of J2000, one Kepler
 * solve and one orbital-plane rotation per body per frame, a subtraction of the
 * Earth's own heliocentric vector for the geocentric place, the J2000 obliquity
 * turn into the J2000 equator, IAU 2006 precession to the equator of date, and
 * the coordinates layer's horizon conversion.  Every constant is transcribed,
 * never re-derived (docs/ACCURACY.md "The float32 / double porting contract").
 *
 * Scale policy, matching the Python module exactly:
 *   - T, the element lines value + rate * T, and the window bounds are double:
 *     a float32 T at 2050 costs 4e-8 centuries, which is 1e-5 degrees of mean
 *     longitude, so the once-per-body element read stays double and only the
 *     six elements it hands back become float.
 *   - the Kepler solve, the orbital-plane rotation, the geocentric subtraction,
 *     the equatorial turn and the horizon conversion are all float, and every
 *     sine, cosine, arctangent, arcsine and square root they use is a coords.c
 *     sky_ wrapper -- this file calls no libc trig of its own.
 *
 * Caller-valid input (src/sky/sky.h): the eight planet names for the public
 * entry points (the Earth row lives in the table only because every geocentric
 * place subtracts it), a finite frame, and an instant inside the fitted element
 * window.  The library does not validate its caller; the window, a positive
 * semi-major axis, a sub-unit eccentricity and the Kepler convergence are
 * internal invariants guarded by assert(), not errors this file reports.
 */

#include <assert.h>

#include "sky.h"

/* ---------------------------------------------------------------------------
 * Constants, transcribed from src/skymodel/planets.py: the same digits the
 * Python module writes, never recomputed or rounded here.
 * ------------------------------------------------------------------------- */

/* The Sun's gravitational parameter as DE421 uses it (AU^3/day^2), the mean
 * motion sqrt(MU / a^3) of the heliocentric velocity comes from. */
#define SKY_PLANET_MU_SUN_AU3_PER_DAY2 0.00029591220828572624

/* Julian dates the fitted lines are valid between, inclusive (1900-01-01 to
 * 2050-01-01); past them the fitted lines are no longer the bodies. */
#define SKY_PLANET_ELEMENT_WINDOW_START_JD 2415020.5
#define SKY_PLANET_ELEMENT_WINDOW_END_JD 2469807.5

/* Newton's Kepler solve stops when |E - e sin E - M| falls under this many
 * radians, at most this many corrections for every eccentricity in the table. */
#define SKY_PLANET_KEPLER_CONVERGENCE_RADIANS 1e-6f
#define SKY_PLANET_KEPLER_MAX_ITERATIONS 10

/* The mean obliquity of the ecliptic at J2000 the element table's frame was cut
 * with; the ecliptic-to-equatorial turn uses this constant, not the obliquity
 * of the date (src/skymodel/coordinates.OBLIQUITY_AT_J2000_DEGREES). */
#define SKY_PLANET_OBLIQUITY_AT_J2000_DEGREES 23.439291

/* Right ascension turns into degrees at 15 degrees per hour. */
#define SKY_PLANET_DEGREES_PER_HOUR 15.0f

/* Bodies in the element table, in src/skymodel/planets.BODY_NAMES order.  The
 * Earth is present because every geocentric place is a subtraction of its own
 * heliocentric vector; the eight public planet names are this list without it. */
#define SKY_PLANET_BODY_COUNT 9
static const char *const BODY_NAMES[SKY_PLANET_BODY_COUNT] = {
    "mercury", "venus", "earth", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto"
};

/* The six element slots of every row, in src/skymodel/planets.ELEMENT_ORDER. */
#define SKY_PLANET_ELEMENT_COUNT 6
#define SKY_PLANET_SEMI_MAJOR_AXIS 0
#define SKY_PLANET_ECCENTRICITY 1
#define SKY_PLANET_INCLINATION 2
#define SKY_PLANET_MEAN_LONGITUDE 3
#define SKY_PLANET_LONGITUDE_OF_PERIHELION 4
#define SKY_PLANET_LONGITUDE_OF_NODE 5

/* The fitted heliocentric ecliptic elements (value at J2000, rate per Julian
 * century), rows in BODY_NAMES order, slots in ELEMENT_ORDER.  Transcribed from
 * KEPLERIAN_ELEMENTS in src/skymodel/planets.py verbatim. */
static const double SKY_PLANET_ELEMENTS[SKY_PLANET_BODY_COUNT][SKY_PLANET_ELEMENT_COUNT][2] = { /* double: value + rate * T at T to 1e-12 */
    { /* mercury */
      {0.3870983712730707, 5.104530623247079e-09},
      {0.20563183600831983, 2.0434670720561815e-05},
      {7.004977778156523, -0.0059514094860876705},
      {252.2508837506466, 149472.67466227623},
      {77.4560938409426, 0.15881153082801283},
      {48.330891360438464, -0.12537795845918784}},
    { /* venus */
      {0.7233315812945533, 1.0686633681597816e-08},
      {0.006771889110340172, -4.7922570738655765e-05},
      {3.3946495266994736, -0.0008399475695483056},
      {181.98001898365328, 58517.8170462006},
      {131.56534225613277, 0.005585115540458718},
      {76.68001036154583, -0.2780547795949672}},
    { /* earth */
      {1.000004896554371, -3.810900655740083e-07},
      {0.0167152584298554, -4.316191406686366e-05},
      {0.0041741720685646265, -0.006035953381410252},
      {100.46425027841178, 35999.37163029628},
      {102.93742725396754, 0.32162382458825245},
      {229.48724033791495, -11079.76880601605}},
    { /* mars */
      {1.5236797492516954, 3.611826464432356e-07},
      {0.09339976834636228, 9.078395080949827e-05},
      {1.8497146970707181, -0.008141710369614879},
      {355.446499329435, 19140.30151169809},
      {336.0587068234489, 0.4431710289553445},
      {49.55843698541858, -0.2944718119807792}},
    { /* jupiter */
      {5.2078641287793195, 2.7461647411062135e-05},
      {0.04838433120426653, -6.966414646758347e-05},
      {1.3042500323620418, -0.001990202996230702},
      {34.39566862701304, 3034.6978360628955},
      {14.744119268593522, 0.295797507929833},
      {100.47828203702292, 0.20786003008285012}},
    { /* saturn */
      {9.554556971927365, -0.001558743786046062},
      {0.05409292489316186, -0.00021320660913368164},
      {2.4865323882342736, 0.0023590178335538745},
      {49.9800597225892, 1222.6303697933527},
      {92.62351807127192, -0.14592786339554512},
      {113.659883098052, -0.29553387040208406}},
    { /* uranus */
      {19.217217407715285, -0.002520824687974338},
      {0.04728549250484803, 0.000601540667201552},
      {0.7725969242282095, -0.002415032925502878},
      {313.23929702876205, 428.4624153186937},
      {170.59503415083654, -0.6914111418018921},
      {74.00910720060776, 0.012612128108041859}},
    { /* neptune */
      {30.11833533148627, 0.0134244053025087},
      {0.00923649758577609, 0.0009715694341807528},
      {1.7700468654546577, 0.0002716902102986108},
      {304.8796045306096, 218.48446911600573},
      {41.98560677276356, -10.024319682342535},
      {131.78499749882792, -0.006259084738166453}},
    { /* pluto */
      {39.56388535213736, 0.029421686702141292},
      {0.24977062335986205, 0.00096439866728112},
      {17.14036255032948, -0.0025258865126771357},
      {238.92895701190307, 145.2030151711032},
      {224.1624483742001, 0.46992783713622455},
      {110.30644553451822, -0.003353223235212781}},
};

/* ---------------------------------------------------------------------------
 * Internal helpers.
 * ------------------------------------------------------------------------- */

/* Index of *name* in BODY_NAMES; the caller range guarantees a hit, so a miss
 * is a programming error in this file rather than a caller error. */
static int body_row(const char *name) {
    for (int index = 0; index < SKY_PLANET_BODY_COUNT; ++index) {
        const char *a = BODY_NAMES[index];
        const char *b = name;
        while (*a != '\0' && *b != '\0' && *a == *b) {
            ++a;
            ++b;
        }
        if (*a == '\0' && *b == '\0') {
            return index;
        }
    }
    assert(0 && "body_row: name is not one of BODY_NAMES");
    return 0;
}

/* The six elements of *row* at time->t_centuries, in ELEMENT_ORDER.  The line
 * value + rate * T is double (T to 1e-12), the angles come back wrapped into
 * [0, 360) and every element is returned as a float. */
static void sky_elements_at(int row, const struct sky_time *time, float *out_elements) {
    const double jd = time->jd;              /* double: JD spacing at 2.4e6 */
    const double t_centuries = time->t_centuries; /* double: T to 1e-12 */

    /* Internal invariant: the fitted lines are only the bodies inside the
     * window they were fitted to; an instant outside it is undefined caller
     * input, guarded rather than silently extrapolated. */
    assert(jd >= SKY_PLANET_ELEMENT_WINDOW_START_JD && jd <= SKY_PLANET_ELEMENT_WINDOW_END_JD);

    const double semi_major_axis = /* double: value + rate * T at T to 1e-12 */
        SKY_PLANET_ELEMENTS[row][SKY_PLANET_SEMI_MAJOR_AXIS][0]
        + SKY_PLANET_ELEMENTS[row][SKY_PLANET_SEMI_MAJOR_AXIS][1] * t_centuries;
    const double eccentricity = /* double: value + rate * T at T to 1e-12 */
        SKY_PLANET_ELEMENTS[row][SKY_PLANET_ECCENTRICITY][0]
        + SKY_PLANET_ELEMENTS[row][SKY_PLANET_ECCENTRICITY][1] * t_centuries;

    /* Internal invariant: inside the window every fitted line stays a physical
     * ellipse (a > 0 and 0 <= e < 1), as the fit that produced it guarantees. */
    assert(semi_major_axis > 0.0);
    assert(eccentricity >= 0.0 && eccentricity < 1.0);

    out_elements[SKY_PLANET_SEMI_MAJOR_AXIS] = (float)semi_major_axis;
    out_elements[SKY_PLANET_ECCENTRICITY] = (float)eccentricity;
    for (int slot = SKY_PLANET_INCLINATION; slot < SKY_PLANET_ELEMENT_COUNT; ++slot) {
        const double degrees = /* double: value + rate * T at T to 1e-12 */
            SKY_PLANET_ELEMENTS[row][slot][0] + SKY_PLANET_ELEMENTS[row][slot][1] * t_centuries;
        out_elements[slot] = skytime_normalize_deg((float)degrees);
    }
}

/* Newton's solve of E - e sin E = M in float, from the Meeus start
 * E0 = M + e sin M.  The convergence bound and the iteration cap are internal
 * invariants asserted after the loop, not caller-facing pass/fail criteria. */
static float sky_kepler_eccentric_anomaly(float mean_anomaly_radians, float eccentricity) {
    const float bound = SKY_PLANET_KEPLER_CONVERGENCE_RADIANS;
    float anomaly = mean_anomaly_radians + eccentricity * sky_sinf(mean_anomaly_radians);
    int iterations = 0;
    float residual = anomaly - eccentricity * sky_sinf(anomaly) - mean_anomaly_radians;

    while (iterations < SKY_PLANET_KEPLER_MAX_ITERATIONS
           && (residual >= bound || residual <= -bound)) {
        const float derivative = 1.0f - eccentricity * sky_cosf(anomaly);
        anomaly -= residual / derivative;
        ++iterations;
        residual = anomaly - eccentricity * sky_sinf(anomaly) - mean_anomaly_radians;
    }

    /* Internal invariants: the table's eccentricities (max Pluto 0.2498) reach
     * the bound well inside the cap, so a cap exhaustion or a still-open
     * residual is a broken table, not a slow instant. */
    assert(iterations < SKY_PLANET_KEPLER_MAX_ITERATIONS);
    assert(residual < bound && residual > -bound);
    return anomaly;
}

/* Heliocentric ecliptic position (AU) and velocity (AU/day) of *name* at *time*,
 * in the mean ecliptic and equinox of J2000 the table is referred to.  No light
 * time is applied: this is where the body is, which is what a subtraction of the
 * Earth needs. */
static void heliocentric_state(int row, const struct sky_time *time, struct sky_state *out_state) {
    float elements[SKY_PLANET_ELEMENT_COUNT];
    sky_elements_at(row, time, elements);

    const float semi_major_axis = elements[SKY_PLANET_SEMI_MAJOR_AXIS];
    const float eccentricity = elements[SKY_PLANET_ECCENTRICITY];
    const float inclination = elements[SKY_PLANET_INCLINATION];
    const float mean_longitude = elements[SKY_PLANET_MEAN_LONGITUDE];
    const float perihelion = elements[SKY_PLANET_LONGITUDE_OF_PERIHELION];
    const float node = elements[SKY_PLANET_LONGITUDE_OF_NODE];

    const float mean_anomaly = sky_deg_to_rad(skytime_normalize_deg(mean_longitude - perihelion));
    const float anomaly = sky_kepler_eccentric_anomaly(mean_anomaly, eccentricity);
    const float sin_anomaly = sky_sinf(anomaly);
    const float cos_anomaly = sky_cosf(anomaly);

    const float semi_latus_rectum = semi_major_axis * sky_sqrtf(1.0f - eccentricity * eccentricity);
    const float x_plane = semi_major_axis * (cos_anomaly - eccentricity);
    const float y_plane = semi_latus_rectum * sin_anomaly;

    const float mean_motion = sky_sqrtf(
        (float)SKY_PLANET_MU_SUN_AU3_PER_DAY2 / (semi_major_axis * semi_major_axis * semi_major_axis));
    const float anomaly_rate = mean_motion / (1.0f - eccentricity * cos_anomaly);
    const float x_dot = -(semi_major_axis * sin_anomaly * anomaly_rate);
    const float y_dot = semi_latus_rectum * cos_anomaly * anomaly_rate;

    /* R3(node) R1(inclination) R3(argument of perihelion), expanded into the
     * ecliptic-frame form that maps the orbital-plane pair (X, Y) to (x, y, z),
     * exactly as skymodel.planets._orbital_rotation writes it. */
    const float argument = sky_deg_to_rad(skytime_normalize_deg(perihelion - node));
    const float node_radians = sky_deg_to_rad(node);
    const float inclination_radians = sky_deg_to_rad(inclination);
    const float cos_argument = sky_cosf(argument);
    const float sin_argument = sky_sinf(argument);
    const float cos_node = sky_cosf(node_radians);
    const float sin_node = sky_sinf(node_radians);
    const float cos_inclination = sky_cosf(inclination_radians);
    const float sin_inclination = sky_sinf(inclination_radians);

    const float row_x_0 = cos_argument * cos_node - sin_argument * sin_node * cos_inclination;
    const float row_x_1 = -(sin_argument * cos_node) - cos_argument * sin_node * cos_inclination;
    const float row_y_0 = cos_argument * sin_node + sin_argument * cos_node * cos_inclination;
    const float row_y_1 = -(sin_argument * sin_node) + cos_argument * cos_node * cos_inclination;
    const float row_z_0 = sin_argument * sin_inclination;
    const float row_z_1 = cos_argument * sin_inclination;

    out_state->x_au = row_x_0 * x_plane + row_x_1 * y_plane;
    out_state->y_au = row_y_0 * x_plane + row_y_1 * y_plane;
    out_state->z_au = row_z_0 * x_plane + row_z_1 * y_plane;
    out_state->vx_au_per_day = row_x_0 * x_dot + row_x_1 * y_dot;
    out_state->vy_au_per_day = row_y_0 * x_dot + row_y_1 * y_dot;
    out_state->vz_au_per_day = row_z_0 * x_dot + row_z_1 * y_dot;
    out_state->distance_au = sky_sqrtf(out_state->x_au * out_state->x_au
                                       + out_state->y_au * out_state->y_au
                                       + out_state->z_au * out_state->z_au);
}

/* *name* relative to the Earth, in the J2000 ecliptic frame: its heliocentric
 * vector minus the Earth's own, both from the same table at the same instant. */
static void geocentric_state(const char *name, const struct sky_time *time,
                             struct sky_geocentric *out_state) {
    struct sky_state target;
    struct sky_state origin;
    heliocentric_state(body_row(name), time, &target);
    heliocentric_state(body_row("earth"), time, &origin);

    out_state->x_au = target.x_au - origin.x_au;
    out_state->y_au = target.y_au - origin.y_au;
    out_state->z_au = target.z_au - origin.z_au;
    out_state->distance_au = sky_sqrtf(out_state->x_au * out_state->x_au
                                       + out_state->y_au * out_state->y_au
                                       + out_state->z_au * out_state->z_au);
}

/* Geocentric RA/Dec of date: scale the ecliptic vector to a unit direction, turn
 * it from the J2000 ecliptic into the J2000 equator through the constant the
 * table was cut with, read (ra, dec) off it, and precess it to the date. */
static struct sky_radec geocentric_radec(const char *name, const struct sky_time *time) {
    struct sky_geocentric state;
    struct sky_radec of_date;
    geocentric_state(name, time, &state);

    const float inverse_distance = 1.0f / state.distance_au;
    const float x = state.x_au * inverse_distance;
    const float y = state.y_au * inverse_distance;
    const float z = state.z_au * inverse_distance;

    const float obliquity_radians = sky_deg_to_rad(SKY_PLANET_OBLIQUITY_AT_J2000_DEGREES);
    const float sin_obliquity = sky_sinf(obliquity_radians);
    const float cos_obliquity = sky_cosf(obliquity_radians);
    const float y_equatorial = y * cos_obliquity - z * sin_obliquity;
    const float z_equatorial = y * sin_obliquity + z * cos_obliquity;

    float unit_z = z_equatorial;
    if (unit_z > 1.0f) {
        unit_z = 1.0f;
    } else if (unit_z < -1.0f) {
        unit_z = -1.0f;
    }

    const float ra_hours = skytime_normalize_hours(
        sky_rad_to_deg(sky_atan2f(y_equatorial, x)) / SKY_PLANET_DEGREES_PER_HOUR);
    const float dec_degrees = sky_rad_to_deg(sky_asinf(unit_z));

    sky_precess(ra_hours, dec_degrees, time, &of_date);
    return of_date;
}

/* ---------------------------------------------------------------------------
 * Public entry points (declared in src/sky/sky.h).
 * ------------------------------------------------------------------------- */

void sky_heliocentric_state_vector(const char *name, const struct sky_time *time,
                                   struct sky_state *out_state) {
    heliocentric_state(body_row(name), time, out_state);
}

void sky_geocentric_state_vector(const char *name, const struct sky_time *time,
                                 struct sky_geocentric *out_state) {
    geocentric_state(name, time, out_state);
}

struct sky_radec sky_planet_geocentric_radec(const char *name, const struct sky_time *time) {
    return geocentric_radec(name, time);
}

struct sky_altaz sky_planet_altaz(const char *name, const struct sky_time *time,
                                  const struct sky_observer *observer) {
    const struct sky_radec place = geocentric_radec(name, time);
    return sky_altaz_from_equatorial(place.ra_hours, place.dec_degrees, time, observer);
}
