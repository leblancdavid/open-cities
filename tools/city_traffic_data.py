"""Attach cached mapped traffic facts to a NEW package without moving geometry."""
import argparse
import copy
import math
from pathlib import Path
import shutil

from shapely.geometry import LineString, Point

from tools.city_package import asset_path, digest, validate
from tools.map_layout import EARTH_RADIUS
from tools.reconstruct import read_json, write_json
from tools.road_metadata import road_facts, traffic_controls


def projector(origin):
    lon0, lat0 = origin

    def project(coord):
        return [EARTH_RADIUS*math.radians(coord[0]-lon0)*math.cos(math.radians(lat0)),
                -EARTH_RADIUS*math.radians(coord[1]-lat0)]
    return project


def replay(data, features, project, *, maximum_horizontal_error_m=.15):
    """Shared mapped-fact/association pass; caller supplies a private data copy."""
    matched, missing = [], []
    by_source = {}
    for road in data["roads"]:
        by_source.setdefault(road["source_feature_id"], []).append(road["id"])
        f = features.get(road["source_feature_id"])
        if not f:
            missing.append(road["id"])
            continue
        kind, coords = f["geometry"]["type"], f["geometry"]["coordinates"]
        lines = [coords] if kind == "LineString" else coords if kind == "MultiLineString" else []
        if not lines:
            raise ValueError("Source feature is not road linework: "+road["id"])
        geometries = [LineString([project(p) for p in line]) for line in lines]
        for p in road["centerline"]:
            if min(line.distance(Point(p[0], p[2])) for line in geometries) > maximum_horizontal_error_m:
                raise ValueError("Traffic snapshot does not match existing road geometry: "+road["id"])
        reversed_geometry = str(road.get("properties", {}).get("source_oneway", road.get("properties", {}).get("oneway"))) == "-1"
        road["traffic"] = road_facts(f.get("properties", {}), reversed_geometry)
        matched.append(road["id"])
    if not matched:
        raise ValueError("No matching source roads for traffic enrichment.")
    controls = traffic_controls(list(features.values()), project)
    for control in controls:
        control["exported_road_ids"] = sorted({rid for sid in control["source_way_ids"] for rid in by_source.get(sid, [])})
        control["exported_road_association"] = "source_node_membership" if control["exported_road_ids"] else "unresolved"
    data["traffic_controls"] = controls
    return dict(schema_version=1, matched_road_ids=matched, missing_road_ids=missing,
                control_counts={kind: sum(c["kind"] == kind for c in controls) for kind in sorted({c["kind"] for c in controls})},
                roads_with_lane_counts=sum(r.get("traffic", {}).get("lanes", {}).get("total") is not None for r in data["roads"]),
                roads_with_known_direction=sum(r.get("traffic", {}).get("direction", "unknown") != "unknown" for r in data["roads"]),
                controls_linked_to_exported_roads=sum(bool(c["exported_road_ids"]) for c in controls),
                geometry_changed=False, collision_changed=False, network_used=False,
                unknown_policy="Missing tags remain unknown; unlinked nodes are retained without nearest-road guesses.")


def run(manifest_path, layout_path, source_manifest_path, output):
    manifest_path, layout_path, source_manifest_path, output = map(
        Path, (manifest_path, layout_path, source_manifest_path, output))
    manifest = validate(manifest_path)
    if output.exists():
        raise ValueError("Traffic-data output must be new; existing cities are never overwritten.")
    if output.resolve().is_relative_to(manifest_path.resolve().parent) or manifest_path.resolve().parent.is_relative_to(output.resolve()):
        raise ValueError("Traffic-data output must be separate from source.")
    if manifest.get("traffic_data"):
        raise ValueError("Traffic-data enrichment already applied.")
    source = read_json(source_manifest_path)
    if source.get("source_type") not in ("openstreetmap", "synthetic_map_fixture") or not source.get("attribution") or not source.get("license"):
        raise ValueError("Mapped traffic facts require a licensed source manifest.")
    layout = read_json(layout_path)
    if layout.get("type") != "FeatureCollection" or layout.get("crs"):
        raise ValueError("Traffic source must be WGS84 GeoJSON.")
    features = {str(f["id"]): f for f in layout["features"]}
    if len(features) != len(layout["features"]):
        raise ValueError("Duplicate source feature IDs.")
    data = read_json(asset_path(manifest_path, manifest["map"]))
    report = replay(data, features, projector(data["georeference"]["origin_lon_lat"]))
    report.update(source_manifest_sha256=digest(source_manifest_path), source_layout_sha256=digest(layout_path))
    output.mkdir(parents=True)
    for relative in manifest["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "traffic_data"
    folder.mkdir()
    write_json(output / manifest["map"], data)
    write_json(folder / "report.json", report)
    write_json(folder / "source_manifest.json", source)
    shutil.copyfile(layout_path, folder / "source_layout.geojson")
    (folder / "ATTRIBUTION.md").write_text(
        "# Mapped traffic facts\n\n"+source["attribution"]+"\n\n"+source["license"]+
        "\n\nControl locations/tags and lane/one-way facts are retained from cached source data. Missing tags "
        "remain unknown. Snapshot coverage/completeness is not guaranteed. No surveyed lane geometry or "
        "legal navigation guarantee. Original source restrictions remain.\n", encoding="utf-8")
    result = copy.deepcopy(manifest)
    result["files"][manifest["map"]] = digest(output / manifest["map"])
    for path in folder.iterdir():
        result["files"]["traffic_data/"+path.name] = digest(path)
    result["traffic_data"] = "traffic_data/report.json"
    result["credits"] = manifest.get("credits", "")+"\n"+source["attribution"]+" — mapped traffic facts."
    result["redistribution_approved"] = False
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("city", "layout", "source-manifest", "output"):
        parser.add_argument("--"+key, type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run(args.city, args.layout, args.source_manifest, args.output)
        print(f"Traffic data: {len(report['matched_road_ids'])} matched roads; {report['control_counts']}. Geometry unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
