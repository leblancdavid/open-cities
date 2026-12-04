"""Small-area OSM read-API fallback; offline normalization of cached XML is default.

Fetches at most one bbox and two complete water relations, never a city crawl.
"""
import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from tools.fetch_osm import bbox_query, normalize
from tools.reconstruct import write_json


def read_elements(payloads):
    records = {}
    for payload in payloads:
        root = ET.fromstring(payload)
        for element in root:
            if element.tag not in ("node", "way", "relation"):
                continue
            key = (element.tag, int(element.get("id")))
            if key not in records or int(element.get("version", "0")) >= int(records[key].get("version", "0")):
                records[key] = element
    return records


def to_overpass(records):
    def geometry(way):
        points = []
        for node in way.findall("nd"):
            entry = records.get(("node", int(node.get("ref"))))
            if entry is None:
                return []  # Never connect across missing source nodes.
            points.append(dict(lon=float(entry.get("lon")), lat=float(entry.get("lat"))))
        return points
    elements = []
    for (kind, ident), element in sorted(records.items()):
        tags = {t.get("k"): t.get("v") for t in element.findall("tag")}
        if kind == "node" and not tags:
            continue
        entry = dict(type=kind, id=ident, tags=tags, version=int(element.get("version", "0")),
                     timestamp=element.get("timestamp"))
        if kind == "node":
            entry.update(lon=float(element.get("lon")), lat=float(element.get("lat")))
        elif kind == "way":
            entry["geometry"] = geometry(element)
            entry["nodes"] = [int(nd.get("ref")) for nd in element.findall("nd")]
        else:
            members = []
            for member in element.findall("member"):
                m = dict(type=member.get("type"), ref=int(member.get("ref")),
                         role=member.get("role", ""))
                way = records.get(("way", m["ref"]))
                if m["type"] == "way":
                    m["geometry"] = geometry(way) if way is not None else []
                members.append(m)
            entry["members"] = members
        elements.append(entry)
    return dict(elements=elements)


def download(url):
    request = Request(url, headers={"User-Agent": "OpenCorners/0.1", "Accept": "application/xml"})
    with urlopen(request, timeout=70) as response:
        payload = response.read(30_000_001)
    if len(payload) > 30_000_000:
        raise ValueError("OSM response exceeds 30 MB; use a smaller area/extract")
    if ET.fromstring(payload).tag != "osm":
        raise ValueError("OSM API returned a non-OSM document")
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bbox", type=float, nargs=4, required=True)
    parser.add_argument("--origin-lon-lat", type=float, nargs=2, required=True)
    parser.add_argument("--input", type=Path, help="Cached OSM map XML; disables network")
    parser.add_argument("--relation-input", type=Path, nargs="*", default=[])
    parser.add_argument("--allow-download", action="store_true")
    parser.add_argument("--skip-elevation", action="store_true",
                        help="Explicitly retain inferred ground instead of fetching elevation")
    parser.add_argument("--elevation-origin-m", type=float)
    parser.add_argument("--terrain-state", type=Path, help="Previous city.json for immutable terrain expansion")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.terrain_state and (args.input or args.skip_elevation):
        raise ValueError("--terrain-state requires live elevation-aware acquisition")
    if args.terrain_state:
        from tools.terrain_elevation import load_city_state
        old, _ = load_city_state(args.terrain_state)
        if args.origin_lon_lat != old["origin_lon_lat"]:
            raise ValueError("Expansion origin differs from terrain state")
    bbox_query(args.bbox)  # Reuse the existing small-area safety limits.
    if args.output.exists() and any(args.output.iterdir()):
        raise SystemExit("Output is nonempty; refusing to overwrite cached data")
    bbox_url = "https://api.openstreetmap.org/api/0.6/map?bbox=" + ",".join(map(str, args.bbox))
    if args.input:
        payloads = [args.input.read_bytes(), *[p.read_bytes() for p in args.relation_input]]
    else:
        if not args.allow_download:
            raise SystemExit("Network disabled; use --input or explicitly --allow-download")
        payloads = [download(bbox_url)]
        records = read_elements(payloads)
        water_relations = []
        for (kind, ident), element in records.items():
            tags = {t.get("k"): t.get("v") for t in element.findall("tag")}
            if kind == "relation" and (tags.get("natural") == "water" or tags.get("waterway") == "riverbank"):
                water_relations.append(ident)
        if len(water_relations) > 2:
            raise ValueError("More than two water relations; use an offline extract")
        for ident in sorted(water_relations):
            payloads.append(download(f"https://api.openstreetmap.org/api/0.6/relation/{ident}/full"))
    records = read_elements(payloads)
    raw = to_overpass(records)
    layout, warnings = normalize(raw, args.bbox)
    if not layout["features"]:
        raise ValueError("No supported map features")
    elevation = {}
    if not args.input and not args.skip_elevation:
        from tools.terrain_elevation import acquire_for_area
        acquire_for_area(layout, args.bbox, args.origin_lon_lat,
                         args.output / "elevation", args.elevation_origin_m, args.terrain_state)
        elevation = {"elevation": "elevation/elevation.json"}
        if args.terrain_state:
            elevation["terrain_state"] = "elevation/previous_support.json"
    else:
        warnings.append(dict(id="terrain", reason="Elevation not acquired: offline normalization or explicit --skip-elevation. Ground remains inferred."))
    water_ids = [e["id"] for e in raw["elements"] if e["type"] == "relation"
                 and e.get("tags", {}).get("natural") == "water"]
    args.output.mkdir(parents=True, exist_ok=True)
    for i, payload in enumerate(payloads):
        (args.output / f"source_{i}.osm").write_bytes(payload)
    write_json(args.output / "layout.geojson", layout)
    write_json(args.output / "manifest.json", dict(
        schema_version=1, source_type="openstreetmap", contributor="OpenStreetMap contributors",
        attribution="© OpenStreetMap contributors", license="ODbL-1.0",
        license_url="https://opendatacommons.org/licenses/odbl/1-0/",
        source_url="https://www.openstreetmap.org/copyright",
        source_urls=[bbox_url, *[f"https://api.openstreetmap.org/api/0.6/relation/{i}/full" for i in water_ids]],
        bbox=args.bbox, origin_lon_lat=args.origin_lon_lat,
        **elevation,
        normalized_utc=datetime.now(timezone.utc).isoformat(),
        network_used=not bool(args.input),
        raw_sha256=[hashlib.sha256(p).hexdigest() for p in payloads],
        feature_ids=[f["id"] for f in layout["features"]], normalization_warnings=warnings))
    print(f"OSM XML: {len(layout['features'])} features, {len(warnings)} warnings -> {args.output}")


if __name__ == "__main__":
    main()
