"""Offline cached Terrarium acquisition and a shared piecewise-planar support grid."""
from datetime import datetime, timezone
import hashlib
import json
from io import BytesIO
import math
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image

from tools.reconstruct import ROOT, read_json, write_json

RADIUS = 6378137.0
ATTRIBUTION_URL = "https://github.com/tilezen/joerd/blob/master/docs/attribution.md"
ATTRIBUTION = """Terrain Tiles / Mapzen, from AWS Open Data.
ArcticDEM DEM(s) were created from DigitalGlobe, Inc., imagery and funded under
National Science Foundation awards 1043681, 1559691, and 1542736.
Australia terrain data © Commonwealth of Australia (Geoscience Australia) 2017.
Austria terrain data © offene Daten Österreichs – Digitales Geländemodell (DGM) Österreich.
Canada contains information licensed under the Open Government Licence – Canada.
Europe produced using Copernicus data and information funded by the European Union – EU-DEM layers.
Global ETOPO1: DOC/NOAA/NESDIS/NCEI, National Centers for Environmental Information,
NESDIS, NOAA, U.S. Department of Commerce; U.S. Government material.
Mexico source: INEGI, Continental relief, 2016.
New Zealand Copyright 2011 Crown copyright (c) Land Information New Zealand and
the New Zealand Government (All rights reserved).
Norway © Kartverket.
United Kingdom © Environment Agency copyright and/or database right 2015. All rights reserved.
United States 3DEP and global GMTED2010 and SRTM courtesy of the U.S. Geological Survey.
Elevation resampled and smoothed by Open Corners; not survey-grade or endorsed by data providers.
Source-specific licensing: """ + ATTRIBUTION_URL


def settings():
    return read_json(ROOT / "config/terrain.json")


def load_city_state(city_path):
    from tools.city_package import asset_path, validate
    city = validate(city_path)
    data = read_json(asset_path(city_path, city["map"]))
    return load_terrain_state(city_path, city, data)


def load_terrain_state(city_path, city, data):
    """Resolve terrain state from an active or already validated archived map."""
    from tools.city_package import asset_path

    terrain = data.get("terrain", {})
    if terrain.get("status") != "applied":
        raise ValueError("Expansion state city has no applied terrain")
    def archived(relative):
        if relative not in city["files"]:
            raise ValueError("Terrain state requires a hashed package asset: "+str(relative))
        return read_json(asset_path(city_path, relative))

    elevation = archived(terrain["source"])
    support = archived(terrain["support"]) if terrain.get("support") else terrain.get("support_grid", elevation)
    if terrain.get("support") and "support_grid" in terrain and terrain["support_grid"] != support:
        raise ValueError("Conflicting inline and archived terrain support; explicit review required")
    SupportGrid(elevation)
    SupportGrid(support)
    if any(elevation[key] != support[key] for key in ("origin_lon_lat", "vertical_origin_m")):
        raise ValueError("Terrain source and support coordinate/vertical references differ")
    return elevation, support


def state_record(elevation, support):
    return dict(origin_lon_lat=elevation["origin_lon_lat"], spacing_m=elevation["spacing_m"],
                vertical_origin_m=elevation["vertical_origin_m"],
                support_sha256=hashlib.sha256(json.dumps(support, sort_keys=True).encode()).hexdigest())


def acquire_for_area(data, bbox, origin, output, vertical_origin_m=None, previous_city=None):
    """Both OSM acquisition adapters share the same geometry-aware coverage."""
    from tools.map_layout import coordinates
    points = [p for feature in data["features"] for p in coordinates(feature["geometry"])]
    bounds = [min([bbox[0]]+[p[0] for p in points]), min([bbox[1]]+[p[1] for p in points]),
              max([bbox[2]]+[p[0] for p in points]), max([bbox[3]]+[p[1] for p in points])]
    cfg = dict(settings())
    old, support = load_city_state(previous_city) if previous_city else (None, None)
    if old:
        if origin != old["origin_lon_lat"]:
            raise ValueError("Expansion must reuse the previous terrain origin")
        if vertical_origin_m is not None and vertical_origin_m != old["vertical_origin_m"]:
            raise ValueError("Expansion must reuse the previous terrain vertical origin")
        # A migrated map may have acquired elevation around the whole ground
        # rectangle, beyond both the query and source geometry. Keep the
        # original unbuffered extent; acquire applies the inherited buffer once.
        previous = SupportGrid(old)
        rows, columns = previous.heights.shape
        if "bounds_lon_lat" in old["provenance"]:
            prior = old["provenance"]["bounds_lon_lat"]
            if (not isinstance(prior, list) or len(prior) != 4 or
                    not all(type(v) in (int, float) and math.isfinite(v) for v in prior) or
                    not (-180 < prior[0] < prior[2] < 180 and -80 < prior[1] < prior[3] < 80) or
                    not (prior[0] <= origin[0] <= prior[2] and prior[1] <= origin[1] <= prior[3])):
                raise ValueError("Invalid inherited terrain acquisition bounds")
            bounds = [min(bounds[0], prior[0]), min(bounds[1], prior[1]),
                      max(bounds[2], prior[2]), max(bounds[3], prior[3])]
        # Earlier grids may predate geographic coverage metadata. Keep
        # those samples on subsequent captures as well.
        cfg["inherited_grid_m"] = (previous.x0, previous.z0, previous.x0+(columns-1)*previous.spacing,
                                   previous.z0+(rows-1)*previous.spacing)
        for key in ("zoom", "smoothing_sigma_m", "buffer_m"):
            cfg[key] = old["processing"][key]
        cfg["spacing_m"] = old["spacing_m"]
        cfg["vertical_origin_m"] = old["vertical_origin_m"]
    else:
        cfg["vertical_origin_m"] = vertical_origin_m or 0
    result = acquire(bounds, origin, output, cfg)
    if old:
        old_hashes = {t["path"]: t["sha256"] for t in old["provenance"]["source_tiles"]}
        new_hashes = {t["path"]: t["sha256"] for t in result["provenance"]["source_tiles"]}
        if not old_hashes.items() <= new_hashes.items():
            raise ValueError("Provider tiles changed or missing since previous terrain build; explicit source migration required")
        dx = (previous.x0-result["x0"])/previous.spacing
        dz = (previous.z0-result["z0"])/previous.spacing
        x, z = round(dx), round(dz)
        if (result["spacing_m"] != previous.spacing or abs(dx-x) > 1e-9 or abs(dz-z) > 1e-9 or
                min(x, z) < 0 or z+rows > len(result["heights_m"]) or x+columns > len(result["heights_m"][0])):
            raise ValueError("Expansion must enclose the entire aligned previous terrain grid")
        for key in ("heights_m", "raw_heights_m"):
            if key not in old:
                continue
            if len(old[key]) != rows or any(len(row) != columns for row in old[key]):
                raise ValueError("Incomplete previous terrain sample array: "+key)
            for index, row in enumerate(old[key]):
                result[key][z+index][x:x+columns] = row
        result["inheritance"] = dict(policy="immutable_overlapping_source_and_support",
                                     previous_support_sha256=hashlib.sha256(
                                         json.dumps(support, sort_keys=True).encode()).hexdigest())
        write_json(Path(output)/"elevation.json", result)
        write_json(Path(output)/"previous_support.json", support)
    return result


def pixel_xy(lon, lat, zoom):
    scale = 256 * 2**zoom
    return ((lon + 180) / 360 * scale,
            (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * scale)


def decode_tile(payload):
    with Image.open(BytesIO(payload)) as image:
        if image.size != (256, 256) or image.mode not in ("RGB", "RGBA"):
            raise ValueError("Elevation provider must return a 256px RGB Terrarium tile")
        pixels = np.asarray(image.convert("RGBA"), dtype=float)
    result = pixels[:, :, 0]*256 + pixels[:, :, 1] + pixels[:, :, 2]/256 - 32768
    if np.any(pixels[:, :, 3] != 255) or np.any((result < -12000) | (result > 10000)):
        raise ValueError("Elevation tile has missing/invalid samples; no flat fallback")
    return result


def download_tile(url):
    request = Request(url, headers={"User-Agent": "OpenCorners/0.1"})
    with urlopen(request, timeout=45) as response:
        payload = response.read(2_000_001)
    if len(payload) > 2_000_000:
        raise ValueError("Elevation tile exceeds 2 MB")
    return payload


def acquire(bounds, origin, output, cfg=None, fetch=download_tile):
    """New capture only. Caller explicitly authorizes network before calling."""
    cfg = dict(settings() if cfg is None else cfg)
    west, south, east, north = bounds
    lon0, lat0 = origin
    if not (-180 < west < east < 180 and -80 < south < north < 80):
        raise ValueError("Terrain requires non-dateline WGS84 bounds within ±80°")
    if not (west <= lon0 <= east and south <= lat0 <= north):
        raise ValueError("Terrain origin must lie inside acquisition bounds")
    zoom, spacing, sigma = cfg["zoom"], cfg["spacing_m"], cfg["smoothing_sigma_m"]
    if not (type(zoom) is int and 8 <= zoom <= 14 and 4 <= spacing <= 60 and 0 <= sigma <= 100):
        raise ValueError("Invalid terrain resolution/smoothing settings")
    if not (50 <= cfg["buffer_m"] <= 500 and math.isfinite(cfg["vertical_origin_m"])):
        raise ValueError("Invalid terrain buffer/vertical origin")
    xscale = RADIUS*math.pi/180*math.cos(math.radians(lat0))
    zscale = RADIUS*math.pi/180
    buffer = cfg["buffer_m"]
    x0 = math.floor(((west-lon0)*xscale-buffer)/spacing)*spacing
    z0 = math.floor(((lat0-north)*zscale-buffer)/spacing)*spacing
    x1, z1 = (east-lon0)*xscale+buffer, (lat0-south)*zscale+buffer
    if "inherited_grid_m" in cfg:
        left, top, right, bottom = cfg["inherited_grid_m"]
        x0, z0 = min(x0, left), min(z0, top)
        x1, z1 = max(x1, right), max(z1, bottom)
    nx = math.ceil((x1-x0)/spacing)+1
    nz = math.ceil((z1-z0)/spacing)+1
    if nx*nz > cfg["maximum_grid_samples"]:
        raise ValueError("Terrain sample budget exceeded; choose a smaller area")
    meters_pixel = 2*math.pi*RADIUS*math.cos(math.radians(lat0))/(256*2**zoom)
    radius = math.ceil(3*sigma/meters_pixel)
    # Include bilinear neighbors and the full smoothing kernel across tile edges.
    left, top = pixel_xy(lon0+x0/xscale, lat0-z0/zscale, zoom)
    right, bottom = pixel_xy(lon0+(x0+(nx-1)*spacing)/xscale,
                             lat0-(z0+(nz-1)*spacing)/zscale, zoom)
    tx0, ty0 = math.floor((left-radius-2)/256), math.floor((top-radius-2)/256)
    tx1, ty1 = math.floor((right+radius+2)/256), math.floor((bottom+radius+2)/256)
    if not (0 <= tx0 <= tx1 < 2**zoom and 0 <= ty0 <= ty1 < 2**zoom):
        raise ValueError("Terrain buffer exceeds supported world bounds")
    if (tx1-tx0+1)*(ty1-ty0+1) > cfg["maximum_tiles"]:
        raise ValueError("Terrain tile budget exceeded")
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("Elevation output must be new/empty; refusing to replace cache")
    mosaic = np.empty(((ty1-ty0+1)*256, (tx1-tx0+1)*256))
    records, payloads = [], []
    for ty in range(ty0, ty1+1):
        for tx in range(tx0, tx1+1):
            url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{zoom}/{tx}/{ty}.png"
            payload = fetch(url)
            tile = decode_tile(payload)
            mosaic[(ty-ty0)*256:(ty-ty0+1)*256, (tx-tx0)*256:(tx-tx0+1)*256] = tile
            name = f"{zoom}_{tx}_{ty}.png"
            records.append(dict(path=name, url=url, sha256=hashlib.sha256(payload).hexdigest()))
            payloads.append((name, payload))
    raw = mosaic.copy()
    if radius:
        kernel = np.exp(-.5*(np.arange(-radius, radius+1)*meters_pixel/sigma)**2)
        kernel /= kernel.sum()
        for axis in (0, 1):
            mosaic = np.apply_along_axis(lambda a: np.convolve(a, kernel, mode="same"), axis, mosaic)

    def resample(array):
        result = []
        for iz in range(nz):
            row = []
            for ix in range(nx):
                px, py = pixel_xy(lon0+(x0+ix*spacing)/xscale,
                                  lat0-(z0+iz*spacing)/zscale, zoom)
                # Terrarium samples are located at pixel centers.
                px, py = px-tx0*256-.5, py-ty0*256-.5
                x, y = math.floor(px), math.floor(py)
                u, v = px-x, py-y
                value = ((1-u)*(1-v)*array[y, x] + u*(1-v)*array[y, x+1]
                         + (1-u)*v*array[y+1, x] + u*v*array[y+1, x+1])
                row.append(round(float(value), 5))
            result.append(row)
        return result

    data = dict(schema_version=1, provider="aws_terrarium", origin_lon_lat=list(origin),
                x0=x0, z0=z0, spacing_m=spacing, vertical_origin_m=cfg["vertical_origin_m"],
                heights_m=resample(mosaic), raw_heights_m=resample(raw),
                processing=dict(zoom=zoom, smoothing_sigma_m=sigma, buffer_m=buffer,
                                algorithm="gaussian-source-pixels_then_local-grid_v1"),
                provenance=dict(bounds_lon_lat=list(bounds), units="meters",
                                horizontal_reference="WGS84 / Web Mercator tiles",
                                vertical_reference="provider composite; upstream vertical datum varies",
                                nominal_pixel_spacing_m=meters_pixel,
                                retrieved_utc=datetime.now(timezone.utc).isoformat(),
                                source_tiles=records, attribution=ATTRIBUTION,
                                license_url=ATTRIBUTION_URL, missing_samples=0))
    SupportGrid(data)  # Validate before publishing.
    output.mkdir(parents=True, exist_ok=True)
    for name, payload in payloads:
        (output / name).write_bytes(payload)
    write_json(output / "elevation.json", data)
    (output / "ATTRIBUTION.md").write_text(ATTRIBUTION+"\n", encoding="utf-8")
    return data


class SupportGrid:
    """Piecewise-planar interpolation matches the exported triangle diagonals."""

    def __init__(self, data):
        if data.get("schema_version") != 1:
            raise ValueError("Unsupported elevation schema")
        self.data = data
        self.heights = np.asarray(data["heights_m"], dtype=float)
        self.x0, self.z0, self.spacing = (data[k] for k in ("x0", "z0", "spacing_m"))
        if (self.heights.ndim != 2 or min(self.heights.shape) < 2 or
                self.heights.size > settings()["maximum_support_samples"] or not np.isfinite(self.heights).all() or
                not all(math.isfinite(v) for v in (self.x0, self.z0, self.spacing, data["vertical_origin_m"]))
                or not 4 <= self.spacing <= 60 or np.any(self.heights < -12000)
                or np.any(self.heights > 10000)):
            raise ValueError("Invalid or missing elevation samples")
        origin = data.get("origin_lon_lat")
        if (not isinstance(origin, list) or len(origin) != 2 or
                not all(isinstance(v, (int, float)) and math.isfinite(v) for v in origin) or
                not -180 <= origin[0] <= 180 or not -80 <= origin[1] <= 80):
            raise ValueError("Invalid elevation coordinate origin")
        if not data.get("provenance", {}).get("attribution"):
            raise ValueError("Elevation source requires attribution")

    def height(self, x, z):
        u, v = (x-self.x0)/self.spacing, (z-self.z0)/self.spacing
        nz, nx = self.heights.shape
        if not (-1e-7 <= u <= nx-1+1e-7 and -1e-7 <= v <= nz-1+1e-7):
            raise ValueError("Elevation coverage missing at map/support boundary; acquire a larger buffer")
        u, v = float(np.clip(u, 0, nx-1)), float(np.clip(v, 0, nz-1))
        ix, iz = min(math.floor(u), nx-2), min(math.floor(v), nz-2)
        u, v = u-ix, v-iz
        a, b = self.heights[iz, ix], self.heights[iz, ix+1]
        c, d = self.heights[iz+1, ix], self.heights[iz+1, ix+1]
        value = (a+(b-a)*u+(c-a)*v if u+v <= 1
                 else d+(c-d)*(1-u)+(b-d)*(1-v))
        return float(value-self.data["vertical_origin_m"])


def apply(surfaces, report, elevation, cfg=None, previous_support=None):
    """Drape at-grade blockout; never deform inherited reviewed city packages."""
    from shapely.geometry import Polygon, box
    from shapely.strtree import STRtree
    from tools.river_layout import triangles, upward

    cfg = settings() if cfg is None else cfg
    support = elevation
    if previous_support:
        from tools.terrain_surface import inherit_surface
        support = inherit_surface(elevation, previous_support)
    if cfg.get("surface_refinement", {}).get("enabled"):
        from tools.terrain_surface import protected_areas, refined_support
        support = refined_support(support, protected_areas(report), cfg["surface_refinement"], previous_support)
    grid = SupportGrid(support)
    if list(report["georeference"]["origin_lon_lat"]) != elevation["origin_lon_lat"]:
        raise ValueError("Map and elevation origins differ; reacquire using the same stable origin")
    if report.get("water"):
        raise ValueError("Elevation-aware river levels/banks and bridges require review; terrain not applied")
    cx, _, cz = report["ground"]["center"]
    sx, _, sz = report["ground"]["size"]
    bounds = box(cx-sx/2, cz-sz/2, cx+sx/2, cz+sz/2)
    for x, z in bounds.exterior.coords:
        grid.height(x, z)  # No silent extrapolation.
    polygons, ground_faces = [], []
    minx, minz, maxx, maxz = bounds.bounds
    for iz in range(math.floor((minz-grid.z0)/grid.spacing),
                    math.ceil((maxz-grid.z0)/grid.spacing)):
        for ix in range(math.floor((minx-grid.x0)/grid.spacing),
                        math.ceil((maxx-grid.x0)/grid.spacing)):
            x, z = grid.x0+ix*grid.spacing, grid.z0+iz*grid.spacing
            a, b, c, d = (x, z), (x+grid.spacing, z), (x, z+grid.spacing), (x+grid.spacing, z+grid.spacing)
            for tri in ((a, c, b), (b, c, d)):
                for clipped in triangles(Polygon(tri).intersection(bounds)):
                    polygons.append(Polygon(clipped))
                    ground_faces.append(upward([[px, grid.height(px, pz), pz] for px, pz in clipped]))
    tree = STRtree(polygons)
    bases, foundation_surfaces = {}, []
    import re
    for building in report["buildings"]:
        ring = Polygon([(p[0], p[2]) for p in building["footprint"]])
        heights = []
        for index in tree.query(ring, predicate="intersects"):
            for tri in triangles(polygons[index].intersection(ring)):
                heights.extend(grid.height(x, z) for x, z in tri)
        if not heights:
            raise ValueError("Building has no terrain support: "+building["id"])
        from tools.terrain_foundations import generate
        base, skirts, foundation = generate(building, grid, min(heights), max(heights), cfg)
        foundation_surfaces.extend(skirts)
        building["foundation"] = foundation
        # Wall-bottom vertices in the source surfaces reference these same lists.
        # Replace the report footprint rather than mutating the source vertices;
        # the surface pass below applies the base height exactly once.
        building["footprint"] = [[point[0], base, point[2]] for point in building["footprint"]]
        building["support"] = dict(base_y=base, terrain_min_y=min(heights), terrain_max_y=max(heights),
                                   basis="inferred level floor above terrain with a solid terrain-following foundation skirt")
        bases[re.sub(r"[^A-Za-z0-9_]", "_", building["id"])+"_inferred_"] = base
    result = [(f"elevation_ground_{i}", face, report["config"]["ground_color"], True)
              for i, face in enumerate(ground_faces)]
    result.extend(foundation_surfaces)
    road_faces = []
    for name, points, color, solid in surfaces:
        if name == "inferred_flat_ground":
            continue
        if name.startswith("road_"):
            ring = Polygon([(p[0], p[2]) for p in points])
            for index in tree.query(ring, predicate="intersects"):
                for tri in triangles(polygons[index].intersection(ring)):
                    face = upward([[x, grid.height(x, z)+.025, z] for x, z in tri])
                    result.append((f"{name}_{len(road_faces)}", face, color, solid))
                    road_faces.append(face)
        else:
            base = next((y for prefix, y in bases.items() if name.startswith(prefix)), 0)
            result.append((name, [[x, y+base, z] for x, y, z in points], color, solid))
    for road in report["roads"]:
        dense = []
        for a, b in zip(road["centerline"], road["centerline"][1:]):
            count = max(1, math.ceil(math.hypot(b[0]-a[0], b[2]-a[2])/grid.spacing))
            dense.extend([[a[0]+(b[0]-a[0])*t/count, 0, a[2]+(b[2]-a[2])*t/count]
                          for t in range(count)])
        dense.append(road["centerline"][-1])
        road["centerline"] = [[x, grid.height(x, z)+.025, z] for x, _, z in dense]
        road["height_source"] = "smoothed DEM support surface; not engineered road survey"
        road["maximum_grade"] = max((abs(b[1]-a[1])/math.hypot(b[0]-a[0], b[2]-a[2])
                                     for a, b in zip(road["centerline"], road["centerline"][1:])
                                     if math.hypot(b[0]-a[0], b[2]-a[2]) > .001), default=0)
        if road["maximum_grade"] > .25:
            report["skipped"].append(dict(id=road["id"],
                                          reason="DEM road grade exceeds 25%; engineered alignment requires review (blockout retained)"))
    report["spawn"][1] = grid.height(report["spawn"][0], report["spawn"][2])+.8
    for control in report.get("traffic_controls", []):
        if "position" in control:
            p = control["position"]
            p[1] = grid.height(p[0], p[2])+.025
    report["overview"]["center"][1] = grid.height(cx, cz)
    report["georeference"]["vertical_origin_m"] = elevation["vertical_origin_m"]
    report.update(ground_collision_faces=ground_faces, road_collision_faces=road_faces, bridge_rails=[])
    report["fall_reset_y"] = min(p[1] for face in ground_faces for p in face)-10
    report["terrain_height_range"] = [min(p[1] for face in ground_faces for p in face),
                                      max(p[1] for face in ground_faces for p in face)]
    report["terrain"] = dict(capability=cfg["capability"], status="applied",
                             source="elevation/elevation.json", support_grid=support,
                             processing=support.get("processing", {}),
                             provenance=elevation["provenance"],
                             review_required=cfg["review_required"])
    report["attribution"] += "\n"+elevation["provenance"]["attribution"]
    report["inferred"] = [s for s in report["inferred"] if s != "flat ground at y=0"]
    report["inferred"].extend(["DEM smoothing and triangulation; not surveyed terrain",
                                "level floors and terrain-following solid foundation skirts; not engineered foundations"])
    return result, report
