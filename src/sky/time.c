/* src/sky/time.c -- the once-per-frame time layer.
 *
 * The call graph is the one src/skymodel/timeutils.py documents, transcribed
 * call for call:
 *
 *     skytime_jd_from_utc -> skytime_julian_centuries
 *                        \-> skytime_gmst_hours -> skytime_lst_hours
 *
 * Scale policy (docs/ACCURACY.md "The float32 / double porting contract"):
 * this file is the library's only double-taking layer.  A Julian date near
 * 2.4e6 has a float32 spacing of 0.25 days -- hours of error -- while a double
 * resolves 4.7e-10 days (40 microseconds) there, 25,000 times finer than the
 * one-second clock the app works with; T is of order 1e-3 and the time
 * polynomials need it at 1e-12; the GMST/LST sum adds a ~0.05-hour precession
 * term to a wrapped ~24-hour turn, so the wrap has to happen in double before
 * the result is handed to the float32 render math.  Every double declaration
 * below names which of those reasons it is, and GMST and LST are downcast to
 * float exactly at the store into struct sky_time, where the per-body layers
 * consume them.
 *
 * Scale policy of the input: the calendar date is read as UT1 (the model's
 * DUT1 = 0.0 policy), so no libc time function, no leap-second table and no
 * zone database is consulted -- which is also why this file includes no OS
 * header, only <math.h> for floor/fmod.
 *
 * The N64P-8 speed ladder and its clamped JD advance extend this layer with
 * pure arithmetic (the section before the once-per-frame build); they add no
 * second call path and no double of their own beyond the JD layer's.
 */

#include <math.h>

#include "sky.h"

/* ---------------------------------------------------------------------------
 * Constants, transcribed verbatim from src/skymodel/timeutils.py: written with
 * the same digits the Python module writes, never recomputed or rounded here.
 * They are macros rather than static const doubles so that the transcription
 * is complete (SIDEREAL_RATE documents the model's sidereal rate even though
 * nothing in this file multiplies by it) without an unused-constant warning.
 * ------------------------------------------------------------------------- */

/* Julian date of epoch J2000.0 = 2000-01-01 12:00:00 TT, which under the
 * DUT1 = 0.0 policy is also the JD of 2000-01-01 12:00:00 UTC. */
#define SKYTIME_J2000_JD 2451545.0

/* Length of a Julian century: T = (jd - SKYTIME_J2000_JD) / days. */
#define SKYTIME_JULIAN_CENTURY_DAYS 36525.0

/* JD of 0000-03-01 00:00:00, the March-based origin that makes the month
 * arithmetic in days_from_civil exact, with no January/February special case. */
#define SKYTIME_JD_AT_MARCH_ORIGIN 1721119.5

#define SKYTIME_SECONDS_PER_DAY 86400.0
#define SKYTIME_SECONDS_PER_HOUR 3600.0
#define SKYTIME_HOURS_PER_DAY 24.0

/* IAU 2000 Resolution B1.6: GMST advances this many times faster than UT1.
 * Kept as the model's stated rate; the sidereal-day length it implies
 * (86164.098 s) is documented in the Python module. */
#define SKYTIME_SIDEREAL_RATE 1.002737909350795982

/* Policy: UT1 - UTC is not modelled, so every JD is UT1 == UTC. */
#define SKYTIME_DUT1_SECONDS 0.0

/* IAU 2000 Resolution B1.8 (note): earth rotation angle in turns of rotation,
 * theta = 0.77905727328248144 + 1.00273781191135448 * UT1 days since J2000.0. */
#define SKYTIME_ERA_TURNS_AT_J2000 0.77905727328248144
#define SKYTIME_ERA_TURNS_PER_DAY 1.00273781191135448

/* IAU Circular 179 eq. (42), the precession-in-RA terms of mean sidereal time
 * in arcseconds of time as a polynomial in Julian centuries.  The negative
 * signs belong to the coefficients, so every Horner step adds. */
#define SKYTIME_PRECESSION_ARCSEC_CONST 0.014506
#define SKYTIME_PRECESSION_ARCSEC_LINEAR 4612.156534
#define SKYTIME_PRECESSION_ARCSEC_QUAD 1.3915817
#define SKYTIME_PRECESSION_ARCSEC_CUBIC -0.00000044
#define SKYTIME_PRECESSION_ARCSEC_QUARTIC -0.000029956
#define SKYTIME_PRECESSION_ARCSEC_QUINTIC -0.0000000368

/* Arcseconds of time per hour: 15 degrees/hour * 3600 arcseconds/degree. */
#define SKYTIME_ARCSEC_PER_HOUR 54000.0

/* ---------------------------------------------------------------------------
 * Internal helpers.
 * ------------------------------------------------------------------------- */

/* Days from 0000-03-01 to year-month-day in the proleptic Gregorian calendar:
 * Howard Hinnant's days_from_civil with the -719468 (days to 1970-01-01)
 * dropped, exactly as src/skymodel/timeutils.py's _days_from_civil.  The
 * era step is the C-integer form of Python's floor division, which is what
 * keeps year_of_era in [0, 399] for a negative March-year too. */
static long days_from_civil(int year, int month, int day) {
    int march_year = (month <= 2) ? year - 1 : year;
    int era = (march_year >= 0) ? march_year / 400 : (march_year - 399) / 400;
    int year_of_era = march_year - era * 400; /* [0, 399] */
    int month_of_march = (month > 2) ? month - 3 : month + 9; /* [0, 11] */
    int day_of_year = (153 * month_of_march + 2) / 5 + day - 1; /* [0, 365] */
    int day_of_era =
        year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    return (long)era * 146097L + (long)day_of_era;
}

/* Wrap a number of turns into [0, 1).  Stays double: at 1950 the turn count
 * reaching this wrap is 9.1e4 turns, and the wrap of a float32 that big would
 * lose the 1e-5 hours (36 ms) the committed GMST band is. */
static double wrap_turns(double turns) { /* double: 9.1e4 turns wrapped at 1e-5 hours */
    return turns - floor(turns);
}

/* Wrap hours into [0, 24).  Stays double: the same 24-hour turn wrap that hands
 * GMST and LST to the float32 layers, done before the downcast. */
static double wrap_hours(double hours) { /* double: wrap before the GMST/LST downcast */
    double wrapped = fmod(hours, SKYTIME_HOURS_PER_DAY); /* double: wrap before the GMST/LST downcast */
    if (wrapped < 0.0) {
        wrapped += SKYTIME_HOURS_PER_DAY;
    }
    return wrapped;
}

/* Precession-in-RA terms of mean sidereal time in arcseconds, IAU Circular 179
 * eq. (42), by Horner from the smallest coefficient as Skyfield and the Python
 * module do.  Stays double: the series is evaluated in T of order 1e-3, whose
 * 1e-12-level terms the polynomial needs. */
static double precession_in_ra_arcseconds(double t_centuries) { /* double: T to 1e-12 */
    double total = SKYTIME_PRECESSION_ARCSEC_QUINTIC * t_centuries /* double: T to 1e-12 */
                 + SKYTIME_PRECESSION_ARCSEC_QUARTIC;
    total = total * t_centuries + SKYTIME_PRECESSION_ARCSEC_CUBIC;
    total = total * t_centuries + SKYTIME_PRECESSION_ARCSEC_QUAD;
    total = total * t_centuries + SKYTIME_PRECESSION_ARCSEC_LINEAR;
    return total * t_centuries + SKYTIME_PRECESSION_ARCSEC_CONST;
}

/* ---------------------------------------------------------------------------
 * UTC calendar -> Julian date -> Julian centuries.
 * ------------------------------------------------------------------------- */

double skytime_jd_from_utc( /* double return: JD spacing at 2.4e6 */
    int year, int month, int day, int hour, int minute, int second) {
    long day_number = days_from_civil(year, month, day);
    double seconds_of_day = (double)hour * SKYTIME_SECONDS_PER_HOUR /* double: JD spacing at 2.4e6 */
                          + (double)minute * 60.0 + (double)second;
    double day_fraction = seconds_of_day / SKYTIME_SECONDS_PER_DAY; /* double: JD spacing at 2.4e6 */
    return SKYTIME_JD_AT_MARCH_ORIGIN + (double)day_number + day_fraction;
}

double skytime_julian_centuries(double jd, double epoch_jd) { /* double: JD spacing at 2.4e6, T to 1e-12 */
    return (jd - epoch_jd) / SKYTIME_JULIAN_CENTURY_DAYS;
}

/* ---------------------------------------------------------------------------
 * Sidereal time.
 * ------------------------------------------------------------------------- */

double skytime_gmst_hours(double jd) { /* double: JD spacing at 2.4e6, GMST wrapped at 1e-5 hours */
    double jd_ut1 = jd + SKYTIME_DUT1_SECONDS / SKYTIME_SECONDS_PER_DAY; /* double: JD spacing at 2.4e6 */
    double days_since_j2000 = jd_ut1 - SKYTIME_J2000_JD; /* double: JD spacing at 2.4e6 */
    double era_turns = /* double: 9.1e4 turns wrapped at 1e-5 hours */
        SKYTIME_ERA_TURNS_AT_J2000 + SKYTIME_ERA_TURNS_PER_DAY * days_since_j2000;
    double era_hours = wrap_turns(era_turns) * SKYTIME_HOURS_PER_DAY; /* double: wrap before the GMST/LST downcast */
    double t_centuries = days_since_j2000 / SKYTIME_JULIAN_CENTURY_DAYS; /* double: T to 1e-12 */
    double precession_hours = /* double: T to 1e-12 */
        precession_in_ra_arcseconds(t_centuries) / SKYTIME_ARCSEC_PER_HOUR;
    return wrap_hours(era_hours + precession_hours);
}

double skytime_lst_hours(double gmst_hours, float longitude_degrees) { /* double: GMST/LST wrapped at 1e-5 hours */
    return wrap_hours(gmst_hours + (double)longitude_degrees / 15.0);
}

float skytime_normalize_deg(float angle_degrees) {
    float wrapped = fmodf(angle_degrees, 360.0f);
    if (wrapped < 0.0f) {
        wrapped += 360.0f;
    }
    if (wrapped >= 360.0f) { /* the +360 correction can round up to the bound */
        wrapped = 0.0f;
    }
    return wrapped;
}

float skytime_normalize_hours(float hours) {
    float wrapped = fmodf(hours, SKYTIME_HOURS_PER_DAY);
    if (wrapped < 0.0f) {
        wrapped += SKYTIME_HOURS_PER_DAY;
    }
    if (wrapped >= SKYTIME_HOURS_PER_DAY) { /* the +24 correction can round up to the bound */
        wrapped = 0.0f;
    }
    return wrapped;
}

/* ---------------------------------------------------------------------------
 * The time-speed ladder and its clamped JD advance (N64P-8).  Pure arithmetic
 * on top of the frame build: the four rungs of the shoulder-button ladder, the
 * one-press index step with its 0..3 clamp, and the per-frame advance that
 * sticks at the DE421 window instead of wrapping past it.  Speed is a
 * magnitude -- time never runs backward -- so no rung is negative, L steps the
 * ladder downward, and the advance only ever moves forward.
 * ------------------------------------------------------------------------- */

/* The four rungs of the speed ladder, in index order: 1x (live time), 60x,
 * 600x and 3600x.  rom/main.c holds only the index; the ladder lives here so
 * the host tests cover it (docs/specs/N64P-8-prd.yaml). */
const float skytime_speed_steps[4] = {1.0f, 60.0f, 600.0f, 3600.0f};

/* One D-pad press on the ladder: direction +1 (R) steps up a rung, -1 (L)
 * steps down, 0 leaves the rung unchanged.  The result clamps into [0, 3], so
 * stepping up from the 3600x rung stays at 3600x and stepping down from the
 * 1x rung stays at 1x. */
int skytime_speed_index_step(int index, int direction) {
    int next = index + direction;
    if (next < 0) {
        next = 0;
    }
    if (next > 3) {
        next = 3;
    }
    return next;
}

/* The per-frame advance: jd + speed * delta_seconds / 86400, clamped into
 * [min_jd, max_jd] -- the DE421 window the caller passes, JD 2415020.5 through
 * 2469807.5 (1900-01-01 through 2050-01-01) -- so the clock sticks at a bound
 * instead of wrapping past it.  Speed is a magnitude: the advance only ever
 * moves forward, time never runs backward.
 * RANGE calendar: min_jd and max_jd must bound the DE421 1900-2050 window;
 * RANGE finite angles: jd, speed and delta_seconds must be finite. */
double skytime_advance_jd(double jd, float speed, float delta_seconds, double min_jd, double max_jd) { /* double: JD spacing at 2.4e6 */
    double advanced = jd + (double)speed * (double)delta_seconds /* double: JD spacing at 2.4e6 */
                    / SKYTIME_SECONDS_PER_DAY;
    if (advanced < min_jd) {
        return min_jd;
    }
    if (advanced > max_jd) {
        return max_jd;
    }
    return advanced;
}

/* ---------------------------------------------------------------------------
 * The once-per-frame build.
 * ------------------------------------------------------------------------- */

void sky_time_build(int year, int month, int day, int hour, int minute,
                    int second, const struct sky_observer *observer,
                    struct sky_time *out_time) {
    double jd = skytime_jd_from_utc(year, month, day, hour, minute, second); /* double: JD spacing at 2.4e6 */
    double gmst = skytime_gmst_hours(jd); /* double: wrap before the GMST/LST downcast */
    double lst = skytime_lst_hours(gmst, observer->longitude_degrees); /* double: wrap before the GMST/LST downcast */

    out_time->jd = jd;
    out_time->t_centuries = skytime_julian_centuries(jd, SKYTIME_J2000_JD);
    out_time->gmst_hours = (float)gmst; /* downcast where the per-body layers read it */
    out_time->lst_hours = (float)lst; /* downcast where the per-body layers read it */
}
