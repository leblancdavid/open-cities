"""Original, capped visual-kit primitives shared by offline asset generators."""
import numpy as np
from shapely.geometry.polygon import orient

from tools.river_layout import polygons, triangles


def box_faces(center, size):
    if not np.isfinite(np.asarray([center, size], dtype=float)).all():
        raise ValueError("Box attributes must be finite.")
    x, y, z = center
    w, h, d = np.asarray(size)/2
    if min(w, h, d) <= 0:
        raise ValueError("Box dimensions must be positive.")
    v = [[x-w, y-h, z-d], [x+w, y-h, z-d], [x+w, y-h, z+d], [x-w, y-h, z+d],
         [x-w, y+h, z-d], [x+w, y+h, z-d], [x+w, y+h, z+d], [x-w, y+h, z+d]]
    return [[v[i] for i in reversed(ids)] for ids in
            ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))]


def extrude_xy(geometry, depth, center_z=0):
    """Cap a planar polygon, including holes, without overlapping stroke boxes."""
    if not 0 < depth <= 1 or not np.isfinite(center_z):
        raise ValueError("Extrusion depth out of bounds.")
    front, back = center_z+depth/2, center_z-depth/2
    result = []
    for polygon in polygons(geometry):
        polygon = orient(polygon, sign=1)
        for tri in triangles(polygon):
            a, b, c = tri
            if (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]) < 0:
                tri = list(reversed(tri))
            result.append([[x, y, front] for x, y in tri])
            result.append([[x, y, back] for x, y in reversed(tri)])
        for ring in [polygon.exterior, *polygon.interiors]:
            points = list(ring.coords)
            for a, b in zip(points, points[1:]):
                result.append([[*a, back], [*b, back], [*b, front], [*a, front]])
    return result
