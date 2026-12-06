/* src/sky/sky.h -- the single public header of the portable C99 sky library.
 *
 * Every translation unit in src/sky/ includes this header and nothing else of
 * the library; there are no per-area public headers, and helpers that belong to
 * one file are static in that file.  The library is plain C99: it includes no
 * libdragon, OS or other platform header, allocates nothing, returns no status
 * code, and its entry points are declared here so the .c files only implement.
 *
 * Math is single precision (float) everywhere a per-frame per-star or per-body
 * angle is computed; double appears only in the once-per-frame time setup, the
 * slow-series arguments and the twilight thresholds, and every such declaration
 * says which of those three reasons it is.
 *
 * Caller-valid input ranges (see the named range comments next to each
 * declaration below): the library does not validate its inputs.  Input outside
 * the documented ranges, or a non-finite angle, is undefined behaviour rather
 * than an error the library reports; assert() inside the library guards
 * internal invariants only.
 */
#ifndef SKY_H
#define SKY_H

/* ---------------------------------------------------------------------------
 * Caller-valid ranges, stated once here and restated next to the declaration
 * each one binds.  Out-of-range or non-finite caller input is undefined
 * behaviour.
 *
 * RANGE latitude: struct sky_observer field latitude_degrees must be within
 *   +/-90 degrees (SKY_RANGE_LATITUDE_DEGREES bound: 90).
 * RANGE longitude: struct sky_observer field longitude_degrees must be within
 *   +/-180 degrees, east-positive (SKY_RANGE_LONGITUDE_DEGREES bound: 180).
 * RANGE finite angles: every float or double angle, hour, degree, vector
 *   component, distance, fraction and altitude passed to any sky_ entry point
 *   must be finite: no NaN, no positive or negative infinity.
 * RANGE planet names: the const char *name of sky_planet_geocentric_radec and
 *   sky_planet_altaz must be one of the eight supported planet names, given
 *   here in the committed BODY_NAMES order: mercury, venus, mars, jupiter,
 *   saturn, uranus, neptune, pluto.
 * RANGE calendar: the calendar fields of skytime_jd_from_utc and sky_time_build
 *   must be a proleptic Gregorian date inside the range covering 1900 through
 *   2050, i.e. 1900-01-01 through 2050-01-01 inclusive (the window the
 *   committed Keplerian element table was fitted to, JD 2415020.5 through
 *   2469807.5).
 * RANGE local time: the calendar fields of struct sky_local_time are a local
 *   wall-clock reading at the observing site, not UTC: the year is 2000-2040
 *   for set-time edits and 1900-2050 for accepted RTC readings, month 1-12,
 *   day a real day of that month, hour 0-23, minute and second 0-59.
 * ------------------------------------------------------------------------- */

/* Site the sky is computed for.  Longitude is east-positive, so Beacon, NY is
 * -73.9713, matching tests/vectors/instants.json. */
struct sky_observer {
    /* RANGE latitude: latitude_degrees must be within +/-90 degrees. */
    float latitude_degrees;
    /* RANGE longitude: longitude_degrees must be within +/-180 degrees,
     * east-positive. */
    float longitude_degrees;
    float elevation_m;
};

/* One instant, built once per frame by sky_time_build and read as a const
 * pointer by every body and coordinates entry point. */
struct sky_time {
    /* Stays double: a float32 Julian date near 2.4e6 has 0.25-day spacing. */
    double jd;
    /* Stays double: T is of order 1e-3 and the time polynomials need it at
     * 1e-12. */
    double t_centuries;
    float gmst_hours; /* Greenwich mean sidereal time, [0, 24) hours. */
    float lst_hours;  /* Local mean sidereal time, [0, 24) hours. */
};

/* One local wall-clock reading: the date and time a person reads on a clock
 * at the observing site, which skytime_jd_from_local converts to the UTC
 * Julian date the sky model works on.
 * RANGE local time: the fields are a wall-clock reading -- year 2000-2040 for
 * set-time edits and 1900-2050 for accepted RTC readings, month 1-12, day a
 * real day of that month, hour 0-23, minute and second 0-59. */
struct sky_local_time {
    int year;
    int month;
    int day;
    int hour;
    int minute;
    int second;
};

struct sky_radec {
    float ra_hours;      /* right ascension, [0, 24) hours */
    float dec_degrees;   /* declination, [-90, +90] degrees */
};

struct sky_altaz {
    float altitude_degrees; /* geometric altitude (no refraction), [-90, +90] */
    float azimuth_degrees;  /* measured north through east, [0, 360) */
};

/* Unit and state vectors: x toward the frame's equinox (or the vernal equinox
 * for ecliptic and equatorial frames), y 90 degrees along the frame's equator
 * or ecliptic, z toward its north pole. */
struct sky_vector {
    float x;
    float y;
    float z;
};

/* Heliocentric state: position in AU, velocity in AU per day. */
struct sky_state {
    float x_au;
    float y_au;
    float z_au;
    float vx_au_per_day;
    float vy_au_per_day;
    float vz_au_per_day;
    float distance_au;
};

/* Geocentric state without velocity: position in AU and the geocentric
 * distance in AU. */
struct sky_geocentric {
    float x_au;
    float y_au;
    float z_au;
    float distance_au;
};

/* The geocentric Moon and its phase bookkeeping: equatorial place of date,
 * distance, the horizon place at one site, parallax and phase. */
struct sky_moon {
    float ra_hours;
    float dec_degrees;
    float distance_km;
    float altitude_degrees;
    float azimuth_degrees;
    float parallax_degrees;
    float phase_angle_degrees;
    float illuminated_fraction;
    float age_days;
    const char *phase_name; /* points into a static const table; never freed */
};

/* The latitude sine and cosine a caller can cache while iterating bodies at
 * one site; filled by sky_observer_horizon_basis. */
struct sky_horizon_basis {
    float sin_latitude;
    float cos_latitude;
};

/* The Beacon, NY observer (latitude 41.4897, longitude -73.9713 east-positive,
 * elevation 60 m) as declared here and defined in src/sky/observer.c.
 * SKY_OBSERVER_BEACON is the name callers use; sky_observer_beacon is the
 * object it refers to. */
extern const struct sky_observer sky_observer_beacon;
#define SKY_OBSERVER_BEACON (sky_observer_beacon)

/* ---------------------------------------------------------------------------
 * Time (src/sky/time.c).  The once-per-frame setup: these are the library's
 * only double-taking interfaces, and each stays double for the reason written
 * on its declaration.
 * ------------------------------------------------------------------------- */

/* Stays double: the Julian date skytime_jd_from_utc builds needs full precision
 * near 2.4e6.
 * RANGE calendar: the year, month, day, hour, minute, second of
 * skytime_jd_from_utc must be a Gregorian instant inside the range covering
 * 1900 through 2050 (1900-01-01 through 2050-01-01 inclusive); hour [0, 23],
 * minute and second [0, 59].  The UTC instant is read as UT1 (the DUT1 = 0
 * policy), so no leap-second table is consulted. */
double skytime_jd_from_utc(int year, int month, int day, int hour, int minute,
                           int second);

/* Stays double: returns Julian centuries of jd about epoch_jd, a number of
 * order 1e-3 that the polynomial terms need at 1e-12.  Pass
 * skytime_julian_centuries(jd, 2451545.0) for centuries of J2000. */
double skytime_julian_centuries(double jd, double epoch_jd);

/* Stays double: the Earth-rotation polynomial and the precession-in-RA series
 * are evaluated in double and normalized into [0, 24) hours.
 * RANGE finite angles: jd must be finite. */
double skytime_gmst_hours(double jd);

/* Stays double: the sidereal-time sum, normalized into [0, 24) hours.
 * RANGE longitude: longitude_degrees must be within +/-180 degrees,
 * east-positive (Beacon is -73.9713). */
double skytime_lst_hours(double gmst_hours, float longitude_degrees);

/* Wraps an angle into [0, 360) degrees.  RANGE finite angles: angle_degrees
 * must be finite. */
float skytime_normalize_deg(float angle_degrees);

/* Wraps a time angle into [0, 24) hours.  RANGE finite angles: hours must be
 * finite. */
float skytime_normalize_hours(float hours);

/* The four rungs of the shoulder-button time-speed ladder, in index order:
 * 1x (live time), 60x, 600x and 3600x.  Speed is a magnitude: time never runs
 * backward, L steps the ladder downward and no rung is negative.
 * RANGE calendar: the instants the ladder drives stay inside the DE421
 * 1900-2050 window -- JD 2415020.5 through 2469807.5 -- that
 * skytime_advance_jd clamps to. */
extern const float skytime_speed_steps[4];

/* One D-pad press on the speed ladder: direction +1 (R) steps up a rung, -1
 * (L) steps down, 0 leaves the rung unchanged.  Returns the next index,
 * clamped into [0, 3]: stepping up from the 3600x rung stays at 3600x and
 * stepping down from the 1x rung stays at 1x.  The returned index is a
 * computed rung, never a status code. */
int skytime_speed_index_step(int index, int direction);

/* Stays double: JD spacing at 2.4e6 -- the reason the whole time layer is
 * double.  skytime_advance_jd returns jd + speed * delta_seconds / 86400
 * clamped into [min_jd, max_jd], so the clock sticks at a bound instead of
 * wrapping past it.  Speed is a magnitude: the advance only ever moves
 * forward, time never runs backward.
 * RANGE calendar: min_jd and max_jd must bound the DE421 1900-2050 window the
 * committed element table was fitted to (JD 2415020.5 through 2469807.5,
 * 1900-01-01 through 2050-01-01 inclusive); the result is always inside them.
 * RANGE finite angles: jd, speed and delta_seconds must be finite, and
 * min_jd <= max_jd. */
double skytime_advance_jd(double jd, float speed, float delta_seconds, double min_jd, double max_jd);

/* Builds one frame's struct sky_time from a broken-down UTC calendar date and
 * a site: jd and t_centuries as double, gmst_hours and lst_hours as float.
 * RANGE calendar: the calendar fields obey the same 1900 through 2050 range as
 * skytime_jd_from_utc; RANGE latitude / RANGE longitude: observer obeys the
 * struct sky_observer ranges.  out_time is caller-provided; nothing is
 * allocated. */
void sky_time_build(int year, int month, int day, int hour, int minute,
                    int second, const struct sky_observer *observer,
                    struct sky_time *out_time);

/* ---------------------------------------------------------------------------
 * Local wall-clock time (src/sky/localtime.c).  The clock-to-model step: the
 * US Eastern offsets and the local-to-UTC Julian date, with the 2026-2030 DST
 * rule (02:00 local on the second Sunday of March to 02:00 local on the first
 * Sunday of November) derived from the calendar itself, never a timezone
 * database, and the documented fall-back fold and spring-forward gap policies.
 * ------------------------------------------------------------------------- */

/* The US Eastern offset from UTC for a local wall-clock reading: -4.0f inside
 * the DST window and -5.0f everywhere else.
 * RANGE local time: local obeys the struct sky_local_time ranges. */
float sky_us_eastern_offset_hours(const struct sky_local_time *local);

/* Stays double: JD spacing -- a float32 Julian date near 2.4e6 resolves
 * 0.25 day, hours of error -- and the UTC seconds this builds are the 1e-12
 * argument of the time setup downstream.  The applied offset is -4.0f inside
 * the DST window whatever base_offset_hours says, and base_offset_hours
 * everywhere else, so a session override is honoured.
 * RANGE local time: local obeys the struct sky_local_time ranges.
 * RANGE finite angles: base_offset_hours, the offset in hours applied when
 * DST is off, must be finite. */
double skytime_jd_from_local(const struct sky_local_time *local,
                             float base_offset_hours);

/* Stays double: JD spacing -- a float32 Julian date near 2.4e6 resolves
 * 0.25 day, hours of error -- and the instant this reads is the double JD the
 * frame clock carries.  The JD-to-local readout step, the inverse of
 * skytime_jd_from_local for every instant its map reaches: the base offset and
 * the 2026-2030 DST rule of src/sky/localtime.c decide the applied offset, so
 * a local reading converts to a JD and back to the same fields.  Where the
 * wall clock is ambiguous or missing an hour, or the instant falls in the hour
 * the rule's map skips after the fall-back, the fields are the civil reading
 * the site's clock shows then.  A clamped instant -- the JD skytime_advance_jd
 * sticks at a DE421 bound -- converts as given, to fields that may name a day
 * or a year outside the accepted range: the civil reading of that instant is
 * still the reading.
 * RANGE finite angles: jd and base_offset_hours must be finite.  The fields
 * filled into out are a real civil reading -- month 1-12, day a real day of
 * that month, hour 0-23, minute and second 0-59 -- for any finite jd. */
void sky_local_time_from_jd(double jd, float base_offset_hours,
                            struct sky_local_time *out);

/* The set-time editor's field steps: each steps one field of local by whole
 * steps -- one D-pad press is one step -- and wraps it inside the field's
 * documented range, carrying into the next larger field when it rolls over
 * (minute into hour, hour into day, day into month, month into year), and
 * the year wraps inside the 2000-2040 edit range.  The year and month steps
 * clamp the day to the new month's length; the second field is never touched.
 * RANGE local time: local obeys the struct sky_local_time ranges; steps is
 * the number of whole steps to move, each in the field's own unit. */
void sky_local_step_year(struct sky_local_time *local, int steps);
void sky_local_step_month(struct sky_local_time *local, int steps);
void sky_local_step_day(struct sky_local_time *local, int steps);
void sky_local_step_hour(struct sky_local_time *local, int steps);
void sky_local_step_minute(struct sky_local_time *local, int steps);

/* Steps the session UTC offset by whole hours and clamps it to the civil
 * offset range, UTC-12 to UTC+14: an offset is clamped, never wrapped, and a
 * whole-hour step keeps whole hours whole.
 * RANGE finite angles: hours must be finite; steps is the number of whole
 * hours to move. */
float sky_local_step_offset_hours(float hours, int steps);

/* ---------------------------------------------------------------------------
 * Coordinates and math wrappers (src/sky/coords.c).  The frame spine and the
 * only place the library calls libc trig.
 * ------------------------------------------------------------------------- */

/* float wrappers around libc single-precision math; every other translation
 * unit calls these and never sinf/cosf/atan2f/asinf/sqrtf directly.
 * RANGE finite angles: every argument must be finite. */
float sky_sinf(float radians);
float sky_cosf(float radians);
float sky_atan2f(float y, float x);
float sky_asinf(float value);
float sky_sqrtf(float value);
float sky_deg_to_rad(float degrees);
float sky_rad_to_deg(float radians);

/* Writes the unit vector of (ra_hours, dec_degrees) into out_vector.
 * RANGE finite angles: ra_hours and dec_degrees must be finite, with
 * dec_degrees within [-90, +90]. */
void sky_unit_vector(float ra_hours, float dec_degrees,
                     struct sky_vector *out_vector);

/* Writes the 3x3 IAU 2006 precession matrix of time->t_centuries into
 * matrix[3][3], row-major.  matrix is caller-provided (a stack array). */
void sky_precession_matrix(const struct sky_time *time, float matrix[3][3]);

/* Writes the equatorial place of date of a J2000 (ra_hours, dec_degrees) pair
 * into out_radec.  RANGE finite angles: ra_hours and dec_degrees must be
 * finite, with dec_degrees within [-90, +90]. */
void sky_precess(float ra_hours, float dec_degrees, const struct sky_time *time,
                 struct sky_radec *out_radec);

/* Returns the altitude and azimuth (azimuth north through east) of an of-date
 * equatorial place at the site in observer, using time->lst_hours.
 * RANGE finite angles: ra_hours and dec_degrees must be finite, with
 * dec_degrees within [-90, +90]; RANGE latitude / RANGE longitude: observer
 * obeys the struct sky_observer ranges. */
struct sky_altaz sky_altaz_from_equatorial(float ra_hours, float dec_degrees,
                                          const struct sky_time *time,
                                          const struct sky_observer *observer);

/* Mean obliquity of the ecliptic at time->jd, degrees, no nutation. */
float sky_mean_obliquity_degrees(const struct sky_time *time);

/* The library's single ecliptic-to-equatorial path (coordinates of date
 * through sky_mean_obliquity_degrees), shared by src/sky/sun.c and
 * src/sky/moon.c.  vector is an ecliptic unit vector.
 * RANGE finite angles: every component of vector must be finite. */
void sky_radec_from_vector(const struct sky_vector *vector,
                          const struct sky_time *time,
                          struct sky_radec *out_radec);

/* ---------------------------------------------------------------------------
 * Observer (src/sky/observer.c).
 * ------------------------------------------------------------------------- */

/* Fills out_basis with the sine and cosine of observer->latitude_degrees so a
 * caller iterating bodies at one site computes the site trig once.
 * RANGE latitude: observer->latitude_degrees must be within +/-90 degrees. */
void sky_observer_horizon_basis(const struct sky_observer *observer,
                                struct sky_horizon_basis *out_basis);

/* ---------------------------------------------------------------------------
 * Sun (src/sky/sun.c).  Truncated Meeus chapter 25, apparent place.
 * ------------------------------------------------------------------------- */

struct sky_radec sky_sun_apparent_position(const struct sky_time *time);
float sky_sun_distance_au(const struct sky_time *time);

/* Geometric (unrefracted) Sun altitude in degrees at the site in observer;
 * this is the number the twilight ladder reads.
 * RANGE latitude / RANGE longitude: observer obeys the struct sky_observer
 * ranges. */
float sky_sun_altitude(const struct sky_time *time,
                       const struct sky_observer *observer);

/* ---------------------------------------------------------------------------
 * Moon (src/sky/moon.c).  Geocentric place, distance and phase.  No
 * topocentric parallax is applied: the place is the geocentre's.
 * ------------------------------------------------------------------------- */

struct sky_radec sky_moon_geocentric_position(const struct sky_time *time);
float sky_moon_distance_km(const struct sky_time *time);
float sky_moon_parallax_degrees(const struct sky_time *time);
struct sky_altaz sky_moon_altaz(const struct sky_time *time,
                               const struct sky_observer *observer);
float sky_moon_phase_angle_degrees(const struct sky_time *time);
float sky_moon_illuminated_fraction(const struct sky_time *time);
float sky_moon_age_days(const struct sky_time *time);

/* Returns a pointer into a static const phase-name table; the caller must not
 * free it. */
const char *sky_moon_phase_name(const struct sky_time *time);

/* ---------------------------------------------------------------------------
 * Planets (src/sky/planets.c).  Eight bodies from the committed Keplerian
 * element table, geometric (no light time, no aberration) place of date.
 * ------------------------------------------------------------------------- */

/* RANGE planet names: the name of sky_heliocentric_state_vector must be one of
 * the eight supported planet names mercury, venus, mars, jupiter, saturn,
 * uranus, neptune, pluto. */
void sky_heliocentric_state_vector(const char *name, const struct sky_time *time,
                                   struct sky_state *out_state);

/* RANGE planet names: the name of sky_geocentric_state_vector must be one of
 * the eight supported planet names mercury, venus, mars, jupiter, saturn,
 * uranus, neptune, pluto. */
void sky_geocentric_state_vector(const char *name, const struct sky_time *time,
                                 struct sky_geocentric *out_state);

/* RANGE planet names: the name of sky_planet_geocentric_radec must be one of
 * the eight supported planet names mercury, venus, mars, jupiter, saturn,
 * uranus, neptune, pluto. */
struct sky_radec sky_planet_geocentric_radec(const char *name,
                                             const struct sky_time *time);

/* RANGE planet names: the name of sky_planet_altaz must be one of the eight
 * supported planet names mercury, venus, mars, jupiter, saturn, uranus,
 * neptune, pluto; RANGE latitude / RANGE longitude: observer obeys the struct
 * sky_observer ranges. */
struct sky_altaz sky_planet_altaz(const char *name, const struct sky_time *time,
                                  const struct sky_observer *observer);

/* ---------------------------------------------------------------------------
 * Twilight (src/sky/twilight.c).  The Sun-altitude ladder, whose thresholds
 * are static const double in that file.
 * ------------------------------------------------------------------------- */

/* Returns one of the fixed ladder strings "night", "astronomical", "nautical",
 * "civil", "day" for a geometric Sun altitude in degrees.
 * RANGE finite angles: sun_altitude_degrees must be finite. */
const char *sky_twilight_class(float sun_altitude_degrees);

/* The ladder class at one site and instant: sky_twilight_class of
 * sky_sun_altitude. */
const char *sky_twilight_class_at(const struct sky_time *time,
                                  const struct sky_observer *observer);

#endif /* SKY_H */
