"""Offline exact local support queries on inherited triangulated surfaces."""
import hashlib
import json

import numpy as np
import shapely
from shapely.strtree import STRtree

from tools.reconstruct import ROOT, read_json


def support_policy(name="street_fixture_base"):
    profile = read_json(ROOT / "config/placement_support.json")
    if profile.get("schema_version") != 1 or profile.get("version") != 1:
        raise ValueError("Unsupported exported support policy.")
    cfg = profile[name]
    for key, high in (("maximum_slope", .2), ("maximum_relief_m", .06),
                      ("maximum_overlap_delta_m", .02), ("maximum_intersecting_triangles", 256)):
        value = cfg.get(key)
        if type(value) not in (int, float) or not np.isfinite(value) or not 0 < value <= high:
            raise ValueError("Invalid exported support limit: "+key)
    if type(cfg["maximum_intersecting_triangles"]) is not int:
        raise ValueError("Exported support triangle budget must be an integer.")
    return cfg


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

    def qualify(self, area, limits):
        """Exact whole-base coverage, clipped-plane extrema, grade and overlap checks.

        A rigid prop remains upright at the lowest support elevation. Its small
        accepted burial/relief is explicit; this does not engineer a foundation.
        """
        if (area.is_empty or not area.is_valid or area.geom_type != "Polygon" or area.area <= 0 or
                not np.isfinite(shapely.get_coordinates(area)).all()):
            raise ValueError("Invalid prop support footprint.")
        if not self.coverage.covers(area):
            raise ValueError("Whole prop base has missing exported support.")
        indices = sorted(self.tree.query(area, predicate="intersects"))
        if len(indices) > limits["maximum_intersecting_triangles"]:
            raise ValueError("Prop support triangle budget exhausted; review required.")
        clipped, fingerprints = [], []
        low, high, slope = float("inf"), -float("inf"), 0.0
        for index in indices:
            part = self.polygons[index].intersection(area)
            coordinates = shapely.get_coordinates(part)
            if not len(coordinates):
                continue
            sx, sz, y0 = self.planes[index]
            heights = coordinates[:, 0]*sx+coordinates[:, 1]*sz+y0
            if not np.isfinite(heights).all():
                raise ValueError("Nonfinite exported prop support.")
            low, high = min(low, float(heights.min())), max(high, float(heights.max()))
            if part.area > 0:
                slope = max(slope, float(np.hypot(sx, sz)))
            clipped.append((part, self.planes[index]))
            fingerprints.append(sorted({tuple(round(float(v), 10)+0.0 for v in (x, y, z))
                                        for (x, z), y in zip(coordinates, heights)}))
        overlap_delta = 0.0
        for index, (a, plane_a) in enumerate(clipped):
            for b, plane_b in clipped[index+1:]:
                common = a.intersection(b)
                coordinates = shapely.get_coordinates(common)
                if len(coordinates):
                    sx, sz, y0 = plane_a-plane_b
                    overlap_delta = max(overlap_delta, float(np.abs(
                        coordinates[:, 0]*sx+coordinates[:, 1]*sz+y0).max()))
        if overlap_delta > limits["maximum_overlap_delta_m"]+1e-9:
            raise ValueError("Ambiguous overlapping or discontinuous prop support.")
        if slope > limits["maximum_slope"]+1e-9:
            raise ValueError("Prop base support too steep.")
        if high-low > limits["maximum_relief_m"]+1e-9:
            raise ValueError("Prop base support relief exceeds its rigid-base limit.")
        fingerprint = hashlib.sha256(json.dumps(sorted(fingerprints), separators=(",", ":")).encode()).hexdigest()
        return dict(version=1, method="whole_base_clipped_exported_triangles",
                    elevation_m=low, maximum_elevation_m=high, relief_m=high-low,
                    maximum_slope=slope, maximum_overlap_delta_m=overlap_delta,
                    contributing_triangles=len(clipped), support_sha256=fingerprint,
                    footprint=[list(point) for point in area.exterior.coords], limits=dict(limits))
