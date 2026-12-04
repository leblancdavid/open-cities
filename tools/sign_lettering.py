"""Capped sign lettering from bundled OFL Barlow Semi Condensed SemiBold outlines."""
from functools import lru_cache
import math
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from PIL import ImageFont
from shapely.affinity import scale, translate
from shapely.geometry import Polygon

from tools.visual_primitives import extrude_xy

FONT_PATH = Path(__file__).resolve().parents[1]/"assets/fonts/BarlowSemiCondensed-SemiBold.ttf"
FONT_LICENSE_PATH = FONT_PATH.parent/"OFL.txt"
FONT_CREDIT = ("Barlow Semi Condensed SemiBold. Copyright 2017 The Barlow Project Authors "
               "(https://github.com/jpt/barlow). SIL Open Font License 1.1; see OFL.txt.")
GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"
TRACKING = 0.035  # In cap-height units, not a fixed monospaced character width.


class OutlinePen(BasePen):
    """Flatten quadratic/cubic contours offline; keep holes through polygon XOR."""
    def __init__(self, glyphs):
        super().__init__(glyphs)
        self.contours = []
        self.points = []

    def _moveTo(self, p):
        self.points = [p]

    def _lineTo(self, p):
        self.points.append(p)

    def _qCurveToOne(self, p1, p2):
        p0 = self._getCurrentPoint()
        for i in range(1, 13):
            t = i/12
            self.points.append(tuple((1-t)**2*p0[k]+2*(1-t)*t*p1[k]+t*t*p2[k] for k in (0, 1)))

    def _curveToOne(self, p1, p2, p3):
        p0 = self._getCurrentPoint()
        for i in range(1, 17):
            t = i/16
            self.points.append(tuple((1-t)**3*p0[k]+3*(1-t)**2*t*p1[k]+
                                     3*(1-t)*t*t*p2[k]+t**3*p3[k] for k in (0, 1)))

    def _closePath(self):
        if len(self.points) >= 3:
            self.contours.append(self.points)
        self.points = []

    def _endPath(self):
        self._closePath()


@lru_cache(maxsize=1)
def font_data():
    font = TTFont(FONT_PATH)
    return font, font.getGlyphSet(), font.getBestCmap(), font["OS/2"].sCapHeight


@lru_cache(maxsize=64)
def unit_glyph(char):
    font, glyphs, cmap, cap = font_data()
    if char not in GLYPHS or ord(char) not in cmap:
        raise ValueError("Unsupported sign glyph.")
    pen = OutlinePen(glyphs)
    glyphs[cmap[ord(char)]].draw(pen)
    result = Polygon()
    for contour in pen.contours:
        part = Polygon(contour)
        if not part.is_valid:
            raise ValueError("Invalid bundled font contour: "+char)
        result = result.symmetric_difference(part)
    result = scale(result, xfact=1/cap, yfact=1/cap, origin=(0, 0))
    result = result.simplify(.002, preserve_topology=True)
    if result.is_empty or not result.is_valid:
        raise ValueError("Invalid bundled font outline: "+char)
    return result


def validate_label(text, maximum=24):
    if (not isinstance(text, str) or not text.strip() or len(text) > maximum or
            text != text.upper() or any(c not in GLYPHS and c != " " for c in text)):
        raise ValueError("Label requires supported uppercase Latin letters, digits, spaces or hyphens.")
    return text


def street_label(name):
    if not isinstance(name, str):
        raise ValueError("Street name is missing.")
    replacements = {"NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W", "STREET": "ST",
                    "AVENUE": "AVE", "ROAD": "RD", "BOULEVARD": "BLVD", "LANE": "LN", "DRIVE": "DR"}
    text = " ".join(replacements.get(word, word) for word in name.upper().replace(".", "").split())
    return validate_label(text)


@lru_cache(maxsize=1)
def layout_font():
    return ImageFont.truetype(str(FONT_PATH), 2048)


@lru_cache(maxsize=256)
def layout(text):
    validate_label(text)
    font, _, _, cap = font_data()
    factor = font["head"].unitsPerEm/(2048*cap)
    placed = []
    for i, char in enumerate(text):
        if char == " ":
            continue
        # Prefix advances retain the real font's proportional spacing/kerning.
        advance = (layout_font().getlength(text[:i+1])-layout_font().getlength(char))*factor
        placed.append(translate(unit_glyph(char), xoff=advance+i*TRACKING))
    left = min(g.bounds[0] for g in placed)
    right = max(g.bounds[2] for g in placed)
    return placed, left, right


def valid_height(height):
    if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(height) or not 0 < height <= 10:
        raise ValueError("Letter height must be finite and positive.")


def text_width(text, height):
    valid_height(height)
    _, left, right = layout(text)
    return height*(right-left)


def glyph_polygon(char, height, stroke=None):
    """Compatibility helper; real outlines supply weight rather than stroked paths."""
    valid_height(height)
    return scale(unit_glyph(char), xfact=height, yfact=height, origin=(0, 0))


def text_faces(text, height, center_y, center_z, depth=0.005, maximum_width=None):
    valid_height(height)
    if not all(math.isfinite(v) for v in (center_y, center_z)):
        raise ValueError("Text placement must be finite.")
    placed, left, right = layout(text)
    if maximum_width is not None:
        valid_height(maximum_width)
        height = min(height, maximum_width/(right-left))
    result = []
    for glyph in placed:
        polygon = translate(scale(glyph, xfact=height, yfact=height, origin=(0, 0)),
                            xoff=-(left+right)*height/2, yoff=center_y-height/2)
        result.extend(extrude_xy(polygon, depth, center_z))
    return result
