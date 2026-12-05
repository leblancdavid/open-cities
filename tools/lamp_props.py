"""Shared, unlit fixture geometry for street furniture and building fittings."""
from tools.visual_primitives import box_faces

STREET_VARIANTS = ("post_cap", "short_arm", "lantern")
WALL_VARIANTS = ("bulkhead", "downlight", "wall_lantern")
PALETTE = {"metal": [.16, .19, .20], "lamp": [.83, .76, .57]}


def fixture_geometry(variant):
    """Local +Z faces away from road/wall. No emission, lights or collision."""
    surfaces = []

    def box(center, size, role="metal"):
        for face in box_faces(center, size):
            surfaces.append((f"{role}_{len(surfaces)}", face, PALETTE[role], True))

    if variant in STREET_VARIANTS:
        box([0, .09, 0], [.32, .18, .32])
        box([0, 2.48, 0], [.10, 4.96, .10])
        box([0, .35, 0], [.17, .5, .17])
        if variant == "post_cap":
            box([0, 5.02, 0], [.42, .18, .42], "lamp")
            box([0, 5.15, 0], [.52, .08, .52])
        elif variant == "short_arm":
            box([0, 4.9, -.21], [.10, .10, .52])
            box([0, 4.85, -.43], [.32, .15, .36], "lamp")
            box([0, 4.96, -.43], [.40, .07, .44])
        else:
            box([0, 5.14, 0], [.32, .40, .32], "lamp")
            for x in (-.18, .18):
                for z in (-.18, .18):
                    box([x, 5.14, z], [.04, .48, .04])
            box([0, 4.90, 0], [.44, .08, .44])
            box([0, 5.40, 0], [.48, .10, .48])
            box([0, 5.50, 0], [.26, .10, .26])
    elif variant in WALL_VARIANTS:
        box([0, 0, .025], [.22, .38, .05])
        if variant == "bulkhead":
            box([0, 0, .10], [.28, .38, .15])
            box([0, 0, .19], [.20, .28, .04], "lamp")
            for y in (-.14, .14):
                box([0, y, .22], [.24, .025, .025])
        elif variant == "downlight":
            box([0, .03, .15], [.22, .32, .25])
            box([0, -.14, .15], [.16, .025, .19], "lamp")
        else:
            box([0, .16, .19], [.06, .06, .34])
            box([0, -.05, .29], [.22, .30, .22], "lamp")
            for x in (-.13, .13):
                box([x, -.05, .41], [.025, .36, .025])
            box([0, .16, .29], [.34, .08, .34])
            box([0, -.24, .29], [.30, .07, .30])
    else:
        raise ValueError("Unknown fixture variant: "+str(variant))
    return surfaces
