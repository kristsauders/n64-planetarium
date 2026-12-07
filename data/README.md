# Reference data

| File | What | Source | Licence |
| --- | --- | --- | --- |
| `de421.bsp` | JPL DE421 planetary and lunar ephemeris, 1900–2050 (16.8 MB) | https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp | US government work, public domain |
| `bsc5.dat.gz` | Yale Bright Star Catalog, 5th revised ed. (Hoffleit & Warren 1991), 9,110 entries | http://tdc-www.harvard.edu/catalogs/bsc5.dat.gz (same as CDS V/50) | Free for scientific use |
| `bsc5-readme.txt` | Byte-by-byte format of `bsc5.dat` | http://tdc-www.harvard.edu/catalogs/bsc5.readme | |
| `constellations/constellations.lines.json` | Stick-figure constellation lines, 88 constellations, GeoJSON MultiLineString, coordinates `[RA degrees in -180..180, Dec degrees]`, J2000 (27 KB) | https://github.com/ofrohn/d3-celestial at commit 7e720a3de062059d4c5400a379146a601d9010e0 | BSD-3-Clause |
| `constellations/LICENSE` | BSD-3-Clause licence of the d3-celestial constellation data (Copyright (c) 2015, Olaf Frohn) | https://github.com/ofrohn/d3-celestial at commit 7e720a3de062059d4c5400a379146a601d9010e0 | BSD-3-Clause |
| `fonts/DejaVuSansMono.ttf` | DejaVu Sans Mono (regular), the panel font source `mkfont --charset` builds the ROM's `.font64` from; copied byte for byte from this machine's font install (335 KB) | Local file `/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf` (fonts-dejavu-core package), copied 2026-12-07; not downloaded | DejaVu Font License (Bitstream Vera derived), text in `fonts/LICENSE` |
| `fonts/LICENSE` | DejaVu Font License (Bitstream Vera derived) text for the TTF; transcribed, because the local font install ships no licence file of its own | `/usr/share/doc/fonts-dejavu-core/copyright` on the build machine (Debian copyright-format file, section `Files: *`), transcribed 2026-12-07 | Bitstream Vera licence, per the text in the file |
| `fonts/panel-charset.txt` | The exact glyph set the ROM prints in the panel font: A–Z, 0–9, space, colon, slash, period, hyphen/minus (one ASCII `-`), plus, percent, degree sign; the input to `mkfont --charset` | Written for N64P-11 from the strings the ROM prints (docs/specs/N64P-11-prd.yaml) | MIT (this project) |

Downloaded Nov 28, 2026.

The `constellations/` files are copied byte for byte from the d3-celestial checkout at commit
7e720a3de062059d4c5400a379146a601d9010e0 (BSD-3-Clause), staged by the operator on 2026-12-01; nothing here is
downloaded by a build target. `constellations.json` (names and label positions) is deliberately not committed:
rendering constellation names on the console is out of scope. The `fonts/` files were staged on 2026-12-07: the
TTF is a byte-for-byte copy of this machine's DejaVu Sans Mono install, and its licence text was transcribed from
the local package's copyright file because the font install ships no licence file of its own; the generated
`DejaVuSansMono.font64` is a staged build output and is never committed here.
