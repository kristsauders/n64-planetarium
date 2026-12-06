/* tests/c/utc_main.c -- the C-side check of src/sky/localtime.c against the
 * committed local-time family in tests/vectors/sky_vectors.h.
 *
 * Compiled and run by tests/test_sky_utc_c.py with the library's own flags,
 * alongside src/sky/localtime.c.  Like tests/c/time_main.c it reads the
 * committed numbers and the JD band out of the generated header by field name
 * rather than restating them here, so a changed row or a changed band changes
 * what this checks; and like tests/c/twilight_main.c it counts mismatches
 * instead of banding them, because the offset and the DST flag are categorical
 * quantities (SKY_CATEGORICAL_FIELDS lists localtime.offset_hours and
 * localtime.dst among them).
 *
 * What it holds localtime.c to:
 *
 *   1. the offset family: sky_us_eastern_offset_hours is the committed
 *      offset_hours of every reading exactly -- the DST-side offset inside
 *      each committed DST window, the standard-side offset outside -- and the
 *      DST side the applied offset implies is the committed dst flag of every
 *      reading; zero mismatches, no band;
 *   2. the JD family: skytime_jd_from_local of every committed reading at the
 *      committed base offset is the committed jd within
 *      SKY_LOCALTIME_JD_TOLERANCE_DAYS days, the band the header commits next
 *      to the family;
 *   3. the wrap family: the set-time editor's field steps wrap every field in
 *      its documented range -- the year inside 2000-2040, the month inside
 *      1-12 with the year carry, the day at the leap-aware month length with
 *      the month and year carry, the hour inside 0-23 and the minute inside
 *      0-59 with the day roll, and the session offset clamped to whole hours
 *      -- exactly, over the table below, with the second field untouched.
 *
 * The two offsets are read off the rows themselves -- the offset the dst rows
 * carry and the offset the standard rows carry -- so the harness restates
 * neither number, and a family that carries only one side of the rule fails
 * here rather than checking half the rule.  A header without the local-time
 * family does not build at all (the #error below and the undeclared
 * identifiers that follow it), so the harness cannot pass vacuously.
 *
 * Exit status 0 means every comparison held.  Every miss prints the reading,
 * the field, the committed value and the computed one.  The last lines report
 * the worst delta of each family and the mismatch counts so the Python gate
 * can pin them.
 */

#include <stdio.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

/* The family must exist: an absent or empty local-time block would let every
 * loop below walk zero rows and pass vacuously, so the harness refuses to
 * build without it. */
#if !defined(SKY_LOCALTIME_COUNT) || SKY_LOCALTIME_COUNT <= 0
#error "the committed vector header carries no local-time family"
#endif

static int failures;

static double abs_delta(double a, double b) {
    return (a > b) ? (a - b) : (b - a);
}

static double worst(double current, double candidate) {
    return (candidate > current) ? candidate : current;
}

/* The fields the set-time editor steps, as the wrap table names them. */
#define WRAP_FIELD_YEAR 0
#define WRAP_FIELD_MONTH 1
#define WRAP_FIELD_DAY 2
#define WRAP_FIELD_HOUR 3
#define WRAP_FIELD_MINUTE 4

/* One wrap case: the field to step, the whole steps to move it, the reading
 * to step from and the reading it must land on.  The seconds of from and want
 * are equal on every row, so a step that touched the second field fails the
 * row even though no row's label names it. */
struct wrap_case {
    const char *label;
    int field;
    int steps;
    struct sky_local_time from;
    struct sky_local_time want;
};

/* The wrap rows the PRD's EPIC-2 / US-3 acceptance criteria name, plus the
 * neighbours that pin the rule they sit in: the year wrap at both ends of the
 * 2000-2040 edit range and a multi-step wrap, February 28/29 in the leap 2028
 * against the common 2027 in both directions, the month-length clamp of a
 * month step, the day carry across a month and a year end, the hour and
 * minute carries with the day roll, and the second field's immobility. */
static const struct wrap_case SKY_WRAP_CASES[] = {
    {"year 2040 + 1 wraps to 2000", WRAP_FIELD_YEAR, 1,
     {2040, 6, 15, 12, 0, 30}, {2000, 6, 15, 12, 0, 30}},
    {"year 2000 - 1 wraps to 2040", WRAP_FIELD_YEAR, -1,
     {2000, 6, 15, 12, 0, 30}, {2040, 6, 15, 12, 0, 30}},
    {"year 2026 + 1", WRAP_FIELD_YEAR, 1,
     {2026, 11, 29, 3, 0, 0}, {2027, 11, 29, 3, 0, 0}},
    {"year step clamps Feb 29 to Feb 28", WRAP_FIELD_YEAR, 1,
     {2028, 2, 29, 0, 0, 0}, {2029, 2, 28, 0, 0, 0}},
    {"year 2038 + 5 wraps to 2002", WRAP_FIELD_YEAR, 5,
     {2038, 5, 10, 8, 30, 0}, {2002, 5, 10, 8, 30, 0}},
    {"month 12 + 1 carries the year", WRAP_FIELD_MONTH, 1,
     {2026, 12, 15, 0, 0, 0}, {2027, 1, 15, 0, 0, 0}},
    {"month 1 - 1 borrows the year", WRAP_FIELD_MONTH, -1,
     {2026, 1, 15, 0, 0, 0}, {2025, 12, 15, 0, 0, 0}},
    {"month 12 + 1 wraps 2040 to 2000", WRAP_FIELD_MONTH, 1,
     {2040, 12, 15, 0, 0, 0}, {2000, 1, 15, 0, 0, 0}},
    {"month step clamps Jan 31 to Feb 29 in 2028", WRAP_FIELD_MONTH, 1,
     {2028, 1, 31, 0, 0, 0}, {2028, 2, 29, 0, 0, 0}},
    {"month step clamps Jan 31 to Feb 28 in 2027", WRAP_FIELD_MONTH, 1,
     {2027, 1, 31, 0, 0, 0}, {2027, 2, 28, 0, 0, 0}},
    {"month step clamps Mar 31 to Feb 29 in 2028", WRAP_FIELD_MONTH, -1,
     {2028, 3, 31, 0, 0, 0}, {2028, 2, 29, 0, 0, 0}},
    {"Feb 28 2028 + 1 day is Feb 29", WRAP_FIELD_DAY, 1,
     {2028, 2, 28, 0, 0, 0}, {2028, 2, 29, 0, 0, 0}},
    {"Feb 29 2028 + 1 day is Mar 1", WRAP_FIELD_DAY, 1,
     {2028, 2, 29, 0, 0, 0}, {2028, 3, 1, 0, 0, 0}},
    {"Feb 28 2027 + 1 day is Mar 1", WRAP_FIELD_DAY, 1,
     {2027, 2, 28, 0, 0, 0}, {2027, 3, 1, 0, 0, 0}},
    {"Mar 1 2028 - 1 day is Feb 29", WRAP_FIELD_DAY, -1,
     {2028, 3, 1, 0, 0, 0}, {2028, 2, 29, 0, 0, 0}},
    {"Mar 1 2027 - 1 day is Feb 28", WRAP_FIELD_DAY, -1,
     {2027, 3, 1, 0, 0, 0}, {2027, 2, 28, 0, 0, 0}},
    {"Jan 31 + 1 day is Feb 1", WRAP_FIELD_DAY, 1,
     {2026, 1, 31, 0, 0, 0}, {2026, 2, 1, 0, 0, 0}},
    {"Dec 31 2040 + 1 day wraps the year to 2000", WRAP_FIELD_DAY, 1,
     {2040, 12, 31, 0, 0, 0}, {2000, 1, 1, 0, 0, 0}},
    {"Jan 1 2000 - 1 day wraps the year to 2040", WRAP_FIELD_DAY, -1,
     {2000, 1, 1, 0, 0, 0}, {2040, 12, 31, 0, 0, 0}},
    {"hour 23 + 1 rolls the day", WRAP_FIELD_HOUR, 1,
     {2026, 11, 29, 23, 0, 0}, {2026, 11, 30, 0, 0, 0}},
    {"hour 0 - 1 borrows the day", WRAP_FIELD_HOUR, -1,
     {2026, 11, 29, 0, 0, 0}, {2026, 11, 28, 23, 0, 0}},
    {"hour 23 + 1 from Dec 31 2040 wraps the year", WRAP_FIELD_HOUR, 1,
     {2040, 12, 31, 23, 0, 0}, {2000, 1, 1, 0, 0, 0}},
    {"23:59 + 1 minute is 00:00 the next day", WRAP_FIELD_MINUTE, 1,
     {2026, 11, 29, 23, 59, 30}, {2026, 11, 30, 0, 0, 30}},
    {"00:00 - 1 minute is 23:59 the previous day", WRAP_FIELD_MINUTE, -1,
     {2026, 11, 29, 0, 0, 30}, {2026, 11, 28, 23, 59, 30}},
    {"23:59 + 1 minute from Dec 31 2040 wraps the year", WRAP_FIELD_MINUTE, 1,
     {2040, 12, 31, 23, 59, 0}, {2000, 1, 1, 0, 0, 0}},
};

/* One offset-step case: the offset to step from, the whole hours to move it
 * and the offset it must land on.  Every row keeps the step a whole hour and
 * the clamps at the civil bounds, UTC-12 and UTC+14, hold. */
struct offset_case {
    const char *label;
    float from;
    int steps;
    float want;
};

static const struct offset_case SKY_OFFSET_CASES[] = {
    {"offset -5 + 1", -5.0f, 1, -4.0f},
    {"offset -5 - 1", -5.0f, -1, -6.0f},
    {"offset -4 + 2", -4.0f, 2, -2.0f},
    {"offset 14 - 1", 14.0f, -1, 13.0f},
    {"offset -12 - 1 clamps", -12.0f, -1, -12.0f},
    {"offset 14 + 1 clamps", 14.0f, 1, 14.0f},
};

int main(void) {
    const int rows = (int)(sizeof(SKY_LOCALTIMES) / sizeof(SKY_LOCALTIMES[0]));
    const int labels = (int)(sizeof(SKY_LOCALTIME_LABELS) / sizeof(SKY_LOCALTIME_LABELS[0]));

    if (rows != SKY_LOCALTIME_COUNT || labels != SKY_LOCALTIME_COUNT) {
        fprintf(stderr, "the header commits %d local-time rows, holds %d and labels %d\n",
                SKY_LOCALTIME_COUNT, rows, labels);
        return 2;
    }

    /* The two offsets the committed rows carry, one per DST flag: the offset
     * of the dst rows is the DST side and the offset of the standard rows is
     * the standard side.  The family must carry both sides, or neither half
     * of the rule is checked. */
    double dst_side_offset = 0.0;
    double standard_side_offset = 0.0;
    int have_dst_side = 0;
    int have_standard_side = 0;
    for (int i = 0; i < rows; ++i) {
        const SkyLocaltime *r = &SKY_LOCALTIMES[i];
        if (r->dst && !have_dst_side) {
            dst_side_offset = r->offset_hours;
            have_dst_side = 1;
        } else if (!r->dst && !have_standard_side) {
            standard_side_offset = r->offset_hours;
            have_standard_side = 1;
        }
    }
    if (!have_dst_side || !have_standard_side) {
        fprintf(stderr, "the committed local-time family carries no row on one side of the "
                        "DST rule, so the harness cannot check both halves\n");
        return 2;
    }
    if (dst_side_offset == standard_side_offset) {
        fprintf(stderr, "the committed local-time family carries one offset on both sides of "
                        "the DST rule, so the rule it commits is not a rule\n");
        return 2;
    }

    double worst_offset = 0.0;
    double worst_jd = 0.0;
    int offset_mismatches = 0;
    int dst_mismatches = 0;

    for (int i = 0; i < rows; ++i) {
        const SkyLocaltime *r = &SKY_LOCALTIMES[i];
        const char *label = SKY_LOCALTIME_LABELS[i];
        const struct sky_local_time local = {
            r->year, r->month, r->day, r->hour, r->minute, r->second
        };

        /* The offset family, exact: the applied offset is the committed one
         * to the last bit -- no band, because the offsets are categorical. */
        const float applied = sky_us_eastern_offset_hours(&local);
        const double offset_delta = abs_delta((double)applied, r->offset_hours);
        worst_offset = worst(worst_offset, offset_delta);
        if (offset_delta != 0.0) {
            ++offset_mismatches;
            ++failures;
            fprintf(stderr, "%s offset_hours: committed %.6f computed %.9f\n",
                    label, r->offset_hours, (double)applied);
        }

        /* The DST flag the applied offset implies is the committed one: an
         * applied offset on the DST side is DST, and every other applied
         * offset is not. */
        const int applied_is_dst = ((double)applied == dst_side_offset);
        if (applied_is_dst != (r->dst != 0)) {
            ++dst_mismatches;
            ++failures;
            fprintf(stderr, "%s dst: committed %d computed %d (applied offset %.6f)\n",
                    label, r->dst, applied_is_dst, (double)applied);
        }

        /* The JD family, banded: every committed local/UTC pair converts
         * within the band the header commits next to the family, read here
         * and not restated. */
        const double jd = skytime_jd_from_local(&local,
                                                (float)SKY_LOCALTIME_BASE_OFFSET_HOURS);
        const double jd_delta = abs_delta(r->jd, jd);
        worst_jd = worst(worst_jd, jd_delta);
        if (!(jd_delta <= SKY_LOCALTIME_JD_TOLERANCE_DAYS)) {
            ++failures;
            fprintf(stderr, "%s jd: committed %.6f computed %.9f delta %.3e band %.1e\n",
                    label, r->jd, jd, jd_delta, (double)SKY_LOCALTIME_JD_TOLERANCE_DAYS);
        }
    }

    /* The wrap family, exact: every row's step lands on the row's want to the
     * last field -- no band, because a calendar step is categorical.  The
     * seconds of the reading are compared too, so a step that touched the
     * second field fails its row. */
    const int wrap_rows =
        (int)(sizeof(SKY_WRAP_CASES) / sizeof(SKY_WRAP_CASES[0]));
    int wrap_walked = 0;
    int wrap_mismatches = 0;
    for (int i = 0; i < wrap_rows; ++i) {
        const struct wrap_case *c = &SKY_WRAP_CASES[i];
        struct sky_local_time local = c->from;

        switch (c->field) {
        case WRAP_FIELD_YEAR:
            sky_local_step_year(&local, c->steps);
            break;
        case WRAP_FIELD_MONTH:
            sky_local_step_month(&local, c->steps);
            break;
        case WRAP_FIELD_DAY:
            sky_local_step_day(&local, c->steps);
            break;
        case WRAP_FIELD_HOUR:
            sky_local_step_hour(&local, c->steps);
            break;
        case WRAP_FIELD_MINUTE:
            sky_local_step_minute(&local, c->steps);
            break;
        default:
            fprintf(stderr, "%s names no wrap field\n", c->label);
            ++failures;
            break;
        }

        if (local.year != c->want.year || local.month != c->want.month ||
            local.day != c->want.day || local.hour != c->want.hour ||
            local.minute != c->want.minute || local.second != c->want.second) {
            ++wrap_mismatches;
            ++failures;
            fprintf(stderr,
                    "%s: from %04d-%02d-%02d %02d:%02d want %04d-%02d-%02d "
                    "%02d:%02d got %04d-%02d-%02d %02d:%02d\n",
                    c->label, c->from.year, c->from.month, c->from.day,
                    c->from.hour, c->from.minute, c->want.year, c->want.month,
                    c->want.day, c->want.hour, c->want.minute, local.year,
                    local.month, local.day, local.hour, local.minute);
        }
        ++wrap_walked;
    }

    /* The offset family, exact: every step is a whole hour and the clamp holds
     * at the civil bounds, so the landed offset is the row's want to the last
     * bit -- no band, because whole hours are categorical. */
    const int offset_rows =
        (int)(sizeof(SKY_OFFSET_CASES) / sizeof(SKY_OFFSET_CASES[0]));
    int offset_walked = 0;
    int offset_step_mismatches = 0;
    for (int i = 0; i < offset_rows; ++i) {
        const struct offset_case *c = &SKY_OFFSET_CASES[i];
        const float stepped = sky_local_step_offset_hours(c->from, c->steps);

        if ((double)stepped != (double)c->want) {
            ++offset_step_mismatches;
            ++failures;
            fprintf(stderr, "%s: from %.1f want %.1f got %.1f\n",
                    c->label, (double)c->from, (double)c->want, (double)stepped);
        }
        ++offset_walked;
    }

    printf("worst offset delta %.3e hours (exact, the committed offsets)\n", worst_offset);
    printf("worst local jd delta %.3e days (band %.1e)\n",
           worst_jd, (double)SKY_LOCALTIME_JD_TOLERANCE_DAYS);
    printf("offset mismatches %d of %d, dst mismatches %d of %d\n",
           offset_mismatches, rows, dst_mismatches, rows);
    printf("wrap mismatches %d of %d, offset step mismatches %d of %d\n",
           wrap_mismatches, wrap_walked, offset_step_mismatches, offset_walked);

    if (failures != 0) {
        fprintf(stderr, "%d local-time vector failures\n", failures);
        return 1;
    }
    printf("utc vectors OK\n");
    return 0;
}
