/* tests/c/main.c -- the whole-library host harness: every committed vector,
 * every site, one runner, no framework and no JSON parser.
 *
 * Built and run by `make test-c` (and through it by `make test`): it links
 * against every src/sky/ translation unit, i.e. exactly how the library is
 * assembled for the console, and it reads the committed numbers *and their
 * tolerance bands* out of tests/vectors/sky_vectors.h.  Nothing here restates a
 * band: change a band in the generated header and this file compares against
 * the changed band, which is what proves the bands are the published ones.
 *
 * What it does at each of the 20 committed instants, at Beacon and at each
 * cross-check site in SKY_SITE_XCHECK_SITES (78 N and 78 S at longitude 15):
 *
 *   1. the frame: sky_time_build from the calendar components in SKY_INSTANTS
 *      -- so every instant reaches the library through skytime_jd_from_utc,
 *      never from a pre-computed Julian date -- then jd, gmst_hours and
 *      lst_hours against SKY_*[instant];
 *   2. the 50 committed stars: sky_precess of the J2000 input place gives the
 *      of-date place, sky_altaz_from_equatorial of that place gives the horizon
 *      place, and the input magnitude is carried through unchanged;
 *   3. the Sun: sky_sun_apparent_position for place, sky_sun_distance_au for
 *      distance, sky_sun_altitude for the altitude the twilight ladder reads and
 *      sky_altaz_from_equatorial for azimuth;
 *   4. twilight: sky_twilight_class_at compared as an exact string, and
 *      twilight.sun_altitude_degrees against the same Sun altitude;
 *   5. the Moon: place, distance, horizon place, parallax, phase angle,
 *      illuminated fraction, age and the exact phase-name string;
 *   6. the 8 planets: sky_planet_geocentric_radec, sky_planet_altaz and the
 *      geocentric distance, each body compared against the column its own
 *      SKY_PLANET_INDEX slot points at, so a body in the wrong row fails
 *      against a real committed number.
 *
 * A field only compared where the header commits it: the cross-check arrays
 * carry the positions (stars, Sun, Moon place/distance/parallax, planets), the
 * sidereal times, the jd and the twilight class, so the phase bookkeeping and
 * the magnitudes -- which do not depend on the site -- are compared at Beacon.
 *
 * Degrees, hours, days and unitless numbers are compared by absolute difference,
 * the distances by difference relative to the committed value, and the
 * categorical fields exactly.  Each quantity carries its worst error over all
 * sites and instants; that table is printed sorted by error-over-band, written
 * to build/worst_errors.txt, and the Kepler iteration count and final residual
 * observed per body are printed as diagnostics rather than passed silently.
 *
 * Exit status 0 only when every committed field landed inside its published
 * band; any violation prints the field, instant, body, site, computed value,
 * committed value and band, and makes the run fail.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

#define INSTANT_COUNT ((int)(sizeof(SKY_INSTANTS) / sizeof((SKY_INSTANTS)[0])))
#define PLANET_COUNT ((int)(sizeof(SKY_PLANET_NAMES) / sizeof((SKY_PLANET_NAMES)[0])))
#define STAR_COUNT ((int)(sizeof(SKY_STAR_INPUT_HRS) / sizeof((SKY_STAR_INPUT_HRS)[0])))
#define SITE_COUNT ((int)(sizeof(SKY_SITE_XCHECK_SITES) / sizeof((SKY_SITE_XCHECK_SITES)[0])))

#define TOLERANCE_COUNT(table) (sizeof(table) / sizeof((table)[0]))

/* src/skymodel/planets.py's own Kepler bookkeeping, restated here only so the
 * harness can reproduce the solve and report its convergence as a diagnostic.
 * The library keeps its solve private in src/sky/planets.c, so the harness
 * recovers the mean anomaly and eccentricity of each body from the public
 * heliocentric state and iterates the same four lines in float. */
#define HARNESS_MU_SUN_AU3_PER_DAY2 0.00029591220828572624 /* double: the model constant */
#define HARNESS_KEPLER_CONVERGENCE_RADIANS 1e-6f
#define HARNESS_KEPLER_MAX_ITERATIONS 10
#define HARNESS_TWO_PI 6.283185307179586 /* double: the angle a mean anomaly wraps over */

/* Where the worst-error table is written, as the bead specifies. */
#define WORST_ERROR_REPORT "build/worst_errors.txt"

#define MAX_QUANTITIES 64

static int total_checks;
static int total_failures;

/* One banded quantity of the committed contract, with the worst error the
 * harness saw for it over every instant, body and site. */
struct Quantity {
    const char *field;
    double band;
    int relative; /* the band is a fraction of the committed value */
    double worst;
    int checks;
    int failures;
    const char *worst_site;
    const char *worst_instant;
    char worst_body[40];
};

static struct Quantity quantities[MAX_QUANTITIES];
static int quantity_count;

/* One comparing table of the generated header: which unit it bands in, and
 * whether the band is absolute or relative. */
struct BandTable {
    const SkyTolerance *table;
    size_t count;
    const char *unit;
    int relative;
};

static int band_tables(const struct BandTable **out_tables) {
    static const struct BandTable tables[] = {
        {SKY_TOLERANCES_DEGREES, TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES), "degrees", 0},
        {SKY_TOLERANCES_HOURS, TOLERANCE_COUNT(SKY_TOLERANCES_HOURS), "hours", 0},
        {SKY_TOLERANCES_DAYS, TOLERANCE_COUNT(SKY_TOLERANCES_DAYS), "days", 0},
        {SKY_TOLERANCES_RELATIVE, TOLERANCE_COUNT(SKY_TOLERANCES_RELATIVE), "relative", 1},
        {SKY_TOLERANCES_UNITLESS, TOLERANCE_COUNT(SKY_TOLERANCES_UNITLESS), "unitless", 0},
    };
    *out_tables = tables;
    return (int)(sizeof(tables) / sizeof(tables[0]));
}

/* The published band of one field, read out of the generated header.  A field
 * the header does not band is a harness bug, not a comparison: stop loudly. */
static struct Quantity *quantity_of(const char *field) {
    for (int i = 0; i < quantity_count; ++i) {
        if (strcmp(quantities[i].field, field) == 0) {
            return &quantities[i];
        }
    }

    const struct BandTable *tables;
    const int table_count = band_tables(&tables);
    for (int t = 0; t < table_count; ++t) {
        for (size_t i = 0; i < tables[t].count; ++i) {
            if (strcmp(tables[t].table[i].field, field) != 0) {
                continue;
            }
            if (quantity_count == MAX_QUANTITIES) {
                fprintf(stderr, "harness: no room for the quantity %s\n", field);
                exit(2);
            }
            struct Quantity *quantity = &quantities[quantity_count++];
            quantity->field = field;
            quantity->band = tables[t].table[i].value;
            quantity->relative = tables[t].relative;
            quantity->worst = 0.0;
            quantity->checks = 0;
            quantity->failures = 0;
            quantity->worst_site = "-";
            quantity->worst_instant = "-";
            snprintf(quantity->worst_body, sizeof(quantity->worst_body), "-");
            return quantity;
        }
    }

    fprintf(stderr, "harness: the generated header has no band for %s\n", field);
    exit(2);
}

static double abs_delta(double a, double b) {
    return (a > b) ? (a - b) : (b - a);
}

/* The error of one comparison: absolute in the field's own unit, or relative to
 * the committed value for the fields the header bands as a fraction. */
static double comparison_error(const struct Quantity *quantity, double got, double expected) {
    const double delta = abs_delta(got, expected);
    if (!quantity->relative) {
        return delta;
    }
    /* A committed value of exactly zero has no relative scale; the absolute
     * difference is the only meaningful one, and no committed distance is zero. */
    return (expected == 0.0) ? delta : delta / abs_delta(expected, 0.0);
}

static void check_numeric(const char *field, const char *site_label, const char *instant,
                          const char *body, double got, double expected) {
    struct Quantity *slot = quantity_of(field);
    const double error = comparison_error(slot, got, expected);

    total_checks += 1;
    slot->checks += 1;
    if (error > slot->worst) {
        slot->worst = error;
        slot->worst_site = site_label;
        slot->worst_instant = instant;
        snprintf(slot->worst_body, sizeof(slot->worst_body), "%s", (body != NULL) ? body : "-");
    }
    if (error > slot->band) {
        slot->failures += 1;
        total_failures += 1;
        printf("FAIL field %s instant %s body %s site %s got %.6f expected %.6f band %.1e error %.1e\n",
               field, instant, (body != NULL) ? body : "-", site_label, got, expected,
               slot->band, error);
    }
}

static void check_string(const char *field, const char *site_label, const char *instant,
                         const char *body, const char *got, const char *expected) {
    total_checks += 1;
    if (strcmp(got, expected) == 0) {
        return;
    }
    total_failures += 1;
    printf("FAIL field %s instant %s body %s site %s got %s expected %s band exact\n",
           field, instant, (body != NULL) ? body : "-", site_label, got, expected);
}

/* One site to run every instant at, with the committed columns it commits.  A
 * NULL column means the header does not commit that field at that site, which
 * is how the cross-check (positions only) differs from Beacon. */
struct RunSite {
    const char *label;
    struct sky_observer observer;
    const double *jd;
    const double *gmst_hours;
    const double *lst_hours;
    const char *const *twilight_class;
    const double *twilight_sun_altitude_degrees;
    const double *sun_altitude_degrees;
    const double *sun_azimuth_degrees;
    const double *sun_dec_degrees;
    const double *sun_ra_hours;
    const double *sun_distance_au;
    const double *moon_altitude_degrees;
    const double *moon_azimuth_degrees;
    const double *moon_dec_degrees;
    const double *moon_ra_hours;
    const double *moon_distance_km;
    const double *moon_parallax_degrees;
    const double *moon_phase_angle_degrees;
    const double *moon_illuminated_fraction;
    const double *moon_age_days;
    const char *const *moon_phase_name;
    const double *planets_altitude_degrees;
    const double *planets_azimuth_degrees;
    const double *planets_dec_degrees;
    const double *planets_ra_hours;
    const double *planets_distance_au;
    const double *stars_altitude_degrees;
    const double *stars_azimuth_degrees;
    const double *stars_dec_degrees;
    const double *stars_ra_hours;
    const double *stars_vmag;
};

static struct RunSite beacon_site(void) {
    struct RunSite site;
    site.label = "beacon"; /* SKY_OBSERVER_NAME, printed as a line of its own */
    site.observer = SKY_OBSERVER_BEACON;
    site.jd = SKY_JD;
    site.gmst_hours = SKY_GMST_HOURS;
    site.lst_hours = SKY_LST_HOURS;
    site.twilight_class = SKY_TWILIGHT_CLASS;
    site.twilight_sun_altitude_degrees = SKY_TWILIGHT_SUN_ALTITUDE_DEGREES;
    site.sun_altitude_degrees = SKY_SUN_ALTITUDE_DEGREES;
    site.sun_azimuth_degrees = SKY_SUN_AZIMUTH_DEGREES;
    site.sun_dec_degrees = SKY_SUN_DEC_DEGREES;
    site.sun_ra_hours = SKY_SUN_RA_HOURS;
    site.sun_distance_au = SKY_SUN_DISTANCE_AU;
    site.moon_altitude_degrees = SKY_MOON_ALTITUDE_DEGREES;
    site.moon_azimuth_degrees = SKY_MOON_AZIMUTH_DEGREES;
    site.moon_dec_degrees = SKY_MOON_DEC_DEGREES;
    site.moon_ra_hours = SKY_MOON_RA_HOURS;
    site.moon_distance_km = SKY_MOON_DISTANCE_KM;
    site.moon_parallax_degrees = SKY_MOON_PARALLAX_DEGREES;
    site.moon_phase_angle_degrees = SKY_MOON_PHASE_ANGLE_DEGREES;
    site.moon_illuminated_fraction = SKY_MOON_ILLUMINATED_FRACTION;
    site.moon_age_days = SKY_MOON_AGE_DAYS;
    site.moon_phase_name = SKY_MOON_PHASE_NAME;
    site.planets_altitude_degrees = SKY_PLANETS_ALTITUDE_DEGREES;
    site.planets_azimuth_degrees = SKY_PLANETS_AZIMUTH_DEGREES;
    site.planets_dec_degrees = SKY_PLANETS_DEC_DEGREES;
    site.planets_ra_hours = SKY_PLANETS_RA_HOURS;
    site.planets_distance_au = SKY_PLANETS_DISTANCE_AU;
    site.stars_altitude_degrees = SKY_STARS_ALTITUDE_DEGREES;
    site.stars_azimuth_degrees = SKY_STARS_AZIMUTH_DEGREES;
    site.stars_dec_degrees = SKY_STARS_DEC_DEGREES;
    site.stars_ra_hours = SKY_STARS_RA_HOURS;
    site.stars_vmag = SKY_STARS_VMAG;
    return site;
}

static struct RunSite cross_check_site(int index) {
    const SkySite *committed = &SKY_SITE_XCHECK_SITES[index];
    const int arctic = (strcmp(committed->key, "arctic") == 0);
    const int antarctic = (strcmp(committed->key, "antarctic") == 0);
    struct RunSite site = beacon_site();

    if (!arctic && !antarctic) {
        fprintf(stderr, "harness: cross-check site %d has the key %s, which names no array set\n",
                index, committed->key);
        exit(2);
    }
    site.label = committed->key;
    site.observer.latitude_degrees = (float)committed->latitude_degrees;
    site.observer.longitude_degrees = (float)committed->longitude_degrees;
    site.observer.elevation_m = (float)committed->elevation_m;
    if (arctic) {
        site.jd = SKY_SITE_XCHECK_ARCTIC_JD;
        site.gmst_hours = SKY_SITE_XCHECK_ARCTIC_GMST_HOURS;
        site.lst_hours = SKY_SITE_XCHECK_ARCTIC_LST_HOURS;
        site.twilight_class = SKY_SITE_XCHECK_ARCTIC_TWILIGHT_CLASS;
        site.sun_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_SUN_ALTITUDE_DEGREES;
        site.sun_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_SUN_AZIMUTH_DEGREES;
        site.sun_dec_degrees = SKY_SITE_XCHECK_ARCTIC_SUN_DEC_DEGREES;
        site.sun_ra_hours = SKY_SITE_XCHECK_ARCTIC_SUN_RA_HOURS;
        site.sun_distance_au = SKY_SITE_XCHECK_ARCTIC_SUN_DISTANCE_AU;
        site.moon_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_ALTITUDE_DEGREES;
        site.moon_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_AZIMUTH_DEGREES;
        site.moon_dec_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_DEC_DEGREES;
        site.moon_ra_hours = SKY_SITE_XCHECK_ARCTIC_MOON_RA_HOURS;
        site.moon_distance_km = SKY_SITE_XCHECK_ARCTIC_MOON_DISTANCE_KM;
        site.moon_parallax_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_PARALLAX_DEGREES;
        site.planets_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_PLANETS_ALTITUDE_DEGREES;
        site.planets_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_PLANETS_AZIMUTH_DEGREES;
        site.planets_dec_degrees = SKY_SITE_XCHECK_ARCTIC_PLANETS_DEC_DEGREES;
        site.planets_ra_hours = SKY_SITE_XCHECK_ARCTIC_PLANETS_RA_HOURS;
        site.planets_distance_au = SKY_SITE_XCHECK_ARCTIC_PLANETS_DISTANCE_AU;
        site.stars_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_STARS_ALTITUDE_DEGREES;
        site.stars_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_STARS_AZIMUTH_DEGREES;
        site.stars_dec_degrees = SKY_SITE_XCHECK_ARCTIC_STARS_DEC_DEGREES;
        site.stars_ra_hours = SKY_SITE_XCHECK_ARCTIC_STARS_RA_HOURS;
    } else {
        site.jd = SKY_SITE_XCHECK_ANTARCTIC_JD;
        site.gmst_hours = SKY_SITE_XCHECK_ANTARCTIC_GMST_HOURS;
        site.lst_hours = SKY_SITE_XCHECK_ANTARCTIC_LST_HOURS;
        site.twilight_class = SKY_SITE_XCHECK_ANTARCTIC_TWILIGHT_CLASS;
        site.sun_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_SUN_ALTITUDE_DEGREES;
        site.sun_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_SUN_AZIMUTH_DEGREES;
        site.sun_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_SUN_DEC_DEGREES;
        site.sun_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_SUN_RA_HOURS;
        site.sun_distance_au = SKY_SITE_XCHECK_ANTARCTIC_SUN_DISTANCE_AU;
        site.moon_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_ALTITUDE_DEGREES;
        site.moon_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_AZIMUTH_DEGREES;
        site.moon_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_DEC_DEGREES;
        site.moon_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_MOON_RA_HOURS;
        site.moon_distance_km = SKY_SITE_XCHECK_ANTARCTIC_MOON_DISTANCE_KM;
        site.moon_parallax_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_PARALLAX_DEGREES;
        site.planets_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_ALTITUDE_DEGREES;
        site.planets_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_AZIMUTH_DEGREES;
        site.planets_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_DEC_DEGREES;
        site.planets_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_RA_HOURS;
        site.planets_distance_au = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_DISTANCE_AU;
        site.stars_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_STARS_ALTITUDE_DEGREES;
        site.stars_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_STARS_AZIMUTH_DEGREES;
        site.stars_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_STARS_DEC_DEGREES;
        site.stars_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_STARS_RA_HOURS;
    }

    /* The cross-check commits the geometry only: no separate twilight altitude
     * column, no lunar phase bookkeeping and no magnitudes, none of which
     * depend on the site. */
    site.twilight_sun_altitude_degrees = NULL;
    site.moon_phase_angle_degrees = NULL;
    site.moon_illuminated_fraction = NULL;
    site.moon_age_days = NULL;
    site.moon_phase_name = NULL;
    site.stars_vmag = NULL;
    return site;
}

static void check_committed(const char *field, const struct RunSite *site, const char *instant,
                            const char *body, const double *committed, int index, double got) {
    if (committed == NULL) {
        return;
    }
    check_numeric(field, site->label, instant, body, got, committed[index]);
}

/* Every committed field of one instant at one site, the frame built through
 * sky_time_build and therefore through skytime_jd_from_utc on the calendar
 * components of the header. */
static void run_instant(const struct RunSite *site, int instant) {
    const SkyInstant *entry = &SKY_INSTANTS[instant];
    const char *instant_label = SKY_INSTANT_STRINGS[instant];
    struct sky_time frame;
    sky_time_build(entry->year, entry->month, entry->day, entry->hour, entry->minute,
                   entry->second, &site->observer, &frame);

    check_committed("jd", site, instant_label, "-", site->jd, instant, frame.jd);
    check_committed("gmst_hours", site, instant_label, "-", site->gmst_hours, instant,
                    frame.gmst_hours);
    check_committed("lst_hours", site, instant_label, "-", site->lst_hours, instant,
                    frame.lst_hours);

    for (int star = 0; star < STAR_COUNT; ++star) {
        char body[40];
        snprintf(body, sizeof(body), "hr %d", SKY_STAR_INPUT_HRS[star]);
        const int slot = SKY_STAR_INDEX(instant, star);
        struct sky_radec place;
        sky_precess((float)SKY_STAR_INPUT_RA_HOURS[star], (float)SKY_STAR_INPUT_DEC_DEGREES[star],
                    &frame, &place);
        const struct sky_altaz horizon =
            sky_altaz_from_equatorial(place.ra_hours, place.dec_degrees, &frame, &site->observer);
        check_committed("stars.ra_hours", site, instant_label, body, site->stars_ra_hours, slot,
                        place.ra_hours);
        check_committed("stars.dec_degrees", site, instant_label, body, site->stars_dec_degrees,
                        slot, place.dec_degrees);
        check_committed("stars.altitude_degrees", site, instant_label, body,
                        site->stars_altitude_degrees, slot, horizon.altitude_degrees);
        check_committed("stars.azimuth_degrees", site, instant_label, body,
                        site->stars_azimuth_degrees, slot, horizon.azimuth_degrees);
        check_committed("stars.vmag", site, instant_label, body, site->stars_vmag, slot,
                        SKY_STAR_INPUT_VMAG[star]);
    }

    const struct sky_radec sun = sky_sun_apparent_position(&frame);
    const float sun_altitude = sky_sun_altitude(&frame, &site->observer);
    const struct sky_altaz sun_horizon =
        sky_altaz_from_equatorial(sun.ra_hours, sun.dec_degrees, &frame, &site->observer);
    check_committed("sun.ra_hours", site, instant_label, "sun", site->sun_ra_hours, instant,
                    sun.ra_hours);
    check_committed("sun.dec_degrees", site, instant_label, "sun", site->sun_dec_degrees, instant,
                    sun.dec_degrees);
    check_committed("sun.altitude_degrees", site, instant_label, "sun", site->sun_altitude_degrees,
                    instant, sun_altitude);
    check_committed("sun.azimuth_degrees", site, instant_label, "sun", site->sun_azimuth_degrees,
                    instant, sun_horizon.azimuth_degrees);
    check_committed("sun.distance_au", site, instant_label, "sun", site->sun_distance_au, instant,
                    sky_sun_distance_au(&frame));
    check_committed("twilight.sun_altitude_degrees", site, instant_label, "sun",
                    site->twilight_sun_altitude_degrees, instant, sun_altitude);
    check_string("twilight.class", site->label, instant_label, "sun",
                 sky_twilight_class_at(&frame, &site->observer), site->twilight_class[instant]);

    const struct sky_radec moon = sky_moon_geocentric_position(&frame);
    const struct sky_altaz moon_horizon = sky_moon_altaz(&frame, &site->observer);
    check_committed("moon.ra_hours", site, instant_label, "moon", site->moon_ra_hours, instant,
                    moon.ra_hours);
    check_committed("moon.dec_degrees", site, instant_label, "moon", site->moon_dec_degrees,
                    instant, moon.dec_degrees);
    check_committed("moon.altitude_degrees", site, instant_label, "moon",
                    site->moon_altitude_degrees, instant, moon_horizon.altitude_degrees);
    check_committed("moon.azimuth_degrees", site, instant_label, "moon",
                    site->moon_azimuth_degrees, instant, moon_horizon.azimuth_degrees);
    check_committed("moon.distance_km", site, instant_label, "moon", site->moon_distance_km,
                    instant, sky_moon_distance_km(&frame));
    check_committed("moon.parallax_degrees", site, instant_label, "moon",
                    site->moon_parallax_degrees, instant, sky_moon_parallax_degrees(&frame));
    check_committed("moon.phase_angle_degrees", site, instant_label, "moon",
                    site->moon_phase_angle_degrees, instant, sky_moon_phase_angle_degrees(&frame));
    check_committed("moon.illuminated_fraction", site, instant_label, "moon",
                    site->moon_illuminated_fraction, instant, sky_moon_illuminated_fraction(&frame));
    check_committed("moon.age_days", site, instant_label, "moon", site->moon_age_days, instant,
                    sky_moon_age_days(&frame));
    if (site->moon_phase_name != NULL) {
        check_string("moon.phase_name", site->label, instant_label, "moon",
                     sky_moon_phase_name(&frame), site->moon_phase_name[instant]);
    }

    for (int planet = 0; planet < PLANET_COUNT; ++planet) {
        const char *name = SKY_PLANET_NAMES[planet];
        const int slot = SKY_PLANET_INDEX(instant, planet);
        const struct sky_radec place = sky_planet_geocentric_radec(name, &frame);
        const struct sky_altaz horizon = sky_planet_altaz(name, &frame, &site->observer);
        struct sky_geocentric geocentric;
        sky_geocentric_state_vector(name, &frame, &geocentric);
        check_committed("planets.ra_hours", site, instant_label, name, site->planets_ra_hours, slot,
                        place.ra_hours);
        check_committed("planets.dec_degrees", site, instant_label, name,
                        site->planets_dec_degrees, slot, place.dec_degrees);
        check_committed("planets.altitude_degrees", site, instant_label, name,
                        site->planets_altitude_degrees, slot, horizon.altitude_degrees);
        check_committed("planets.azimuth_degrees", site, instant_label, name,
                        site->planets_azimuth_degrees, slot, horizon.azimuth_degrees);
        check_committed("planets.distance_au", site, instant_label, name,
                        site->planets_distance_au, slot, geocentric.distance_au);
    }
}

/* ---------------------------------------------------------------------------
 * Kepler diagnostics.  src/sky/planets.c keeps its solve private, so the
 * harness recovers each body's mean anomaly and eccentricity from the public
 * heliocentric state (a, e and E from the position and velocity of the focus,
 * M = E - e sin E) and then iterates the same Newton correction in float.  What
 * it reports is the convergence the library's solve runs in, per body, over the
 * 20 committed instants -- a diagnostic the harness prints, never a pass/fail
 * branch it takes.
 * ------------------------------------------------------------------------- */

struct KeplerObservation {
    int valid;
    int iterations;
    double residual_radians;
};

static struct KeplerObservation observe_kepler(const char *name, const struct sky_time *frame) {
    struct sky_state state;
    sky_heliocentric_state_vector(name, frame, &state);

    const double x = state.x_au, y = state.y_au, z = state.z_au;
    const double vx = state.vx_au_per_day, vy = state.vy_au_per_day, vz = state.vz_au_per_day;
    const double radius = sqrt(x * x + y * y + z * z);
    const double speed_squared = vx * vx + vy * vy + vz * vz;
    const double hx = y * vz - z * vy, hy = z * vx - x * vz, hz = x * vy - y * vx;
    const double h_squared = hx * hx + hy * hy + hz * hz;

    struct KeplerObservation observation;
    observation.valid = 0;
    observation.iterations = 0;
    observation.residual_radians = 0.0;

    /* Vis-viva for the semi-major axis and |h|^2 / mu for the semi-latus rectum. */
    const double inverse_axis = 2.0 / radius - speed_squared / HARNESS_MU_SUN_AU3_PER_DAY2;
    if (!(inverse_axis > 0.0) || !(h_squared > 0.0)) {
        return observation;
    }
    const double semi_major_axis = 1.0 / inverse_axis;
    const double semi_latus_rectum = h_squared / HARNESS_MU_SUN_AU3_PER_DAY2;
    double eccentricity_squared = 1.0 - semi_latus_rectum / semi_major_axis;
    if (eccentricity_squared < 0.0) {
        eccentricity_squared = 0.0;
    }
    const double eccentricity = sqrt(eccentricity_squared);
    if (!(eccentricity < 1.0)) {
        return observation;
    }

    double eccentric_anomaly;
    if (eccentricity < 1e-9) {
        eccentric_anomaly = atan2(y, x);
    } else {
        const double radial_velocity = x * vx + y * vy + z * vz;
        eccentric_anomaly = atan2(radial_velocity / (eccentricity * sqrt(HARNESS_MU_SUN_AU3_PER_DAY2 * semi_major_axis)),
                                  1.0 - radius / semi_major_axis);
    }
    if (eccentric_anomaly < 0.0) {
        eccentric_anomaly += 2.0 * HARNESS_TWO_PI;
    }
    double mean_anomaly = eccentric_anomaly - eccentricity * sin(eccentric_anomaly);
    while (mean_anomaly < 0.0) {
        mean_anomaly += 2.0 * HARNESS_TWO_PI;
    }
    while (mean_anomaly >= 2.0 * HARNESS_TWO_PI) {
        mean_anomaly -= 2.0 * HARNESS_TWO_PI;
    }

    /* The library's four Newton lines, in float, from the same Meeus start. */
    const float anomaly_start = (float)mean_anomaly;
    const float ecc = (float)eccentricity;
    float anomaly = anomaly_start + ecc * sky_sinf(anomaly_start);
    int iterations = 0;
    double residual = anomaly - ecc * sky_sinf(anomaly) - anomaly_start;
    while (iterations < HARNESS_KEPLER_MAX_ITERATIONS && fabs(residual) >= HARNESS_KEPLER_CONVERGENCE_RADIANS) {
        const float derivative = 1.0f - ecc * sky_cosf(anomaly);
        anomaly -= (float)(residual / derivative);
        ++iterations;
        residual = anomaly - ecc * sky_sinf(anomaly) - anomaly_start;
    }

    observation.valid = 1;
    observation.iterations = iterations;
    observation.residual_radians = fabs(residual);
    return observation;
}

static void print_kepler_diagnostics(void) {
    printf("kepler diagnostics: harness solve of E - e sin E = M on the mean anomaly\n");
    printf("recovered from sky_heliocentric_state_vector, bound %.1e rad, cap %d\n",
           (double)HARNESS_KEPLER_CONVERGENCE_RADIANS, HARNESS_KEPLER_MAX_ITERATIONS);

    const struct RunSite beacon = beacon_site();
    int overall_iterations = 0;
    double overall_residual = 0.0;

    for (int planet = 0; planet < PLANET_COUNT; ++planet) {
        const char *name = SKY_PLANET_NAMES[planet];
        int max_iterations = 0;
        double max_residual = 0.0;
        int solves = 0;

        for (int instant = 0; instant < INSTANT_COUNT; ++instant) {
            struct sky_time frame;
            sky_time_build(SKY_INSTANTS[instant].year, SKY_INSTANTS[instant].month,
                           SKY_INSTANTS[instant].day, SKY_INSTANTS[instant].hour,
                           SKY_INSTANTS[instant].minute, SKY_INSTANTS[instant].second,
                           &beacon.observer, &frame);
            const struct KeplerObservation observation = observe_kepler(name, &frame);
            if (!observation.valid) {
                printf("kepler %s unresolved state at %s\n", name, SKY_INSTANT_STRINGS[instant]);
                continue;
            }
            solves += 1;
            if (observation.iterations > max_iterations) {
                max_iterations = observation.iterations;
            }
            if (observation.residual_radians > max_residual) {
                max_residual = observation.residual_radians;
            }
        }

        printf("kepler %s solves %d max_iterations %d final_residual %.3e\n", name, solves,
               max_iterations, max_residual);
        if (max_iterations > overall_iterations) {
            overall_iterations = max_iterations;
        }
        if (max_residual > overall_residual) {
            overall_residual = max_residual;
        }
    }

    printf("kepler worst max_iterations %d worst final_residual %.3e\n", overall_iterations,
           overall_residual);
}

/* ---------------------------------------------------------------------------
 * The worst-error table: one row per committed quantity, sorted by how much of
 * its published band the worst observed error used, printed and written to
 * build/worst_errors.txt so a pass reports its margins and a failure reports
 * the same numbers next to its field list.
 * ------------------------------------------------------------------------- */

static double band_usage(const struct Quantity *quantity) {
    return (quantity->band > 0.0) ? (quantity->worst / quantity->band) : quantity->worst;
}

static int compare_by_band_usage(const void *left, const void *right) {
    const struct Quantity *a = *(const struct Quantity *const *)left;
    const struct Quantity *b = *(const struct Quantity *const *)right;
    const double usage_a = band_usage(a);
    const double usage_b = band_usage(b);
    if (usage_a > usage_b) {
        return -1;
    }
    if (usage_a < usage_b) {
        return 1;
    }
    return strcmp(a->field, b->field);
}

static void print_quantity_row(const struct Quantity *quantity) {
    printf("worst field %s kind %s error %.3e band %.1e band_used %.3f checks %d failures %d "
           "worst_at instant %s site %s body %s\n",
           quantity->field, quantity->relative ? "relative" : "absolute", quantity->worst,
           quantity->band, band_usage(quantity), quantity->checks, quantity->failures,
           quantity->worst_instant, quantity->worst_site, quantity->worst_body);
}

static int write_worst_error_report(const struct Quantity *const *ordered, int count) {
    FILE *report = fopen(WORST_ERROR_REPORT, "w");
    if (report == NULL) {
        fprintf(stderr, "harness: cannot write %s (run from the repository root, after "
                        "`make test-c` has created build/)\n", WORST_ERROR_REPORT);
        return 0;
    }

    fprintf(report, "model_version %s\n", SKY_VECTORS_MODEL_VERSION);
    fprintf(report, "checks %d failures %d\n", total_checks, total_failures);
    for (int i = 0; i < count; ++i) {
        const struct Quantity *quantity = ordered[i];
        fprintf(report,
                "worst field %s kind %s error %.3e band %.1e band_used %.3f checks %d failures %d "
                "worst_at instant %s site %s body %s\n",
                quantity->field, quantity->relative ? "relative" : "absolute", quantity->worst,
                quantity->band, band_usage(quantity), quantity->checks, quantity->failures,
                quantity->worst_instant, quantity->worst_site, quantity->worst_body);
    }
    fclose(report);
    printf("worst_errors_written %s\n", WORST_ERROR_REPORT);
    return 1;
}

int main(void) {
    printf("model_version %s\n", SKY_VECTORS_MODEL_VERSION);
    printf("harness %s: %d instants at %d sites: %d stars, sun, twilight, moon, %d planets\n",
           SKY_VECTORS_GENERATED_BY, INSTANT_COUNT, SITE_COUNT + 1, STAR_COUNT, PLANET_COUNT);
    printf("site beacon name %s lat %.6f lon %.6f elev %.6f\n", SKY_OBSERVER_NAME,
           SKY_OBSERVER_LATITUDE_DEGREES, SKY_OBSERVER_LONGITUDE_DEGREES,
           SKY_OBSERVER_ELEVATION_M);
    for (int site = 0; site < SITE_COUNT; ++site) {
        const SkySite *committed = &SKY_SITE_XCHECK_SITES[site];
        printf("site %s name cross-check lat %.6f lon %.6f elev %.6f\n", committed->key,
               committed->latitude_degrees, committed->longitude_degrees, committed->elevation_m);
    }

    const struct RunSite beacon = beacon_site();
    for (int instant = 0; instant < INSTANT_COUNT; ++instant) {
        run_instant(&beacon, instant);
    }
    for (int site = 0; site < SITE_COUNT; ++site) {
        const struct RunSite cross_check = cross_check_site(site);
        for (int instant = 0; instant < INSTANT_COUNT; ++instant) {
            run_instant(&cross_check, instant);
        }
    }

    print_kepler_diagnostics();

    const struct Quantity *ordered[MAX_QUANTITIES];
    for (int i = 0; i < quantity_count; ++i) {
        ordered[i] = &quantities[i];
    }
    qsort(ordered, (size_t)quantity_count, sizeof(ordered[0]), compare_by_band_usage);

    printf("worst-error table (%d quantities, sorted by fraction of band used):\n", quantity_count);
    for (int i = 0; i < quantity_count; ++i) {
        print_quantity_row(ordered[i]);
    }

    printf("checks %d failures %d\n", total_checks, total_failures);
    const int written = write_worst_error_report(ordered, quantity_count);
    printf("result %s\n", (total_failures == 0 && written) ? "PASS" : "FAIL");

    if (total_failures != 0) {
        return 1;
    }
    return written ? 0 : 2;
}
