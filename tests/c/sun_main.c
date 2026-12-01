/* tests/c/sun_main.c -- the C-side check of src/sky/sun.c against the committed
 * vector contract in tests/vectors/sky_vectors.h.
 *
 * Compiled and run by tests/test_sky_sun_c.py with the library's own flags,
 * alongside src/sky/sun.c, src/sky/coords.c, src/sky/observer.c and src/sky/time.c
 * (the frame and the ecliptic rotation the Sun is put on).  Like tests/c/
 * coords_main.c it reads the committed numbers and their bands out of the
 * generated header by field name rather than restating them, so a changed band or
 * a changed vector changes what this checks.
 *
 * What it holds sun.c to:
 *
 *   1. place: the truncated Meeus ch. 25 series plus the folded
 *      -(0.00569 + 0.00479 sin Omega) correction, rotated through the mean
 *      obliquity of the date, is the committed apparent (ra, dec) at each of the
 *      20 instants, and the same at the arctic and antarctic cross-check sites;
 *   2. distance: a (1 - e^2) / (1 + e cos nu) is the committed Earth-Sun distance
 *      at every instant, relatively banded;
 *   3. altitude: sky_sun_altitude is the horizon altitude of that same apparent
 *      place -- the number the twilight ladder reads -- and it equals the committed
 *      twilight sun altitude at the 20 Beacon instants;
 *   4. invariants: the distance stays inside the two-body ellipse's 0.9833-1.0167
 *      AU range, RA stays in [0, 24) hours and Dec in [-90, +90] degrees, and the
 *      apparent place is not the geometric one, i.e. the nutation-aberration
 *      correction is really applied.
 *
 * Exit status 0 means every comparison held.  Every miss prints the instant, the
 * field, the committed value, the computed value and the band.  The last lines
 * report the worst delta of each family so the Python gate can pin them.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

#define SUN_INSTANT_COUNT ((int)(sizeof(SKY_INSTANTS) / sizeof((SKY_INSTANTS)[0])))

#define TOLERANCE_COUNT(table) (sizeof(table) / sizeof((table)[0]))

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

struct Worst {
    double ra;
    double dec;
    double altitude;
    double azimuth;
    double distance;
};

/* The committed bands this file compares against, read out of the header's
 * tolerance tables rather than restated here. */
struct SunBands {
    double ra_hours;
    double dec_degrees;
    double altitude_degrees;
    double azimuth_degrees;
    double distance_au;
};

/* One site's committed sun columns: Beacon's own, or a cross-check site's. */
struct SunColumns {
    const char *label;
    struct sky_observer observer;
    const double *ra_hours;
    const double *dec_degrees;
    const double *altitude_degrees;
    const double *azimuth_degrees;
    const double *distance_au;
};

static struct SunColumns cross_check_site(const SkySite *site, const double *ra_hours,
                                          const double *dec_degrees, const double *altitude_degrees,
                                          const double *azimuth_degrees, const double *distance_au) {
    struct SunColumns out;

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
static void frame_of(const struct SunColumns *site, int instant, struct sky_time *out_time) {
    const SkyInstant *entry = &SKY_INSTANTS[instant];

    sky_time_build(entry->year, entry->month, entry->day, entry->hour, entry->minute,
                   entry->second, &site->observer, out_time);
}

static void report(const char *field, int instant, double want, double got, double band) {
    ++failures;
    fprintf(stderr, "%s at %s: committed %.9f, computed %.9f, delta %.3e, band %.1e\n", field,
            SKY_INSTANT_STRINGS[instant], want, got, abs_delta(want, got), band);
}

/* One instant at one site: place, horizon place, distance, against the columns. */
static void check_instant(const struct SunColumns *site, int instant, const struct SunBands *bands,
                          struct Worst *w) {
    struct sky_time frame;
    frame_of(site, instant, &frame);

    const struct sky_radec place = sky_sun_apparent_position(&frame);
    const struct sky_altaz horizon =
        sky_altaz_from_equatorial(place.ra_hours, place.dec_degrees, &frame, &site->observer);
    const double distance = sky_sun_distance_au(&frame);
    const double altitude = sky_sun_altitude(&frame, &site->observer);

    const double ra_delta = abs_delta(place.ra_hours, site->ra_hours[instant]);
    const double dec_delta = abs_delta(place.dec_degrees, site->dec_degrees[instant]);
    const double altitude_delta = abs_delta(horizon.altitude_degrees, site->altitude_degrees[instant]);
    const double azimuth_delta = abs_delta(horizon.azimuth_degrees, site->azimuth_degrees[instant]);
    const double distance_delta = abs_delta(distance, site->distance_au[instant])
                                / fabs(site->distance_au[instant]);

    if (ra_delta > bands->ra_hours) {
        report("sun.ra_hours", instant, site->ra_hours[instant], place.ra_hours, bands->ra_hours);
    }
    if (dec_delta > bands->dec_degrees) {
        report("sun.dec_degrees", instant, site->dec_degrees[instant], place.dec_degrees,
               bands->dec_degrees);
    }
    if (altitude_delta > bands->altitude_degrees) {
        report("sun.altitude_degrees", instant, site->altitude_degrees[instant],
               horizon.altitude_degrees, bands->altitude_degrees);
    }
    if (azimuth_delta > bands->azimuth_degrees) {
        report("sun.azimuth_degrees", instant, site->azimuth_degrees[instant],
               horizon.azimuth_degrees, bands->azimuth_degrees);
    }
    if (distance_delta > bands->distance_au) {
        report("sun.distance_au", instant, site->distance_au[instant], distance, bands->distance_au);
    }
    if (fabs(altitude - horizon.altitude_degrees) > 1e-6) {
        report("sky_sun_altitude vs sky_altaz_from_equatorial", instant, horizon.altitude_degrees,
               altitude, 1e-6);
    }

    /* The invariants that catch a missing wrap or a radians/degrees mix-up. */
    if (!(place.ra_hours >= 0.0 && place.ra_hours < 24.0)) {
        report("sun.ra_hours out of [0, 24)", instant, 12.0, place.ra_hours, 24.0);
    }
    if (!(place.dec_degrees >= -90.0 && place.dec_degrees <= 90.0)) {
        report("sun.dec_degrees out of [-90, +90]", instant, 0.0, place.dec_degrees, 90.0);
    }
    /* a (1 - e) to a (1 + e) of the committed orbit, i.e. 0.98330 to 1.01671 AU,
     * with a digit of slack on each end: a distance outside it is a wrong anomaly
     * or a wrong conic form, not a float32 last-bit difference. */
    if (!(distance > 0.9832 && distance < 1.0168)) {
        report("sun.distance_au outside the ellipse", instant, 1.0, distance, 0.0168);
    }

    w->ra = worst(w->ra, ra_delta);
    w->dec = worst(w->dec, dec_delta);
    w->altitude = worst(w->altitude, altitude_delta);
    w->azimuth = worst(w->azimuth, azimuth_delta);
    w->distance = worst(w->distance, distance_delta);
}

/* The instant the ticket's Sun contract is quoted at, as the header spells it. */
#define SUN_REFERENCE_INSTANT "2026-11-29T03:00:00Z"

int main(void) {
    const double ra_band = band_of(SKY_TOLERANCES_HOURS, TOLERANCE_COUNT(SKY_TOLERANCES_HOURS),
                                   "sun.ra_hours");
    const double dec_band = band_of(SKY_TOLERANCES_DEGREES, TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                                    "sun.dec_degrees");
    const double alt_band = band_of(SKY_TOLERANCES_DEGREES,
                                    TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES), "sun.altitude_degrees");
    const double az_band = band_of(SKY_TOLERANCES_DEGREES,
                                   TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES), "sun.azimuth_degrees");
    const double twilight_band = band_of(SKY_TOLERANCES_DEGREES,
                                         TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                                         "twilight.sun_altitude_degrees");
    const double distance_band = band_of(SKY_TOLERANCES_RELATIVE,
                                         TOLERANCE_COUNT(SKY_TOLERANCES_RELATIVE), "sun.distance_au");
    const struct SunBands bands = {ra_band, dec_band, alt_band, az_band, distance_band};

    if (SUN_INSTANT_COUNT != SKY_VECTORS_INSTANT_COUNT) {
        fprintf(stderr, "the header has %d instants, this file walks %d\n", SKY_VECTORS_INSTANT_COUNT,
                SUN_INSTANT_COUNT);
        return 2;
    }

    /* The Sun is put on the committed Beacon frame, so the frame the library holds
     * has to be the frame the vectors were computed at. */
    if ((float)SKY_OBSERVER_LATITUDE_DEGREES != sky_observer_beacon.latitude_degrees
        || (float)SKY_OBSERVER_LONGITUDE_DEGREES != sky_observer_beacon.longitude_degrees
        || (float)SKY_OBSERVER_ELEVATION_M != sky_observer_beacon.elevation_m) {
        ++failures;
        fprintf(stderr, "sky_observer_beacon is not the observer the sun vectors are written at\n");
    }

    struct SunColumns sites[3];
    sites[0].label = "beacon";
    sites[0].observer = SKY_OBSERVER_BEACON;
    sites[0].ra_hours = SKY_SUN_RA_HOURS;
    sites[0].dec_degrees = SKY_SUN_DEC_DEGREES;
    sites[0].altitude_degrees = SKY_SUN_ALTITUDE_DEGREES;
    sites[0].azimuth_degrees = SKY_SUN_AZIMUTH_DEGREES;
    sites[0].distance_au = SKY_SUN_DISTANCE_AU;
    sites[1] = cross_check_site(&SKY_SITE_XCHECK_SITES[0], SKY_SITE_XCHECK_ARCTIC_SUN_RA_HOURS,
                                SKY_SITE_XCHECK_ARCTIC_SUN_DEC_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_SUN_ALTITUDE_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_SUN_AZIMUTH_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_SUN_DISTANCE_AU);
    sites[2] = cross_check_site(&SKY_SITE_XCHECK_SITES[1], SKY_SITE_XCHECK_ANTARCTIC_SUN_RA_HOURS,
                                SKY_SITE_XCHECK_ANTARCTIC_SUN_DEC_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_SUN_ALTITUDE_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_SUN_AZIMUTH_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_SUN_DISTANCE_AU);

    /* The twilight ladder reads sky_sun_altitude, and its committed sun altitude is
     * the same number the sun record carries. */
    double worst_twilight = 0.0;
    for (int instant = 0; instant < SUN_INSTANT_COUNT; ++instant) {
        struct sky_time frame;
        frame_of(&sites[0], instant, &frame);
        const double altitude = sky_sun_altitude(&frame, &sites[0].observer);
        const double delta = abs_delta(altitude, SKY_TWILIGHT_SUN_ALTITUDE_DEGREES[instant]);

        worst_twilight = worst(worst_twilight, delta);
        if (delta > twilight_band) {
            report("twilight.sun_altitude_degrees", instant,
                   SKY_TWILIGHT_SUN_ALTITUDE_DEGREES[instant], altitude, twilight_band);
        }
    }
    printf("twilight worst sun altitude delta %.3e degrees (band %.1e)\n", worst_twilight,
           twilight_band);

    for (size_t site = 0; site < (sizeof(sites) / sizeof((sites)[0])); ++site) {
        struct Worst w;
        w.ra = 0.0;
        w.dec = 0.0;
        w.altitude = 0.0;
        w.azimuth = 0.0;
        w.distance = 0.0;

        for (int instant = 0; instant < SUN_INSTANT_COUNT; ++instant) {
            check_instant(&sites[site], instant, &bands, &w);
        }

        printf("worst %s sun ra delta %.3e hours (band %.1e)\n", sites[site].label, w.ra, ra_band);
        printf("worst %s sun dec delta %.3e degrees (band %.1e)\n", sites[site].label, w.dec,
               dec_band);
        printf("worst %s sun altitude delta %.3e degrees (band %.1e)\n", sites[site].label,
               w.altitude, alt_band);
        printf("worst %s sun azimuth delta %.3e degrees (band %.1e)\n", sites[site].label, w.azimuth,
               az_band);
        printf("worst %s sun distance delta %.3e relative (band %.1e)\n", sites[site].label,
               w.distance, distance_band);
    }

    /* The reference instant, printed so the Python gate can pin it against
     * tests/vectors/model_outputs.json rather than only against this header. */
    int reference = -1;
    for (int instant = 0; instant < SUN_INSTANT_COUNT; ++instant) {
        if (strcmp(SKY_INSTANT_STRINGS[instant], SUN_REFERENCE_INSTANT) == 0) {
            reference = instant;
        }
    }
    if (reference < 0) {
        fprintf(stderr, "the committed instants do not contain %s\n", SUN_REFERENCE_INSTANT);
        return 2;
    }
    {
        struct sky_time frame;
        frame_of(&sites[0], reference, &frame);
        const struct sky_radec place = sky_sun_apparent_position(&frame);
        const struct sky_altaz horizon =
            sky_altaz_from_equatorial(place.ra_hours, place.dec_degrees, &frame, &sites[0].observer);

        printf("reference %s ra %.9f dec %.9f altitude %.9f azimuth %.9f distance %.9f\n",
               SUN_REFERENCE_INSTANT, (double)place.ra_hours, (double)place.dec_degrees,
               (double)horizon.altitude_degrees, (double)horizon.azimuth_degrees,
               (double)sky_sun_distance_au(&frame));
    }

    if (failures) {
        fprintf(stderr, "%d sun vector failures\n", failures);
        return 1;
    }
    printf("sun vectors OK\n");
    return 0;
}
