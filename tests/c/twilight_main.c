/* tests/c/twilight_main.c -- the C-side check of src/sky/twilight.c against the
 * committed class strings in tests/vectors/sky_vectors.h.
 *
 * Compiled and run by tests/test_sky_twilight_c.py with the library's own flags,
 * alongside src/sky/twilight.c and the four files its altitude comes from
 * (sun.c, coords.c, time.c, observer.c).  Like tests/c/sun_main.c it reads the
 * committed strings out of the generated header by name rather than restating them,
 * so a changed class vector changes what this checks.
 *
 * What it holds twilight.c to:
 *
 *   1. class: sky_twilight_class_at is the committed twilight.class string,
 *      character for character, at each of the 20 instants at Beacon and at the
 *      arctic and antarctic cross-check sites -- 60 exact comparisons, no band,
 *      because a class is a categorical quantity (SKY_CATEGORICAL_FIELDS);
 *   2. the ladder on its own: sky_twilight_class of each committed
 *      twilight.sun_altitude_degrees is that record's committed class, so the
 *      threshold table is right even if the Sun that feeds it were wrong;
 *   3. the four boundaries: the class changes exactly at -0.8333, -6, -12 and -18
 *      degrees -- the smallest float at or above a limit is the brighter class and
 *      the largest float below it is the dimmer one, with each side within one
 *      float32 ulp of the limit, which is what a double threshold promises and a
 *      float32 one cannot (docs/ACCURACY.md "Stays double");
 *   4. the names: only the five committed ladder strings are ever returned, and a
 *      repeated call returns the same pointer, i.e. a static table rather than a
 *      fresh string.
 *
 * Exit status 0 means every comparison held.  Every miss prints the instant, the
 * site, the committed string and the returned one.  The last lines report the
 * mismatch counts and the four boundaries so the Python gate can pin them.
 */

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

#define TWILIGHT_INSTANT_COUNT ((int)(sizeof(SKY_INSTANTS) / sizeof((SKY_INSTANTS)[0])))

/* The five committed rung names, spelled here only to compare against and to
 * classify the boundary sides; the vectors header carries the classes themselves. */
#define TWILIGHT_LADDER_COUNT 5
static const char *const TWILIGHT_LADDER[TWILIGHT_LADDER_COUNT] = {
    "night", "astronomical", "nautical", "civil", "day"
};

/* The four limits, in degrees, as docs/ACCURACY.md and skymodel.twilight name them,
 * paired with the class each one opens (the brighter side of the boundary).  The
 * Python gate pins these literals to skymodel.twilight's constants and to the
 * declarations in src/sky/twilight.c, so they are restated once rather than twice. */
struct Threshold {
    const char *name;
    double limit_degrees;
    const char *brighter;
    const char *dimmer;
};

static const struct Threshold TWILIGHT_THRESHOLDS[4] = {
    {"HORIZON_DEG", -0.8333, "day", "civil"},
    {"CIVIL_LIMIT", -6.0, "civil", "nautical"},
    {"NAUTICAL_LIMIT", -12.0, "nautical", "astronomical"},
    {"ASTRONOMICAL_LIMIT", -18.0, "astronomical", "night"},
};

static int failures;

/* One site's committed twilight columns: Beacon's own, or a cross-check site's. */
struct TwilightColumns {
    const char *label;
    struct sky_observer observer;
    const char *const *class_name;
    const double *altitude_degrees;
};

static void report_class(const struct TwilightColumns *site, int instant, const char *kind,
                         const char *want, const char *got) {
    ++failures;
    fprintf(stderr, "%s %s at %s: committed %s, computed %s\n", site->label, kind,
            SKY_INSTANT_STRINGS[instant], want, got);
}

/* The smallest float32 value that is at or above a double limit, and the largest
 * one strictly below it: the two altitudes a ladder must disagree about. */
static float float_at_or_above(double limit_degrees) {
    float candidate = (float)limit_degrees;

    if ((double)candidate >= limit_degrees) {
        return candidate;
    }
    return nextafterf(candidate, FLT_MAX);
}

/* The boundary at one limit: the classes the two straddling float32 altitudes get,
 * and how far each sits from the limit.  A limit compared in float32 would show up
 * here as a boundary displaced by up to 1e-7 degrees, which is the failure
 * docs/ACCURACY.md says must not happen; at most a couple of float32 ulps of the
 * altitude itself may separate the two sides. */
static void check_threshold(const struct Threshold *threshold) {
    const float at_or_above = float_at_or_above(threshold->limit_degrees);
    const float below = nextafterf(at_or_above, -FLT_MAX);
    const char *upper_class = sky_twilight_class(at_or_above);
    const char *lower_class = sky_twilight_class(below);
    const double limit = fabs(threshold->limit_degrees);
    /* Two ulps of a float32 is 2.4e-7 of the value, with room for the rounding of
     * the limit itself: a boundary anywhere outside that is a moved boundary. */
    const double slack = limit * 3.0e-7;
    const double upper_gap = (double)at_or_above - threshold->limit_degrees;
    const double lower_gap = threshold->limit_degrees - (double)below;

    if (strcmp(upper_class, threshold->brighter) != 0) {
        ++failures;
        fprintf(stderr, "threshold %s: the float32 altitude %.9f at or above %.9f is %s, not %s\n",
                threshold->name, (double)at_or_above, threshold->limit_degrees, upper_class,
                threshold->brighter);
    }
    if (strcmp(lower_class, threshold->dimmer) != 0) {
        ++failures;
        fprintf(stderr, "threshold %s: the float32 altitude %.9f just below %.9f is %s, not %s\n",
                threshold->name, (double)below, threshold->limit_degrees, lower_class,
                threshold->dimmer);
    }
    if (!(upper_gap >= 0.0 && upper_gap <= slack)) {
        ++failures;
        fprintf(stderr, "threshold %s: %.9f is %.3e from the limit %.9f, outside the %.1e slack\n",
                threshold->name, (double)at_or_above, upper_gap, threshold->limit_degrees, slack);
    }
    if (!(lower_gap > 0.0 && lower_gap <= slack)) {
        ++failures;
        fprintf(stderr, "threshold %s: %.9f is %.3e from the limit %.9f, outside the %.1e slack\n",
                threshold->name, (double)below, lower_gap, threshold->limit_degrees, slack);
    }

    printf("threshold %s limit %.9f at_or_above %.9f class %s below %.9f class %s\n",
           threshold->name, threshold->limit_degrees, (double)at_or_above, upper_class,
           (double)below, lower_class);
}

/* One instant at one site: the class the ladder gives that site and instant, the
 * class the same ladder gives the committed altitude, and the committed string. */
static void check_instant(const struct TwilightColumns *site, int instant, int *class_misses,
                          int *ladder_misses) {
    const SkyInstant *entry = &SKY_INSTANTS[instant];
    struct sky_time frame;

    sky_time_build(entry->year, entry->month, entry->day, entry->hour, entry->minute,
                   entry->second, &site->observer, &frame);

    const float altitude = sky_sun_altitude(&frame, &site->observer);
    const char *class_at = sky_twilight_class_at(&frame, &site->observer);
    const char *class_of_altitude = sky_twilight_class(altitude);
    const char *class_of_committed = sky_twilight_class((float)site->altitude_degrees[instant]);

    if (strcmp(class_at, site->class_name[instant]) != 0) {
        ++(*class_misses);
        report_class(site, instant, "twilight.class", site->class_name[instant], class_at);
    }
    if (strcmp(class_of_committed, site->class_name[instant]) != 0) {
        ++(*ladder_misses);
        report_class(site, instant, "ladder of committed altitude", site->class_name[instant],
                     class_of_committed);
    }
    /* The two entry points are one decision on one number: the class at an instant
     * is the class of that instant's own Sun altitude. */
    if (strcmp(class_at, class_of_altitude) != 0) {
        ++(*ladder_misses);
        report_class(site, instant, "sky_twilight_class_at vs sky_twilight_class",
                     class_of_altitude, class_at);
    }
}

/* The returned name is always one of the five ladder strings, and the same class
 * always comes back as the same pointer: a static table, not a fresh string. */
static void check_names(void) {
    static const float altitudes[8] = {-89.0f, -20.0f, -18.0f, -13.0f, -7.0f, -1.0f, 0.0f, 80.0f};
    const char *seen[TWILIGHT_LADDER_COUNT];

    for (size_t i = 0; i < TWILIGHT_LADDER_COUNT; ++i) {
        seen[i] = NULL;
    }
    for (size_t i = 0; i < (sizeof(altitudes) / sizeof((altitudes)[0])); ++i) {
        const char *name = sky_twilight_class(altitudes[i]);
        int index = -1;

        for (size_t candidate = 0; candidate < TWILIGHT_LADDER_COUNT; ++candidate) {
            if (strcmp(name, TWILIGHT_LADDER[candidate]) == 0) {
                index = (int)candidate;
            }
        }
        if (index < 0) {
            ++failures;
            fprintf(stderr, "sky_twilight_class(%.1f) returned %s, which is not a ladder name\n",
                    (double)altitudes[i], name);
            continue;
        }
        seen[index] = name;
    }

    for (size_t i = 0; i < TWILIGHT_LADDER_COUNT; ++i) {
        if (seen[i] == NULL) {
            ++failures;
            fprintf(stderr, "no altitude in the sweep reaches the ladder name %s\n",
                    TWILIGHT_LADDER[i]);
        }
    }

    if (sky_twilight_class(-89.0f) != sky_twilight_class(-20.0f)) {
        ++failures;
        fprintf(stderr, "two night altitudes returned different string objects, so the names are "
                        "not a static table\n");
    }
    if (sky_twilight_class(80.0f) != sky_twilight_class(81.5f)) {
        ++failures;
        fprintf(stderr, "two day altitudes returned different string objects, so the names are "
                        "not a static table\n");
    }
}

/* The instant the ticket's twilight contract is quoted at, printed so the Python
 * gate can pin the class against tests/vectors/model_outputs.json. */
#define TWILIGHT_REFERENCE_INSTANT "2026-11-29T03:00:00Z"

int main(void) {
    if (TWILIGHT_INSTANT_COUNT != SKY_VECTORS_INSTANT_COUNT) {
        fprintf(stderr, "the header has %d instants, this file walks %d\n", SKY_VECTORS_INSTANT_COUNT,
                TWILIGHT_INSTANT_COUNT);
        return 2;
    }

    /* The ladder reads sky_sun_altitude, so the site it is asked about has to be the
     * site the committed classes were computed at. */
    if ((float)SKY_OBSERVER_LATITUDE_DEGREES != sky_observer_beacon.latitude_degrees
        || (float)SKY_OBSERVER_LONGITUDE_DEGREES != sky_observer_beacon.longitude_degrees
        || (float)SKY_OBSERVER_ELEVATION_M != sky_observer_beacon.elevation_m) {
        ++failures;
        fprintf(stderr, "sky_observer_beacon is not the observer the twilight vectors are "
                        "written at\n");
    }

    struct TwilightColumns sites[3];
    sites[0].label = "beacon";
    sites[0].observer = SKY_OBSERVER_BEACON;
    sites[0].class_name = SKY_TWILIGHT_CLASS;
    sites[0].altitude_degrees = SKY_TWILIGHT_SUN_ALTITUDE_DEGREES;
    sites[1].label = SKY_SITE_XCHECK_SITES[0].key;
    sites[1].observer.latitude_degrees = (float)SKY_SITE_XCHECK_SITES[0].latitude_degrees;
    sites[1].observer.longitude_degrees = (float)SKY_SITE_XCHECK_SITES[0].longitude_degrees;
    sites[1].observer.elevation_m = (float)SKY_SITE_XCHECK_SITES[0].elevation_m;
    sites[1].class_name = SKY_SITE_XCHECK_ARCTIC_TWILIGHT_CLASS;
    sites[1].altitude_degrees = SKY_SITE_XCHECK_ARCTIC_SUN_ALTITUDE_DEGREES;
    sites[2].label = SKY_SITE_XCHECK_SITES[1].key;
    sites[2].observer.latitude_degrees = (float)SKY_SITE_XCHECK_SITES[1].latitude_degrees;
    sites[2].observer.longitude_degrees = (float)SKY_SITE_XCHECK_SITES[1].longitude_degrees;
    sites[2].observer.elevation_m = (float)SKY_SITE_XCHECK_SITES[1].elevation_m;
    sites[2].class_name = SKY_SITE_XCHECK_ANTARCTIC_TWILIGHT_CLASS;
    sites[2].altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_SUN_ALTITUDE_DEGREES;

    int total_class_misses = 0;
    int total_ladder_misses = 0;
    for (size_t site = 0; site < (sizeof(sites) / sizeof((sites)[0])); ++site) {
        int class_misses = 0;
        int ladder_misses = 0;

        for (int instant = 0; instant < TWILIGHT_INSTANT_COUNT; ++instant) {
            check_instant(&sites[site], instant, &class_misses, &ladder_misses);
        }

        total_class_misses += class_misses;
        total_ladder_misses += ladder_misses;
        printf("site %s twilight class mismatches %d of %d\n", sites[site].label, class_misses,
               TWILIGHT_INSTANT_COUNT);
        printf("site %s ladder mismatches %d of %d\n", sites[site].label, ladder_misses,
               TWILIGHT_INSTANT_COUNT);
    }
    printf("twilight class mismatches %d over %d site instants\n", total_class_misses,
           (int)(sizeof(sites) / sizeof((sites)[0])) * TWILIGHT_INSTANT_COUNT);

    const size_t threshold_count = sizeof(TWILIGHT_THRESHOLDS) / sizeof((TWILIGHT_THRESHOLDS)[0]);
    for (size_t threshold = 0; threshold < threshold_count; ++threshold) {
        check_threshold(&TWILIGHT_THRESHOLDS[threshold]);
    }

    check_names();

    {
        int reference = -1;
        for (int instant = 0; instant < TWILIGHT_INSTANT_COUNT; ++instant) {
            if (strcmp(SKY_INSTANT_STRINGS[instant], TWILIGHT_REFERENCE_INSTANT) == 0) {
                reference = instant;
            }
        }
        if (reference < 0) {
            fprintf(stderr, "the committed instants do not contain %s\n", TWILIGHT_REFERENCE_INSTANT);
            return 2;
        }
        struct sky_time frame;
        const SkyInstant *entry = &SKY_INSTANTS[reference];
        sky_time_build(entry->year, entry->month, entry->day, entry->hour, entry->minute,
                       entry->second, &sites[0].observer, &frame);
        printf("reference %s altitude %.9f class %s\n", TWILIGHT_REFERENCE_INSTANT,
               (double)sky_sun_altitude(&frame, &sites[0].observer),
               sky_twilight_class_at(&frame, &sites[0].observer));
    }

    if (failures) {
        fprintf(stderr, "%d twilight vector failures\n", failures);
        return 1;
    }
    printf("twilight vectors OK\n");
    return 0;
}
