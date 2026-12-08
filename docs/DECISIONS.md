# Decisions recorded from the approved ticket specs (docs/specs/).

## N64P-12: Zoom

- Decision: the ladder lives in the render layer — starfield.h declares STARFIELD_ZOOM_STEP_COUNT and starfield_fov_degrees(int step); the FOV is a field of struct star_view, not a compile-time constant.
- Decision: struct star_view gains float fov_degrees; the existing exact-equality stamp in view_cache_refresh (rom/main.c:3113) gains a fov_degrees comparison so a zoom change rebuilds all cached tables with no second stamp.
- Decision: vertical FOV is 0.75x horizontal at every rung, preserving the 4:3 ratio of STARS_SCREEN_WIDTH/HEIGHT.
- Decision: STARFIELD_FOV_X_DEGREES / STARFIELD_FOV_Y_DEGREES keep their names and values as rung 0 so N64P-13's pinned regression expectations remain valid; the ladder is a separate table consumed by the basis.
- Decision: the interview's request to record decisions in docs/DECISIONS.md is superseded — that file does not exist; decisions live in docs/specs/N64P-12-prd.yaml, matching the repo's spec convention.
- Decision: starfield_zoom(struct star_view *view, int delta_steps) clamps fov_degrees to the nearest ladder rung in the render layer, keeping FOV knowledge out of rom/main.c (Draft 1 pattern); rom/main.c calls it with +1 or -1 per press and checks the return value for a no-op.
- Decision: starfield_pan_scale(float fov_degrees) -> float returns fov_degrees / 90.0f (exactly 1.0 at rung 0); rom/main.c reads the factor from this accessor rather than computing the ratio inline, keeping the FOV-to-rate mapping in the render layer.
- Decision: extend tests/test_render_harness_c.py with a rung oracle rather than adding a per-ticket copy; model on tests/test_horizon_harness_c.py (constants read from starfield.h, perturbation checks).