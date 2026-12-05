"""Offline exact local support queries on inherited triangulated surfaces."""
import numpy as np
import shapely
from shapely.strtree import STRtree


class TriangleSurface:
    def __init__(self, triangles):
        points = np.asarray(triangles, dtype=float).reshape(-1, 3, 3)
        if not len(points):
            self.polygons = np.array([], dtype=object)
            self.coverage = shapely.GeometryCollection()
            self.tree = STRtree([])
            self.planes = np.empty((0, 3))
            return
        u, v = points[:, 1]-points[:, 0], points[:, 2]-points[:, 0]
        det = u[:, 0]*v[:, 2]-v[:, 0]*u[:, 2]
        valid = np.abs(det) > 1e-10
        p, u, v, det = points[valid], u[valid], v[valid], det[valid]
        sx = (u[:, 1]*v[:, 2]-v[:, 1]*u[:, 2])/det
        sz = (u[:, 0]*v[:, 1]-v[:, 0]*u[:, 1])/det
        self.planes = np.stack([sx, sz, p[:, 0, 1]-sx*p[:, 0, 0]-sz*p[:, 0, 2]], axis=1)
        self.polygons = shapely.polygons(p[:, :, [0, 2]])
        self.tree = STRtree(self.polygons)
        self.coverage = shapely.union_all(self.polygons)

    def maximum(self, area):
        """Max of the actual clipped planes, not distant triangle/map extrema."""
        highest = None
        for index in self.tree.query(area, predicate="intersects"):
            clipped = self.polygons[index].intersection(area)
            coordinates = shapely.get_coordinates(clipped)
            if not len(coordinates):
                continue
            sx, sz, y0 = self.planes[index]
            value = float(np.max(coordinates[:, 0]*sx+coordinates[:, 1]*sz+y0))
            highest = value if highest is None else max(highest, value)
        return highest
