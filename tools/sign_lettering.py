"""Original monoline uppercase sign alphabet; no downloaded fonts or textures."""
from functools import lru_cache

from shapely.affinity import scale, translate
from shapely.geometry import LineString
from shapely.ops import unary_union

from tools.visual_primitives import extrude_xy

# Artist-authored unit-height paths. Letter strokes are unioned before capping.
GLYPHS = {
    "A": [[(0, 0), (.5, 1), (1, 0)], [(.2, .4), (.8, .4)]],
    "B": [[(0, 0), (0, 1), (.7, 1), (1, .8), (.7, .55), (0, .55)],
          [(.7, .55), (1, .3), (.8, 0), (0, 0)]],
    "C": [[(1, .9), (.75, 1), (.2, 1), (0, .8), (0, .2), (.2, 0), (.75, 0), (1, .1)]],
    "D": [[(0, 0), (0, 1), (.65, 1), (1, .75), (1, .25), (.65, 0), (0, 0)]],
    "E": [[(1, 1), (0, 1), (0, 0), (1, 0)], [(0, .5), (.8, .5)]],
    "F": [[(0, 0), (0, 1), (1, 1)], [(0, .5), (.8, .5)]],
    "G": [[(1, .9), (.75, 1), (.2, 1), (0, .8), (0, .2), (.2, 0), (.8, 0), (1, .2), (1, .5), (.55, .5)]],
    "H": [[(0, 0), (0, 1)], [(1, 0), (1, 1)], [(0, .5), (1, .5)]],
    "I": [[(0, 1), (1, 1)], [(.5, 1), (.5, 0)], [(0, 0), (1, 0)]],
    "J": [[(0, 1), (1, 1), (1, .2), (.8, 0), (.2, 0), (0, .2)]],
    "K": [[(0, 0), (0, 1)], [(1, 1), (0, .45), (1, 0)]],
    "L": [[(0, 1), (0, 0), (1, 0)]],
    "M": [[(0, 0), (0, 1), (.5, .45), (1, 1), (1, 0)]],
    "N": [[(0, 0), (0, 1), (1, 0), (1, 1)]],
    "O": [[(.2, 0), (0, .2), (0, .8), (.2, 1), (.8, 1), (1, .8), (1, .2), (.8, 0), (.2, 0)]],
    "P": [[(0, 0), (0, 1), (.8, 1), (1, .8), (1, .6), (.8, .5), (0, .5)]],
    "Q": [[(.2, 0), (0, .2), (0, .8), (.2, 1), (.8, 1), (1, .8), (1, .2), (.8, 0), (.2, 0)],
          [(.55, .35), (1, -.05)]],
    "R": [[(0, 0), (0, 1), (.8, 1), (1, .8), (1, .6), (.8, .5), (0, .5)], [(.55, .5), (1, 0)]],
    "S": [[(1, .9), (.75, 1), (.2, 1), (0, .8), (.2, .55), (.8, .45), (1, .2), (.8, 0), (.2, 0), (0, .1)]],
    "T": [[(0, 1), (1, 1)], [(.5, 1), (.5, 0)]],
    "U": [[(0, 1), (0, .2), (.2, 0), (.8, 0), (1, .2), (1, 1)]],
    "V": [[(0, 1), (.5, 0), (1, 1)]],
    "W": [[(0, 1), (.2, 0), (.5, .55), (.8, 0), (1, 1)]],
    "X": [[(0, 0), (1, 1)], [(0, 1), (1, 0)]],
    "Y": [[(0, 1), (.5, .5), (1, 1)], [(.5, .5), (.5, 0)]],
    "Z": [[(0, 1), (1, 1), (0, 0), (1, 0)]],
    "0": [[(.2, 0), (0, .2), (0, .8), (.2, 1), (.8, 1), (1, .8), (1, .2), (.8, 0), (.2, 0)]],
    "1": [[(.2, .8), (.5, 1), (.5, 0)], [(.1, 0), (.9, 0)]],
    "2": [[(0, .8), (.2, 1), (.8, 1), (1, .8), (1, .65), (0, 0), (1, 0)]],
    "3": [[(0, 1), (.8, 1), (1, .8), (.65, .5), (1, .25), (.8, 0), (0, 0)], [(.3, .5), (.65, .5)]],
    "4": [[(.8, 0), (.8, 1), (0, .3), (1, .3)]],
    "5": [[(1, 1), (0, 1), (0, .55), (.8, .55), (1, .35), (1, .2), (.8, 0), (0, 0)]],
    "6": [[(1, .95), (.6, 1), (.2, .8), (0, .35), (0, .2), (.2, 0), (.8, 0), (1, .2), (1, .45), (.8, .6), (.1, .6)]],
    "7": [[(0, 1), (1, 1), (.25, 0)]],
    "8": [[(.2, .5), (0, .7), (0, .85), (.2, 1), (.8, 1), (1, .85), (1, .7), (.8, .5), (.2, .5),
           (0, .3), (0, .15), (.2, 0), (.8, 0), (1, .15), (1, .3), (.8, .5)]],
    "9": [[(.9, .4), (.2, .4), (0, .6), (0, .8), (.2, 1), (.8, 1), (1, .8), (1, .3), (.8, 0), (.2, 0)]],
    "-": [[(.1, .5), (.9, .5)]],
}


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


def text_width(text, height):
    validate_label(text)
    return height*(0.74*(len(text)-1)+0.58)


@lru_cache(maxsize=256)
def glyph_polygon(char, height, stroke):
    paths = [scale(LineString(path), xfact=height*0.58, yfact=height, origin=(0, 0)) for path in GLYPHS[char]]
    return unary_union([path.buffer(stroke/2, cap_style="square", join_style="mitre") for path in paths]).simplify(
        0.00001, preserve_topology=True)


def text_faces(text, height, center_y, center_z, depth=0.005):
    width = text_width(text, height)
    result = []
    for i, char in enumerate(text):
        if char == " ":
            continue
        polygon = translate(glyph_polygon(char, height, height*0.14),
                            xoff=-width/2+i*height*0.74, yoff=center_y-height/2)
        result.extend(extrude_xy(polygon, depth, center_z))
    return result
