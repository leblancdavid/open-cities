"""Opt-in small-area OSM download via Overpass, or normalize a cached response."""
import argparse
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from shapely.geometry import box, mapping, shape
from tools.building_passages import is_connector

from tools.reconstruct import read_json, write_json
from tools.road_metadata import is_control
from tools.scenery_data import scenery_kind


def join_rings(parts):
    remaining = [list(part) for part in parts if len(part) >= 2]
    rings = []
    while remaining:
        ring = remaining.pop(0)
        while ring[0] != ring[-1]:
            for i, part in enumerate(remaining):
                if part[0] == ring[-1]:
                    ring.extend(part[1:])
                elif part[-1] == ring[-1]:
                    ring.extend(list(reversed(part))[1:])
                else:
                    continue
                remaining.pop(i)
                break
            else:
                raise ValueError("Multipolygon members do not form closed rings")
        rings.append(ring)
    return rings


def clip_line(line, bbox):
    """Clip road centerlines at the query edge, retaining disconnected pieces."""
    west, south, east, north = bbox
    result = []
    for a, b in zip(line, line[1:]):
        dx, dy = b[0]-a[0], b[1]-a[1]
        start, end = 0.0, 1.0
        for p, q in [(-dx, a[0]-west), (dx, east-a[0]),
                     (-dy, a[1]-south), (dy, north-a[1])]:
            if abs(p) < 1e-15:
                if q < 0:
                    break
                continue
            ratio = q/p
            if p < 0:
                start = max(start, ratio)
            else:
                end = min(end, ratio)
            if start > end:
                break
        else:
            if end-start < 1e-12:
                continue
            first = [a[0]+start*dx, a[1]+start*dy]
            last = [a[0]+end*dx, a[1]+end*dy]
            if result and all(abs(x-y) < 1e-12 for x, y in zip(result[-1][-1], first)):
                result[-1].append(last)
            else:
                result.append([first, last])
    return result


def normalize(raw, bbox=None):
    if raw.get("remark"):
        raise ValueError(f"Overpass returned an incomplete/error response: {raw['remark']}")
    features, warnings = [], []
    elements = raw.get("elements", [])
    memberships = {}
    for way in elements:
        if way["type"] == "way" and way.get("tags", {}).get("highway"):
            for node_id in way.get("nodes", []):
                memberships.setdefault(node_id, []).append(f"osm/way/{way['id']}")
    # Relation member ways must not also become filled standalone buildings.
    member_ways = {member["ref"] for element in elements if element["type"] == "relation"
                    and (element.get("tags", {}).get("building") or is_connector(element.get("tags", {}))
                         or element.get("tags", {}).get("natural") == "water"
                         or element.get("tags", {}).get("waterway") == "riverbank"
                         or scenery_kind(element.get("tags", {})))
                   for member in element.get("members", []) if member["type"] == "way"}
    def coords(geometry):
        return [[p["lon"], p["lat"]] for p in geometry]
    for element in elements:
        kind = element["type"]
        tags = element.get("tags", {})
        ident = f"osm/{kind}/{element['id']}"
        properties = {**tags, "osm_type": kind, "osm_id": element["id"],
                      "osm_version": element.get("version"),
                      "osm_timestamp": element.get("timestamp")}
        water = tags.get("natural") == "water" or tags.get("waterway") == "riverbank"
        scenery = scenery_kind(tags)
        if kind == "node" and is_control(tags) and "lon" in element and "lat" in element:
            lon, lat = element["lon"], element["lat"]
            if bbox and not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
                continue
            geometry = dict(type="Point", coordinates=[lon, lat])
            properties["source_way_ids"] = sorted(set(memberships.get(element["id"], [])))
        elif kind == "relation" and (tags.get("building") or is_connector(tags) or water or scenery):
            members = element.get("members", [])
            if any(m["type"] == "way" and not m.get("geometry") for m in members):
                warnings.append(dict(id=ident, reason="Incomplete multipolygon member geometry; not filled"))
                continue
            # Preserve courtyard holes so the geometry builder can explicitly
            # skip them, rather than accidentally filling the courtyard.
            try:
                outer = join_rings([coords(m.get("geometry", [])) for m in members
                                    if m.get("role") in ("outer", "") and m["type"] == "way"])
                inner = join_rings([coords(m.get("geometry", [])) for m in members
                                    if m.get("role") == "inner" and m["type"] == "way"])
                if not outer:
                    raise ValueError("No complete outer ring")
                if inner and len(outer) != 1:
                    raise ValueError("Multiple outer rings with holes unsupported")
                polygons = [[ring] for ring in outer]
                if inner:
                    polygons[0].extend(inner)
                geometry = dict(type="MultiPolygon", coordinates=polygons)
            except ValueError as error:
                warnings.append(dict(id=ident, reason=str(error)))
                continue
        elif kind == "way" and element.get("geometry"):
            line = coords(element["geometry"])
            if (tags.get("building") or is_connector(tags) or water or scenery) and element["id"] not in member_ways:
                if line[0] != line[-1]:
                    warnings.append(dict(id=ident, reason="Unclosed polygon way"))
                    continue
                geometry = dict(type="Polygon", coordinates=[line])
            elif tags.get("highway") and not scenery:
                properties["source_node_ids"] = element.get("nodes", [])
                if bbox:
                    lines = clip_line(line, bbox)
                    if not lines:
                        continue
                    geometry = dict(type="MultiLineString", coordinates=lines)
                    properties["geometry_note"] = "Road centerline clipped at requested bbox"
                else:
                    geometry = dict(type="LineString", coordinates=line)
                # Don't treat a building relation member as a separate building.
                if element["id"] in member_ways:
                    properties.pop("building", None)
            else:
                continue
        else:
            continue
        if (water or scenery) and bbox:
            polygon = shape(geometry)
            if not polygon.is_valid:
                warnings.append(dict(id=ident, reason="Invalid area boundary; not repaired"))
                continue
            clipped = polygon.intersection(box(*bbox))
            if clipped.is_empty or clipped.geom_type not in ("Polygon", "MultiPolygon"):
                continue
            geometry = mapping(clipped)
            properties["geometry_note"] = "Area boundary clipped at requested bbox"
        features.append(dict(type="Feature", id=ident, properties=properties, geometry=geometry))
    return dict(type="FeatureCollection", features=features), warnings


def bbox_query(bbox):
    west, south, east, north = bbox
    if not (-180 <= west < east <= 180 and -80 <= south < north <= 80):
        raise ValueError("bbox order is WEST SOUTH EAST NORTH, valid WGS84 degrees")
    width = (east-west)*111320*math.cos(math.radians((south+north)/2))
    height = (north-south)*111320
    if max(width, height) > 1000 or width*height > 500000:
        raise ValueError("Use one small block: max 1 km each dimension and 0.5 km² area")
    bounds = f"{south},{west},{north},{east}"
    return (f'[out:json][timeout:45];('
            f'way["building"]({bounds});'
            f'relation["building"]["type"="multipolygon"]({bounds});'
            f'way["building:part"]["bridge"]({bounds});'
            f'relation["building:part"]["bridge"]["type"="multipolygon"]({bounds});'
            f'way["highway"]({bounds});'
            f'node["highway"~"^(traffic_signals|stop|give_way|crossing)$"]({bounds});'
            f'node["crossing"]({bounds});node["traffic_sign"]({bounds});'
            f'way["natural"="water"]({bounds});relation["natural"="water"]({bounds});'
            f'way["waterway"="riverbank"]({bounds});'
            f'relation["waterway"="riverbank"]({bounds});'
            f'nwr["amenity"="parking"]({bounds});'
            f'nwr["leisure"~"^(park|garden)$"]({bounds});'
            f'nwr["landuse"~"^(grass|meadow|village_green|forest)$"]({bounds});'
            f'nwr["natural"~"^(wood|scrub)$"]({bounds});'
            f'nwr["highway"="pedestrian"]["area"="yes"]({bounds}););out meta geom;')


def download_bbox(bbox, *, allow_download=False,
                  endpoint="https://overpass-api.de/api/interpreter", http_method="GET"):
    """One bounded request; caller must authorize it explicitly. Does not cache."""
    import json
    query = bbox_query(bbox)
    if not allow_download:
        raise ValueError("Network is disabled by default. Add --allow-download to fetch this bbox.")
    if urlparse(endpoint).scheme != "https" or http_method not in ("GET", "POST"):
        raise ValueError("Use an HTTPS Overpass endpoint and GET or POST.")
    encoded = urlencode({"data": query})
    request_url = (endpoint + ("&" if "?" in endpoint else "?") + encoded
                   if http_method == "GET" else endpoint)
    request = Request(request_url, data=encoded.encode() if http_method == "POST" else None,
                      headers={"User-Agent": "OpenCorners/0.1", "Accept": "application/json"})
    with urlopen(request, timeout=70) as response:
        payload = response.read(30_000_001)
        content_type = response.headers.get_content_type()
    if content_type != "application/json":
        raise ValueError(f"Overpass returned {content_type}, not JSON. Try a different endpoint.")
    if len(payload) > 30_000_000:
        raise ValueError("Response exceeds 30 MB; choose a smaller block")
    return query, payload, json.loads(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bbox", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    source.add_argument("--input", type=Path, help="Cached Overpass JSON; no network")
    parser.add_argument("--allow-download", action="store_true")
    parser.add_argument("--endpoint", default="https://overpass-api.de/api/interpreter")
    parser.add_argument("--http-method", choices=("GET", "POST"), default="GET")
    parser.add_argument("--origin-lon-lat", type=float, nargs=2,
                        help="Explicit stable projection origin (longitude latitude)")
    parser.add_argument("--skip-elevation", action="store_true",
                        help="Explicit flat/inferred fallback; live area downloads fetch elevation by default")
    parser.add_argument("--elevation-origin-m", type=float,
                        help="Stable vertical offset in meters; reuse on expansion (default: absolute elevations)")
    parser.add_argument("--terrain-state", type=Path, help="Previous city.json; reuse immutable terrain reference on expansion")
    parser.add_argument("--output", type=Path, required=True, help="New capture folder")
    args = parser.parse_args()
    if args.terrain_state and (not args.bbox or args.skip_elevation):
        raise ValueError("--terrain-state requires a live elevation-aware bbox capture")
    if args.terrain_state:
        from tools.terrain_elevation import load_city_state
        old, _ = load_city_state(args.terrain_state)
        if args.origin_lon_lat and args.origin_lon_lat != old["origin_lon_lat"]:
            raise ValueError("Expansion origin differs from terrain state")
        args.origin_lon_lat = old["origin_lon_lat"]
    if args.output.exists() and any(args.output.iterdir()):
        raise SystemExit("Output folder is not empty; refusing to overwrite cached map data")
    if args.bbox:
        query = bbox_query(args.bbox)
        if not args.allow_download:
            raise SystemExit("Network is disabled by default. Add --allow-download to fetch this bbox.")
        if urlparse(args.endpoint).scheme != "https":
            raise SystemExit("Use an HTTPS Overpass endpoint")
        # One bounded request, no automatic retries against a shared public API.
        query, payload, raw = download_bbox(args.bbox, allow_download=True,
                                           endpoint=args.endpoint, http_method=args.http_method)
    else:
        query = None
        payload = args.input.read_bytes()
        raw = read_json(args.input)
    data, warnings = normalize(raw, args.bbox)
    if not data["features"]:
        raise ValueError("No usable OSM features in response")
    elevation = {}
    if args.bbox and not args.skip_elevation:
        from tools.terrain_elevation import acquire_for_area
        # Buildings may extend beyond the query bbox: acquire for actual geometry.
        origin = args.origin_lon_lat or [(args.bbox[0]+args.bbox[2])/2, (args.bbox[1]+args.bbox[3])/2]
        acquire_for_area(data, args.bbox, origin, args.output / "elevation", args.elevation_origin_m,
                         args.terrain_state)
        elevation = {"elevation": "elevation/elevation.json"}
        if args.terrain_state:
            elevation["terrain_state"] = "elevation/previous_support.json"
    else:
        warnings.append(dict(id="terrain", reason="Elevation not acquired: cached OSM normalization or explicit --skip-elevation. Ground remains inferred."))
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "overpass.json").write_bytes(payload)
    write_json(args.output / "layout.geojson", data)
    write_json(args.output / "manifest.json", dict(
        schema_version=1, source_type="openstreetmap",
        contributor="OpenStreetMap contributors", attribution="© OpenStreetMap contributors",
        license="ODbL-1.0", license_url="https://opendatacommons.org/licenses/odbl/1-0/",
        source_url="https://www.openstreetmap.org/copyright",
        endpoint=args.endpoint if args.bbox else None, query=query, bbox=args.bbox,
        http_method=args.http_method if args.bbox else None,
        **elevation,
        **({"origin_lon_lat": args.origin_lon_lat or
            [(args.bbox[0]+args.bbox[2])/2, (args.bbox[1]+args.bbox[3])/2]}
           if args.bbox else {}),
        retrieved_utc=datetime.now(timezone.utc).isoformat(),
        raw_sha256=hashlib.sha256(payload).hexdigest(),
        feature_ids=[f["id"] for f in data["features"]], normalization_warnings=warnings))
    print(f"Cached {len(data['features'])} features, {len(warnings)} warnings in {args.output}")


if __name__ == "__main__":
    main()
