/* src/sky/observer.c -- the site layer: the Beacon constant and the site trig.
 *
 * This file is the only place in src/sky/ that knows a place on Earth.  Every
 * entry point that needs a horizon takes a const struct sky_observer *, and the
 * one site the library commits -- the Beacon, NY observer the committed vectors
 * were computed at -- is the object SKY_OBSERVER_BEACON refers to here.  The
 * numbers are skymodel.observer's, written with the same digits: latitude
 * 41.4897 N, longitude -73.9713 (east-positive, so Beacon's 73.9713 W is
 * negative), elevation 60 m.  The site is a project default, not a property of
 * the app: change these three numbers (and skymodel/observer.py, which mirrors
 * them) to render from your own location.
 *
 * sky_observer_horizon_basis is the once-per-site half of the horizon rotation:
 * a caller that iterates the catalog or the planets at one site calls it once
 * and reuses the two floats for every body, instead of running the latitude
 * through sinf and cosf per star.  It goes through the coords.c wrappers like
 * every other angle in the library, so this file contains no bare libc trig
 * either.  Nothing is allocated: the basis is the caller's struct.
 */

#include "sky.h"

const struct sky_observer sky_observer_beacon = {
    41.4897f,  /* latitude, degrees north */
    -73.9713f, /* longitude, degrees east-positive: 73.9713 W */
    60.0f      /* elevation above mean sea level, metres */
};

void sky_observer_horizon_basis(const struct sky_observer *observer,
                                struct sky_horizon_basis *out_basis) {
    const float latitude_radians = sky_deg_to_rad(observer->latitude_degrees);

    out_basis->sin_latitude = sky_sinf(latitude_radians);
    out_basis->cos_latitude = sky_cosf(latitude_radians);
}
