# Specs by ticket

Each approved ticket records its interview and PRD here as `<ticket>-interview.yaml` and `<ticket>-prd.yaml` (byte-identical copies of the `.ticket/` artifacts).

| Ticket | Title | Summary |
| --- | --- | --- |
| N64P-3 | First ROM: packed star catalog and a pannable star field | Builds the first libdragon ROM: packs BSC5 stars brighter than magnitude 6.5 into a documented compact binary shipped in DragonFS, projects them through a fixed 90 x 67.5 deg gnomonic view over Beacon, NY at one deep-night instant, and draws a 320x240 analog-stick-pannable star field with a frame-time readout. |
| N64P-4 | Emulator smoke test (ares screenshot) and hardware fixes | Adds an automated ares/Xvfb/ImageMagick screenshot smoke gate and fixes the all-black first ROM picture. |
| N64P-9 | 60 fps star field: measure and cut per-frame cost | Measures per-stage frame cost (projection, star drawing, text, total) in emulated CPU ticks with RDP sync, then cuts projection and draw cost via precomputed star vectors, a cull before division, cached redraws when the view is idle, and conditional brightness batching toward 60 fps. |
| N64P-5 | Coloured stars and constellation lines (build order step 4, part 1) | Packs d3-celestial constellation stick figures into a documented compact constellations.bin shipped in DragonFS, projects both segment ends through N64P-9's cached view projection, draws thin dim rdpq line quads that skip segments with a culled or below-horizon endpoint, toggles them with C-down, and reports frame time with lines on and off. |
| N64P-13 | Code review: render layer (hy4 review test) | Single reviewer-hy4 call over src/render/, verdict triage, confirmed fixes with host regression tests, and gate verification. |
| N64P-10 | Round, gently coloured stars | Tints every star from its packed B-V index with a documented, moderately saturated B-V to RGB tint scaled onto the existing grey luma ramp, and draws stars larger than about 2 px as small filled round discs while single-pixel stars stay single pixels, preserving brightness ordering. |
| N64P-6 | Sun, Moon, planets and labels (build order step 4, part 2) | Places the Sun, Moon and five visible planets from the N64P-2 C core once at startup with a distinct marker per body, and draws text labels for all seven bodies, 25 proper-named stars and the constellations, culled when off-screen or over the readout and cycled with C-up. |
