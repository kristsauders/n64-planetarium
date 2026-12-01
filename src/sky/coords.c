/* src/sky/coords.c -- the frame spine, and the only place the library calls libc trig.
 *
 * The call graph is the one src/skymodel/coordinates.py documents, transcribed
 * call for call:
 *
 *     (ra, dec) --unit_vector--> ICRS unit vector
 *                     |            precession_matrix(T) . v
 *                     v            v
 *                 precess  ----->  equatorial-of-date vector --radec_from_
 *                                     |                      equatorial_vector
 *                    altaz_from_equatorial                   |
 *                                     v                      v
 *                          altitude, azimuth          (ra, dec) of date
 *
 * Scale policy (docs/ACCURACY.md "The float32 / double porting contract"):
 * every angle, unit-vector component, right ascension, declination, altitude and
 * azimuth produced here is a float, and it comes out of the sky_ wrappers at the
 * bottom of this file -- which are the library's only sinf/cosf/atan2f/asinf/
 * sqrtf calls, so no other translation unit in src/sky/ needs libc trig.
 * double appears in exactly one role in this file: the Julian centuries T the
 * three precession-rate series are evaluated in, whose 1e-12-level terms a
 * float32 T at T = 0.5 would destroy (7 arcsec of error of its own, against the
 * 18 arcsec the star band allows in total).  Each such declaration says so.
 * The rotation angles those series produce are float again: the largest matrix
 * entry at T = 0.5 differs from the identity by 1.2e-2, which float32 resolves
 * to 4e-4 arcsec.
 *
 * Rounding order is the Python module's, term by term and sum by sum
 * (skymodel.coordinates._term and ._total multiply and add left to right in
 * float32), so this file's unrolled rows agree with the committed vectors by
 * construction rather than by tolerance.  Multiplication is left-associative in
 * C exactly as _term folds it, and negating a product is exact in IEEE-754, so
 * -_term(a, b) and (-a) * b are the same float.
 *
 * No site data lives here: latitude arrives through the observer pointer, and
 * its sine and cosine through src/sky/observer.c's sky_observer_horizon_basis.
 * No allocation happens here: the 3x3 matrix and the vector intermediates are
 * stack locals of the caller's own frame.
 */

#include <math.h>

#include "sky.h"

/* ---------------------------------------------------------------------------
 * Constants, transcribed from src/skymodel/coordinates.py: the same digits the
 * Python module writes, never recomputed or rounded here.  They are macros so
 * that a scalar the module only mentions is still transcribed (DEGREES_PER_HOUR
 * documents the hour/degree ratio the module uses) without an unused-constant
 * warning.
 * ------------------------------------------------------------------------- */

/* Right ascension turns into degrees at 15 degrees per hour. */
#define SKY_DEGREES_PER_HOUR 15.0

#define SKY_ARCSEC_PER_DEGREE 3600.0

/* One arcsecond in radians, derived the way the Python module derives it --
 * pi / (180 * 3600) -- so the precession angles are converted with the same
 * double constant skymodel.coordinates.ARCSEC_TO_RADIANS is. */
#define SKY_PI 3.14159265358979323846
#define SKY_ARCSEC_TO_RADIANS (SKY_PI / (180.0 * SKY_ARCSEC_PER_DEGREE))

/* The float32 degree/radian factors the wrappers below convert with; these are
 * the float32 nearest values of 180/pi and pi/180, i.e. precision.F32_DEG_PER_RAD
 * and precision.F32_RAD_PER_DEG. */
#define SKY_DEGREES_PER_RADIAN 57.2957795130823208768f
#define SKY_RADIANS_PER_DEGREE 0.01745329251994329577f

/* Mean obliquity of the ecliptic at J2000.0 (23d26'21.448") and its rate, the
 * pair skymodel.coordinates writes for the truncated Meeus series. */
#define SKY_OBLIQUITY_AT_J2000_DEGREES 23.439291
#define SKY_OBLIQUITY_RATE_DEGREES_PER_CENTURY -0.0130042

/* IAU 2006 general precession (Capitaine et al. 2003, eqs. 4, 37, 39) in the
 * four-angle factorization skymodel.coordinates transcribes from Skyfield 1.49's
 * precessionlib: psi_A (accumulated precession in right ascension), omega_A
 * (accumulated motion of the equinox about the mean equator, whose constant term
 * is the J2000 obliquity eps0 = 84381.406" seen as an arcsec angle) and chi_A.
 * The coefficients are indexed the way the Python tuples are: c0 is the term
 * multiplied by T, c4 the smallest. */
#define SKY_PRECESSION_EPS0_ARCSEC 84381.406
#define SKY_PRECESSION_PSI_A_C0 5038.481507
#define SKY_PRECESSION_PSI_A_C1 -1.0790069
#define SKY_PRECESSION_PSI_A_C2 -0.00114045
#define SKY_PRECESSION_PSI_A_C3 0.000132851
#define SKY_PRECESSION_PSI_A_C4 -0.0000000951
#define SKY_PRECESSION_OMEGA_A_C0 -0.025754
#define SKY_PRECESSION_OMEGA_A_C1 0.0512623
#define SKY_PRECESSION_OMEGA_A_C2 -0.00772503
#define SKY_PRECESSION_OMEGA_A_C3 -0.000000467
#define SKY_PRECESSION_OMEGA_A_C4 0.0000003337
#define SKY_PRECESSION_CHI_A_C0 10.556403
#define SKY_PRECESSION_CHI_A_C1 -2.3814292
#define SKY_PRECESSION_CHI_A_C2 -0.00121197
#define SKY_PRECESSION_CHI_A_C3 0.000170663
#define SKY_PRECESSION_CHI_A_C4 -0.0000000560

/* ---------------------------------------------------------------------------
 * Internal helpers.
 * ------------------------------------------------------------------------- */

/* psi_A, omega_A and chi_A in arcseconds, by Horner from the smallest
 * coefficient exactly as skymodel.coordinates._rotation_arcseconds does it: the
 * series are T * (c0 + T * (c1 + ...)), so every angle is exactly 0 at T = 0 and
 * precession_matrix is the identity at the epoch rather than a rotation by the
 * J2000 obliquity. */
static double psi_a_arcseconds(double t_centuries) { /* double: T to 1e-12 */
    double total = SKY_PRECESSION_PSI_A_C4; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_PRECESSION_PSI_A_C3;
    total = total * t_centuries + SKY_PRECESSION_PSI_A_C2;
    total = total * t_centuries + SKY_PRECESSION_PSI_A_C1;
    total = total * t_centuries + SKY_PRECESSION_PSI_A_C0;
    return total * t_centuries;
}

static double omega_a_arcseconds(double t_centuries) { /* double: T to 1e-12 */
    double total = SKY_PRECESSION_OMEGA_A_C4; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_PRECESSION_OMEGA_A_C3;
    total = total * t_centuries + SKY_PRECESSION_OMEGA_A_C2;
    total = total * t_centuries + SKY_PRECESSION_OMEGA_A_C1;
    total = total * t_centuries + SKY_PRECESSION_OMEGA_A_C0;
    return total * t_centuries;
}

static double chi_a_arcseconds(double t_centuries) { /* double: T to 1e-12 */
    double total = SKY_PRECESSION_CHI_A_C4; /* double: T to 1e-12 */
    total = total * t_centuries + SKY_PRECESSION_CHI_A_C3;
    total = total * t_centuries + SKY_PRECESSION_CHI_A_C2;
    total = total * t_centuries + SKY_PRECESSION_CHI_A_C1;
    total = total * t_centuries + SKY_PRECESSION_CHI_A_C0;
    return total * t_centuries;
}

/* (ra_hours, dec_degrees) as radians, the pair every angle in this file starts
 * from; RA is wrapped into [0, 24) hours first, as the Python module does, so a
 * caller that hands in 24.5h gets the direction it meant. */
static float ra_hours_to_radians(float ra_hours) {
    return sky_deg_to_rad(skytime_normalize_hours(ra_hours) * SKY_DEGREES_PER_HOUR);
}

/* The RA/Dec of an equatorial-frame unit vector.
 *
 * Declination is atan2(z, hypot(x, y)) rather than asin(z), exactly as
 * skymodel.coordinates._radec_from_equatorial_vector writes it: asin flattens
 * near the poles, where it loses half its significant digits, and this form
 * cannot leave [-90, +90] because the hypotenuse is never outside the vector
 * length.  The RA wrap is time.c's float wrap, applied to degrees before the
 * division into hours. */
static void radec_from_equatorial_vector(float x, float y, float z, struct sky_radec *out_radec) {
    const float horizontal = sky_sqrtf(x * x + y * y);
    const float dec_radians = sky_atan2f(z, horizontal);
    const float ra_degrees = sky_rad_to_deg(sky_atan2f(y, x));

    const float ra_hours_wrapped = skytime_normalize_deg(ra_degrees) / (float)SKY_DEGREES_PER_HOUR;

    out_radec->ra_hours = skytime_normalize_hours(ra_hours_wrapped);
    out_radec->dec_degrees = sky_rad_to_deg(dec_radians);
}

/* matrix . vector with each product and each sum in float32, left to right, as
 * skymodel.coordinates._rotate does it.  Unrolled: no temporaries beyond the
 * three floats it has to return, and no allocation. */
static void rotate_vector(const float matrix[3][3], const struct sky_vector *vector,
                          struct sky_vector *out_vector) {
    out_vector->x = matrix[0][0] * vector->x + matrix[0][1] * vector->y
                  + matrix[0][2] * vector->z;
    out_vector->y = matrix[1][0] * vector->x + matrix[1][1] * vector->y
                  + matrix[1][2] * vector->z;
    out_vector->z = matrix[2][0] * vector->x + matrix[2][1] * vector->y
                  + matrix[2][2] * vector->z;
}

/* ---------------------------------------------------------------------------
 * Unit vectors and RA/Dec.
 * ------------------------------------------------------------------------- */

void sky_unit_vector(float ra_hours, float dec_degrees, struct sky_vector *out_vector) {
    const float ra_radians = ra_hours_to_radians(ra_hours);
    const float dec_radians = sky_deg_to_rad(dec_degrees);
    const float cos_dec = sky_cosf(dec_radians);

    out_vector->x = cos_dec * sky_cosf(ra_radians);
    out_vector->y = cos_dec * sky_sinf(ra_radians);
    out_vector->z = sky_sinf(dec_radians);
}

/* ---------------------------------------------------------------------------
 * Precession: ICRS/J2000 -> mean equator and equinox of date.
 * ------------------------------------------------------------------------- */

void sky_precession_matrix(const struct sky_time *time, float matrix[3][3]) {
    const double t_centuries = time->t_centuries; /* double: T to 1e-12 */

    const float eps0_radians = (float)(SKY_PRECESSION_EPS0_ARCSEC * SKY_ARCSEC_TO_RADIANS);
    const float psi_radians = (float)(psi_a_arcseconds(t_centuries) * SKY_ARCSEC_TO_RADIANS);
    const double omega_arcseconds = /* double: T to 1e-12 */
        SKY_PRECESSION_EPS0_ARCSEC + omega_a_arcseconds(t_centuries);
    const float omega_radians = /* float: the rotation angle the series produce */
        (float)((omega_arcseconds) * SKY_ARCSEC_TO_RADIANS);
    const float chi_radians = (float)(chi_a_arcseconds(t_centuries) * SKY_ARCSEC_TO_RADIANS);

    /* The four Capitaine rotations, in the Python module's order: Rz(chi) Rx(-eps0)
     * ... written out as the single 3x3 product that module returns, with the
     * J2000 obliquity as the a-row and psi/omega/chi as b/c/d. */
    const float sa = sky_sinf(eps0_radians);
    const float ca = sky_cosf(eps0_radians);
    const float sb = sky_sinf(-psi_radians);
    const float cb = sky_cosf(-psi_radians);
    const float sc = sky_sinf(-omega_radians);
    const float cc = sky_cosf(-omega_radians);
    const float sd = sky_sinf(chi_radians);
    const float cd = sky_cosf(chi_radians);

    matrix[0][0] = cd * cb - sb * sd * cc;
    matrix[0][1] = cd * sb * ca + sd * cc * cb * ca - sa * sd * sc;
    matrix[0][2] = cd * sb * sa + sd * cc * cb * sa + ca * sd * sc;

    matrix[1][0] = -sd * cb - sb * cd * cc;
    matrix[1][1] = -sd * sb * ca + cd * cc * cb * ca - sa * cd * sc;
    matrix[1][2] = -sd * sb * sa + cd * cc * cb * sa + ca * cd * sc;

    matrix[2][0] = sb * sc;
    matrix[2][1] = -sc * cb * ca - sa * cc;
    matrix[2][2] = -sc * cb * sa + cc * ca;
}

void sky_precess(float ra_hours, float dec_degrees, const struct sky_time *time,
                 struct sky_radec *out_radec) {
    float matrix[3][3];
    struct sky_vector vector;
    struct sky_vector rotated;

    sky_unit_vector(ra_hours, dec_degrees, &vector);
    sky_precession_matrix(time, matrix);
    rotate_vector(matrix, &vector, &rotated);
    radec_from_equatorial_vector(rotated.x, rotated.y, rotated.z, out_radec);
}

/* ---------------------------------------------------------------------------
 * Equatorial of date -> horizon.
 * ------------------------------------------------------------------------- */

struct sky_altaz sky_altaz_from_equatorial(float ra_hours, float dec_degrees,
                                           const struct sky_time *time,
                                           const struct sky_observer *observer) {
    struct sky_horizon_basis basis;
    struct sky_altaz out_altaz;

    /* The site trig comes from the observer layer, so this file holds no
     * latitude of its own; the hour angle comes from the frame's local sidereal
     * time, which is already the east-positive longitude's LST. */
    sky_observer_horizon_basis(observer, &basis);

    const float hour_angle_degrees =
        skytime_normalize_deg((time->lst_hours - ra_hours) * SKY_DEGREES_PER_HOUR);
    const float hour_angle_radians = sky_deg_to_rad(hour_angle_degrees);
    const float dec_radians = sky_deg_to_rad(dec_degrees);
    const float sin_dec = sky_sinf(dec_radians);
    const float cos_dec = sky_cosf(dec_radians);
    const float sin_hour = sky_sinf(hour_angle_radians);
    const float cos_hour = sky_cosf(hour_angle_radians);

    const float up = basis.sin_latitude * sin_dec + basis.cos_latitude * cos_dec * cos_hour;
    const float east = -(cos_dec * sin_hour);
    const float north = sin_dec * basis.cos_latitude - cos_dec * cos_hour * basis.sin_latitude;

    /* atan2 of the same (vertical, horizontal-plane) pair for both angles keeps
     * every quadrant right for every hour angle: altitude is atan2(up, |horizon
     * projection|), which cannot leave [-90, +90], and azimuth is atan2(east,
     * north), i.e. measured north through east -- 0 at north, 90 at east, 180 at
     * south -- the convention Skyfield's altaz() and the renderer's camera yaw
     * use.  Azimuth is wrapped into [0, 360). */
    const float horizon = sky_sqrtf(east * east + north * north);

    out_altaz.altitude_degrees = sky_rad_to_deg(sky_atan2f(up, horizon));
    out_altaz.azimuth_degrees =
        skytime_normalize_deg(sky_rad_to_deg(sky_atan2f(east, north)));
    return out_altaz;
}

/* ---------------------------------------------------------------------------
 * Obliquity and the single ecliptic -> equatorial path.
 * ------------------------------------------------------------------------- */

float sky_mean_obliquity_degrees(const struct sky_time *time) {
    const double degrees = SKY_OBLIQUITY_AT_J2000_DEGREES /* double: T to 1e-12 */
                         + SKY_OBLIQUITY_RATE_DEGREES_PER_CENTURY * time->t_centuries;
    return (float)degrees; /* float32: the angle every body rotation uses */
}

void sky_radec_from_vector(const struct sky_vector *vector, const struct sky_time *time,
                           struct sky_radec *out_radec) {
    const float obliquity_radians = sky_deg_to_rad(sky_mean_obliquity_degrees(time));
    const float sin_eps = sky_sinf(obliquity_radians);
    const float cos_eps = sky_cosf(obliquity_radians);

    /* Rotation about the x axis -- the equinox line the ecliptic and the equator
     * share -- through the mean obliquity of the date: the ecliptic pole goes to
     * dec 90 - eps at RA 18h, the equinox stays at RA 0h Dec 0. */
    const float y_equatorial = vector->y * cos_eps - vector->z * sin_eps;
    const float z_equatorial = vector->y * sin_eps + vector->z * cos_eps;

    radec_from_equatorial_vector(vector->x, y_equatorial, z_equatorial, out_radec);
}

/* ---------------------------------------------------------------------------
 * The math wrappers: the library's only libc trig calls, one bare call per
 * return line here and nowhere else in src/sky/.
 * ------------------------------------------------------------------------- */

float sky_sinf(float radians) { return sinf(radians); }

float sky_cosf(float radians) { return cosf(radians); }

float sky_atan2f(float y, float x) { return atan2f(y, x); }

float sky_asinf(float value) { return asinf(value); }

float sky_sqrtf(float value) { return sqrtf(value); }

float sky_deg_to_rad(float degrees) { return degrees * SKY_RADIANS_PER_DEGREE; }

float sky_rad_to_deg(float radians) { return radians * SKY_DEGREES_PER_RADIAN; }
