# Specs by ticket

Each approved ticket records its interview and PRD here as `<ticket>-interview.yaml` and `<ticket>-prd.yaml` (byte-identical copies of the `.ticket/` artifacts).

| Ticket | Title | Summary |
| --- | --- | --- |
| N64P-3 | First ROM: packed star catalog and a pannable star field | Builds the first libdragon ROM: packs BSC5 stars brighter than magnitude 6.5 into a documented compact binary shipped in DragonFS, projects them through a fixed 90 x 67.5 deg gnomonic view over Beacon, NY at one deep-night instant, and draws a 320x240 analog-stick-pannable star field with a frame-time readout. |
| N64P-4 | Emulator smoke test (ares screenshot) and hardware fixes | Adds an automated ares/Xvfb/ImageMagick screenshot smoke gate and fixes the all-black first ROM picture. |
