/* tests/c/coords_main.c -- the C-side check of src/sky/coords.c and
 * src/sky/observer.c against the committed vector contract in
 * tests/vectors/sky_vectors.h.
 *
 * Compiled and run by tests/test_sky_coords.py with the library's own flags,
 * alongside src/sky/coords.c, src/sky/observer.c and src/sky/time.c (which the
 * frame comes from).  Like tests/c/time_main.c it reads the committed numbers
 * and their bands out of the generated header by field name rather than
 * restating them, so a changed band or a changed vector changes what this checks.
 *
 * What it holds the two files to:
 *
 *   1. precession: J2000 (ra, dec) of the 50 committed star inputs, precessed to
 *      the date of each of the 20 instants, is the committed of-date (ra, dec);
 *   2. horizon: the committed of-date (ra, dec) through the committed frame is
 *      the committed altitude and azimuth at Beacon, and the same at the arctic
 *      and antarctic cross-check sites, so the site enters only through the
 *      observer record;
 *   3. conventions: azimuth measured north through east (a flipped azimuth is
 *      shown to miss), and a site that is not Beacon produces Beacon's numbers
 *      from the Beacon record and nothing else;
 *   4. invariants: the precession matrix is the identity at T = 0 and orthonormal
 *      away from it, unit vectors have unit length, RA/Dec survive a round trip,
 *      and the mean obliquity is the one the ecliptic rotation is built on.
 *
 * Exit status 0 means every comparison held.  Every miss prints the instant, the
 * field, the committed value, the computed value and the band.  The last lines
 * report the worst delta of each family and the counted convention checks, so the
 * Python gate can pin them.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

#define ARRAY_COUNT(a) (sizeof(a) / sizeof((a)[0]))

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

static void compare(const char *field, const char *instant, int star, double committed,
                    double computed, double band) {
    const double delta = abs_delta(committed, computed);
    if (delta <= band) {
        return;
    }
    ++failures;
    if (star < 0) {
        fprintf(stderr, "%s %s: committed %.6f computed %.9f delta %.3e band %.1e\n",
                instant, field, committed, computed, delta, band);
    } else {
        fprintf(stderr, "%s star %d %s: committed %.6f computed %.9f delta %.3e band %.1e\n",
                instant, star, field, committed, computed, delta, band);
    }
}

/* The 20 x 50 committed star fields of one observing site, as the header writes
 * them, plus that site's committed LST. */
typedef struct {
    const char *name;
    const double *ra_hours;
    const double *dec_degrees;
    const double *altitude_degrees;
    const double *azimuth_degrees;
    const double *lst_hours;
} SkyStarFields;

struct SiteWorst {
    double ra;
    double dec;
    double altitude;
    double azimuth;
    double lst;
};

/* Precess every committed star input and put it on the horizon of one site, for
 * all 20 committed instants, against that site's committed fields. */
static void check_site(const SkyInstant *instants, const char *const *instant_strings,
                       int instant_count, const struct sky_observer *observer,
                       const SkyStarFields *fields, double ra_band, double dec_band,
                       double alt_band, double az_band, double lst_band,
                       struct SiteWorst *worst_out) {
    for (int i = 0; i < instant_count; ++i) {
        const SkyInstant *r = &instants[i];
        const char *instant = instant_strings[i];

        struct sky_time frame;
        sky_time_build(r->year, r->month, r->day, r->hour, r->minute, r->second, observer, &frame);
        compare("sky_time.lst_hours", instant, -1, fields->lst_hours[i], (double)frame.lst_hours,
                lst_band);
        worst_out->lst = worst(worst_out->lst, abs_delta(fields->lst_hours[i],
                                                         (double)frame.lst_hours));

        for (int s = 0; s < SKY_VECTORS_STAR_COUNT; ++s) {
            const int slot = SKY_STAR_INDEX(i, s);

            struct sky_radec of_date;
            sky_precess((float)SKY_STAR_INPUT_RA_HOURS[s], (float)SKY_STAR_INPUT_DEC_DEGREES[s],
                        &frame, &of_date);
            compare("stars.ra_hours", instant, s, fields->ra_hours[slot], (double)of_date.ra_hours,
                    ra_band);
            compare("stars.dec_degrees", instant, s, fields->dec_degrees[slot],
                    (double)of_date.dec_degrees, dec_band);
            worst_out->ra = worst(worst_out->ra, abs_delta(fields->ra_hours[slot],
                                                           (double)of_date.ra_hours));
            worst_out->dec = worst(worst_out->dec, abs_delta(fields->dec_degrees[slot],
                                                             (double)of_date.dec_degrees));

            /* The horizon half takes the committed of-date position, so a horizon
             * miss cannot be excused by a precession miss. */
            const struct sky_altaz altaz = sky_altaz_from_equatorial((float)fields->ra_hours[slot],
                                                                     (float)fields->dec_degrees[slot],
                                                                     &frame, observer);
            compare("stars.altitude_degrees", instant, s, fields->altitude_degrees[slot],
                    (double)altaz.altitude_degrees, alt_band);
            compare("stars.azimuth_degrees", instant, s, fields->azimuth_degrees[slot],
                    (double)altaz.azimuth_degrees, az_band);
            worst_out->altitude = worst(worst_out->altitude, abs_delta(fields->altitude_degrees[slot],
                                                                       (double)altaz.altitude_degrees));
            worst_out->azimuth = worst(worst_out->azimuth, abs_delta(fields->azimuth_degrees[slot],
                                                                     (double)altaz.azimuth_degrees));
        }
    }
}

/* The two conventions the committed vectors are written in, shown to be
 * conventions and not accidents: azimuth north through east, and the site coming
 * from the observer record rather than from a latitude baked into coords.c.
 *
 * The flipped azimuth is the same horizon rotation with the east and north
 * components negated, which is azimuth + 180 -- the south-through-east reading
 * the renderer would show if the sign were written the other way.  Beacon's
 * committed azimuths have none of them near 0 or 180, so it has to miss every
 * one of the 1000.
 *
 * The observer perturbations are the same arithmetic on a record that is not
 * Beacon's: moving the latitude 10 degrees north and the longitude 15 degrees
 * east has to move the star field, while moving the elevation 5 km has to leave
 * a star's geometric altitude and azimuth exactly as they were -- a distant
 * direction does not depend on how high the observer stands, so a file that used
 * elevation here would be caught by that equality. */
static void check_conventions(const struct sky_observer *beacon, const SkyStarFields *fields,
                              double alt_band, double az_band) {
    const int total = SKY_VECTORS_INSTANT_COUNT * SKY_VECTORS_STAR_COUNT;
    int flipped_matches = 0;
    int latitude_matches = 0;
    int longitude_matches = 0;
    int elevation_identical = 0;

    const struct sky_observer lat_moved = {beacon->latitude_degrees + 10.0f,
                                           beacon->longitude_degrees, beacon->elevation_m};
    const struct sky_observer lon_moved = {beacon->latitude_degrees,
                                           beacon->longitude_degrees + 15.0f, beacon->elevation_m};
    const struct sky_observer elev_moved = {beacon->latitude_degrees, beacon->longitude_degrees,
                                            beacon->elevation_m + 5000.0f};

    struct sky_horizon_basis beacon_basis;
    struct sky_horizon_basis moved_basis;
    sky_observer_horizon_basis(beacon, &beacon_basis);
    sky_observer_horizon_basis(&lat_moved, &moved_basis);
    printf("basis beacon %.17g %.17g\n", (double)beacon_basis.sin_latitude,
           (double)beacon_basis.cos_latitude);
    printf("basis lat_moved %.17g %.17g\n", (double)moved_basis.sin_latitude,
           (double)moved_basis.cos_latitude);

    for (int i = 0; i < SKY_VECTORS_INSTANT_COUNT; ++i) {
        const SkyInstant *r = &SKY_INSTANTS[i];
        struct sky_time frame;
        struct sky_time lat_frame;
        struct sky_time lon_frame;
        struct sky_time elev_frame;
        sky_time_build(r->year, r->month, r->day, r->hour, r->minute, r->second, beacon, &frame);
        sky_time_build(r->year, r->month, r->day, r->hour, r->minute, r->second, &lat_moved,
                       &lat_frame);
        sky_time_build(r->year, r->month, r->day, r->hour, r->minute, r->second, &lon_moved,
                       &lon_frame);
        sky_time_build(r->year, r->month, r->day, r->hour, r->minute, r->second, &elev_moved,
                       &elev_frame);

        for (int s = 0; s < SKY_VECTORS_STAR_COUNT; ++s) {
            const int slot = SKY_STAR_INDEX(i, s);
            const struct sky_altaz altaz = sky_altaz_from_equatorial((float)fields->ra_hours[slot],
                                                                     (float)fields->dec_degrees[slot],
                                                                     &frame, beacon);
            const float flipped = skytime_normalize_deg(altaz.azimuth_degrees + 180.0f);
            if (abs_delta(fields->azimuth_degrees[slot], (double)flipped) <= az_band) {
                ++flipped_matches;
            }

            const struct sky_altaz lat_altaz = sky_altaz_from_equatorial(
                (float)fields->ra_hours[slot], (float)fields->dec_degrees[slot], &lat_frame,
                &lat_moved);
            const struct sky_altaz lon_altaz = sky_altaz_from_equatorial(
                (float)fields->ra_hours[slot], (float)fields->dec_degrees[slot], &lon_frame,
                &lon_moved);
            const struct sky_altaz elev_altaz = sky_altaz_from_equatorial(
                (float)fields->ra_hours[slot], (float)fields->dec_degrees[slot], &elev_frame,
                &elev_moved);

            if (abs_delta(fields->altitude_degrees[slot], (double)lat_altaz.altitude_degrees) <= alt_band
                && abs_delta(fields->azimuth_degrees[slot], (double)lat_altaz.azimuth_degrees) <= az_band) {
                ++latitude_matches;
            }
            if (abs_delta(fields->altitude_degrees[slot], (double)lon_altaz.altitude_degrees) <= alt_band
                && abs_delta(fields->azimuth_degrees[slot], (double)lon_altaz.azimuth_degrees) <= az_band) {
                ++longitude_matches;
            }
            if (elev_altaz.altitude_degrees == altaz.altitude_degrees
                && elev_altaz.azimuth_degrees == altaz.azimuth_degrees) {
                ++elevation_identical;
            }
        }
    }

    printf("azimuth flip matches %d of %d committed azimuths\n", flipped_matches, total);
    printf("observer latitude change matches %d of %d committed pairs\n", latitude_matches, total);
    printf("observer longitude change matches %d of %d committed pairs\n", longitude_matches, total);
    printf("observer elevation change identical %d of %d committed pairs\n", elevation_identical,
           total);

    if (flipped_matches != 0 || latitude_matches != 0 || longitude_matches != 0
        || elevation_identical != total) {
        ++failures;
        fprintf(stderr, "a horizon convention does not hold: flip %d, lat %d, lon %d, elev %d\n",
                flipped_matches, latitude_matches, longitude_matches, elevation_identical);
    }
}

/* One precession matrix, printed for the Python gate to compare with
 * skymodel.coordinates.precession_matrix, and checked here for the two properties
 * that do not need a reference: the identity at T = 0 (the series are written so
 * that every angle vanishes at the epoch) and orthonormality everywhere else. */
static void print_matrix(const char *label, const struct sky_time *frame, double identity_band,
                         double orthonormal_band) {
    float matrix[3][3];
    sky_precession_matrix(frame, matrix);

    printf("precmat %s %.17g", label, frame->t_centuries);
    for (int row = 0; row < 3; ++row) {
        for (int col = 0; col < 3; ++col) {
            printf(" %.9g", (double)matrix[row][col]);
        }
    }
    printf("\n");

    for (int row = 0; row < 3; ++row) {
        for (int col = 0; col < 3; ++col) {
            const double want = (row == col) ? 1.0 : 0.0;
            const double dot = (double)matrix[row][0] * (double)matrix[col][0]
                             + (double)matrix[row][1] * (double)matrix[col][1]
                             + (double)matrix[row][2] * (double)matrix[col][2];
            const double band = (frame->t_centuries == 0.0) ? identity_band : orthonormal_band;
            if (abs_delta(want, dot) > band) {
                ++failures;
                fprintf(stderr, "%s matrix: rows %d.%d dot %.9f want %.1f band %.1e\n", label, row, col,
                        dot, want, band);
            }
        }
    }
}

/* The invariants the committed vectors lean on but do not themselves state: a
 * unit vector is unit length and points where its (ra, dec) says, a (ra, dec)
 * survives unit vector and precession at the epoch, and the ecliptic rotation is
 * the mean obliquity of the date. */
static void check_invariants(const struct sky_time *epoch, double obliquity_at_epoch) {
    const float ra_inputs[4] = {0.0f, 6.0f, 0.0f, 12.0f};
    const float dec_inputs[4] = {0.0f, 0.0f, 90.0f, -90.0f};
    const float want[4][3] = {{1.0f, 0.0f, 0.0f}, {0.0f, 1.0f, 0.0f}, {0.0f, 0.0f, 1.0f},
                              {0.0f, 0.0f, -1.0f}};

    for (size_t i = 0; i < ARRAY_COUNT(ra_inputs); ++i) {
        struct sky_vector vector;
        sky_unit_vector(ra_inputs[i], dec_inputs[i], &vector);
        for (int axis = 0; axis < 3; ++axis) {
            const float component = (axis == 0) ? vector.x : (axis == 1) ? vector.y : vector.z;
            if (abs_delta((double)want[i][axis], (double)component) > 1e-6) {
                ++failures;
                fprintf(stderr, "unit_vector(%.1f, %+.1f) axis %d is %.9f, want %.1f\n",
                        (double)ra_inputs[i], (double)dec_inputs[i], axis, (double)component,
                        (double)want[i][axis]);
            }
        }
    }

    for (int s = 0; s < SKY_VECTORS_STAR_COUNT; ++s) {
        struct sky_vector vector;
        sky_unit_vector((float)SKY_STAR_INPUT_RA_HOURS[s], (float)SKY_STAR_INPUT_DEC_DEGREES[s],
                        &vector);
        const double length = sqrt((double)vector.x * vector.x + (double)vector.y * vector.y
                                   + (double)vector.z * vector.z);
        if (abs_delta(1.0, length) > 1e-6) {
            ++failures;
            fprintf(stderr, "star %d unit vector length is %.9f\n", s, length);
        }

        /* At the epoch the precession matrix is the identity, so precess is a
         * round trip through atan2 and has to land back on the input. */
        struct sky_radec round_trip;
        sky_precess((float)SKY_STAR_INPUT_RA_HOURS[s], (float)SKY_STAR_INPUT_DEC_DEGREES[s], epoch,
                    &round_trip);
        if (abs_delta((double)SKY_STAR_INPUT_RA_HOURS[s], (double)round_trip.ra_hours) > 1e-5) {
            ++failures;
            fprintf(stderr, "star %d ra round trip at the epoch: %.9f from %.9f\n", s,
                    (double)round_trip.ra_hours, SKY_STAR_INPUT_RA_HOURS[s]);
        }
        if (abs_delta((double)SKY_STAR_INPUT_DEC_DEGREES[s], (double)round_trip.dec_degrees) > 1e-4) {
            ++failures;
            fprintf(stderr, "star %d dec round trip at the epoch: %.9f from %.9f\n", s,
                    (double)round_trip.dec_degrees, SKY_STAR_INPUT_DEC_DEGREES[s]);
        }
    }

    if (abs_delta(23.439291, obliquity_at_epoch) > 1e-6) {
        ++failures;
        fprintf(stderr, "mean obliquity at the epoch is %.9f, want 23.439291\n", obliquity_at_epoch);
    }

    struct sky_vector pole;
    struct sky_vector equinox;
    struct sky_radec pole_radec;
    struct sky_radec equinox_radec;
    pole.x = 0.0f;
    pole.y = 0.0f;
    pole.z = 1.0f;
    equinox.x = 1.0f;
    equinox.y = 0.0f;
    equinox.z = 0.0f;
    sky_radec_from_vector(&pole, epoch, &pole_radec);
    sky_radec_from_vector(&equinox, epoch, &equinox_radec);

    const float pole_dec_want = 90.0f - sky_mean_obliquity_degrees(epoch);
    if (abs_delta((double)pole_dec_want, (double)pole_radec.dec_degrees) > 1e-3
        || abs_delta(18.0, (double)pole_radec.ra_hours) > 1e-2) {
        ++failures;
        fprintf(stderr, "ecliptic pole: %.9f h %+.9f deg, want 18 h %+.9f deg\n",
                (double)pole_radec.ra_hours, (double)pole_radec.dec_degrees,
                (double)pole_dec_want);
    }
    if (abs_delta(0.0, (double)equinox_radec.ra_hours) > 1e-2
        || abs_delta(0.0, (double)equinox_radec.dec_degrees) > 1e-3) {
        ++failures;
        fprintf(stderr, "equinox: %.9f h %+.9f deg, want 0 h 0 deg\n", (double)equinox_radec.ra_hours,
                (double)equinox_radec.dec_degrees);
    }
}

int main(void) {
    const double ra_band = band_of(SKY_TOLERANCES_HOURS, ARRAY_COUNT(SKY_TOLERANCES_HOURS),
                                   "stars.ra_hours");
    const double lst_band = band_of(SKY_TOLERANCES_HOURS, ARRAY_COUNT(SKY_TOLERANCES_HOURS),
                                    "lst_hours");
    const double dec_band = band_of(SKY_TOLERANCES_DEGREES, ARRAY_COUNT(SKY_TOLERANCES_DEGREES),
                                    "stars.dec_degrees");
    const double alt_band = band_of(SKY_TOLERANCES_DEGREES, ARRAY_COUNT(SKY_TOLERANCES_DEGREES),
                                    "stars.altitude_degrees");
    const double az_band = band_of(SKY_TOLERANCES_DEGREES, ARRAY_COUNT(SKY_TOLERANCES_DEGREES),
                                   "stars.azimuth_degrees");

    /* The committed Beacon record, held by the library itself, has to be the
     * record the vectors were computed at -- compared as the float32 the header's
     * six-decimal numbers become. */
    if ((float)SKY_OBSERVER_LATITUDE_DEGREES != sky_observer_beacon.latitude_degrees
        || (float)SKY_OBSERVER_LONGITUDE_DEGREES != sky_observer_beacon.longitude_degrees
        || (float)SKY_OBSERVER_ELEVATION_M != sky_observer_beacon.elevation_m) {
        ++failures;
        fprintf(stderr, "sky_observer_beacon is %.9f %.9f %.9f, the header says %.6f %.6f %.6f\n",
                (double)sky_observer_beacon.latitude_degrees, (double)sky_observer_beacon.longitude_degrees,
                (double)sky_observer_beacon.elevation_m, SKY_OBSERVER_LATITUDE_DEGREES,
                SKY_OBSERVER_LONGITUDE_DEGREES, SKY_OBSERVER_ELEVATION_M);
    }
    printf("beacon %.17g %.17g %.17g\n", (double)sky_observer_beacon.latitude_degrees,
           (double)sky_observer_beacon.longitude_degrees, (double)sky_observer_beacon.elevation_m);

    const struct sky_observer beacon = SKY_OBSERVER_BEACON;
    const SkyStarFields fields[3] = {
        {"beacon", SKY_STARS_RA_HOURS, SKY_STARS_DEC_DEGREES, SKY_STARS_ALTITUDE_DEGREES,
         SKY_STARS_AZIMUTH_DEGREES, SKY_LST_HOURS},
        {SKY_SITE_XCHECK_SITES[0].key, SKY_SITE_XCHECK_ARCTIC_STARS_RA_HOURS,
         SKY_SITE_XCHECK_ARCTIC_STARS_DEC_DEGREES, SKY_SITE_XCHECK_ARCTIC_STARS_ALTITUDE_DEGREES,
         SKY_SITE_XCHECK_ARCTIC_STARS_AZIMUTH_DEGREES, SKY_SITE_XCHECK_ARCTIC_LST_HOURS},
        {SKY_SITE_XCHECK_SITES[1].key, SKY_SITE_XCHECK_ANTARCTIC_STARS_RA_HOURS,
         SKY_SITE_XCHECK_ANTARCTIC_STARS_DEC_DEGREES, SKY_SITE_XCHECK_ANTARCTIC_STARS_ALTITUDE_DEGREES,
         SKY_SITE_XCHECK_ANTARCTIC_STARS_AZIMUTH_DEGREES, SKY_SITE_XCHECK_ANTARCTIC_LST_HOURS},
    };
    const struct sky_observer sites[3] = {
        beacon,
        {(float)SKY_SITE_XCHECK_SITES[0].latitude_degrees, (float)SKY_SITE_XCHECK_SITES[0].longitude_degrees,
         (float)SKY_SITE_XCHECK_SITES[0].elevation_m},
        {(float)SKY_SITE_XCHECK_SITES[1].latitude_degrees, (float)SKY_SITE_XCHECK_SITES[1].longitude_degrees,
         (float)SKY_SITE_XCHECK_SITES[1].elevation_m},
    };

    struct SiteWorst worsts[3] = {{0.0, 0.0, 0.0, 0.0, 0.0}, {0.0, 0.0, 0.0, 0.0, 0.0},
                                  {0.0, 0.0, 0.0, 0.0, 0.0}};
    for (size_t i = 0; i < ARRAY_COUNT(fields); ++i) {
        check_site(SKY_INSTANTS, SKY_INSTANT_STRINGS, SKY_VECTORS_INSTANT_COUNT, &sites[i],
                   &fields[i], ra_band, dec_band, alt_band, az_band, lst_band, &worsts[i]);
    }
    check_conventions(&beacon, &fields[0], alt_band, az_band);

    /* A frame at the epoch: T = 0, and the two instants at the ends of the
     * committed range, so the matrices printed are the ones the model range
     * actually reaches as well as the round endpoint centuries. */
    const struct sky_time epoch = {2451545.0, 0.0, 0.0f, 0.0f};
    const struct sky_time far_past = {2415385.0, -1.0, 0.0f, 0.0f};
    const struct sky_time half_past = {2433147.5, -0.5, 0.0f, 0.0f};
    const struct sky_time half_future = {2469942.5, 0.5, 0.0f, 0.0f};
    struct sky_time first_frame;
    struct sky_time last_frame;
    sky_time_build(SKY_INSTANTS[0].year, SKY_INSTANTS[0].month, SKY_INSTANTS[0].day,
                   SKY_INSTANTS[0].hour, SKY_INSTANTS[0].minute, SKY_INSTANTS[0].second, &beacon,
                   &first_frame);
    sky_time_build(SKY_INSTANTS[SKY_VECTORS_INSTANT_COUNT - 1].year,
                   SKY_INSTANTS[SKY_VECTORS_INSTANT_COUNT - 1].month,
                   SKY_INSTANTS[SKY_VECTORS_INSTANT_COUNT - 1].day,
                   SKY_INSTANTS[SKY_VECTORS_INSTANT_COUNT - 1].hour,
                   SKY_INSTANTS[SKY_VECTORS_INSTANT_COUNT - 1].minute,
                   SKY_INSTANTS[SKY_VECTORS_INSTANT_COUNT - 1].second, &beacon, &last_frame);

    /* At T = 0 the matrix is the identity but written as cos^2 + sin^2, so its
     * diagonal carries float32 rounding; the off-diagonals are differences of
     * equal products and land on zero. */
    print_matrix("epoch", &epoch, 3e-7, 2e-6);
    print_matrix("far_past", &far_past, 3e-7, 2e-6);
    print_matrix("half_past", &half_past, 3e-7, 2e-6);
    print_matrix("half_future", &half_future, 3e-7, 2e-6);
    print_matrix("first_instant", &first_frame, 3e-7, 2e-6);
    print_matrix("last_instant", &last_frame, 3e-7, 2e-6);

    printf("obliquity 0 %s %.17g\n", SKY_INSTANT_STRINGS[0],
           (double)sky_mean_obliquity_degrees(&first_frame));
    printf("obliquity %d %s %.17g\n", SKY_VECTORS_INSTANT_COUNT - 1,
           SKY_INSTANT_STRINGS[SKY_VECTORS_INSTANT_COUNT - 1],
           (double)sky_mean_obliquity_degrees(&last_frame));
    printf("obliquity epoch %.17g\n", (double)sky_mean_obliquity_degrees(&epoch));

    check_invariants(&epoch, (double)sky_mean_obliquity_degrees(&epoch));

    for (size_t i = 0; i < ARRAY_COUNT(fields); ++i) {
        const struct SiteWorst *w = &worsts[i];
        printf("worst %s ra delta %.3e hours (band %.1e)\n", fields[i].name, w->ra, ra_band);
        printf("worst %s dec delta %.3e degrees (band %.1e)\n", fields[i].name, w->dec, dec_band);
        printf("worst %s altitude delta %.3e degrees (band %.1e)\n", fields[i].name, w->altitude,
               alt_band);
        printf("worst %s azimuth delta %.3e degrees (band %.1e)\n", fields[i].name, w->azimuth,
               az_band);
        printf("worst %s lst delta %.3e hours (band %.1e)\n", fields[i].name, w->lst, lst_band);
    }

    if (failures != 0) {
        fprintf(stderr, "%d coords vector failures\n", failures);
        return 1;
    }
    printf("coords vectors OK\n");
    return 0;
}
