# N64 Planetarium: plan

Exported Nov 28, 2026 from the planning doc "AI Agent Project Ideas & N64 Planetarium Plan" (N64 sections only).

A planetarium app / game for the Nintendo 64, written with libdragon, run on real hardware from an EverDrive 64 X7
(Expansion Pak on hand) and developed in the ares emulator. The sky is the real sky over Beacon, NY
(Maidenhead grid FN31AL, latitude 41.4897° N, longitude 73.9713° W).

## Guiding principle: give agents an oracle

Every step should have something that checks it: a test suite, a reference implementation, real data, or an emulator
screenshot to compare against. Steps 1–2 below have a hard numeric oracle and are the best unattended work.

## Features and feasibility

The N64 can handle every planned feature on the base 4 MB of RAM; the Expansion Pak is an upgrade, not a requirement.

| Feature | Difficulty | How it works |
| --- | --- | --- |
| Star field (~9,000 stars) | Medium | Batched sized and tinted points through rdpq; magnitude maps to brightness |
| Constellation lines | Easy | About 700 segments, trivial at 60 fps |
| Time speed-up and rewind | Easy | Update sidereal time and re-rotate; planets recomputed each frame; shoulder buttons scrub from 1× up to a day per second |
| Sunrise and sunset | Medium | Sun altitude drives a night → astronomical → nautical → civil twilight → day gradient; stars fade by magnitude; Mount Beacon ridgeline silhouette on the horizon |
| Moon phases | Easy–medium | Moon position plus a phase-shaded sprite |
| Constellation artwork | Hardest | TMEM is only 4 KB, so art is small 4-bit grayscale/alpha tiles drawn faintly behind the lines; all 88 figures live in ROM and load on demand; source art: Hevelius's *Uranographia* (1690, public domain) |
| 3D solar-system zoom | Medium | tiny3d with glTF models |
| Date and time input | Easy | The N64 has no clock; the X7 may have an RTC, but libdragon support is unconfirmed, so plan a set-the-date screen (doubles as time travel) |

What the Expansion Pak (8 MB) adds later: more cached artwork, hi-res 640×480 mode, and fancier effects.

Fiddly parts to budget for: differences between ares and real hardware, memory budgeting, and the VR4300's slow
double-precision math (keep rendering math in single precision).

## Toolchain and data

| Piece | Role | Notes |
| --- | --- | --- |
| libdragon (preview branch) | Open-source N64 SDK, GCC toolchain | Installed in the agent container: `N64_INST=/opt/libdragon`, source in `/opt/libdragon-src`; preview branch has the rdpq graphics API |
| tiny3d | 3D library on libdragon | Planets and solar-system view; glTF models via its converter (later) |
| ares | Accurate emulator | The dev loop; screenshots for self-checking (not yet installed) |
| UNFLoader | USB ROM upload and debug printf to the X7 | Fallback: copy ROMs to the SD card |
| Python + Skyfield | Reference astronomy model | Generates test vectors; cross-check with JPL Horizons |
| Yale Bright Star Catalog | ~9,000 stars to naked-eye limit | `data/bsc5.dat.gz`; pack to a compact binary |
| Constellation line data | Stick figures for the 88 constellations | About 700 segments (later) |
| Keplerian elements or truncated VSOP87 | Planet positions | Cheap enough to compute per frame |
| Hevelius *Uranographia* scans | Constellation artwork | Public domain; convert to 4-bit tiles (later) |

## Build order

1. **Python reference model.** Star, sun, moon and planet positions for a given time and place (FN31AL, 41.4897,
   −73.9713), verified against Skyfield (and JPL Horizons); emit test vectors.
2. **C port with unit tests.** Single-precision math checked against the test vectors on the host, then in ares.
3. **Rendering demo.** Pan a star field with the stick at a steady frame rate; checked with ares screenshots.
4. **Sky features.** Constellation lines, labels with a bitmap font, planets, and a "what's up tonight over FN31" mode.
5. **Time and daylight.** Time speed-up and rewind on the shoulder buttons, twilight gradient, star fading, horizon
   silhouette, moon phases.
6. **Extras.** Constellation artwork tiles, 3D solar-system zoom, Rumble Pak buzz on landing at Saturn.
7. **Expansion Pak upgrades.** More cached art, hi-res mode, richer effects.

## Notes for the agents

- Search the real libdragon API in `/opt/libdragon-src` (headers in `include/`, examples in `examples/`) instead of
  guessing: it is a niche, recently changed API.
- Keep tasks small: one function or one feature at a time.
- Done means: it compiles, the tests pass, and (from step 3 on) the emulator screenshot matches a reference image.
