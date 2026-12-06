/* src/sky/localtime.c -- local wall-clock time to UTC Julian date.
 *
 * The app converts the clock the user reads -- a wall-clock date and time at
 * the Beacon, NY observing site -- into the UTC (== UT1, by the DUT1 = 0.0
 * policy of src/sky/time.c) Julian date the sky model wants.  This unit is
 * the calendar half of that conversion on the console side, the C counterpart
 * of src/skymodel/localtime.py, which states the same rule and the same
 * policies this file implements.
 *
 * The DST rule is a project convention, not an oracle result: Skyfield carries
 * no timezone database, and neither does this unit.  Every transition is
 * derived from the rule itself -- pure calendar arithmetic, no pasted table of
 * instants, no zone database:
 *
 *     DST applies from 02:00 local wall-clock time on the second Sunday of
 *     March to 02:00 local wall-clock time on the first Sunday of November,
 *     and only for the years 2026 through 2030.  Every other date, inside or
 *     outside that year range, is standard.
 *
 * Both transition hours are ambiguous or missing on the wall clock, and each
 * is resolved by the policy src/skymodel/localtime.py documents, the way the
 * DUT1 = 0.0 policy is documented there:
 *
 * - Fall-back fold (first Sunday of November, 01:00-02:00 local): the wall
 *   clock shows this hour twice.  Policy: earliest reading, DST side -- the
 *   fold is read with the DST offset, the earlier of the two instants.  The
 *   end-day test below reads hour < 02:00 as DST, which is that policy.
 * - Spring-forward gap (second Sunday of March, 02:00-03:00 local): no
 *   instant carries this hour.  Policy: read it as DST.  The start-day test
 *   below reads hour >= 02:00 as DST, which is that policy.
 *
 * Both policies buy an error of at most one hour, and only on the two Sundays
 * where the wall clock is ambiguous or missing an hour; every other conversion
 * is exact to the second.
 *
 * No libc time function, no zone database and no allocation: the civil-day
 * machinery is the days_from_civil shape of src/sky/time.c (that file's copy
 * is static and not shared, so this unit carries its own), which is also why
 * this file reaches no OS header -- only <math.h>, for the floor() that
 * normalizes the seconds of the UTC day, and the public header.
 */

#include <math.h>

#include "sky.h"

/* ---------------------------------------------------------------------------
 * Constants.  The JD origin and the seconds-per-day/hour are the same numbers
 * src/sky/time.c builds its Julian dates on, restated here so this unit stays
 * self-contained; the offsets, the rule years, the transition hour and the
 * transition Sundays are the DST rule of src/skymodel/localtime.py.
 * ------------------------------------------------------------------------- */

/* JD of 0000-03-01 00:00:00, the March-based origin that makes the month
 * arithmetic in days_from_civil exact, with no January/February special case. */
#define SKY_LOCALTIME_JD_AT_MARCH_ORIGIN 1721119.5

#define SKY_LOCALTIME_SECONDS_PER_DAY 86400.0
#define SKY_LOCALTIME_SECONDS_PER_HOUR 3600.0

/* The US Eastern offsets from UTC, hours: DST on (EDT) and DST off (EST). */
#define SKY_LOCALTIME_DST_OFFSET_HOURS (-4.0f)
#define SKY_LOCALTIME_STANDARD_OFFSET_HOURS (-5.0f)

/* The DST window exists only for these years; every other year, inside or
 * outside the library's 1900-2050 range, is standard. */
#define SKY_LOCALTIME_DST_FIRST_YEAR 2026
#define SKY_LOCALTIME_DST_LAST_YEAR 2030

/* Both transitions happen at 02:00 local wall-clock time. */
#define SKY_LOCALTIME_TRANSITION_HOUR 2

/* The transition months and the Sunday of each: the second Sunday of March
 * starts the window, the first Sunday of November ends it. */
#define SKY_LOCALTIME_DST_START_MONTH 3
#define SKY_LOCALTIME_DST_START_COUNT 2
#define SKY_LOCALTIME_DST_END_MONTH 11
#define SKY_LOCALTIME_DST_END_COUNT 1

/* The weekday numbers this unit uses: 0 = Sunday through 6 = Saturday. */
#define SKY_LOCALTIME_SUNDAY 0

/* Aligns days_from_civil's day number with the weekday: (day number + anchor)
 * % 7 is the weekday with Sunday 0.  Derived, not fitted: 2026-11-29 is a
 * Sunday and (days_from_civil(2026, 11, 29) + 3) % 7 is 0. */
#define SKY_LOCALTIME_WEEKDAY_ANCHOR 3

/* The year range the set-time editor wraps inside: struct sky_local_time's
 * RANGE local time names 2000-2040 for set-time edits, and the editor's year
 * field closes that range into a cycle -- 2040 + 1 year is 2000 and 2000 - 1
 * year is 2040 -- because a year outside the range has no wall clock this
 * program can show and no sky it can compute. */
#define SKY_LOCALTIME_EDIT_YEAR_MIN 2000
#define SKY_LOCALTIME_EDIT_YEAR_MAX 2040

/* The civil UTC-offset range the session-offset field clamps to, in whole
 * hours: the offsets the world's time zones span, UTC-12 to UTC+14.  An
 * offset is clamped, never wrapped: it is a position on the number line, not
 * an angle, so -13 hours is not +14 hours, it is nothing.  The PRD names no
 * offset range, so this bound is the documented decision. */
#define SKY_LOCALTIME_OFFSET_MIN_HOURS (-12.0f)
#define SKY_LOCALTIME_OFFSET_MAX_HOURS 14.0f

/* ---------------------------------------------------------------------------
 * Internal helpers: the civil-day machinery, static here as in time.c.
 * ------------------------------------------------------------------------- */

/* Days from 0000-03-01 to year-month-day in the proleptic Gregorian calendar:
 * Howard Hinnant's days_from_civil with the -719468 (days to 1970-01-01)
 * dropped, exactly as src/sky/time.c's copy, which is static there and not
 * shared. */
static long days_from_civil(int year, int month, int day) {
    int march_year = (month <= 2) ? year - 1 : year;
    int era = (march_year >= 0) ? march_year / 400 : (march_year - 399) / 400;
    int year_of_era = march_year - era * 400; /* [0, 399] */
    int month_of_march = (month > 2) ? month - 3 : month + 9; /* [0, 11] */
    int day_of_year = (153 * month_of_march + 2) / 5 + day - 1; /* [0, 365] */
    int day_of_era =
        year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    return (long)era * 146097L + (long)day_of_era;
}

/* The civil date of a March-origin day number: the inverse of
 * days_from_civil, Howard Hinnant's civil_from_days run on the day number
 * days_from_civil already produces.  His += 719468 shift from 1970-01-01 to
 * the March origin is already inside that number, so the shift is not repeated
 * here; the era, year-of-era and day-of-year arithmetic is the same shape the
 * forward direction above runs. */
static void civil_from_day_number(long day_number, int *year, int *month, int *day) {
    long era = (day_number >= 0) ? day_number / 146097
                                 : (day_number - 146096) / 146097;
    long day_of_era = day_number - era * 146097; /* [0, 146096] */
    long year_of_era =
        (day_of_era - day_of_era / 1460 + day_of_era / 36524 - day_of_era / 146096) / 365;
    long full_year = year_of_era + era * 400;
    long day_of_year =
        day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100); /* [0, 365] */
    long month_pair = (5 * day_of_year + 2) / 153; /* [0, 11], March = 0 */
    long day_of_month = day_of_year - (153 * month_pair + 2) / 5 + 1; /* [1, 31] */
    long month_of_year = month_pair + ((month_pair < 10) ? 3 : -9); /* [1, 12] */
    full_year += (month_of_year <= 2) ? 1 : 0;
    *year = (int)full_year;
    *month = (int)month_of_year;
    *day = (int)day_of_month;
}

/* The leap rule of the proleptic Gregorian calendar: a year is a leap year
 * when it divides by 4 and not by 100, or divides by 400. */
static int sky_local_is_leap_year(int year) {
    return (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
}

/* The length of month in year, in days: the month-length table with the leap
 * rule applied to February. */
static int sky_local_days_in_month(int year, int month) {
    static const int month_length_days[12] = {31, 28, 31, 30, 31, 30,
                                              31, 31, 30, 31, 30, 31};
    int days = month_length_days[month - 1];
    return (month == 2 && sky_local_is_leap_year(year)) ? days + 1 : days;
}

/* The weekday of year-month-day, 0 = Sunday through 6 = Saturday: the weekday
 * of January 1 -- the day number from days_from_civil reduced with the anchor
 * -- plus the day-of-year offset, the days summed through the month-length
 * table with the leap rule. */
static int sky_local_weekday(int year, int month, int day) {
    int day_of_year = day;
    for (int walked = 1; walked < month; ++walked) {
        day_of_year += sky_local_days_in_month(year, walked);
    }
    long january_first_number = days_from_civil(year, 1, 1);
    int january_first_weekday =
        (int)((january_first_number + SKY_LOCALTIME_WEEKDAY_ANCHOR) % 7);
    return (january_first_weekday + day_of_year - 1) % 7;
}

/* The day-of-month of the count-th Sunday of month in year (count is 1-based):
 * step from the first of the month to its first Sunday, then add whole weeks,
 * exactly as src/skymodel/localtime.py's _nth_sunday.  The second Sunday of
 * March always falls on day 8-14 and the first Sunday of November on day 1-7,
 * so both transition days the DST window needs are well inside their months. */
static int nth_sunday_day_of_month(int year, int month, int count) {
    int first_sunday =
        1 + ((SKY_LOCALTIME_SUNDAY - sky_local_weekday(year, month, 1) + 7) % 7);
    return first_sunday + 7 * (count - 1);
}

/* True when the wall-clock reading is inside the 2026-2030 DST window:
 * [02:00 local on the second Sunday of March, 02:00 local on the first Sunday
 * of November).  The start-day test reads hour >= 02:00 as DST, the documented
 * spring-forward gap policy; the end-day test reads hour < 02:00 as DST, the
 * documented fall-back fold policy (earliest reading, DST side).  Years
 * outside 2026-2030 are never DST. */
static int sky_local_dst_in_effect(const struct sky_local_time *local) {
    long day_number = days_from_civil(local->year, local->month, local->day);
    long start_number =
        days_from_civil(local->year, SKY_LOCALTIME_DST_START_MONTH,
                        nth_sunday_day_of_month(local->year,
                                                SKY_LOCALTIME_DST_START_MONTH,
                                                SKY_LOCALTIME_DST_START_COUNT));
    long end_number =
        days_from_civil(local->year, SKY_LOCALTIME_DST_END_MONTH,
                        nth_sunday_day_of_month(local->year,
                                                SKY_LOCALTIME_DST_END_MONTH,
                                                SKY_LOCALTIME_DST_END_COUNT));
    int in_rule_year = local->year >= SKY_LOCALTIME_DST_FIRST_YEAR &&
                       local->year <= SKY_LOCALTIME_DST_LAST_YEAR;
    int after_start = day_number > start_number ||
                      (day_number == start_number &&
                       local->hour >= SKY_LOCALTIME_TRANSITION_HOUR);
    int before_end = day_number < end_number ||
                     (day_number == end_number &&
                      local->hour < SKY_LOCALTIME_TRANSITION_HOUR);
    return in_rule_year && after_start && before_end;
}

/* Splits a UTC Julian date into the civil reading it names at an offset: the
 * local JD is the UTC JD shifted by the offset, its March-origin day number is
 * the floor of that shift, and the carried fraction is the seconds of the UTC
 * day at 86400 seconds per day.  The seconds are rounded to the nearest whole
 * second -- the resolution the readout shows -- so an instant built from
 * whole seconds comes back as the same whole seconds despite the double
 * noise of the JD itself; a round-up past the end of the day carries into the
 * next day number. */
static void sky_local_split_jd(double jd, float offset_hours,
                               struct sky_local_time *out) {
    double local_jd = /* double: JD spacing at 2.4e6, the shift the offset adds */
        jd + (double)offset_hours / 24.0;
    double day_value = /* double: JD spacing at 2.4e6 */
        local_jd - SKY_LOCALTIME_JD_AT_MARCH_ORIGIN;
    long day_number = (long)floor(day_value);
    double seconds_of_day = /* double: the carried fraction of the day at JD spacing */
        (day_value - (double)day_number) * SKY_LOCALTIME_SECONDS_PER_DAY;
    long whole_seconds = (long)floor(seconds_of_day + 0.5);
    if (whole_seconds >= SKY_LOCALTIME_SECONDS_PER_DAY) {
        whole_seconds -= SKY_LOCALTIME_SECONDS_PER_DAY;
        day_number += 1;
    }
    civil_from_day_number(day_number, &out->year, &out->month, &out->day);
    out->hour = (int)(whole_seconds / 3600);
    out->minute = (int)((whole_seconds % 3600) / 60);
    out->second = (int)(whole_seconds % 60);
}

/* ---------------------------------------------------------------------------
 * The public surface: the offsets, the local-to-JD step and the JD-to-local
 * readout step.
 * ------------------------------------------------------------------------- */

float sky_us_eastern_offset_hours(const struct sky_local_time *local) {
    return sky_local_dst_in_effect(local) ? SKY_LOCALTIME_DST_OFFSET_HOURS
                                          : SKY_LOCALTIME_STANDARD_OFFSET_HOURS;
}

double skytime_jd_from_local( /* double: JD spacing at 2.4e6 */
    const struct sky_local_time *local, float base_offset_hours) {
    float offset_hours = sky_local_dst_in_effect(local)
                             ? SKY_LOCALTIME_DST_OFFSET_HOURS
                             : base_offset_hours;
    long civil_day = days_from_civil(local->year, local->month, local->day);
    double utc_seconds = /* double: the UTC seconds of the reading, JD spacing at 2.4e6 */
        (double)local->hour * SKY_LOCALTIME_SECONDS_PER_HOUR
        + (double)local->minute * 60.0
        + (double)local->second
        - (double)offset_hours * SKY_LOCALTIME_SECONDS_PER_HOUR;
    double day_shift = /* double: the whole-day carry in the double seconds domain, floor over 86400 */
        floor(utc_seconds / SKY_LOCALTIME_SECONDS_PER_DAY);
    double seconds_of_day = /* double: the carried seconds of the UTC day, JD spacing at 2.4e6 */
        utc_seconds - day_shift * SKY_LOCALTIME_SECONDS_PER_DAY;
    long utc_day = civil_day + (long)day_shift;
    return SKY_LOCALTIME_JD_AT_MARCH_ORIGIN + (double)utc_day
        + seconds_of_day / SKY_LOCALTIME_SECONDS_PER_DAY;
}

/* The JD-to-local readout step, the inverse of skytime_jd_from_local for every
 * instant its map reaches: the reading it converts to a JD comes back as the
 * same fields.  The UTC instant is read against two candidate offsets -- the
 * base offset and the DST offset -- and the DST rule of this file decides
 * which candidate is the reading: the base side when the base-split reading is
 * outside the window, the DST side when both splits are inside it.  The two
 * instants where that decision is not a single answer resolve to the civil
 * reading the site's clock shows: on the start Sunday the hour the spring-forward
 * gap maps onto also carries the real hour before the jump, and the base side
 * (the real one) is the earlier reading; in the hour the rule's map skips after
 * the fall-back -- no wall-clock reading converts to it -- the base split is
 * the clock's second pass through the fold hour and is shown as given.  A
 * clamped instant, the JD skytime_advance_jd sticks at, converts as given, to
 * fields that may name a day or a year outside the accepted RTC range: the
 * civil reading of that instant is still the reading. */
void sky_local_time_from_jd( /* double: JD spacing at 2.4e6 */
    double jd, float base_offset_hours, struct sky_local_time *out) {
    struct sky_local_time standard_reading;
    struct sky_local_time dst_reading;
    sky_local_split_jd(jd, base_offset_hours, &standard_reading);
    sky_local_split_jd(jd, SKY_LOCALTIME_DST_OFFSET_HOURS, &dst_reading);
    const int standard_in_window = sky_local_dst_in_effect(&standard_reading);
    const int dst_in_window = sky_local_dst_in_effect(&dst_reading);
    if (standard_in_window && dst_in_window) {
        *out = dst_reading;
    } else {
        *out = standard_reading;
    }
}

/* ---------------------------------------------------------------------------
 * The set-time editor's field steps: the wrap rules the Start-opened set-time
 * screen edits by (docs/specs/N64P-7-prd.yaml EPIC-2 / US-3).  Each public
 * step moves one field by whole steps -- one D-pad press is one step -- and
 * wraps it inside the field's documented range, carrying into the next larger
 * field when it rolls over: the minute carries into the hour, the hour into
 * the day, the day into the month and the month into the year, and the year
 * itself wraps inside the 2000-2040 edit range.  Every step is a loop of
 * single-field steps, so any number of steps wraps exactly as one step at a
 * time would, and the second field is never touched: the editor edits to the
 * minute and the seconds of the applied reading are the clock's own.
 *
 * The wraps are the calendar's, not a table's: the day rolls into the next
 * month at that month's length -- the leap rule of sky_local_days_in_month,
 * so 2028-02-28 + 1 day is 2028-02-29 and 2027-02-28 + 1 day is 2027-03-01 --
 * and borrows from the previous month the same way.  A month or year step
 * clamps the day to the new month's length rather than wrapping it:
 * 2028-01-31 + 1 month is 2028-02-29, the last day the new February has,
 * because a day past the month's length does not exist to wrap into.  The
 * offset step is the one field that is not a calendar field: whole hours,
 * clamped to the civil offset range above.
 * ------------------------------------------------------------------------- */

/* Clamps the day field to the length of its month: the day a month or year
 * step leaves behind when the new month is shorter than the old one. */
static void sky_local_clamp_day(struct sky_local_time *local) {
    int days = sky_local_days_in_month(local->year, local->month);
    if (local->day > days) {
        local->day = days;
    }
}

/* One year step: the year moves by direction and wraps inside the edit range,
 * which closes 2040 + 1 into 2000 and 2000 - 1 into 2040. */
static void sky_local_step_year_once(struct sky_local_time *local, int direction) {
    local->year += direction;
    if (local->year > SKY_LOCALTIME_EDIT_YEAR_MAX) {
        local->year = SKY_LOCALTIME_EDIT_YEAR_MIN;
    } else if (local->year < SKY_LOCALTIME_EDIT_YEAR_MIN) {
        local->year = SKY_LOCALTIME_EDIT_YEAR_MAX;
    }
}

/* One month step: the month moves by direction, wrapping inside 1-12 and
 * carrying into the year -- which wraps inside the edit range like any other
 * year step.  The day is not clamped here: the day carry of the day step
 * arrives with a day that is already valid, and the public month step clamps
 * once after its whole loop. */
static void sky_local_step_month_once(struct sky_local_time *local, int direction) {
    local->month += direction;
    if (local->month > 12) {
        local->month = 1;
        sky_local_step_year_once(local, 1);
    } else if (local->month < 1) {
        local->month = 12;
        sky_local_step_year_once(local, -1);
    }
}

/* One day step: the day moves by direction and rolls into the next month at
 * that month's length, or borrows from the previous month its own length --
 * both through the month step, which carries the year with it.  The borrow
 * steps the month first and then sets the day to the new month's length, the
 * only order that lands 2028-03-01 - 1 day on 2028-02-29 and 2027-03-01 - 1
 * day on 2027-02-28. */
static void sky_local_step_day_once(struct sky_local_time *local, int direction) {
    int days = sky_local_days_in_month(local->year, local->month);
    local->day += direction;
    if (local->day > days) {
        local->day = 1;
        sky_local_step_month_once(local, 1);
    } else if (local->day < 1) {
        sky_local_step_month_once(local, -1);
        local->day = sky_local_days_in_month(local->year, local->month);
    }
}

/* One hour step: the hour moves by direction, wrapping inside 0-23 and
 * carrying into the day -- which rolls, borrows and carries the year with it
 * like any other day step, so 2040-12-31 23:00 + 1 hour is 2000-01-01
 * 00:00. */
static void sky_local_step_hour_once(struct sky_local_time *local, int direction) {
    local->hour += direction;
    if (local->hour > 23) {
        local->hour = 0;
        sky_local_step_day_once(local, 1);
    } else if (local->hour < 0) {
        local->hour = 23;
        sky_local_step_day_once(local, -1);
    }
}

/* One minute step: the minute moves by direction, wrapping inside 0-59 and
 * carrying into the hour, so 23:59 + 1 minute is 00:00 of the next day and
 * 00:00 - 1 minute is 23:59 of the previous one. */
static void sky_local_step_minute_once(struct sky_local_time *local, int direction) {
    local->minute += direction;
    if (local->minute > 59) {
        local->minute = 0;
        sky_local_step_hour_once(local, 1);
    } else if (local->minute < 0) {
        local->minute = 59;
        sky_local_step_hour_once(local, -1);
    }
}

/* The step loop's two halves: the direction one step moves in, and how many
 * steps to move.  steps is any int; 0 steps move nowhere and the loop runs
 * zero times. */
static int sky_local_step_direction(int steps) {
    return (steps < 0) ? -1 : 1;
}

static int sky_local_step_count(int steps) {
    return (steps < 0) ? -steps : steps;
}

/* Steps the year field by whole years inside the 2000-2040 edit range,
 * wrapping at both ends, and clamps the day to the new year's month length:
 * 2028-02-29 + 1 year is 2029-02-28, the last day February 2029 has.
 * RANGE local time: local obeys the struct sky_local_time ranges; steps is
 * the number of years to move, each a whole year. */
void sky_local_step_year(struct sky_local_time *local, int steps) {
    int direction = sky_local_step_direction(steps);
    int count = sky_local_step_count(steps);
    for (int i = 0; i < count; ++i) {
        sky_local_step_year_once(local, direction);
    }
    sky_local_clamp_day(local);
}

/* Steps the month field by whole months inside 1-12, carrying into the year,
 * which wraps inside the 2000-2040 edit range, and clamps the day to the new
 * month's length: 2028-01-31 + 1 month is 2028-02-29, the leap February's
 * last day, and 2027-12-31 + 1 month is 2028-01-31.
 * RANGE local time: local obeys the struct sky_local_time ranges; steps is
 * the number of months to move, each a whole month. */
void sky_local_step_month(struct sky_local_time *local, int steps) {
    int direction = sky_local_step_direction(steps);
    int count = sky_local_step_count(steps);
    for (int i = 0; i < count; ++i) {
        sky_local_step_month_once(local, direction);
    }
    sky_local_clamp_day(local);
}

/* Steps the day field by whole days, rolling into the next month at that
 * month's length -- the leap rule of sky_local_days_in_month, so February
 * ends at 28 or 29 with the year -- borrowing from the previous month the
 * same way, and carrying the month and year with both.
 * RANGE local time: local obeys the struct sky_local_time ranges; steps is
 * the number of days to move, each a whole day. */
void sky_local_step_day(struct sky_local_time *local, int steps) {
    int direction = sky_local_step_direction(steps);
    int count = sky_local_step_count(steps);
    for (int i = 0; i < count; ++i) {
        sky_local_step_day_once(local, direction);
    }
}

/* Steps the hour field by whole hours inside 0-23, carrying into the day --
 * which rolls, borrows and carries the year with it -- so 23:00 + 1 hour is
 * 00:00 of the next day and 00:00 - 1 hour is 23:00 of the previous one.
 * RANGE local time: local obeys the struct sky_local_time ranges; steps is
 * the number of hours to move, each a whole hour. */
void sky_local_step_hour(struct sky_local_time *local, int steps) {
    int direction = sky_local_step_direction(steps);
    int count = sky_local_step_count(steps);
    for (int i = 0; i < count; ++i) {
        sky_local_step_hour_once(local, direction);
    }
}

/* Steps the minute field by whole minutes inside 0-59, carrying into the
 * hour, so 23:59 + 1 minute is 00:00 of the next day and 00:00 - 1 minute is
 * 23:59 of the previous one.  The second field is never touched.
 * RANGE local time: local obeys the struct sky_local_time ranges; steps is
 * the number of minutes to move, each a whole minute. */
void sky_local_step_minute(struct sky_local_time *local, int steps) {
    int direction = sky_local_step_direction(steps);
    int count = sky_local_step_count(steps);
    for (int i = 0; i < count; ++i) {
        sky_local_step_minute_once(local, direction);
    }
}

/* Steps the session UTC offset by whole hours and clamps it to the civil
 * offset range, UTC-12 to UTC+14: an offset is clamped, never wrapped, and
 * the step is a whole number of hours added to a whole-hour offset, so whole
 * hours stay whole.
 * RANGE finite angles: hours must be finite. */
float sky_local_step_offset_hours(float hours, int steps) {
    float stepped = hours + (float)steps;
    if (stepped < SKY_LOCALTIME_OFFSET_MIN_HOURS) {
        stepped = SKY_LOCALTIME_OFFSET_MIN_HOURS;
    }
    if (stepped > SKY_LOCALTIME_OFFSET_MAX_HOURS) {
        stepped = SKY_LOCALTIME_OFFSET_MAX_HOURS;
    }
    return stepped;
}
