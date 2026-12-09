/* tests/c/time_main.c -- the C-side check of src/sky/time.c against the
 * committed vector contract in tests/vectors/sky_vectors.h.
 *
 * Compiled and run by tests/test_sky_time.py with the library's own flags,
 * alongside src/sky/time.c.  It reads the committed numbers, and their
 * tolerance bands, out of the generated header by field name rather than
 * restating them here, so a changed band or a changed vector changes what this
 * checks.
 *
 * Exit status 0 means every comparison held.  Every miss prints the instant,
 * the field, the committed value, the computed value and the band.  The last
 * lines report the worst delta of each family so the Python gate can pin them.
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

static double wrap24(double hours) {
    double wrapped = fmod(hours, 24.0);
    return (wrapped < 0.0) ? wrapped + 24.0 : wrapped;
}

static void compare(const char *field, const char *instant, double committed,
                    double computed, double band) {
    const double delta = abs_delta(committed, computed);
    if (!(delta <= band)) {
        ++failures;
        fprintf(stderr, "%s %s: committed %.6f computed %.9f delta %.3e band %.1e\n",
                instant, field, committed, computed, delta, band);
    }
}

static double worst(double current, double candidate) {
    return (candidate > current) ? candidate : current;
}

/* The index of the acceptance instant 2000-01-01T12:00:00Z in the committed
 * table, so the epoch check compares against committed data. */
static int j2000_index(void) {
    for (int i = 0; i < SKY_VECTORS_INSTANT_COUNT; ++i) {
        const SkyInstant *r = &SKY_INSTANTS[i];
        if (r->year == 2000 && r->month == 1 && r->day == 1 && r->hour == 12 && r->minute == 0
            && r->second == 0) {
            return i;
        }
    }
    fprintf(stderr, "the committed instants do not contain 2000-01-01T12:00:00Z\n");
    exit(2);
}

int main(void) {
    const double jd_band = band_of(SKY_TOLERANCES_DAYS, ARRAY_COUNT(SKY_TOLERANCES_DAYS), "jd");
    const double gmst_band =
        band_of(SKY_TOLERANCES_HOURS, ARRAY_COUNT(SKY_TOLERANCES_HOURS), "gmst_hours");
    const double lst_band =
        band_of(SKY_TOLERANCES_HOURS, ARRAY_COUNT(SKY_TOLERANCES_HOURS), "lst_hours");
    const float longitude = (float)SKY_OBSERVER_LONGITUDE_DEGREES;
    const struct sky_observer site = {(float)SKY_OBSERVER_LATITUDE_DEGREES, longitude,
                                      (float)SKY_OBSERVER_ELEVATION_M};

    double worst_jd = 0.0;
    double worst_gmst = 0.0;
    double worst_lst = 0.0;
    double worst_offset = 0.0;
    double worst_centuries = 0.0;
    double worst_frame = 0.0;

    /* The acceptance criterion: the epoch JD comes back exactly, not merely
     * inside the 1e-6 day band. */
    const int epoch = j2000_index();
    const double j2000_jd =
        skytime_jd_from_utc(2000, 1, 1, 12, 0, 0);
    if (j2000_jd != SKY_INSTANTS[epoch].jd) {
        ++failures;
        fprintf(stderr, "J2000: committed %.6f computed %.9f (want the same double)\n",
                SKY_INSTANTS[epoch].jd, j2000_jd);
    } else {
        printf("epoch jd exact %.6f from (%d, 1, 1, 12, 0, 0)\n", j2000_jd, 2000);
    }

    for (int i = 0; i < SKY_VECTORS_INSTANT_COUNT; ++i) {
        const SkyInstant *r = &SKY_INSTANTS[i];
        const char *instant = SKY_INSTANT_STRINGS[i];

        const double jd = skytime_jd_from_utc(r->year, r->month, r->day, r->hour, r->minute,
                                              r->second);
        const double gmst = skytime_gmst_hours(jd);
        const double lst = skytime_lst_hours(gmst, longitude);

        compare("jd", instant, r->jd, jd, jd_band);
        compare("gmst_hours", instant, SKY_GMST_HOURS[i], gmst, gmst_band);
        compare("lst_hours", instant, SKY_LST_HOURS[i], lst, lst_band);
        worst_jd = worst(worst_jd, abs_delta(r->jd, jd));
        worst_gmst = worst(worst_gmst, abs_delta(SKY_GMST_HOURS[i], gmst));
        worst_lst = worst(worst_lst, abs_delta(SKY_LST_HOURS[i], lst));

        /* The full-precision GMST row tests/test_sky_time.py asserts against
         * skymodel.timeutils.gmst_hours to 1e-12 hours: the precession-sign fix
         * moves the window endpoints by ~7e-11 hours, three orders below the
         * committed 1e-5 hour band above, so only a row this precise sees it.
         * The jd rides along so the Python side feeds the very double this GMST
         * was computed from. */
        printf("gmst full %s jd %.17g gmst %.17g\n", instant, jd, gmst);

        /* The sign convention the committed LST is built on: GMST plus the
         * east-positive longitude, so Beacon's offset is -4.931420 h and every
         * instant shares it.  Feeding the longitude with the other sign has to
         * miss, which is what makes this a sign test and not a tautology. */
        const double offset = wrap24(lst - gmst);
        const double committed_offset = wrap24(SKY_OBSERVER_LST_OFFSET_HOURS);
        compare("lst_offset_hours", instant, committed_offset, offset, lst_band);
        const double flipped = wrap24(skytime_lst_hours(gmst, -longitude) - gmst);
        if (abs_delta(flipped, committed_offset) <= lst_band) {
            ++failures;
            fprintf(stderr, "%s lst sign: east-negative longitude also matches the offset\n",
                    instant);
        }
        worst_offset = worst(worst_offset, abs_delta(committed_offset, offset));

        /* The once-per-frame build fills the same four fields. */
        struct sky_time frame;
        sky_time_build(r->year, r->month, r->day, r->hour, r->minute, r->second, &site, &frame);
        compare("sky_time.jd", instant, r->jd, frame.jd, jd_band);
        compare("sky_time.gmst_hours", instant, SKY_GMST_HOURS[i], (double)frame.gmst_hours,
                gmst_band);
        compare("sky_time.lst_hours", instant, SKY_LST_HOURS[i], (double)frame.lst_hours,
                lst_band);
        /* T is made of the computed JD, so its exact check is against the same
         * arithmetic on that JD; against the 6-decimal committed JD it only has
         * to hold within the committed JD band converted to centuries. */
        const double from_frame_jd = skytime_julian_centuries(jd, SKY_INSTANTS[epoch].jd);
        compare("sky_time.t_centuries", instant, from_frame_jd, frame.t_centuries, 1e-15);
        const double from_committed_jd = (r->jd - SKY_INSTANTS[epoch].jd) / 36525.0;
        compare("sky_time.t_centuries (committed jd)", instant, from_committed_jd,
                frame.t_centuries, jd_band / 36525.0);
        worst_centuries = worst(worst_centuries, abs_delta(from_committed_jd, frame.t_centuries));
        worst_frame = worst(worst_frame, abs_delta(lst, (double)frame.lst_hours));

        if (!(frame.gmst_hours >= 0.0f && frame.gmst_hours < 24.0f)) {
            ++failures;
            fprintf(stderr, "%s sky_time.gmst_hours %.9f is outside [0, 24)\n", instant,
                    (double)frame.gmst_hours);
        }
        if (!(frame.lst_hours >= 0.0f && frame.lst_hours < 24.0f)) {
            ++failures;
            fprintf(stderr, "%s sky_time.lst_hours %.9f is outside [0, 24)\n", instant,
                    (double)frame.lst_hours);
        }
    }

    /* The two public float wrappers: inside the band on both sides of zero and
     * past more than one full turn. */
    const float deg_inputs[7] = {0.0f, 359.9f, 360.0f, 370.0f, -10.0f, -370.0f, -10000.0f};
    const float hour_inputs[7] = {0.0f, 23.9f, 24.0f, 25.0f, -1.0f, -25.0f, -1000.0f};
    for (size_t i = 0; i < ARRAY_COUNT(deg_inputs); ++i) {
        const float deg = skytime_normalize_deg(deg_inputs[i]);
        const float hours = skytime_normalize_hours(hour_inputs[i]);
        if (!(deg >= 0.0f && deg < 360.0f)) {
            ++failures;
            fprintf(stderr, "normalize_deg(%+.4f) = %+.6f is outside [0, 360)\n", deg_inputs[i],
                    (double)deg);
        }
        if (!(hours >= 0.0f && hours < 24.0f)) {
            ++failures;
            fprintf(stderr, "normalize_hours(%+.4f) = %+.6f is outside [0, 24)\n", hour_inputs[i],
                    (double)hours);
        }
    }
    const float deg_wrap = skytime_normalize_deg(-10.0f);
    const float hour_wrap = skytime_normalize_hours(-1.0f);
    if (abs_delta((double)deg_wrap, 350.0) > 1e-3 || abs_delta((double)hour_wrap, 23.0) > 1e-5) {
        ++failures;
        fprintf(stderr, "normalize_deg(-10) = %+.6f, normalize_hours(-1) = %+.6f\n", (double)deg_wrap,
                (double)hour_wrap);
    }

    printf("worst jd delta %.3e days (band %.1e)\n", worst_jd, jd_band);
    printf("worst gmst delta %.3e hours (band %.1e)\n", worst_gmst, gmst_band);
    printf("worst lst delta %.3e hours (band %.1e)\n", worst_lst, lst_band);
    printf("worst lst offset delta %.3e hours (band %.1e)\n", worst_offset, lst_band);
    printf("worst t_centuries delta %.3e centuries (band %.1e, the jd band / 36525)\n",
           worst_centuries, jd_band / 36525.0);
    printf("worst frame lst vs lst_hours delta %.3e hours (the float32 store)\n", worst_frame);

    if (failures != 0) {
        fprintf(stderr, "%d time vector failures\n", failures);
        return 1;
    }
    printf("time vectors OK\n");
    return 0;
}
