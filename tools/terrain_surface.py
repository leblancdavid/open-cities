"""Smooth terrain shape on a finer support grid; preserve occupied boundaries."""
import copy
import math

import numpy as np
import shapely
from shapely.geometry import Polygon, box

from tools.terrain_elevation import SupportGrid, settings


def protected_areas(data, additional=()):
    shapes = list(additional)
    shapes.extend(Polygon([(p[0], p[2]) for p in b["footprint"]]) for b in data["buildings"])
    for key in ("road_collision_faces", "bridge_collision_faces"):
        faces = data.get(key, [])
        if faces:
            shapes.extend(shapely.polygons(np.asarray(faces)[:, :, [0, 2]]))
    if not data.get("road_collision_faces"):
        from shapely.geometry import LineString
        shapes.extend(LineString([(p[0], p[2]) for p in r["centerline"]]).buffer(r["width_m"]/2)
                      for r in data["roads"] if len(r["centerline"]) > 1)
    if data.get("water"):
        shapes.extend(shapely.polygons(np.asarray(data["water"]["triangles"])[:, :, [0, 2]]))
    return shapely.union_all(shapes) if shapes else shapely.GeometryCollection()


def _gaussian(values, sigma):
    radius = max(1, math.ceil(3*sigma))
    kernel = np.exp(-.5*(np.arange(-radius, radius+1)/sigma)**2)
    kernel /= kernel.sum()
    for axis in (0, 1):
        values = np.apply_along_axis(lambda a: np.convolve(
            np.pad(a, radius, mode="edge"), kernel, mode="valid"), axis, values)
    return values


def _cubic_weights(t):
    return np.array([-.5*t+t*t-.5*t*t*t, 1-2.5*t*t+1.5*t*t*t,
                     .5*t+2*t*t-1.5*t*t*t, -.5*t*t+.5*t*t*t])


def refined_support(data, protected, cfg=None, previous=None):
    """Deterministic bounded smoothing; no source downloads or invented features."""
    policy = dict(settings()["surface_refinement"] if cfg is None else cfg)
    grid = SupportGrid(data)
    spacing, sigma = policy["spacing_m"], policy["smoothing_sigma_m"]
    maximum, transition = policy["maximum_height_change_m"], policy["transition_m"]
    if (not all(isinstance(v, (int, float)) and math.isfinite(v)
                for v in (spacing, sigma, maximum, transition, policy["protection_margin_m"]))
            or not 4 <= spacing <= grid.spacing or not 1 <= sigma <= 100
            or not 0 < maximum <= 5 or not 4 <= transition <= 100
            or not 0 <= policy["protection_margin_m"] <= 20):
        raise ValueError("Invalid bounded terrain refinement settings")
    factor = round(grid.spacing/spacing)
    if not math.isclose(factor*spacing, grid.spacing, abs_tol=1e-7):
        raise ValueError("Terrain refinement spacing must divide inherited grid spacing")
    nz, nx = grid.heights.shape
    rows, columns = (nz-1)*factor+1, (nx-1)*factor+1
    if rows*columns > settings()["maximum_support_samples"]:
        raise ValueError("Refined support sample budget exceeded")
    yy, xx = np.meshgrid(np.arange(rows)/factor, np.arange(columns)/factor, indexing="ij")
    ix, iz = np.minimum(xx.astype(int), nx-2), np.minimum(yy.astype(int), nz-2)
    u, v = xx-ix, yy-iz
    a, b, c, d = (grid.heights[iz, ix], grid.heights[iz, ix+1],
                  grid.heights[iz+1, ix], grid.heights[iz+1, ix+1])
    original = np.where(u+v <= 1, a+(b-a)*u+(c-a)*v, d+(c-d)*(1-u)+(b-d)*(1-v))
    smoothed = _gaussian(grid.heights, sigma/grid.spacing)
    wx, wz = _cubic_weights(u), _cubic_weights(v)
    target = np.zeros_like(original)
    for j in range(4):
        for i in range(4):
            target += wx[i]*wz[j]*smoothed[np.clip(iz+j-1, 0, nz-1), np.clip(ix+i-1, 0, nx-1)]
    x, z = grid.x0+xx*grid.spacing, grid.z0+yy*grid.spacing
    if protected.is_empty:
        blend = np.ones_like(original)
    else:
        distances = shapely.distance(shapely.points(x, z), protected)
        # An entire fine cell touching an occupied area retains the old planes.
        halo = math.sqrt(2)*spacing+policy["protection_margin_m"]
        blend = np.clip((distances-halo)/transition, 0, 1)
        blend = blend*blend*(3-2*blend)
    if previous:
        old = SupportGrid(previous)
        if old.data["origin_lon_lat"] != data["origin_lon_lat"]:
            raise ValueError("Refined expansion horizontal reference changed")
        if old.data["vertical_origin_m"] != data["vertical_origin_m"]:
            raise ValueError("Refined expansion vertical reference changed")
        inside = ((x >= old.x0-1e-7) & (z >= old.z0-1e-7)
                  & (x <= old.x0+(old.heights.shape[1]-1)*old.spacing+1e-7)
                  & (z <= old.z0+(old.heights.shape[0]-1)*old.spacing+1e-7))
        # Caller already copied inherited support samples; never smooth them.
        blend[inside] = 0
    refined = original+blend*np.clip(target-original, -maximum, maximum)
    result = copy.deepcopy(data)
    result.pop("raw_heights_m", None)  # Raw observations remain in the source DEM.
    result["spacing_m"] = spacing
    result["heights_m"] = refined.tolist()
    result["processing"] = {**result.get("processing", {}), "surface_refinement": {
        **policy, "source_spacing_m": grid.spacing,
        "maximum_applied_change_m": float(np.abs(refined-original).max()),
        "protected_samples": int(np.count_nonzero(blend == 0)),
        "algorithm": "gaussian_catmull_rom_bounded_protected_blend_v1"}}
    SupportGrid(result)
    return result


def resample_for_inheritance(data, spacing):
    """Align a new DEM to a finer inherited grid before freezing overlap."""
    grid = SupportGrid(data)
    factor = round(grid.spacing/spacing)
    if factor < 1 or not math.isclose(factor*spacing, grid.spacing):
        raise ValueError("Incompatible inherited support spacing")
    nz, nx = grid.heights.shape
    if ((nz-1)*factor+1)*((nx-1)*factor+1) > settings()["maximum_support_samples"]:
        raise ValueError("Inherited support sample budget exceeded")
    yy, xx = np.meshgrid(np.arange((nz-1)*factor+1)/factor,
                         np.arange((nx-1)*factor+1)/factor, indexing="ij")
    ix, iz = np.minimum(xx.astype(int), nx-2), np.minimum(yy.astype(int), nz-2)
    u, v = xx-ix, yy-iz
    a, b, c, d = (grid.heights[iz, ix], grid.heights[iz, ix+1],
                  grid.heights[iz+1, ix], grid.heights[iz+1, ix+1])
    values = np.where(u+v <= 1, a+(b-a)*u+(c-a)*v, d+(c-d)*(1-u)+(b-d)*(1-v))
    result = copy.deepcopy(data)
    result.pop("raw_heights_m", None)
    result.update(spacing_m=spacing, heights_m=values.tolist())
    return result


def inherit_surface(data, previous):
    """Copy aligned fine support samples exactly, independently of source DEM."""
    if data["origin_lon_lat"] != previous["origin_lon_lat"] or data["vertical_origin_m"] != previous["vertical_origin_m"]:
        raise ValueError("Inherited terrain reference changed")
    result = resample_for_inheritance(data, previous["spacing_m"])
    current, old = SupportGrid(result), SupportGrid(previous)
    dx, dz = (old.x0-current.x0)/current.spacing, (old.z0-current.z0)/current.spacing
    if not math.isclose(dx, round(dx), abs_tol=1e-7) or not math.isclose(dz, round(dz), abs_tol=1e-7):
        raise ValueError("Inherited terrain grid anchors changed")
    dx, dz = round(dx), round(dz)
    x0, z0 = max(0, dx), max(0, dz)
    x1, z1 = min(current.heights.shape[1], dx+old.heights.shape[1]), min(current.heights.shape[0], dz+old.heights.shape[0])
    if x0 >= x1 or z0 >= z1:
        raise ValueError("Terrain expansion has no overlapping support")
    current.heights[z0:z1, x0:x1] = old.heights[z0-dz:z1-dz, x0-dx:x1-dx]
    result["heights_m"] = current.heights.tolist()
    return result
