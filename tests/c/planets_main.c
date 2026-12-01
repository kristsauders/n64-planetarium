/* tests/c/planets_main.c -- the C-side check of src/sky/planets.c against the
 * committed vector contract in tests/vectors/sky_vectors.h.
 *
 * Compiled and run by tests/test_sky_planets_c.py with the library's own flags,
 * alongside src/sky/planets.c, src/sky/coords.c, src/sky/time.c and src/sky/
 * observer.c (the frame, the J2000 ecliptic turn, the precession and the horizon
 * the planets are put through).  Like tests/c/sun_main.c it reads the committed
 * numbers and their bands out of the generated header by field name rather than
 * restating them, so a changed band or a changed vector changes what this checks.
 *
 * What it holds planets.c to:
 *
 *   1. every body at every instant: all eight names in SKY_PLANET_NAMES are
 *      compared at each of the 20 instants against the column SKY_PLANET_INDEX
 *      points at, so a body placed in the wrong table row, or a body skipped,
 *      fails against a real committed number instead of silently reusing a
 *      neighbour's -- the same at the arctic and antarctic cross-check sites;
 *   2. place: the Kepler solve, the orbital-plane rotation, the geocentric
 *      subtraction of the Earth and the J2000-obliquity turn (not the obliquity
 *      of the date) put each body at the committed place of date;
 *   3. distance: the |target - Earth| of the same two heliocentric vectors is the
 *      committed geocentric distance, relatively banded;
 *   4. altitude / azimuth: sky_planet_altaz is the horizon place of that same
 *      place of date at the site;
 *   5. window: every committed instant is inside src/skymodel/planets.
 *      ELEMENT_WINDOW_JD, so this file only ever compares instants the fitted
 *      element lines are the bodies at -- a vector regeneration that pushed an
 *      instant outside the window makes this file refuse to compare, rather than
 *      compare an extrapolation.
 *
 * Exit status 0 means every comparison held.  Every miss prints the instant, the
 * body, the field, the committed value, the computed value and the band.  The last
 * lines report the worst delta of each family per site, and one reference instant
 * per body, so the Python gate can pin them against tests/vectors/model_outputs.json.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

#define PLANET_INSTANT_COUNT ((int)(sizeof(SKY_INSTANTS) / sizeof((SKY_INSTANTS)[0])))
#define PLANET_BODY_COUNT ((int)(sizeof(SKY_PLANET_NAMES) / sizeof((SKY_PLANET_NAMES)[0])))

#define TOLERANCE_COUNT(table) (sizeof(table) / sizeof((table)[0]))

/* src/skymodel/planets.ELEMENT_WINDOW_JD, restated here only so the harness can
 * refuse to compare an instant the fitted lines are not the bodies at. */
#define ELEMENT_WINDOW_START_JD 2415020.5
#define ELEMENT_WINDOW_END_JD 2469807.5

static int failures;

/* The committed band of one field, read from the generated tolerance tables. */
static double band_of(const SkyTolerance *table, size_t count, const char *field) {
    for (size_t i = 0; i < count; ++i) {
        if (strcmp(table[i].field, field) == 0) {
            return table[i].value;
        }
    }
    fprintf(stderr, "the committed vector header has no band for %s\n", field);
    exit(2);
}

static double abs_delta(double a, double b) {
    return (a > b) ? (a - b) : (b - a);
}

static double worst(double current, double candidate) {
    return (candidate > current) ? candidate : current;
}

struct PlanetBands {
    double ra_hours;
    double dec_degrees;
    double altitude_degrees;
    double azimuth_degrees;
    double distance_au;
};

struct Worst {
    double ra;
    double dec;
    double altitude;
    double azimuth;
    double distance;
};

/* One site's committed planet columns: Beacon's own, or a cross-check site's. */
struct PlanetColumns {
    const char *label;
    struct sky_observer observer;
    const double *ra_hours;
    const double *dec_degrees;
    const double *altitude_degrees;
    const double *azimuth_degrees;
    const double *distance_au;
};

static struct PlanetColumns cross_check_site(const SkySite *site, const double *ra_hours,
                                             const double *dec_degrees, const double *altitude_degrees,
                                             const double *azimuth_degrees, const double *distance_au) {
    struct PlanetColumns out;

    out.label = site->key;
    out.observer.latitude_degrees = (float)site->latitude_degrees;
    out.observer.longitude_degrees = (float)site->longitude_degrees;
    out.observer.elevation_m = (float)site->elevation_m;
    out.ra_hours = ra_hours;
    out.dec_degrees = dec_degrees;
    out.altitude_degrees = altitude_degrees;
    out.azimuth_degrees = azimuth_degrees;
    out.distance_au = distance_au;
    return out;
}

/* The frame of one committed instant at one site, from the time layer's own build. */
static void frame_of(const struct PlanetColumns *site, int instant, struct sky_time *out_time) {
    const SkyInstant *entry = &SKY_INSTANTS[instant];

    sky_time_build(entry->year, entry->month, entry->day, entry->hour, entry->minute,
                   entry->second, &site->observer, out_time);
}

static void report(const char *field, const char *body, int instant, double want, double got,
                   double band) {
    ++failures;
    fprintf(stderr, "%s %s at %s: committed %.9f, computed %.9f, delta %.3e, band %.1e\n", field,
            body, SKY_INSTANT_STRINGS[instant], want, got, abs_delta(want, got), band);
}

/* One body at one instant at one site, against its own committed column. */
static void check_planet(const struct PlanetColumns *site, int instant, int planet,
                         const struct PlanetBands *bands, struct Worst *w) {
    const int column = SKY_PLANET_INDEX(instant, planet);
    const char *name = SKY_PLANET_NAMES[planet];

    struct sky_time frame;
    frame_of(site, instant, &frame);

    const struct sky_radec place = sky_planet_geocentric_radec(name, &frame);
    const struct sky_altaz horizon = sky_planet_altaz(name, &frame, &site->observer);

    struct sky_geocentric state;
    sky_geocentric_state_vector(name, &frame, &state);

    const double ra_delta = abs_delta(place.ra_hours, site->ra_hours[column]);
    const double dec_delta = abs_delta(place.dec_degrees, site->dec_degrees[column]);
    const double altitude_delta = abs_delta(horizon.altitude_degrees, site->altitude_degrees[column]);
    const double azimuth_delta = abs_delta(horizon.azimuth_degrees, site->azimuth_degrees[column]);
    const double distance_delta
        = abs_delta(state.distance_au, site->distance_au[column]) / fabs(site->distance_au[column]);

    if (ra_delta > bands->ra_hours) {
        report("planets.ra_hours", name, instant, site->ra_hours[column], place.ra_hours,
               bands->ra_hours);
    }
    if (dec_delta > bands->dec_degrees) {
        report("planets.dec_degrees", name, instant, site->dec_degrees[column], place.dec_degrees,
               bands->dec_degrees);
    }
    if (altitude_delta > bands->altitude_degrees) {
        report("planets.altitude_degrees", name, instant, site->altitude_degrees[column],
               horizon.altitude_degrees, bands->altitude_degrees);
    }
    if (azimuth_delta > bands->azimuth_degrees) {
        report("planets.azimuth_degrees", name, instant, site->azimuth_degrees[column],
               horizon.azimuth_degrees, bands->azimuth_degrees);
    }
    if (distance_delta > bands->distance_au) {
        report("planets.distance_au", name, instant, site->distance_au[column], state.distance_au,
               bands->distance_au);
    }

    /* The invariants that catch a missing wrap or a radians/degrees mix-up: the
     * geocentric distance is a body-geometry bound (0.28 AU Venus minimum to
     * 50 AU Pluto maximum) with slack, not a last-bit float32 margin. */
    if (!(place.ra_hours >= 0.0 && place.ra_hours < 24.0)) {
        report("planets.ra_hours out of [0, 24)", name, instant, 12.0, place.ra_hours, 24.0);
    }
    if (!(place.dec_degrees >= -90.0 && place.dec_degrees <= 90.0)) {
        report("planets.dec_degrees out of [-90, +90]", name, instant, 0.0, place.dec_degrees, 90.0);
    }
    if (!(state.distance_au > 0.2 && state.distance_au < 60.0)) {
        report("planets.distance_au outside body geometry", name, instant, 1.0, state.distance_au,
               60.0);
    }

    w->ra = worst(w->ra, ra_delta);
    w->dec = worst(w->dec, dec_delta);
    w->altitude = worst(w->altitude, altitude_delta);
    w->azimuth = worst(w->azimuth, azimuth_delta);
    w->distance = worst(w->distance, distance_delta);
}

#define PLANET_REFERENCE_INSTANT "2000-01-01T12:00:00Z"

int main(void) {
    const double ra_band = band_of(SKY_TOLERANCES_HOURS, TOLERANCE_COUNT(SKY_TOLERANCES_HOURS),
                                   "planets.ra_hours");
    const double dec_band = band_of(SKY_TOLERANCES_DEGREES, TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                                    "planets.dec_degrees");
    const double alt_band
        = band_of(SKY_TOLERANCES_DEGREES, TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                  "planets.altitude_degrees");
    const double az_band
        = band_of(SKY_TOLERANCES_DEGREES, TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                  "planets.azimuth_degrees");
    const double distance_band
        = band_of(SKY_TOLERANCES_RELATIVE, TOLERANCE_COUNT(SKY_TOLERANCES_RELATIVE),
                  "planets.distance_au");
    const struct PlanetBands bands = {ra_band, dec_band, alt_band, az_band, distance_band};

    if (PLANET_INSTANT_COUNT != SKY_VECTORS_INSTANT_COUNT) {
        fprintf(stderr, "the header has %d instants, this file walks %d\n", SKY_VECTORS_INSTANT_COUNT,
                PLANET_INSTANT_COUNT);
        return 2;
    }
    if (PLANET_BODY_COUNT != SKY_VECTORS_PLANET_COUNT) {
        fprintf(stderr, "the header has %d planets, this file walks %d\n", SKY_VECTORS_PLANET_COUNT,
                PLANET_BODY_COUNT);
        return 2;
    }

    /* Window guard: the fitted element lines are the bodies only between their
     * window bounds, so a committed instant outside them is a contract this file
     * refuses to compare rather than an extrapolation it would compare. */
    for (int instant = 0; instant < PLANET_INSTANT_COUNT; ++instant) {
        const double jd = SKY_INSTANTS[instant].jd;
        if (!(jd >= ELEMENT_WINDOW_START_JD && jd <= ELEMENT_WINDOW_END_JD)) {
            fprintf(stderr,
                    "%s is at JD %.6f, outside the fitted element window [%.1f, %.1f]\n",
                    SKY_INSTANT_STRINGS[instant], jd, ELEMENT_WINDOW_START_JD, ELEMENT_WINDOW_END_JD);
            return 2;
        }
    }
    printf("element window guard: %d committed instants inside [%.1f, %.1f]\n", PLANET_INSTANT_COUNT,
           ELEMENT_WINDOW_START_JD, ELEMENT_WINDOW_END_JD);

    /* The planets are put on the committed Beacon frame, so the frame the library
     * holds has to be the frame the vectors were computed at. */
    if ((float)SKY_OBSERVER_LATITUDE_DEGREES != sky_observer_beacon.latitude_degrees
        || (float)SKY_OBSERVER_LONGITUDE_DEGREES != sky_observer_beacon.longitude_degrees
        || (float)SKY_OBSERVER_ELEVATION_M != sky_observer_beacon.elevation_m) {
        ++failures;
        fprintf(stderr, "sky_observer_beacon is not the observer the planet vectors are written at\n");
    }

    struct PlanetColumns sites[3];
    sites[0].label = "beacon";
    sites[0].observer = SKY_OBSERVER_BEACON;
    sites[0].ra_hours = SKY_PLANETS_RA_HOURS;
    sites[0].dec_degrees = SKY_PLANETS_DEC_DEGREES;
    sites[0].altitude_degrees = SKY_PLANETS_ALTITUDE_DEGREES;
    sites[0].azimuth_degrees = SKY_PLANETS_AZIMUTH_DEGREES;
    sites[0].distance_au = SKY_PLANETS_DISTANCE_AU;
    sites[1] = cross_check_site(&SKY_SITE_XCHECK_SITES[0], SKY_SITE_XCHECK_ARCTIC_PLANETS_RA_HOURS,
                                SKY_SITE_XCHECK_ARCTIC_PLANETS_DEC_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_PLANETS_ALTITUDE_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_PLANETS_AZIMUTH_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_PLANETS_DISTANCE_AU);
    sites[2] = cross_check_site(&SKY_SITE_XCHECK_SITES[1], SKY_SITE_XCHECK_ANTARCTIC_PLANETS_RA_HOURS,
                                SKY_SITE_XCHECK_ANTARCTIC_PLANETS_DEC_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_PLANETS_ALTITUDE_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_PLANETS_AZIMUTH_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_PLANETS_DISTANCE_AU);

    for (size_t site = 0; site < (sizeof(sites) / sizeof((sites)[0])); ++site) {
        struct Worst w;
        w.ra = 0.0;
        w.dec = 0.0;
        w.altitude = 0.0;
        w.azimuth = 0.0;
        w.distance = 0.0;

        for (int instant = 0; instant < PLANET_INSTANT_COUNT; ++instant) {
            for (int planet = 0; planet < PLANET_BODY_COUNT; ++planet) {
                check_planet(&sites[site], instant, planet, &bands, &w);
            }
        }

        printf("worst %s planets ra delta %.3e hours (band %.1e)\n", sites[site].label, w.ra, ra_band);
        printf("worst %s planets dec delta %.3e degrees (band %.1e)\n", sites[site].label, w.dec,
               dec_band);
        printf("worst %s planets altitude delta %.3e degrees (band %.1e)\n", sites[site].label,
               w.altitude, alt_band);
        printf("worst %s planets azimuth delta %.3e degrees (band %.1e)\n", sites[site].label,
               w.azimuth, az_band);
        printf("worst %s planets distance delta %.3e relative (band %.1e)\n", sites[site].label,
               w.distance, distance_band);
    }

    /* The reference instant, printed per body, so the Python gate can pin each
     * against tests/vectors/model_outputs.json rather than only against this header. */
    int reference = -1;
    for (int instant = 0; instant < PLANET_INSTANT_COUNT; ++instant) {
        if (strcmp(SKY_INSTANT_STRINGS[instant], PLANET_REFERENCE_INSTANT) == 0) {
            reference = instant;
        }
    }
    if (reference < 0) {
        fprintf(stderr, "the committed instants do not contain %s\n", PLANET_REFERENCE_INSTANT);
        return 2;
    }
    for (int planet = 0; planet < PLANET_BODY_COUNT; ++planet) {
        const char *name = SKY_PLANET_NAMES[planet];
        struct sky_time frame;
        frame_of(&sites[0], reference, &frame);

        const struct sky_radec place = sky_planet_geocentric_radec(name, &frame);
        const struct sky_altaz horizon = sky_planet_altaz(name, &frame, &sites[0].observer);
        struct sky_geocentric state;
        sky_geocentric_state_vector(name, &frame, &state);

        printf("reference %s %s ra %.9f dec %.9f altitude %.9f azimuth %.9f distance %.9f\n",
               PLANET_REFERENCE_INSTANT, name, (double)place.ra_hours, (double)place.dec_degrees,
               (double)horizon.altitude_degrees, (double)horizon.azimuth_degrees,
               (double)state.distance_au);
    }

    if (failures) {
        fprintf(stderr, "%d planet vector failures\n", failures);
        return 1;
    }
    printf("planets vectors OK\n");
    return 0;
}
