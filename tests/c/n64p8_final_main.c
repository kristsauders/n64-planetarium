/* tests/c/n64p8_final_main.c -- the N64P-8 final acceptance harness.
 *
 * A data emitter, not a checker: it walks the portable units the ticket
 * (docs/specs/N64P-8-prd.yaml) put the behaviour in -- src/sky/time.c for the
 * speed ladder and the clamped JD advance, src/sky/localtime.c for the
 * JD-to-local readout step, src/sky/coords.c and src/sky/sun.c and
 * src/sky/moon.c for the rebuilt-instant chain, and src/render/starfield.c
 * for the sidereal rotation, the twilight ramp, the per-star fade and the
 * moon phase lit rows -- over workloads tests/test_n64p8_final_acceptance.py
 * passes on the command line, prints one deterministic row per input, and
 * lets the pytest side compare the rows against the Python reference in
 * src/skymodel and the PRD's contract.  The checker lives in pytest so the
 * expected values come from the committed model, never restated here.
 *
 * Modes (argv[1]):
 *
 *   ladder <n>     then n groups of two ints (index direction): prints
 *                  `steps v0=.. v1=.. v2=.. v3=..` for skytime_speed_steps,
 *                  then `spd i=.. index=.. dir=.. next=..` per row after
 *                  skytime_speed_index_step.
 *   advance <n>    then n groups of three floats (jd speed delta_seconds):
 *                  prints `bounds min=.. max=..` from skytime_jd_from_utc
 *                  for 1900-01-01 and 2050-01-01, then
 *                  `adv i=.. out=..` per row after skytime_advance_jd.
 *   fromjd <n>     then n groups of two floats (jd base_offset_hours):
 *                  prints `fjd i=.. y=.. mo=.. d=.. h=.. mi=.. s=..` after
 *                  sky_local_time_from_jd.
 *   flow <y mo d h mi s> <speed> <delta> <steps>: builds the instant over
 *                  SKY_OBSERVER_BEACON with sky_time_build, then walks
 *                  `steps` frames of the running clock: each frame advances
 *                  the jd through skytime_advance_jd between the DE421
 *                  bounds, rebuilds the rest of struct sky_time through the
 *                  skytime_julian_centuries / skytime_gmst_hours /
 *                  skytime_lst_hours chain rom/main.c's sky_time_run_advance
 *                  runs, and prints `fl i=.. jd=.. alt=.. class=.. r=..
 *                  g=.. b=.. f65=.. f25=.. f0=..` for the step (i = 0 is the
 *                  start instant before any advance).
 *   rotate <n>     then n groups of seven floats (north east up axis_north
 *                  axis_east axis_up angle_degrees): prints
 *                  `rot i=.. n=.. e=.. u=.. len=..` after
 *                  starfield_rotate_around_axis.
 *   parity <n>     then n groups of nine values (ra_hours dec_degrees
 *                  year month day hour minute second lst_delta_hours):
 *                  precesses the place at the instant, writes its site-frame
 *                  vector at the instant's LST, rotates that vector around
 *                  the north-celestial-pole axis by lst_delta_hours * 15
 *                  degrees, and prints `par i=.. fn=.. fe=.. fu=.. rn=..
 *                  re=.. ru=.. dn=.. de=.. du=..` -- the frozen vector, the
 *                  rotated vector against the vector the horizon conversion
 *                  writes for the LST an hour-angle delta later.
 *   phase <n>      then n groups of six ints (UTC year month day hour
 *                  minute second): prints `ph i=.. f=.. sun_ra=.. sun_dec=..
 *                  moon_ra=.. moon_dec=..` from sky_moon_illuminated_fraction
 *                  and the two position entry points.
 *   moon <n>       then n groups of three values (fraction side radius_px):
 *                  prints `mn i=.. count=.. area=.. r=..` plus one
 *                  `ms i=.. row=.. x0=.. x1=..` row per lit span after
 *                  starfield_moon_lit_rows.
 *
 * Every row ends in the exact format above; the program prints
 * `n64p8 final OK` and exits 0 after a full walk, and exits 2 with a message
 * on stderr for an unknown mode or a malformed workload.  It links against
 * the src/sky/ units and src/render/starfield.c and calls no console API, so
 * the same rows the ROM's paths produce are what the pytest gate judges.
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/render/starfield.h"

/* The J2000 epoch skytime_julian_centuries is documented to be called with
 * (src/sky/sky.h), the number rom/main.c's SKYTIME_J2000_EPOCH_JD carries. */
#define N64P8_J2000_EPOCH_JD 2451545.0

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

static int run_ladder(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p8_final: ladder needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 2) {
        fprintf(stderr, "n64p8_final: ladder workload size mismatch\n");
        return 2;
    }

    printf("steps v0=%.9g v1=%.9g v2=%.9g v3=%.9g\n",
           (double)skytime_speed_steps[0], (double)skytime_speed_steps[1],
           (double)skytime_speed_steps[2], (double)skytime_speed_steps[3]);

    position = 3;
    for (index = 0; index < count; index++) {
        long fields[2];
        int i;
        int ok = 1;

        for (i = 0; i < 2; i++) {
            if (!parse_int(argv[position + i], &fields[i])) {
                ok = 0;
                break;
            }
        }
        if (!ok) {
            fprintf(stderr, "n64p8_final: ladder row %ld malformed\n", index);
            return 2;
        }
        position += 2;

        printf("spd i=%ld index=%ld dir=%ld next=%d\n",
               index, fields[0], fields[1],
               skytime_speed_index_step((int)fields[0], (int)fields[1]));
    }
    return 0;
}

static int run_advance(int argc, char **argv)
{
    long count;
    long index;
    int position;
    const double min_jd = /* double: JD spacing at 2.4e6 */
        skytime_jd_from_utc(1900, 1, 1, 0, 0, 0);
    const double max_jd = /* double: JD spacing at 2.4e6 */
        skytime_jd_from_utc(2050, 1, 1, 0, 0, 0);

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p8_final: advance needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 3) {
        fprintf(stderr, "n64p8_final: advance workload size mismatch\n");
        return 2;
    }

    printf("bounds min=%.12f max=%.12f\n", min_jd, max_jd);

    position = 3;
    for (index = 0; index < count; index++) {
        char *jd_text = argv[position];
        float speed;
        float delta;
        double jd;
        char *end = NULL;

        if (jd_text == NULL || *jd_text == '\0') {
            fprintf(stderr, "n64p8_final: advance row %ld malformed\n", index);
            return 2;
        }
        jd = strtod(jd_text, &end);
        if (end == NULL || *end != '\0') {
            fprintf(stderr, "n64p8_final: advance row %ld malformed\n", index);
            return 2;
        }
        if (!parse_float(argv[position + 1], &speed)
            || !parse_float(argv[position + 2], &delta)) {
            fprintf(stderr, "n64p8_final: advance row %ld malformed\n", index);
            return 2;
        }
        position += 3;

        printf("adv i=%ld out=%.12f\n", index,
               skytime_advance_jd(jd, speed, delta, min_jd, max_jd));
    }
    return 0;
}

static int run_fromjd(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p8_final: fromjd needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 2) {
        fprintf(stderr, "n64p8_final: fromjd workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        char *jd_text = argv[position];
        float offset;
        double jd;
        char *end = NULL;
        struct sky_local_time local;

        if (jd_text == NULL || *jd_text == '\0') {
            fprintf(stderr, "n64p8_final: fromjd row %ld malformed\n", index);
            return 2;
        }
        jd = strtod(jd_text, &end);
        if (end == NULL || *end != '\0') {
            fprintf(stderr, "n64p8_final: fromjd row %ld malformed\n", index);
            return 2;
        }
        if (!parse_float(argv[position + 1], &offset)) {
            fprintf(stderr, "n64p8_final: fromjd row %ld malformed\n", index);
            return 2;
        }
        position += 2;

        sky_local_time_from_jd(jd, offset, &local);
        printf("fjd i=%ld y=%d mo=%d d=%d h=%d mi=%d s=%d\n",
               index, local.year, local.month, local.day,
               local.hour, local.minute, local.second);
    }
    return 0;
}

static int run_flow(int argc, char **argv)
{
    long fields[6];
    long steps;
    float speed;
    float delta;
    double jd;
    double min_jd;
    double max_jd;
    struct sky_time time;
    long step;
    int i;
    int ok = 1;

    if (argc != 11) {
        fprintf(stderr, "n64p8_final: flow needs an instant, a speed, a delta and a step count\n");
        return 2;
    }
    for (i = 0; i < 6; i++) {
        if (!parse_int(argv[2 + i], &fields[i])) {
            ok = 0;
            break;
        }
    }
    if (!ok || !parse_float(argv[8], &speed) || !parse_float(argv[9], &delta)
        || !parse_int(argv[10], &steps) || steps < 0) {
        fprintf(stderr, "n64p8_final: flow workload malformed\n");
        return 2;
    }

    sky_time_build((int)fields[0], (int)fields[1], (int)fields[2],
                   (int)fields[3], (int)fields[4], (int)fields[5],
                   &SKY_OBSERVER_BEACON, &time);
    min_jd = skytime_jd_from_utc(1900, 1, 1, 0, 0, 0); /* double: JD spacing at 2.4e6 */
    max_jd = skytime_jd_from_utc(2050, 1, 1, 0, 0, 0); /* double: JD spacing at 2.4e6 */
    jd = time.jd; /* double: JD spacing at 2.4e6 */

    for (step = -1; step <= steps; step++) {
        float altitude;
        uint8_t colour[3];
        if (step >= 0) {
            jd = skytime_advance_jd(jd, speed, delta, min_jd, max_jd);
            time.jd = /* double: JD spacing at 2.4e6 */ jd;
            time.t_centuries = skytime_julian_centuries(jd, N64P8_J2000_EPOCH_JD);
            {
                double gmst = skytime_gmst_hours(jd); /* double: wrap before the downcast */
                time.gmst_hours = (float)gmst;
                time.lst_hours = (float)skytime_lst_hours(gmst,
                                  SKY_OBSERVER_BEACON.longitude_degrees);
            }
        }

        altitude = sky_sun_altitude(&time, &SKY_OBSERVER_BEACON);
        starfield_twilight_rgb(altitude, colour);
        printf("fl i=%ld jd=%.12f alt=%.9g class=%s r=%u g=%u b=%u "
               "f65=%.9g f25=%.9g f0=%.9g\n",
               step, time.jd, (double)altitude, sky_twilight_class(altitude),
               (unsigned)colour[0], (unsigned)colour[1], (unsigned)colour[2],
               (double)starfield_star_fade(altitude, 6.5f),
               (double)starfield_star_fade(altitude, 2.5f),
               (double)starfield_star_fade(altitude, 0.0f));
    }
    return 0;
}

static int run_rotate(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p8_final: rotate needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 7) {
        fprintf(stderr, "n64p8_final: rotate workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        float values[7];
        struct star_unit_vector vec;
        struct star_unit_vector axis;
        struct star_unit_vector out;
        double length;
        int i;
        int ok = 1;

        for (i = 0; i < 7; i++) {
            if (!parse_float(argv[position + i], &values[i])) {
                ok = 0;
                break;
            }
        }
        if (!ok) {
            fprintf(stderr, "n64p8_final: rotate row %ld malformed\n", index);
            return 2;
        }
        position += 7;

        vec.north = values[0];
        vec.east = values[1];
        vec.up = values[2];
        axis.north = values[3];
        axis.east = values[4];
        axis.up = values[5];

        starfield_rotate_around_axis(&vec, &axis, values[6], &out);

        length = sqrt((double)out.north * out.north
                      + (double)out.east * out.east
                      + (double)out.up * out.up);
        printf("rot i=%ld n=%.9g e=%.9g u=%.9g len=%.9g\n",
               index, (double)out.north, (double)out.east, (double)out.up, length);
    }
    return 0;
}

static int run_parity(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p8_final: parity needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 9) {
        fprintf(stderr, "n64p8_final: parity workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        float ra;
        float dec;
        float lst_delta;
        long fields[6];
        struct sky_time time;
        struct sky_time later;
        struct sky_radec of_date;
        struct sky_altaz horizon;
        struct star_unit_vector frozen;
        struct star_unit_vector direct;
        struct star_unit_vector rotated;
        struct star_unit_vector axis;
        int i;
        int ok = 1;

        if (!parse_float(argv[position], &ra) || !parse_float(argv[position + 1], &dec)) {
            ok = 0;
        }
        for (i = 0; ok && i < 6; i++) {
            if (!parse_int(argv[position + 2 + i], &fields[i])) {
                ok = 0;
            }
        }
        if (ok && !parse_float(argv[position + 8], &lst_delta)) {
            ok = 0;
        }
        if (!ok) {
            fprintf(stderr, "n64p8_final: parity row %ld malformed\n", index);
            return 2;
        }
        position += 9;

        sky_time_build((int)fields[0], (int)fields[1], (int)fields[2],
                       (int)fields[3], (int)fields[4], (int)fields[5],
                       &SKY_OBSERVER_BEACON, &time);
        sky_precess(ra, dec, &time, &of_date);

        horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                            &time, &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon.altitude_degrees, horizon.azimuth_degrees,
                              &frozen);

        later = time;
        later.lst_hours = time.lst_hours + lst_delta;
        horizon = sky_altaz_from_equatorial(of_date.ra_hours, of_date.dec_degrees,
                                            &later, &SKY_OBSERVER_BEACON);
        starfield_unit_vector(horizon.altitude_degrees, horizon.azimuth_degrees,
                              &direct);

        starfield_unit_vector(SKY_OBSERVER_BEACON.latitude_degrees, 0.0f, &axis);
        starfield_rotate_around_axis(&frozen, &axis, lst_delta * 15.0f, &rotated);

        printf("par i=%ld fn=%.9g fe=%.9g fu=%.9g rn=%.9g re=%.9g ru=%.9g "
               "dn=%.9g de=%.9g du=%.9g\n",
               index, (double)frozen.north, (double)frozen.east,
               (double)frozen.up, (double)rotated.north, (double)rotated.east,
               (double)rotated.up, (double)direct.north, (double)direct.east,
               (double)direct.up);
    }
    return 0;
}

static int run_phase(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p8_final: phase needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 6) {
        fprintf(stderr, "n64p8_final: phase workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        long fields[6];
        struct sky_time time;
        struct sky_radec sun_place;
        struct sky_radec moon_place;
        int i;
        int ok = 1;

        for (i = 0; i < 6; i++) {
            if (!parse_int(argv[position + i], &fields[i])) {
                ok = 0;
                break;
            }
        }
        if (!ok) {
            fprintf(stderr, "n64p8_final: phase row %ld malformed\n", index);
            return 2;
        }
        position += 6;

        sky_time_build((int)fields[0], (int)fields[1], (int)fields[2],
                       (int)fields[3], (int)fields[4], (int)fields[5],
                       &SKY_OBSERVER_BEACON, &time);
        sun_place = sky_sun_apparent_position(&time);
        moon_place = sky_moon_geocentric_position(&time);
        printf("ph i=%ld f=%.9g sun_ra=%.9g sun_dec=%.9g moon_ra=%.9g moon_dec=%.9g\n",
               index, (double)sky_moon_illuminated_fraction(&time),
               (double)sun_place.ra_hours, (double)sun_place.dec_degrees,
               (double)moon_place.ra_hours, (double)moon_place.dec_degrees);
    }
    return 0;
}

static int run_moon(int argc, char **argv)
{
    long count;
    long index;
    int position;

    if (argc < 3 || !parse_int(argv[2], &count) || count < 0) {
        fprintf(stderr, "n64p8_final: moon needs a count\n");
        return 2;
    }
    if ((long)(argc - 3) != count * 3) {
        fprintf(stderr, "n64p8_final: moon workload size mismatch\n");
        return 2;
    }

    position = 3;
    for (index = 0; index < count; index++) {
        float fraction;
        long side;
        long radius;
        struct moon_lit_rows rows;
        int i;
        int ok = 1;

        if (!parse_float(argv[position], &fraction)) {
            ok = 0;
        }
        if (ok && !parse_int(argv[position + 1], &side)) {
            ok = 0;
        }
        if (ok && !parse_int(argv[position + 2], &radius)) {
            ok = 0;
        }
        if (!ok) {
            fprintf(stderr, "n64p8_final: moon row %ld malformed\n", index);
            return 2;
        }
        position += 3;

        starfield_moon_lit_rows(fraction, (int)side, (int)radius, &rows);

        {
            int area = 0;
            for (i = 0; i < rows.count; i++) {
                area += rows.rows[i].x1 - rows.rows[i].x0 + 1;
            }
            printf("mn i=%ld count=%d area=%d r=%d\n",
                   index, rows.count, area, rows.radius_px);
            for (i = 0; i < rows.count; i++) {
                printf("ms i=%ld row=%d x0=%d x1=%d\n",
                       index, rows.rows[i].row, rows.rows[i].x0, rows.rows[i].x1);
            }
        }
    }
    return 0;
}

int main(int argc, char **argv)
{
    int status;

    if (argc < 2) {
        fprintf(stderr, "n64p8_final: a mode is required\n");
        return 2;
    }
    if (strcmp(argv[1], "ladder") == 0) {
        status = run_ladder(argc, argv);
    } else if (strcmp(argv[1], "advance") == 0) {
        status = run_advance(argc, argv);
    } else if (strcmp(argv[1], "fromjd") == 0) {
        status = run_fromjd(argc, argv);
    } else if (strcmp(argv[1], "flow") == 0) {
        status = run_flow(argc, argv);
    } else if (strcmp(argv[1], "rotate") == 0) {
        status = run_rotate(argc, argv);
    } else if (strcmp(argv[1], "parity") == 0) {
        status = run_parity(argc, argv);
    } else if (strcmp(argv[1], "phase") == 0) {
        status = run_phase(argc, argv);
    } else if (strcmp(argv[1], "moon") == 0) {
        status = run_moon(argc, argv);
    } else {
        fprintf(stderr, "n64p8_final: unknown mode %s\n", argv[1]);
        return 2;
    }
    if (status != 0) {
        return status;
    }
    printf("n64p8 final OK\n");
    return 0;
}