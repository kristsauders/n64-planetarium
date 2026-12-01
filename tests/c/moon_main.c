/* tests/c/moon_main.c -- the C-side check of src/sky/moon.c against the committed
 * vector contract in tests/vectors/sky_vectors.h.
 *
 * Compiled and run by tests/test_sky_moon_c.py with the library's own flags,
 * alongside src/sky/moon.c, src/sky/sun.c (whose apparent place moon.c recovers a
 * longitude from), src/sky/coords.c (the ecliptic rotation and the horizon), and
 * src/sky/time.c and src/sky/observer.c (the frame and Beacon).  Like tests/c/
 * sun_main.c it reads the committed numbers and their bands out of the generated
 * header by field name rather than restating them, so a changed band or a changed
 * vector changes what this checks.
 *
 * What it holds moon.c to:
 *
 *   1. place: the truncated Meeus ch. 47 series, referred to the mean equinox of the
 *      date, rotated through the mean obliquity of the date, is the committed
 *      geocentric (ra, dec) at each of the 20 instants, and the same at the arctic
 *      and antarctic cross-check sites;
 *   2. distance and parallax: R_E / sin(pi) is the committed geocentric distance,
 *      relatively banded, and pi is the committed horizontal parallax, at Beacon and
 *      at both cross-check sites;
 *   3. horizon place: sky_moon_altaz is the horizon place of that geocentric place
 *      (no topocentric parallax), matching the committed altitude and azimuth at the
 *      20 Beacon instants and both cross-check sites;
 *   4. phase: the Sun-Moon elongation is the committed phase angle, the illuminated
 *      fraction is (1 - cos phase) / 2, the age is that elongation on the mean synodic
 *      month, and the sector name is the committed categorical string -- each at the
 *      20 Beacon instants, where phase is site-independent;
 *   5. invariants: RA stays in [0, 24) hours, Dec in [-90, +90], parallax in the
 *      0.899-1.025 deg band, distance in the 356k-407k km band, illuminated fraction
 *      in [0, 1], and sky_moon_phase_name is a pointer into the static name table.
 *
 * Exit status 0 means every comparison held.  Every miss prints the instant, the
 * field, the committed value, the computed value and the band.  The last lines report
 * the worst delta of each family so the Python gate can pin them.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

#define MOON_INSTANT_COUNT ((int)(sizeof(SKY_INSTANTS) / sizeof((SKY_INSTANTS)[0])))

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

/* The committed bands this file compares against, read out of the header's
 * tolerance tables rather than restated here. */
struct MoonBands {
    double ra_hours;
    double dec_degrees;
    double altitude_degrees;
    double azimuth_degrees;
    double parallax_degrees;
    double phase_angle_degrees;
    double distance_km;
    double age_days;
    double illuminated_fraction;
};

struct Worst {
    double ra;
    double dec;
    double altitude;
    double azimuth;
    double parallax;
    double distance;
    double phase_angle;
    double illuminated;
    double age;
};

/* One site's committed moon columns: Beacon's own, or a cross-check site's.  A NULL
 * column is a field that site does not commit (the phase fields are site-independent
 * and live only on the Beacon records). */
struct MoonColumns {
    const char *label;
    struct sky_observer observer;
    const double *ra_hours;
    const double *dec_degrees;
    const double *altitude_degrees;
    const double *azimuth_degrees;
    const double *distance_km;
    const double *parallax_degrees;
    const double *phase_angle_degrees;
    const double *illuminated_fraction;
    const double *age_days;
    const char *const *phase_name;
};

static struct MoonColumns beacon_columns(void) {
    struct MoonColumns out;
    out.label = "beacon";
    out.observer = SKY_OBSERVER_BEACON;
    out.ra_hours = SKY_MOON_RA_HOURS;
    out.dec_degrees = SKY_MOON_DEC_DEGREES;
    out.altitude_degrees = SKY_MOON_ALTITUDE_DEGREES;
    out.azimuth_degrees = SKY_MOON_AZIMUTH_DEGREES;
    out.distance_km = SKY_MOON_DISTANCE_KM;
    out.parallax_degrees = SKY_MOON_PARALLAX_DEGREES;
    out.phase_angle_degrees = SKY_MOON_PHASE_ANGLE_DEGREES;
    out.illuminated_fraction = SKY_MOON_ILLUMINATED_FRACTION;
    out.age_days = SKY_MOON_AGE_DAYS;
    out.phase_name = SKY_MOON_PHASE_NAME;
    return out;
}

static struct MoonColumns cross_check_site(const SkySite *site, const double *ra_hours,
                                           const double *dec_degrees, const double *altitude_degrees,
                                           const double *azimuth_degrees, const double *distance_km,
                                           const double *parallax_degrees) {
    struct MoonColumns out;
    out.label = site->key;
    out.observer.latitude_degrees = (float)site->latitude_degrees;
    out.observer.longitude_degrees = (float)site->longitude_degrees;
    out.observer.elevation_m = (float)site->elevation_m;
    out.ra_hours = ra_hours;
    out.dec_degrees = dec_degrees;
    out.altitude_degrees = altitude_degrees;
    out.azimuth_degrees = azimuth_degrees;
    out.distance_km = distance_km;
    out.parallax_degrees = parallax_degrees;
    out.phase_angle_degrees = NULL;
    out.illuminated_fraction = NULL;
    out.age_days = NULL;
    out.phase_name = NULL;
    return out;
}

/* The frame of one committed instant at one site, from the time layer's own build. */
static void frame_of(const struct MoonColumns *site, int instant, struct sky_time *out_time) {
    const SkyInstant *entry = &SKY_INSTANTS[instant];
    sky_time_build(entry->year, entry->month, entry->day, entry->hour, entry->minute,
                   entry->second, &site->observer, out_time);
}

static void report(const char *field, int instant, double want, double got, double band) {
    ++failures;
    fprintf(stderr, "%s at %s: committed %.9f, computed %.9f, delta %.3e, band %.1e\n", field,
            SKY_INSTANT_STRINGS[instant], want, got, abs_delta(want, got), band);
}

static void report_text(const char *field, int instant, const char *want, const char *got) {
    ++failures;
    fprintf(stderr, "%s at %s: committed \"%s\", computed \"%s\"\n", field,
            SKY_INSTANT_STRINGS[instant], want, got);
}

/* One instant at one site: geocentric place, horizon place, distance, parallax, and
 * (Beacon only) the phase family, against the columns. */
static void check_instant(const struct MoonColumns *site, int instant, const struct MoonBands *bands,
                          struct Worst *w) {
    struct sky_time frame;
    frame_of(site, instant, &frame);

    const struct sky_radec place = sky_moon_geocentric_position(&frame);
    const struct sky_altaz horizon = sky_moon_altaz(&frame, &site->observer);
    const double distance = sky_moon_distance_km(&frame);
    const double parallax = sky_moon_parallax_degrees(&frame);

    const double ra_delta = abs_delta(place.ra_hours, site->ra_hours[instant]);
    const double dec_delta = abs_delta(place.dec_degrees, site->dec_degrees[instant]);
    const double altitude_delta = abs_delta(horizon.altitude_degrees, site->altitude_degrees[instant]);
    const double azimuth_delta = abs_delta(horizon.azimuth_degrees, site->azimuth_degrees[instant]);
    const double parallax_delta = abs_delta(parallax, site->parallax_degrees[instant]);
    const double distance_delta = abs_delta(distance, site->distance_km[instant])
                                / fabs(site->distance_km[instant]);

    if (ra_delta > bands->ra_hours) {
        report("moon.ra_hours", instant, site->ra_hours[instant], place.ra_hours, bands->ra_hours);
    }
    if (dec_delta > bands->dec_degrees) {
        report("moon.dec_degrees", instant, site->dec_degrees[instant], place.dec_degrees,
               bands->dec_degrees);
    }
    if (altitude_delta > bands->altitude_degrees) {
        report("moon.altitude_degrees", instant, site->altitude_degrees[instant],
               horizon.altitude_degrees, bands->altitude_degrees);
    }
    if (azimuth_delta > bands->azimuth_degrees) {
        report("moon.azimuth_degrees", instant, site->azimuth_degrees[instant],
               horizon.azimuth_degrees, bands->azimuth_degrees);
    }
    if (parallax_delta > bands->parallax_degrees) {
        report("moon.parallax_degrees", instant, site->parallax_degrees[instant], parallax,
               bands->parallax_degrees);
    }
    if (distance_delta > bands->distance_km) {
        report("moon.distance_km", instant, site->distance_km[instant], distance, bands->distance_km);
    }

    /* The phase family only exists on the Beacon records: it is site-independent, so
     * the cross-check sites commit no phase columns. */
    if (site->phase_angle_degrees != NULL) {
        const double phase = sky_moon_phase_angle_degrees(&frame);
        const double illuminated = sky_moon_illuminated_fraction(&frame);
        const double age = sky_moon_age_days(&frame);
        const double phase_delta = abs_delta(phase, site->phase_angle_degrees[instant]);
        const double illuminated_delta = abs_delta(illuminated, site->illuminated_fraction[instant]);
        const double age_delta = abs_delta(age, site->age_days[instant]);

        if (phase_delta > bands->phase_angle_degrees) {
            report("moon.phase_angle_degrees", instant, site->phase_angle_degrees[instant], phase,
                   bands->phase_angle_degrees);
        }
        if (illuminated_delta > bands->illuminated_fraction) {
            report("moon.illuminated_fraction", instant, site->illuminated_fraction[instant],
                   illuminated, bands->illuminated_fraction);
        }
        if (age_delta > bands->age_days) {
            report("moon.age_days", instant, site->age_days[instant], age, bands->age_days);
        }
        if (strcmp(site->phase_name[instant], sky_moon_phase_name(&frame)) != 0) {
            report_text("moon.phase_name", instant, site->phase_name[instant], sky_moon_phase_name(&frame));
        }

        w->phase_angle = worst(w->phase_angle, phase_delta);
        w->illuminated = worst(w->illuminated, illuminated_delta);
        w->age = worst(w->age, age_delta);
    }

    /* The invariants that catch a missing wrap, a radians/degrees mix-up, or a wrong
     * parallax-to-distance inversion. */
    if (!(place.ra_hours >= 0.0 && place.ra_hours < 24.0)) {
        report("moon.ra_hours out of [0, 24)", instant, 12.0, place.ra_hours, 24.0);
    }
    if (!(place.dec_degrees >= -90.0 && place.dec_degrees <= 90.0)) {
        report("moon.dec_degrees out of [-90, +90]", instant, 0.0, place.dec_degrees, 90.0);
    }
    if (!(parallax > 0.899 && parallax < 1.025)) {
        report("moon.parallax_degrees outside its anomalistic band", instant, 0.95, parallax, 1.025);
    }
    if (!(distance > 356000.0 && distance < 407000.0)) {
        report("moon.distance_km outside the parallax inversion", instant, 384000.0, distance, 407000.0);
    }
    if (!(sky_moon_illuminated_fraction(&frame) >= 0.0
          && sky_moon_illuminated_fraction(&frame) <= 1.0)) {
        report("moon.illuminated_fraction out of [0, 1]", instant, 0.5,
               sky_moon_illuminated_fraction(&frame), 1.0);
    }

    w->ra = worst(w->ra, ra_delta);
    w->dec = worst(w->dec, dec_delta);
    w->altitude = worst(w->altitude, altitude_delta);
    w->azimuth = worst(w->azimuth, azimuth_delta);
    w->parallax = worst(w->parallax, parallax_delta);
    w->distance = worst(w->distance, distance_delta);
}

/* The instant the ticket's Moon contract is quoted at, as the header spells it. */
#define MOON_REFERENCE_INSTANT "2026-11-29T03:00:00Z"

int main(void) {
    const double ra_band = band_of(SKY_TOLERANCES_HOURS, TOLERANCE_COUNT(SKY_TOLERANCES_HOURS),
                                   "moon.ra_hours");
    const double dec_band = band_of(SKY_TOLERANCES_DEGREES, TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                                    "moon.dec_degrees");
    const double alt_band = band_of(SKY_TOLERANCES_DEGREES,
                                    TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES), "moon.altitude_degrees");
    const double az_band = band_of(SKY_TOLERANCES_DEGREES,
                                   TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES), "moon.azimuth_degrees");
    const double parallax_band = band_of(SKY_TOLERANCES_DEGREES,
                                         TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                                         "moon.parallax_degrees");
    const double phase_band = band_of(SKY_TOLERANCES_DEGREES,
                                      TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES),
                                      "moon.phase_angle_degrees");
    const double distance_band = band_of(SKY_TOLERANCES_RELATIVE,
                                         TOLERANCE_COUNT(SKY_TOLERANCES_RELATIVE), "moon.distance_km");
    const double age_band = band_of(SKY_TOLERANCES_DAYS, TOLERANCE_COUNT(SKY_TOLERANCES_DAYS),
                                    "moon.age_days");
    const double illuminated_band = band_of(SKY_TOLERANCES_UNITLESS,
                                            TOLERANCE_COUNT(SKY_TOLERANCES_UNITLESS),
                                            "moon.illuminated_fraction");
    const struct MoonBands bands = {ra_band, dec_band, alt_band, az_band, parallax_band, phase_band,
                                    distance_band, age_band, illuminated_band};

    if (MOON_INSTANT_COUNT != SKY_VECTORS_INSTANT_COUNT) {
        fprintf(stderr, "the header has %d instants, this file walks %d\n", SKY_VECTORS_INSTANT_COUNT,
                MOON_INSTANT_COUNT);
        return 2;
    }

    /* The Moon is put on the committed Beacon frame, so the frame the library holds
     * has to be the frame the vectors were computed at. */
    if ((float)SKY_OBSERVER_LATITUDE_DEGREES != sky_observer_beacon.latitude_degrees
        || (float)SKY_OBSERVER_LONGITUDE_DEGREES != sky_observer_beacon.longitude_degrees
        || (float)SKY_OBSERVER_ELEVATION_M != sky_observer_beacon.elevation_m) {
        ++failures;
        fprintf(stderr, "sky_observer_beacon is not the observer the moon vectors are written at\n");
    }

    struct MoonColumns sites[3];
    sites[0] = beacon_columns();
    sites[1] = cross_check_site(&SKY_SITE_XCHECK_SITES[0], SKY_SITE_XCHECK_ARCTIC_MOON_RA_HOURS,
                                SKY_SITE_XCHECK_ARCTIC_MOON_DEC_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_MOON_ALTITUDE_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_MOON_AZIMUTH_DEGREES,
                                SKY_SITE_XCHECK_ARCTIC_MOON_DISTANCE_KM,
                                SKY_SITE_XCHECK_ARCTIC_MOON_PARALLAX_DEGREES);
    sites[2] = cross_check_site(&SKY_SITE_XCHECK_SITES[1], SKY_SITE_XCHECK_ANTARCTIC_MOON_RA_HOURS,
                                SKY_SITE_XCHECK_ANTARCTIC_MOON_DEC_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_MOON_ALTITUDE_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_MOON_AZIMUTH_DEGREES,
                                SKY_SITE_XCHECK_ANTARCTIC_MOON_DISTANCE_KM,
                                SKY_SITE_XCHECK_ANTARCTIC_MOON_PARALLAX_DEGREES);

    for (size_t site = 0; site < (sizeof(sites) / sizeof((sites)[0])); ++site) {
        struct Worst w;
        w.ra = 0.0;
        w.dec = 0.0;
        w.altitude = 0.0;
        w.azimuth = 0.0;
        w.parallax = 0.0;
        w.distance = 0.0;
        w.phase_angle = 0.0;
        w.illuminated = 0.0;
        w.age = 0.0;

        for (int instant = 0; instant < MOON_INSTANT_COUNT; ++instant) {
            check_instant(&sites[site], instant, &bands, &w);
        }

        printf("worst %s moon ra delta %.3e hours (band %.1e)\n", sites[site].label, w.ra, ra_band);
        printf("worst %s moon dec delta %.3e degrees (band %.1e)\n", sites[site].label, w.dec, dec_band);
        printf("worst %s moon altitude delta %.3e degrees (band %.1e)\n", sites[site].label, w.altitude,
               alt_band);
        printf("worst %s moon azimuth delta %.3e degrees (band %.1e)\n", sites[site].label, w.azimuth,
               az_band);
        printf("worst %s moon parallax delta %.3e degrees (band %.1e)\n", sites[site].label, w.parallax,
               parallax_band);
        printf("worst %s moon distance delta %.3e relative (band %.1e)\n", sites[site].label, w.distance,
               distance_band);

        if (sites[site].phase_angle_degrees != NULL) {
            printf("worst %s moon phase_angle delta %.3e degrees (band %.1e)\n", sites[site].label,
                   w.phase_angle, phase_band);
            printf("worst %s moon illuminated delta %.3e (band %.1e)\n", sites[site].label,
                   w.illuminated, illuminated_band);
            printf("worst %s moon age delta %.3e days (band %.1e)\n", sites[site].label, w.age, age_band);
        }
    }

    /* The reference instant, printed so the Python gate can pin it against
     * tests/vectors/model_outputs.json rather than only against this header. */
    int reference = -1;
    for (int instant = 0; instant < MOON_INSTANT_COUNT; ++instant) {
        if (strcmp(SKY_INSTANT_STRINGS[instant], MOON_REFERENCE_INSTANT) == 0) {
            reference = instant;
        }
    }
    if (reference < 0) {
        fprintf(stderr, "the committed instants do not contain %s\n", MOON_REFERENCE_INSTANT);
        return 2;
    }
    {
        struct sky_time frame;
        frame_of(&sites[0], reference, &frame);
        const struct sky_radec place = sky_moon_geocentric_position(&frame);
        const struct sky_altaz horizon = sky_moon_altaz(&frame, &sites[0].observer);

        printf("reference %s ra %.9f dec %.9f altitude %.9f azimuth %.9f distance %.9f "
               "illuminated %.9f phase %.9f age %.9f parallax %.9f phase_name %s\n",
               MOON_REFERENCE_INSTANT, (double)place.ra_hours, (double)place.dec_degrees,
               (double)horizon.altitude_degrees, (double)horizon.azimuth_degrees,
               (double)sky_moon_distance_km(&frame), (double)sky_moon_illuminated_fraction(&frame),
               (double)sky_moon_phase_angle_degrees(&frame), (double)sky_moon_age_days(&frame),
               (double)sky_moon_parallax_degrees(&frame), sky_moon_phase_name(&frame));
    }

    if (failures) {
        fprintf(stderr, "%d moon vector failures\n", failures);
        return 1;
    }
    printf("moon vectors OK\n");
    return 0;
}
