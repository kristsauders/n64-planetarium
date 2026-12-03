# Reference data

| File | What | Source | Licence |
| --- | --- | --- | --- |
| `de421.bsp` | JPL DE421 planetary and lunar ephemeris, 1900–2050 (16.8 MB) | https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp | US government work, public domain |
| `bsc5.dat.gz` | Yale Bright Star Catalog, 5th revised ed. (Hoffleit & Warren 1991), 9,110 entries | http://tdc-www.harvard.edu/catalogs/bsc5.dat.gz (same as CDS V/50) | Free for scientific use |
| `bsc5-readme.txt` | Byte-by-byte format of `bsc5.dat` | http://tdc-www.harvard.edu/catalogs/bsc5.readme | |
| `constellations/constellations.lines.json` | Stick-figure constellation lines, 88 constellations, GeoJSON MultiLineString, coordinates `[RA degrees in -180..180, Dec degrees]`, J2000 (27 KB) | https://github.com/ofrohn/d3-celestial at commit 7e720a3de062059d4c5400a379146a601d9010e0 | BSD-3-Clause |
| `constellations/LICENSE` | BSD-3-Clause licence of the d3-celestial constellation data (Copyright (c) 2015, Olaf Frohn) | https://github.com/ofrohn/d3-celestial at commit 7e720a3de062059d4c5400a379146a601d9010e0 | BSD-3-Clause |

Downloaded Nov 28, 2026.

The `constellations/` files are copied byte for byte from the d3-celestial checkout at commit
7e720a3de062059d4c5400a379146a601d9010e0 (BSD-3-Clause), staged by the operator on 2026-12-01; nothing here is
downloaded by a build target. `constellations.json` (names and label positions) is deliberately not committed:
rendering constellation names on the console is out of scope.
