"""Read-only terrain coverage at authored and Godot Vector3 storage precision."""
import math

import numpy as np
from shapely import union_all
from shapely.geometry import Polygon, box

from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json

CAPABILITY = "native_float32_terrain_coverage_v1"
BOOLEAN_GRID = 1e-8


def policy():
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False or
            cfg["maximum_coverage_error_m2"] != .001 or
            cfg["maximum_coordinate_rounding_m"] != .0001 or cfg["maximum_faces"] != 500000):
        raise ValueError("Terrain coverage requires the frozen bounded precision policy.")
    return {key: cfg[key] for key in ("maximum_coverage_error_m2", "maximum_coordinate_rounding_m",
                                      "maximum_faces")}


def envelope(data):
    center, size = data["ground"]["center"], data["ground"]["size"]
    bounds = [center[0]-size[0]/2, center[2]-size[2]/2,
              center[0]+size[0]/2, center[2]+size[2]/2]
    if not all(math.isfinite(v) for v in bounds) or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        raise ValueError("Terrain coverage requires a finite nonempty envelope.")
    return bounds


def projected(faces):
    points = np.asarray(faces, dtype=float)
    if points.ndim != 3 or points.shape[1:] != (3, 3) or not np.isfinite(points).all():
        raise ValueError("Terrain coverage requires finite triangle arrays.")
    return points[:, :, [0, 2]]


def footprint(points):
    return union_all([Polygon(row) for row in points], grid_size=BOOLEAN_GRID)


def errors(land, water, expected):
    coverage = land.union(water)
    return dict(missing_m2=expected.difference(coverage).area,
                outside_m2=coverage.difference(expected).area,
                symmetric_difference_m2=coverage.symmetric_difference(expected).area,
                overlap_m2=land.intersection(water).area)


def acceptable(metrics, limit):
    return metrics["symmetric_difference_m2"] <= limit and metrics["overlap_m2"] <= limit


def analyze(data):
    """Assess the whole inventory; never edit, snap or fill published geometry."""
    cfg = policy()
    ground, water = data.get("ground_collision_faces", []), data.get("water", {}).get("triangles", [])
    count = len(ground)+len(water)
    if not ground or not water or count > cfg["maximum_faces"]:
        raise ValueError("Terrain coverage needs complete land/water triangles within the finite face budget.")
    a, b = projected(ground), projected(water)
    bounds = np.asarray(envelope(data))
    land, wet, expected = footprint(a), footprint(b), box(*bounds)
    raw = errors(land, wet, expected)
    report = dict(capability=CAPABILITY, policy=cfg, ground_face_count=len(ground), water_face_count=len(water),
                  scan_complete=True, geometry_changed=False, coordinates_rewritten=False,
                  source_geometry_sha256=signature(dict(ground=data["ground"], land=ground, water=water)),
                  authored=raw, mode="authored", accepted=False, review_required=True)
    if wet.is_empty:
        report["reason"] = "Water has no projected area; review its source/cutout geometry."
        return report
    # This is exactly the float32 conversion used by native Vector3 collision
    # points, not a spatial weld, clearance waiver or arbitrary larger epsilon.
    native_a, native_b = a.astype("<f4").astype(float), b.astype("<f4").astype(float)
    native_bounds = bounds.astype("<f4").astype(float)
    displacement = float(max(np.abs(native_a-a).max(), np.abs(native_b-b).max(),
                             np.abs(native_bounds-bounds).max()))
    report["maximum_coordinate_rounding_m"] = displacement
    if acceptable(raw, cfg["maximum_coverage_error_m2"]):
        report.update(accepted=True, review_required=False)
        return report
    report["mode"] = "review_required"
    if not math.isfinite(displacement) or displacement > cfg["maximum_coordinate_rounding_m"]:
        report["reason"] = "Native coordinate rounding exceeds the bounded local-map precision contract."
        return report
    native_land, native_wet = footprint(native_a), footprint(native_b)
    native_expected = box(*native_bounds)
    metrics = errors(native_land, native_wet, native_expected)
    report["native_float32"] = metrics
    # Include inherited land-join boundaries as well as envelope/shoreline
    # edges. A prior expansion can have an authored sub-ULP seam that closes
    # exactly in Vector3 storage. Wider real holes still fail native coverage.
    band = expected.boundary.union(wet.boundary).union(land.boundary).buffer(
        2*displacement+BOOLEAN_GRID)
    residual = land.union(wet).symmetric_difference(expected).difference(band).area
    report["authored_error_outside_rounding_band_m2"] = residual
    report["native_zero_projected_ground_faces"] = sum(Polygon(row).area == 0 for row in native_a)
    report["native_zero_projected_water_faces"] = sum(Polygon(row).area == 0 for row in native_b)
    if (native_wet.is_empty or not acceptable(metrics, cfg["maximum_coverage_error_m2"]) or
            residual > cfg["maximum_coverage_error_m2"]):
        report["reason"] = "Land/water coverage fails at native precision; review gaps, overlaps and envelope ownership."
        return report
    report.update(mode="native_float32", accepted=True, review_required=False,
                  reason="Native Vector3 coverage meets the unchanged area budget; authored geometry remains immutable.")
    return report


class CoverageReviewRequired(ValueError):
    def __init__(self, report):
        self.assessment = report
        super().__init__("Inherited land/water cutout does not cover the declared terrain envelope: "+report["reason"])


def require(data):
    report = analyze(data)
    if not report["accepted"]:
        raise CoverageReviewRequired(report)
    return report


def conservative_reservation(data, *, native_only=False):
    """Reserve both precision forms, including any inherited boundary overshoot."""
    bounds = envelope(data)
    native_bounds = np.asarray(bounds, dtype="<f4").astype(float)
    shapes = [box(*native_bounds)] if native_only else [box(*bounds), box(*native_bounds)]
    for faces in (data["ground_collision_faces"], data["water"]["triangles"]):
        points = projected(faces)
        if not native_only:
            shapes.append(footprint(points))
        shapes.append(footprint(points.astype("<f4").astype(float)))
    return union_all(shapes, grid_size=BOOLEAN_GRID)


def check_new_ground(data, faces):
    if not faces:
        return
    if len(faces) > policy()["maximum_faces"]:
        raise ValueError("New ground exceeds the complete precision-check face budget.")
    points = projected(faces)
    if (footprint(points).intersection(conservative_reservation(data)).area > 1e-5 or
            footprint(points.astype("<f4").astype(float)).intersection(
                conservative_reservation(data, native_only=True)).area > 1e-5):
        raise ValueError("New ground overlaps inherited authored/native terrain ownership.")
