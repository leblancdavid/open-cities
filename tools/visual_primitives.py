"""Original, capped visual-kit primitives shared by offline asset generators."""
import math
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


def ellipsoid_faces(center, radii, sides=10, bands=6):
    """Capped low-poly solid with single pole vertices, never collapsed rings."""
    if (not np.isfinite(np.asarray([center, radii], dtype=float)).all() or min(radii) <= 0 or
            type(sides) is not int or not 6 <= sides <= 24 or type(bands) is not int or not 3 <= bands <= 12):
        raise ValueError("Invalid ellipsoid dimensions/tessellation.")
    center, radii = np.asarray(center), np.asarray(radii)
    rings = []
    for row in range(1, bands):
        latitude = -math.pi/2+row*math.pi/bands
        rings.append([center+radii*np.array([math.cos(latitude)*math.cos(i*math.tau/sides),
                                            math.sin(latitude), math.cos(latitude)*math.sin(i*math.tau/sides)])
                      for i in range(sides)])
    bottom, top = center-np.array([0, radii[1], 0]), center+np.array([0, radii[1], 0])
    faces = []
    for i in range(sides):
        j = (i+1)%sides
        faces.extend([[bottom, rings[0][j], rings[0][i]], [top, rings[-1][i], rings[-1][j]]])
        for a, b in zip(rings, rings[1:]):
            faces.extend([[a[i], a[j], b[j]], [a[i], b[j], b[i]]])
    result = []
    for face in faces:
        normal = np.cross(face[1]-face[0], face[2]-face[0])
        if normal @ (np.mean(face, axis=0)-center) < 0:
            face.reverse()
        result.append([p.tolist() for p in face])
    return result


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
