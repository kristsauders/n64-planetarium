/* tests/c/final_acceptance_main.c -- the N64P-7 final acceptance harness.
 *
 * A data emitter, not a checker: it walks the portable units the ticket
 * (docs/specs/N64P-7-prd.yaml) put the behaviour in -- src/sky/localtime.c
 * for the local-to-UTC conversion, the set-time editor's field steps and the
 * session-offset step, and src/render/starfield.c for the tonight list --
 * over workloads the feature gates pass on the command line
 * (tests/test_localtime.py drives the localtime and wrap modes,
 * tests/test_sky_utc_c.py the offsetstep mode and the chain line,
 * tests/test_render_harness_c.py and tests/test_sky_twilight_c.py the
 * tonight mode; the shared build lives in tests/oracle.py), prints one
 * deterministic row per input, and lets the pytest side compare the rows
 * against the Python reference and the list contract.  The checker lives in
 * pytest, so the expected values come from src/skymodel, never restated here.
 *
 * Modes (argv[1]):
 *
 *   localtime <n>   then n groups of six ints (year month day hour minute
 *                   second): prints `lt i=.. y=.. mo=.. d=.. h=.. mi=.. s=..
 *                   offset=.. jd=..` with sky_us_eastern_offset_hours and
 *                   skytime_jd_from_local at the session default offset -5.0f,
 *                   then one `chain jd_utc=.. jd_local=.. jd_built=..` line
 *                   linking the fallback instant 2026-11-29T03:00:00Z to its
 *                   Beacon local reading through the two library entry points
 *                   and sky_time_build.
 *   wrap <n>        then n groups of seven ints (year month day hour minute
 *                   field steps), field 0..4 naming year, month, day, hour or
 *                   minute: prints `wrap i=.. field=.. y=.. mo=.. d=.. h=..
 *                   mi=..` after the matching sky_local_step_* call.
 *   offsetstep <n>  then n groups of a float and an int (hours steps): prints
 *                   `offs i=.. in=.. steps=.. out=..` after
 *                   sky_local_step_offset_hours.
 *   tonight <n>     then n groups of six ints (UTC year month day hour minute
 *                   second): builds the instant over SKY_OBSERVER_BEACON with
 *                   sky_time_build, gathers it with starfield_tonight_build and
 *                   prints `tn i=.. count=.. sun=.. reason=..` plus one
 *                   `tn i=.. e=.. name=.. alt=.. az=.. dir=..` row per entry.
 *
 * Every row ends in the exact format above; the program prints
 * `final acceptance OK` and exits 0 after a full walk, and exits 2 with a
 * message on stderr for an unknown mode or a malformed workload.  It links
 * against the src/sky/ units and src/render/starfield.c and calls no console
 * API, so the same rows the ROM's paths produce are what the pytest gate
 * judges.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"

/* The session default offset the ROM's SKY_UTC_OFFSET_DEFAULT knob feeds:
 * US Eastern standard time.  The pytest side reads the same number out of
 * rom/Makefile; restating it here is what keeps the harness honest about
 * which offset the chain converts at. */
#define FINAL_SESSION_OFFSET_HOURS (-5.0f)

/* The fallback instant rom/main.c builds when no cartridge clock answers,
 * and its Beacon local reading at the session offset: 2026-11-29T03:00:00Z
 * is 2026-11-28 22:00 EST. */
#define FALLBACK_UTC_YEAR 2026
#define FALLBACK_UTC_MONTH 11
#define FALLBACK_UTC_DAY 29
#define FALLBACK_UTC_HOUR 3
#define FALLBACK_UTC_MINUTE 0
#define FALLBACK_LOCAL_YEAR 2026
#define FALLBACK_LOCAL_MONTH 11
#define FALLBACK_LOCAL_DAY 28
#define FALLBACK_LOCAL_HOUR 22

static int parse_int(const char *text, long *value)
{
    char *end = NULL;
    long parsed;

    if (text == NULL || *text == '\0') {
        return 0;
    }
    parsed = strtol(text, &end, 10);
    if (end == NULL || *end != '\0') {
        return 0;
    }
    *value = parsed;
    return 1;
}

static int parse_float(const char *text, float *value)
{
    char *end = NULL;
    float parsed;

    if (text == NULL || *text == '\0') {
        return 0;
    }
    parsed = strtof(text, &end);
    if (end == NULL || *end != '\0') {
        return 0;
    }
    *value = parsed;
    return 1;
}

static int run_localtime(int argc, char **argv)
{
    long count;
    long index;
    int position;
    struct sky_local_time local;
    struct sky_time built;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "final_acceptance: localtime needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 6) {
        fprintf(stderr, "final_acceptance: localtime workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        long fields[6];
        int i;
        int ok = 1;

        for (i = 0; i < 6; i++) {
            if (!parse_int(argv[position + i], &fields[i])) {
                ok = 0;
                break;
            }
        }
        if (!ok) {
            fprintf(stderr, "final_acceptance: localtime row %ld malformed\n", index);
            return 2;
        }
        position += 6;

        local.year = (int)fields[0];
        local.month = (int)fields[1];
        local.day = (int)fields[2];
        local.hour = (int)fields[3];
        local.minute = (int)fields[4];
        local.second = (int)fields[5];

        printf("lt i=%ld y=%d mo=%d d=%d h=%d mi=%d s=%d offset=%.9g jd=%.12f\n",
               index, local.year, local.month, local.day, local.hour,
               local.minute, local.second,
               (double)sky_us_eastern_offset_hours(&local),
               skytime_jd_from_local(&local, FINAL_SESSION_OFFSET_HOURS));
    }

    /* The chain line: the fallback instant three ways.  jd_utc is the instant
     * the library builds from the UTC fields, jd_local the same instant
     * converted from its Beacon local reading through the local entry points,
     * and jd_built the JD sky_time_build itself carries for the instant. */
    local.year = FALLBACK_LOCAL_YEAR;
    local.month = FALLBACK_LOCAL_MONTH;
    local.day = FALLBACK_LOCAL_DAY;
    local.hour = FALLBACK_LOCAL_HOUR;
    local.minute = 0;
    local.second = 0;
    sky_time_build(FALLBACK_UTC_YEAR, FALLBACK_UTC_MONTH, FALLBACK_UTC_DAY,
                   FALLBACK_UTC_HOUR, FALLBACK_UTC_MINUTE, 0,
                   &SKY_OBSERVER_BEACON, &built);
    printf("chain jd_utc=%.12f jd_local=%.12f jd_built=%.12f\n",
           skytime_jd_from_utc(FALLBACK_UTC_YEAR, FALLBACK_UTC_MONTH,
                               FALLBACK_UTC_DAY, FALLBACK_UTC_HOUR,
                               FALLBACK_UTC_MINUTE, 0),
           skytime_jd_from_local(&local, FINAL_SESSION_OFFSET_HOURS),
           built.jd);
    return 0;
}

static const char *const wrap_field_names[5] = {
    "year", "month", "day", "hour", "minute"
};

static int run_wrap(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "final_acceptance: wrap needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 7) {
        fprintf(stderr, "final_acceptance: wrap workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        long fields[7];
        struct sky_local_time local;
        int i;
        int ok = 1;

        for (i = 0; i < 7; i++) {
            if (!parse_int(argv[position + i], &fields[i])) {
                ok = 0;
                break;
            }
        }
        if (!ok) {
            fprintf(stderr, "final_acceptance: wrap row %ld malformed\n", index);
            return 2;
        }
        position += 7;

        if (fields[5] < 0 || fields[5] > 4) {
            fprintf(stderr, "final_acceptance: wrap row %ld field out of range\n",
                    index);
            return 2;
        }

        local.year = (int)fields[0];
        local.month = (int)fields[1];
        local.day = (int)fields[2];
        local.hour = (int)fields[3];
        local.minute = (int)fields[4];
        local.second = 0;

        switch ((int)fields[5]) {
        case 0:
            sky_local_step_year(&local, (int)fields[6]);
            break;
        case 1:
            sky_local_step_month(&local, (int)fields[6]);
            break;
        case 2:
            sky_local_step_day(&local, (int)fields[6]);
            break;
        case 3:
            sky_local_step_hour(&local, (int)fields[6]);
            break;
        default:
            sky_local_step_minute(&local, (int)fields[6]);
            break;
        }

        printf("wrap i=%ld field=%s y=%d mo=%d d=%d h=%d mi=%d\n",
               index, wrap_field_names[fields[5]], local.year, local.month,
               local.day, local.hour, local.minute);
    }
    return 0;
}

static int run_offsetstep(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "final_acceptance: offsetstep needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 2) {
        fprintf(stderr, "final_acceptance: offsetstep workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        float hours;
        long steps;

        if (!parse_float(argv[position], &hours)
            || !parse_int(argv[position + 1], &steps)) {
            fprintf(stderr, "final_acceptance: offsetstep row %ld malformed\n",
                    index);
            return 2;
        }
        position += 2;

        printf("offs i=%ld in=%.9g steps=%ld out=%.9g\n",
               index, (double)hours, steps,
               (double)sky_local_step_offset_hours(hours, (int)steps));
    }
    return 0;
}

static int run_tonight(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "final_acceptance: tonight needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 6) {
        fprintf(stderr, "final_acceptance: tonight workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        long fields[6];
        struct sky_time time;
        struct star_tonight_list list;
        const struct sky_observer *observer = &SKY_OBSERVER_BEACON;
        int i;
        int ok = 1;

        for (i = 0; i < 6; i++) {
            if (!parse_int(argv[position + i], &fields[i])) {
                ok = 0;
                break;
            }
        }
        if (!ok) {
            fprintf(stderr, "final_acceptance: tonight row %ld malformed\n", index);
            return 2;
        }
        position += 6;

        sky_time_build((int)fields[0], (int)fields[1], (int)fields[2],
                       (int)fields[3], (int)fields[4], (int)fields[5],
                       observer, &time);
        starfield_tonight_build(&time, observer, &list);

        printf("tn i=%ld count=%d sun=%.9g reason=%s\n",
               index, list.count, (double)sky_sun_altitude(&time, observer),
               list.reason != NULL ? list.reason : "-");
        for (i = 0; i < list.count; i++) {
            const struct star_tonight_entry *entry = &list.entries[i];
            printf("tn i=%ld e=%d name=%s alt=%.9g az=%.9g dir=%s\n",
                   index, i, entry->name != NULL ? entry->name : "(null)",
                   (double)entry->altitude_degrees,
                   (double)entry->azimuth_degrees,
                   entry->direction != NULL ? entry->direction : "(null)");
        }
    }
    return 0;
}

int main(int argc, char **argv)
{
    int status;

    if (argc < 2) {
        fprintf(stderr, "final_acceptance: a mode is required\n");
        return 2;
    }
    if (strcmp(argv[1], "localtime") == 0) {
        status = run_localtime(argc, argv);
    } else if (strcmp(argv[1], "wrap") == 0) {
        status = run_wrap(argc, argv);
    } else if (strcmp(argv[1], "offsetstep") == 0) {
        status = run_offsetstep(argc, argv);
    } else if (strcmp(argv[1], "tonight") == 0) {
        status = run_tonight(argc, argv);
    } else {
        fprintf(stderr, "final_acceptance: unknown mode %s\n", argv[1]);
        return 2;
    }
    if (status != 0) {
        return status;
    }
    printf("final acceptance OK\n");
    return 0;
}