"""Statistical gate for a captured emulator picture (docs/specs/N64P-4-prd.yaml US-5).

What this decides
-----------------

``python3 tools/check_screenshot.py --image build/smoke.png`` answers one question about
the 320x240 picture ``make smoke`` crops out of the ares window: *did the ROM draw its
star field, and did it draw it coloured?*  It answers statistically rather than by comparing
against a reference image (docs/specs/N64P-4-interview.yaml Q01), so it survives an ares or
ImageMagick version change: the rules are counts of pixels against named thresholds, and
every threshold is a module constant with its derivation written next to it, in the repo's
tolerance-next-to-the-test convention.

=====  ===================================================================
rule   what it says
=====  ===================================================================
size   the captured picture is the 320x240 the ROM renders, not chrome,
       a scaled variant or a crop gone wrong
lit    enough pixels are lit to be stars, counted outside the frame-time
       text box so drawn text alone cannot pass
 sky    the rest of the picture is black, i.e. a lit star field on a black
        fill rather than a white or garbage frame
 hue    enough lit pixels are distinctly blue-white (blue over red by a
        named margin) and enough are distinctly orange-red (red over blue
        by the same margin): the two ends of the B-V tint starfield_bv_to_rgb
        puts on the stars, counted on the already-decoded RGB
=====  ===================================================================

Exit codes follow the Makefile gate convention the PRD's api_contracts records: 0 pass,
1 a threshold was violated, 2 the input was unusable (no file, not a PNG, a PNG broken
beyond both decode routes).

PNG decode
----------

No PIL here (it is not installed), so the decode is a stdlib zlib/struct PNG reader:
signature, IHDR, concatenated IDAT inflated with :func:`zlib.decompress`, the five PNG
scanline filters undone, IEND checked, with ``crc32`` on every chunk.  It reads 8-bit
truecolour and greyscale non-interlaced images, i.e. what
``convert -filter point -resize 320x240!`` writes, and refuses anything else (16-bit,
palette, interlaced) by name rather than decoding it into wrong pixels.  Such a PNG -- a
near-uniform capture ImageMagick squeezed into an indexed form -- is then handed to
``convert``, the second decode route docs/specs/N64P-4-prd.yaml names, so it is measured
against the thresholds instead of being called unusable; a structurally broken file gets
no second chance.
"""

from __future__ import annotations

import argparse
import binascii
import struct
import subprocess
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

__all__ = [
    "BLACK_LUMINANCE_MAX",
    "BLUEWHITE_BLUE_OVER_RED_MARGIN",
    "LIT_LUMINANCE_MIN",
    "LUMA_WEIGHTS",
    "MAX_NONBLACK_FRACTION",
    "MIN_BLUEWHITE_PIXELS",
    "MIN_LIT_PIXELS",
    "MIN_ORANGERED_PIXELS",
    "ORANGERED_RED_OVER_BLUE_MARGIN",
    "PICTURE_HEIGHT",
    "PICTURE_WIDTH",
    "TEXT_REGION_EXCLUDE",
    "ImageCheck",
    "PixelCounts",
    "RuleCheck",
    "ScreenshotError",
    "UnsupportedPngError",
    "check_image",
    "classify_pixels",
    "decode_png",
    "load_rgb",
    "main",
    "summarise",
]

# The screen the ROM renders and the capture must therefore have: STARS_SCREEN_WIDTH /
# STARS_SCREEN_HEIGHT in rom/main.c, which tests/test_rom_source.py pins to
# STARFIELD_SCREEN_WIDTH/HEIGHT in src/render/starfield.c.
PICTURE_WIDTH = 320
PICTURE_HEIGHT = 240

# The half-open box (x0, y0, x1, y1) that is not counted: the frame-time readout
# rom/main.c prints with rdpq_text_printf(NULL, STARS_FONT_ID, 8, 12, "%.1f ms", ...),
# i.e. glyphs starting at x=8, y=12 in the ~8x16 debug-mono cell, plus the two lines
# fail() writes at y=12 and y=28.  Counting it would let drawn text alone pass the lit
# rule, so it is excluded from both counts.
TEXT_REGION_EXCLUDE = (0, 0, 160, 48)

# Rec. 601 luma weights: the weights an image tool applies when it flattens RGB to a
# single grey, which is what a capture's brightness comparison works on.
LUMA_WEIGHTS = (0.299, 0.587, 0.114)

# A pixel counts as lit when its luma reaches this.  The dimmest star the ROM fills with
# is STARS_GREY_MIN (96 in rom/main.c, grey_level()), so this sits below 96 to survive
# the capture path (ares scaling plus the point resize) darkening a grey by some counts.
LIT_LUMINANCE_MIN = 64

# A pixel counts as non-black when its luma is above this.  The frame is filled with
# RGBA32(0, 0, 0, 255) and stars start at grey 96, so the gap between 32 and 96 is the
# band a capture could lift black into without it becoming a star; anything at or below
# 32 is sky.
BLACK_LUMINANCE_MAX = 32

# At most this fraction of the pixels outside the text box may be non-black.  The host
# pipeline harness draws 796 stars with point sizes 1.003..2.963 px (pipeline drawn,
# size_min, size_max in tests/c/pipeline_main.c), i.e. about 1,200-1,400 covered pixels
# out of 320*240 = 76,800 (about 0.018); this leaves room for the text box's neighbours
# and a slightly bigger draw while still refusing the all-white or garbage frame at 1.0.
MAX_NONBLACK_FRACTION = 0.10

# At least this many pixels outside the text box must be lit.  Calibrated as about half
# the lit-pixel count the host pipeline harness implies (pipeline drawn 796 stars at
# 1..3 px per tests/c/pipeline_main.c for the fixed instant and the opening view
# azimuth 180 / altitude 30, i.e. ~1,200 covered pixels, of which the ~5% text box
# removes a little): the half is the headroom for capture scaling, overlap and a view
# that has been panned before the capture.
MIN_LIT_PIXELS = 600

# The hue margins.  A lit pixel is distinctly blue-white when its blue channel is more than
# this much above its red, and distinctly orange-red when its red is more than this much
# above its blue -- a strict comparison, so a pixel exactly at the margin is neither -- both
# compared on the RGB the decoder already produced.
#
# 48 is the smallest multiple of 8 above the constellation-line colour's own channel gap:
# STARS_LINE_R 56 and STARS_LINE_B 96 in rom/main.c are B - R = 40, and lines are lit (their
# Rec. 601 luma is 68, over LIT_LUMINANCE_MIN), so a margin at or under 40 would let the
# stick figures carry the blue-white count -- make smoke's 320x240 capture has 800 lit pixels
# at exactly B - R = 40 and only 218 above 48.  Above the line colour the count is the stars'
# B-V tint: the render harness's tint rows put the blue-white end (B-V -0.4..0.1) at
# B - R = 69..130 and the orange-red end (B-V 1.0..2.0) at R - B = 87..201, all over 48,
# while the near-neutral B-V 0.47 sits at |B - R| = 6 and is counted as neither.  Both sides
# share one number so the two counts measure the same colour distance.
BLUEWHITE_BLUE_OVER_RED_MARGIN = 48
ORANGERED_RED_OVER_BLUE_MARGIN = 48

# At least this many lit pixels outside the text box must be distinctly blue-white.  Half the
# count make smoke measured on the lines-on ROM at the round-tinted-star HEAD, rounded down to
# a multiple of 50: 218 blue-white pixels of 1,748 lit, so 100 is 46% of the measured count,
# i.e. the blue-white end of the tint of the ~800 stars the opening view draws.  The half is
# the headroom for a view panned before the capture and for a catalogue cut, the same headroom
# MIN_LIT_PIXELS states.
MIN_BLUEWHITE_PIXELS = 100

# At least this many lit pixels outside the text box must be distinctly orange-red.  Half the
# count the same make smoke run measured, again rounded down to a multiple of 50: 415 orange-red
# pixels of 1,748 lit, so 200 is 48% of the measured count -- the cool end of the B-V
# distribution is the wider part of a bright-star catalogue, which is why this minimum is above
# MIN_BLUEWHITE_PIXELS rather than the two being one number.
MIN_ORANGERED_PIXELS = 200

# The horizon scene (smoke scene 3) opens at altitude 2 on the widest rung, so about half of
# the frame sits below the horizon and draws no stars: its lit count and both hue counts come
# out roughly half the full-sky view the minimums above were calibrated on.  Measured on that
# view at make smoke: 97 blue-white and 164 orange-red of 2877 lit, against the global 100 and
# 200 -- no altitude of the horizon view satisfies both the global hue minimums and
# MAX_NONBLACK_FRACTION at once (measured at altitudes 2, 6, 7, 8 and 12).  The scene-3
# minimums below follow the same half-the-measured-count convention the global minimums use,
# rounded down to a multiple of 10: 50 is 52% and 80 is 49% of the measured counts.  Scenes
# 0-2 open on the full-sky view and keep the global minimums above untouched; a scene with no
# profile here is checked against them, so the flag only ever widens the horizon scene.
SCENE_HORIZON_MIN_BLUEWHITE_PIXELS = 50
SCENE_HORIZON_MIN_ORANGERED_PIXELS = 80
SCENE_PROFILES: dict[int, tuple[int, int]] = {
    3: (SCENE_HORIZON_MIN_BLUEWHITE_PIXELS, SCENE_HORIZON_MIN_ORANGERED_PIXELS),
}

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_IHDR = struct.Struct("!IIBBBBB")
_CHUNK_HEAD = struct.Struct("!I4s")
_UINT32 = struct.Struct("!I")
_CHANNELS = {0: 1, 2: 3, 6: 4}
_FILTERS = {0: "None", 1: "Sub", 2: "Up", 3: "Average", 4: "Paeth"}

# ImageMagick's converter, the other decode route docs/specs/N64P-4-prd.yaml names: used
# only as a fallback for a PNG this reader refuses (an indexed or sub-8-bit one ImageMagick
# wrote for a near-uniform capture), so such a picture is still measured, not "unusable".
CONVERT_TOOL = "convert"


class ScreenshotError(ValueError):
    """A picture this checker cannot use at all: no file, not a PNG, a PNG it cannot read."""


class UnsupportedPngError(ScreenshotError):
    """A whole PNG whose sample encoding the stdlib reader here does not implement."""


def _paeth(left: int, up: int, upper_left: int) -> int:
    """The Paeth predictor of PNG's fourth filter: the neighbour nearest the linear guess."""
    guess = left + up - upper_left
    delta_left = abs(guess - left)
    delta_up = abs(guess - up)
    delta_upper_left = abs(guess - upper_left)
    if delta_left <= delta_up and delta_left <= delta_upper_left:
        return left
    if delta_up <= delta_upper_left:
        return up
    return upper_left


def _iter_chunks(data: bytes) -> Iterator[tuple[str, bytes]]:
    """Yield the ``(type, body)`` pairs of a PNG, refusing a blob that is not one.

    :raises ScreenshotError: on a missing signature, a chunk cut short, or a chunk whose
    CRC does not match its bytes -- a capture written by a crashed tool is not evidence.
    """
    if not data.startswith(_PNG_MAGIC):
        raise ScreenshotError(
            f"check_screenshot: the first bytes are {data[:8]!r}, not the PNG signature "
            f"{_PNG_MAGIC!r}; this is not a PNG"
        )
    offset = len(_PNG_MAGIC)
    while offset < len(data):
        if offset + _CHUNK_HEAD.size > len(data):
            raise ScreenshotError(
                f"check_screenshot: a chunk header starts at byte {offset} of a "
                f"{len(data)}-byte file and runs past the end"
            )
        length, kind = _CHUNK_HEAD.unpack_from(data, offset)
        body_end = offset + _CHUNK_HEAD.size + length
        if body_end + _UINT32.size > len(data):
            raise ScreenshotError(
                f"check_screenshot: the {kind.decode('ascii', errors='replace')} chunk at "
                f"byte {offset} says {length} bytes and the file has "
                f"{len(data) - offset - _CHUNK_HEAD.size}"
            )
        body = data[offset + _CHUNK_HEAD.size : body_end]
        (crc,) = _UINT32.unpack_from(data, body_end)
        if binascii.crc32(kind + body) & 0xFFFFFFFF != crc:
            raise ScreenshotError(
                f"check_screenshot: the {kind.decode('ascii', errors='replace')} chunk at "
                f"byte {offset} has CRC 0x{crc:08X}, its bytes give "
                f"0x{binascii.crc32(kind + body) & 0xFFFFFFFF:08X}"
            )
        try:
            name = kind.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ScreenshotError(
                f"check_screenshot: the chunk type at byte {offset} is {kind!r}, "
                f"which is not ASCII"
            ) from exc
        yield name, body
        offset = body_end + _UINT32.size


def _read_ihdr(body: bytes) -> tuple[int, int, int]:
    """Return ``(width, height, channels)`` of an IHDR body, refusing what cannot be read.

    :raises ScreenshotError: on a non-8-bit, interlaced, palette or greyscale-with-alpha
    image, or on zero dimensions.  A capture is always 8-bit truecolour, so accepting a
    16-bit or interlaced PNG here would mean reading its bytes as if they were the
    8-bit rows the classifier indexes.
    """
    if len(body) != _IHDR.size:
        raise ScreenshotError(
            f"check_screenshot: IHDR is {len(body)} bytes, not the {_IHDR.size} the "
            "PNG header chunk has"
        )
    width, height, depth, color, compression, filter_method, interlace = _IHDR.unpack(body)
    if width <= 0 or height <= 0:
        raise ScreenshotError(f"check_screenshot: IHDR says {width}x{height}, which is no picture")
    if depth != 8:
        raise UnsupportedPngError(
            f"check_screenshot: this reader decodes 8-bit samples, IHDR says {depth}-bit"
        )
    if color not in _CHANNELS:
        raise UnsupportedPngError(
            f"check_screenshot: this reader decodes greyscale (0), truecolour (2) and "
            f"truecolour with alpha (6); IHDR says colour type {color}"
        )
    if compression != 0 or filter_method != 0:
        raise UnsupportedPngError(
            f"check_screenshot: IHDR says compression {compression} and filter method "
            f"{filter_method}; PNG defines only 0/0, which is what convert writes"
        )
    if interlace != 0:
        raise UnsupportedPngError(
            f"check_screenshot: this reader decodes non-interlaced images, IHDR says "
            f"interlace method {interlace}"
        )
    return width, height, _CHANNELS[color]


def _unfilter(raw: bytes, width: int, height: int, channels: int) -> bytes:
    """Undo the PNG per-scanline filters and return the raw ``width*height*channels`` bytes.

    :raises ScreenshotError: when the inflated IDAT is not exactly one filter byte plus
    one row per row, or carries a filter type PNG does not define.
    """
    stride = width * channels
    expected = height * (stride + 1)
    if len(raw) != expected:
        raise ScreenshotError(
            f"check_screenshot: the IDAT inflates to {len(raw)} bytes, which is not the "
            f"{expected} = {height} rows x (1 filter byte + {stride} bytes) this picture says"
        )
    pixels = bytearray(width * height * channels)
    previous = bytes(stride)
    offset = 0
    for row in range(height):
        kind = raw[offset]
        offset += 1
        if kind not in _FILTERS:
            raise ScreenshotError(
                f"check_screenshot: row {row} uses filter {kind}, which PNG does not define "
                f"({', '.join(f'{code}={name}' for code, name in sorted(_FILTERS.items()))})"
            )
        scan = raw[offset : offset + stride]
        offset += stride
        line = bytearray(stride)
        for index in range(stride):
            left = line[index - channels] if index >= channels else 0
            up = previous[index]
            upper_left = previous[index - channels] if index >= channels else 0
            value = scan[index]
            if kind == 0:
                delta = 0
            elif kind == 1:
                delta = left
            elif kind == 2:
                delta = up
            elif kind == 3:
                delta = (left + up) // 2
            else:
                delta = _paeth(left, up, upper_left)
            line[index] = (value + delta) & 0xFF
        start = row * stride
        pixels[start : start + stride] = line
        previous = line
    return bytes(pixels)


def _to_rgb(pixels: bytes, channels: int) -> bytes:
    """Return *pixels* as straight RGB triples, dropping alpha and expanding greyscale."""
    if channels == 3:
        return pixels
    if channels == 1:
        out = bytearray(len(pixels) * 3)
        for index, grey in enumerate(pixels):
            start = index * 3
            out[start] = grey
            out[start + 1] = grey
            out[start + 2] = grey
        return bytes(out)
    out = bytearray(len(pixels) // 4 * 3)
    for index in range(0, len(pixels), 4):
        start = index // 4 * 3
        out[start : start + 3] = pixels[index : index + 3]
    return bytes(out)


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """Return ``(width, height, rgb)`` of the PNG bytes *data*.

    :raises ScreenshotError: on anything that is not a decodable 8-bit PNG, naming what
    was wrong rather than returning pixels that would be misread as a star field.
    """
    width = height = channels = 0
    idat = bytearray()
    seen_iend = False
    for name, body in _iter_chunks(data):
        if name == "IEND":
            seen_iend = True
            continue
        if seen_iend:
            raise ScreenshotError(f"check_screenshot: a {name} chunk follows IEND")
        if name == "IHDR":
            if width or height:
                raise ScreenshotError("check_screenshot: more than one IHDR chunk")
            width, height, channels = _read_ihdr(body)
        elif name == "IDAT":
            if not width:
                raise ScreenshotError("check_screenshot: an IDAT chunk precedes IHDR")
            idat += body
        elif name[0].isupper():
            raise ScreenshotError(
                f"check_screenshot: the critical chunk {name} is not one this reader knows"
            )
    if not width:
        raise ScreenshotError("check_screenshot: the PNG has no IHDR chunk")
    if not seen_iend:
        raise ScreenshotError("check_screenshot: the PNG has no IEND chunk; it is cut short")
    if not idat:
        raise ScreenshotError("check_screenshot: the PNG has no IDAT chunk, so it has no pixels")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise ScreenshotError(f"check_screenshot: the IDAT stream does not inflate: {exc}") from exc
    return width, height, _to_rgb(_unfilter(raw, width, height, channels), channels)


def _run_convert(path: Path, *args: str) -> bytes:
    """Run ImageMagick's converter on *path* and return its stdout bytes.

    :raises ScreenshotError: when the tool is not installed, or when it fails on the file.
    """
    command = [CONVERT_TOOL, str(path), *args]
    try:
        completed = subprocess.run(command, capture_output=True, check=True)
    except FileNotFoundError as exc:
        raise ScreenshotError(
            f"check_screenshot: {CONVERT_TOOL} is not on PATH, so a PNG this reader cannot "
            "decode has no second decode route"
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise ScreenshotError(
            f"check_screenshot: {CONVERT_TOOL} failed on {path} with exit "
            f"{exc.returncode}: {exc.stderr.decode('utf-8', errors='replace').strip()}"
        ) from exc
    return completed.stdout


def _decode_with_convert(path: Path) -> tuple[int, int, bytes]:
    """Return ``(width, height, rgb)`` of *path* through ImageMagick, which writes raw RGB.

    :raises ScreenshotError: when the geometry and the raw byte count disagree, i.e. the
    converter wrote something other than one 8-bit triple per pixel it reported.
    """
    geometry = _run_convert(path, "-format", "%w %h", "info:").decode("utf-8").split()
    if len(geometry) != 2:
        raise ScreenshotError(
            f"check_screenshot: {CONVERT_TOOL} reported geometry {geometry!r} for {path}, "
            "which is not a width and a height"
        )
    width, height = (int(part) for part in geometry)
    raw = _run_convert(path, "-depth", "8", "rgb:-")
    expected = width * height * 3
    if len(raw) != expected:
        raise ScreenshotError(
            f"check_screenshot: {CONVERT_TOOL} wrote {len(raw)} bytes for a "
            f"{width}x{height} picture, which is not the {expected} bytes its 8-bit RGB needs"
        )
    return width, height, raw


def load_rgb(path: Path) -> tuple[int, int, bytes]:
    """Return ``(width, height, bytes)``: the PNG *path* decoded to row-major 8-bit RGB.

    The stdlib reader is tried first; a PNG it refuses because ImageMagick squeezed the
    capture into an indexed or sub-8-bit form is handed to ``convert``, the second route
    docs/specs/N64P-4-prd.yaml names, so a near-uniform frame is still measured against
    the thresholds instead of being called unusable.

    :raises ScreenshotError: when the file cannot be read, is not a PNG, or neither decode
    route can produce its pixels.  A missing capture is an unusable input (exit 2), never
    a black picture that happens to fail a threshold.
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ScreenshotError(f"check_screenshot: {path} could not be read: {exc}") from exc
    if not data.startswith(_PNG_MAGIC):
        raise ScreenshotError(
            f"check_screenshot: the first bytes of {path} are {data[:8]!r}, not the PNG "
            f"signature {_PNG_MAGIC!r}; this is not a PNG"
        )
    try:
        return decode_png(data)
    except UnsupportedPngError as exc:
        try:
            return _decode_with_convert(path)
        except ScreenshotError as fallback_exc:
            raise ScreenshotError(
                f"check_screenshot: {path}: the PNG reader says {exc}; {CONVERT_TOOL} says "
                f"{fallback_exc}"
            ) from fallback_exc


@dataclass(frozen=True)
class PixelCounts:
    """What the classifier measured in one picture, against nothing yet.

    ``lit_pixels`` and ``nonblack_pixels`` are the counts that face the thresholds; the
    ``*_in_text_region`` fields carry what the excluded box held, so a report can show
    that the frame-time text was seen and still not counted.  ``bluewhite_pixels`` and
    ``orangered_pixels`` are the hue counts: subsets of ``lit_pixels`` outside the box
    whose channels pass the two margins, so a grey-lit picture scores 0 on both.
    """

    total_pixels: int
    counted_pixels: int
    excluded_pixels: int
    lit_pixels: int
    lit_pixels_in_text_region: int
    nonblack_pixels: int
    nonblack_fraction: float
    max_luminance: int
    bluewhite_pixels: int
    orangered_pixels: int


@dataclass(frozen=True)
class RuleCheck:
    """One threshold and the number that faced it."""

    name: str
    passed: bool
    measured: str
    threshold: str
    meaning: str


@dataclass(frozen=True)
class ImageCheck:
    """The verdict for one picture: the counts, the rules, and whether all of them held."""

    path: str
    width: int
    height: int
    counts: PixelCounts
    rules: tuple[RuleCheck, ...]
    passed: bool


def _luma(red: int, green: int, blue: int) -> int:
    """Return the Rec. 601 luma of one RGB triple as an integer in ``[0, 255]``."""
    weights = LUMA_WEIGHTS
    return round(red * weights[0] + green * weights[1] + blue * weights[2])


def classify_pixels(rgb: bytes, width: int, height: int) -> PixelCounts:
    """Count the lit and non-black pixels of *rgb* outside :data:`TEXT_REGION_EXCLUDE`.

    *rgb* is the row-major RGB the decoder returns, exactly ``width * height * 3`` bytes.
    A pixel is lit when its luma reaches :data:`LIT_LUMINANCE_MIN` and non-black when it
    is above :data:`BLACK_LUMINANCE_MAX`; both counts, and the fraction, are taken over
    the pixels outside the excluded box, so text drawn in that box raises no count.  A lit
    pixel is additionally counted as blue-white when its blue channel is more than
    :data:`BLUEWHITE_BLUE_OVER_RED_MARGIN` above its red and as orange-red when its red is
    more than :data:`ORANGERED_RED_OVER_BLUE_MARGIN` above its blue -- hue is a property of
    a lit pixel only, so the black sky is never a colour and a grey star is neither hue.

    :raises ScreenshotError: on a buffer whose length is not the one the dimensions say,
    or on non-positive dimensions.
    """
    if width <= 0 or height <= 0:
        raise ScreenshotError(f"classify_pixels: {width}x{height} is no picture")
    expected = width * height * 3
    if len(rgb) != expected:
        raise ScreenshotError(
            f"classify_pixels: {len(rgb)} bytes is not the {expected} bytes "
            f"{width}x{height} RGB needs"
        )
    box_x0, box_y0, box_x1, box_y1 = TEXT_REGION_EXCLUDE
    total = 0
    counted = 0
    excluded = 0
    lit = 0
    lit_in_box = 0
    nonblack = 0
    max_luma = 0
    bluewhite = 0
    orangered = 0
    for row in range(height):
        in_box_row = box_y0 <= row < box_y1
        base = row * width * 3
        for column in range(width):
            index = base + column * 3
            red = rgb[index]
            blue = rgb[index + 2]
            luminance = _luma(red, rgb[index + 1], blue)
            total += 1
            if in_box_row and box_x0 <= column < box_x1:
                excluded += 1
                if luminance >= LIT_LUMINANCE_MIN:
                    lit_in_box += 1
                continue
            counted += 1
            if luminance > max_luma:
                max_luma = luminance
            if luminance >= LIT_LUMINANCE_MIN:
                lit += 1
                if blue > red + BLUEWHITE_BLUE_OVER_RED_MARGIN:
                    bluewhite += 1
                elif red > blue + ORANGERED_RED_OVER_BLUE_MARGIN:
                    orangered += 1
            if luminance > BLACK_LUMINANCE_MAX:
                nonblack += 1
    # A picture with nothing outside the text box has no black sky to show at all, so it
    # is reported as fully non-black rather than divided by zero.
    fraction = 1.0 if counted == 0 else nonblack / counted
    return PixelCounts(
        total_pixels=total,
        counted_pixels=counted,
        excluded_pixels=excluded,
        lit_pixels=lit,
        lit_pixels_in_text_region=lit_in_box,
        nonblack_pixels=nonblack,
        nonblack_fraction=fraction,
        max_luminance=max_luma,
        bluewhite_pixels=bluewhite,
        orangered_pixels=orangered,
    )


def check_image(path: Path, *, scene: int | None = None) -> ImageCheck:
    """Return the verdict for the PNG *path*: every rule with its measured number.

    The rules are the three the PRD's US-5 states -- the picture is the 320x240 the ROM
    renders, it has at least :data:`MIN_LIT_PIXELS` lit pixels outside the frame-time box,
    and those pixels sit on a black sky -- plus the two hue counts docs/specs/N64P-10-prd.yaml
    US-4 adds: enough of the lit pixels are distinctly blue-white and enough are distinctly
    orange-red.  The hue rules are additional, not replacements: every one of them has to
    hold for the picture to pass.  A failure to read the picture is a
    :class:`ScreenshotError`, not a rule failure: an absent or unreadable capture is an
    unusable input (exit 2), while a readable picture that draws too little is a
    threshold failure (exit 1).
    """
    width, height, rgb = load_rgb(path)
    counts = classify_pixels(rgb, width, height)
    profile = SCENE_PROFILES.get(scene) if scene is not None else None
    min_bluewhite, min_orangered = profile or (MIN_BLUEWHITE_PIXELS, MIN_ORANGERED_PIXELS)
    rules = (
        RuleCheck(
            name="size",
            passed=width == PICTURE_WIDTH and height == PICTURE_HEIGHT,
            measured=f"{width}x{height}",
            threshold=f"{PICTURE_WIDTH}x{PICTURE_HEIGHT}",
            meaning="the capture is the picture the ROM renders, not chrome or a wrong crop",
        ),
        RuleCheck(
            name="lit_pixels",
            passed=counts.lit_pixels >= MIN_LIT_PIXELS,
            measured=str(counts.lit_pixels),
            threshold=f">= {MIN_LIT_PIXELS}",
            meaning="enough pixels are lit to be the drawn star field, outside the text box",
        ),
        RuleCheck(
            name="mostly_black_sky",
            passed=counts.nonblack_fraction <= MAX_NONBLACK_FRACTION,
            measured=f"{counts.nonblack_fraction:.4f}",
            threshold=f"<= {MAX_NONBLACK_FRACTION}",
            meaning="the lit pixels are a star field on black, not a white or garbage frame",
        ),
        RuleCheck(
            name="bluewhite_pixels",
            passed=counts.bluewhite_pixels >= min_bluewhite,
            measured=str(counts.bluewhite_pixels),
            threshold=f">= {min_bluewhite}",
            meaning=(
                "lit pixels reach a blue channel more than "
                f"{BLUEWHITE_BLUE_OVER_RED_MARGIN} over red: the tint's blue-white end is drawn"
            ),
        ),
        RuleCheck(
            name="orangered_pixels",
            passed=counts.orangered_pixels >= min_orangered,
            measured=str(counts.orangered_pixels),
            threshold=f">= {min_orangered}",
            meaning=(
                "lit pixels reach a red channel more than "
                f"{ORANGERED_RED_OVER_BLUE_MARGIN} over blue: the tint's orange-red end is drawn"
            ),
        ),
    )
    return ImageCheck(
        path=str(path),
        width=width,
        height=height,
        counts=counts,
        rules=rules,
        passed=all(rule.passed for rule in rules),
    )


def summarise(result: ImageCheck) -> str:
    """Return the one-line measurement report of *result*."""
    counts = result.counts
    return (
        f"{result.width}x{result.height}, {counts.lit_pixels} lit of {counts.counted_pixels} "
        f"counted pixels ({counts.excluded_pixels} excluded in the text box, "
        f"{counts.lit_pixels_in_text_region} lit there), "
        f"{counts.bluewhite_pixels} blue-white and {counts.orangered_pixels} orange-red of "
        f"the lit pixels, "
        f"non-black fraction {counts.nonblack_fraction:.4f}, "
        f"max luma {counts.max_luminance}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Check one captured picture against the named thresholds; 0 pass, 1 fail, 2 unusable.

    ``argv`` is the argument list rather than a bare list on purpose, the same shape
    :func:`tools/pack_catalog.main` takes, so a test can hand it any sequence of flags.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Statistically check a captured emulator picture (make smoke's build/smoke.png) "
            f"against the named thresholds in this file: the picture is "
            f"{PICTURE_WIDTH}x{PICTURE_HEIGHT}, it has at least {MIN_LIT_PIXELS} pixels of "
            f"luma at or above {LIT_LUMINANCE_MIN} outside the {TEXT_REGION_EXCLUDE} "
            f"frame-time box, at most {MAX_NONBLACK_FRACTION} of the pixels outside "
            f"that box are above {BLACK_LUMINANCE_MAX}, and at least "
            f"{MIN_BLUEWHITE_PIXELS} of its lit pixels have blue more than "
            f"{BLUEWHITE_BLUE_OVER_RED_MARGIN} over red while at least "
            f"{MIN_ORANGERED_PIXELS} have red more than "
            f"{ORANGERED_RED_OVER_BLUE_MARGIN} over blue.  Exits 0 when every rule holds, 1 "
            "when a threshold was violated, 2 when the image is missing, is not a PNG, or "
            "is a PNG neither this reader nor the convert fallback can produce pixels from."
        )
    )
    parser.add_argument(
        "--image",
        type=Path,
        required=True,
        help="the PNG to check (make smoke writes build/smoke.png)",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="print every rule, measured against threshold, not only the violated ones",
    )
    parser.add_argument(
        "--scene",
        type=int,
        default=None,
        help=(
            "the smoke scene id this capture came from; a scene named in SCENE_PROFILES "
            "is checked against that profile's hue minimums (the horizon scene draws fewer "
            "stars because half its frame is below the horizon), every other scene and no "
            "--scene at all against the global minimums"
        ),
    )
    arguments = parser.parse_args(argv)

    try:
        result = check_image(arguments.image, scene=arguments.scene)
    except ScreenshotError as exc:
        print(f"UNUSABLE {exc}", file=sys.stderr)
        return 2

    print(f"{'PASS' if result.passed else 'FAIL'} {result.path}: {summarise(result)}")
    for rule in result.rules:
        if rule.passed and not arguments.report:
            continue
        print(
            f"{'PASS' if rule.passed else 'FAIL'} {rule.name}: {rule.measured} "
            f"(threshold {rule.threshold}) -- {rule.meaning}"
        )
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
