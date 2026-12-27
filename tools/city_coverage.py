"""Offline spatial detail inventory. Presence is not completion or reconstruction."""
import argparse
from collections import Counter
import hashlib
from html import escape
import json
import math
from pathlib import Path

from shapely.geometry import Polygon, box, shape

from tools.building_templates import classify
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json


COLORS = dict(detailed="#377f70", partial="#b18b39", blockout="#ae5656", unassessed="#394654")


def inventory(city_path, city, data):
    """Read active reports only; never treat batched mesh origins as prop positions."""
    from tools.building_passages import is_connector

    records, sources = [], {}
    protected = {e.get("building_id") for e in city["visual_overrides"]}
    review = {}
    if city.get("pipeline"):
        pipeline = read_json(asset_path(city_path, city["pipeline"]))
        sources[city["pipeline"]] = digest(asset_path(city_path, city["pipeline"]))
        review = {r["feature_id"]: r["reason"] for r in pipeline.get("review_queue", [])
                  if r.get("kind") == "building"}
    for building in sorted(data["buildings"], key=lambda b: b["id"]):
        detailed = building["id"] in protected
        roof_only = classify(building.get("properties", {}))[0] == "roof_only"
        grounded = is_connector(building.get("properties", {})) and not roof_only
        if grounded and not detailed:
            records.append(dict(id=building["id"], category="building", status="blockout",
                                basis="legacy_grounded_connector",
                                reason="Grounded connector retains its blockage. Review clearance and collision.",
                                footprint=[[p[0], p[2]] for p in building["footprint"]]))
            continue
        records.append(dict(id=building["id"], category="building",
                            status="detailed" if detailed else "source_preserved" if roof_only else "blockout",
                            basis="existing_visual_override" if detailed else "legacy_enclosed_roof_blockout" if roof_only else "source_blockout",
                            reason="" if detailed else "Inherited enclosed blockout retained; review before replacement." if roof_only else review.get(building["id"],
                                "No visual override; inspect template/foundation eligibility."),
                            footprint=[[p[0], p[2]] for p in building["footprint"]]))

    def collect(relative, arrays, omit=()):
        if not relative:
            return
        report = read_json(asset_path(city_path, relative))
        sources[relative] = digest(asset_path(city_path, relative))
        for array, category in arrays:
            for row in report.get(array, []):
                if row.get("kind") in omit:
                    continue
                footprint = row.get("footprint")
                if not footprint and "bounds_min" in row and "bounds_max" in row:
                    low, high = row["bounds_min"], row["bounds_max"]
                    footprint = [[low[0], low[2]], [high[0], low[2]],
                                 [high[0], high[2]], [low[0], high[2]]]
                if not footprint:
                    continue
                polygon = Polygon(footprint)
                if not polygon.is_valid or polygon.area <= 0:
                    continue
                # Legacy records lack stable anchors. Content identity is for inventory,
                # not a promise that legacy generators preserve their choices.
                identity = row.get("anchor_id") or row.get("identity") or hashlib.sha256(
                    json.dumps([category, footprint], sort_keys=True).encode()).hexdigest()[:20]
                records.append(dict(id=category+"/"+identity, category=category, status="detail",
                                    source_report=relative, basis=row.get("basis", row.get(
                                        "placement", "inherited_report_not_surveyed")), footprint=footprint))
                if row.get("geometry"):
                    records[-1]["geometry"] = row["geometry"]

    # Initial furniture is a protected report, not a top-level manifest field.
    if city.get("presentation") and "finish/report.json" in city["files"]:
        collect("finish/report.json", [("instances_data", "furniture")], omit=("planter",))
    collect(city.get("furniture_extension"), [("instances_data", "furniture")])
    collect(city.get("graded_furniture"), [("placements", "furniture")])
    collect(city.get("graded_wayfinding"), [("placements", "wayfinding")])
    collect(city.get("lamp_props"), [("placements", "fixture")])
    collect(city.get("urban_surfaces"), [("placements", "urban_surface")])
    collect(city.get("frontage"), [("placements", "facade_detail")])
    collect(city.get("terrain_sidewalks"), [("placements", "sidewalk")])
    collect(city.get("mapped_crossings"), [("placements", "crossing_paint")])
    collect(city.get("mapped_paving"), [("placements", "mapped_paving")])
    collect(city.get("mapped_woodland"), [("trees", "tree")])
    collect(city.get("mapped_open_roofs"), [("placements", "open_roof_visual")])
    collect(city.get("lane_markings"), [("placements", "lane_paint")])
    collect(city.get("bridge_finish"), [("placements", "bridge_finish")])
    for passage in data.get("building_passages", []):
        records.append(dict(id=passage["anchor_id"], category="building_passage", status="detail",
                            basis=passage["basis"], footprint=passage["footprint"]))
    if city.get("building_passages"):
        relative = city["building_passages"]
        sources[relative] = digest(asset_path(city_path, relative))
    collect(city.get("mapped_grass"), [("placements", "mapped_grass")])
    collect(city.get("mapped_plaza"), [("placements", "mapped_plaza")])
    collect(city.get("street_life"), [("displays", "display"), ("details", "street_detail")])
    collect(city.get("occupancy"), [("vehicles", "parked_vehicle")])
    if city.get("natural_planting"):
        collect(city["natural_planting"], [("trees", "tree"), ("clusters", "planting")])
    else:
        collect(city.get("vegetation"), [("trees", "tree")])
        collect(city.get("occupancy") or city.get("scenery"), [("trees", "tree")])
        collect(city.get("riverfront"), [("clusters", "planting")])
    unique = {r["id"]: r for r in records}
    return sorted(unique.values(), key=lambda r: r["id"]), sources


def spatial_report(data, records, cell_size=50):
    """Fixed-origin grid survives feature reordering/expansion with the same georeference."""
    if isinstance(cell_size, bool) or not math.isfinite(cell_size) or not 10 <= cell_size <= 500:
        raise ValueError("Coverage cell size must be 10–500 meters.")
    center, size = data["ground"]["center"], data["ground"]["size"]
    bounds = [center[0]-size[0]/2, center[2]-size[2]/2,
              center[0]+size[0]/2, center[2]+size[2]/2]
    x0, z0 = [math.floor(v/cell_size) for v in bounds[:2]]
    x1, z1 = [math.ceil(v/cell_size) for v in bounds[2:]]
    if (x1-x0)*(z1-z0) > 10000:
        raise ValueError("Coverage grid exceeds 10,000 cells; increase cell size.")
    cells = {}
    for x in range(x0, x1):
        for z in range(z0, z1):
            cells[x, z] = dict(id=f"grid/{cell_size:g}/{x}/{z}",
                              bounds_xz=[x*cell_size, z*cell_size, (x+1)*cell_size, (z+1)*cell_size],
                              detailed_buildings=[], missing_buildings=[], source_preserved=[], detail_ids=[])
    for record in records:
        polygon = shape(record["geometry"]) if record.get("geometry") else Polygon(record["footprint"])
        if not polygon.is_valid:
            continue
        lowx, lowz, highx, highz = polygon.bounds
        key = ("source_preserved" if record["status"] == "source_preserved" else
               "detailed_buildings" if record["status"] == "detailed" else "missing_buildings"
               if record["category"] == "building" else "detail_ids")
        for x in range(max(x0, math.floor(lowx/cell_size)), min(x1, math.floor(highx/cell_size)+1)):
            for z in range(max(z0, math.floor(lowz/cell_size)), min(z1, math.floor(highz/cell_size)+1)):
                cell = cells[x, z]
                if polygon.intersection(box(*cell["bounds_xz"])).area > 1e-8:
                    cell[key].append(record["id"])
    for cell in cells.values():
        for key in ("detailed_buildings", "missing_buildings", "source_preserved", "detail_ids"):
            cell[key] = sorted(set(cell[key]))
        has_detail = bool(cell["detailed_buildings"] or cell["detail_ids"])
        cell["status"] = ("partial" if has_detail else "blockout") if cell["missing_buildings"] else (
            "detailed" if has_detail else "unassessed")
    rows = list(cells.values())
    return dict(schema_version=1, kind="CITY_SPATIAL_DETAIL_COVERAGE", cell_size_m=cell_size,
                georeference=data.get("georeference"), bounds_xz=bounds, cells=rows, features=records,
                counts=dict(cells=dict(Counter(c["status"] for c in rows)),
                            features=dict(Counter(r["category"] for r in records)),
                            missing_buildings=sum(r["status"] == "blockout" for r in records)),
                policy="Detailed means recorded visual detail exists, NOT complete or reconstructed. "
                       "Unassessed includes source gaps and acquisition buffers; never permission to fill. "
                       "Prop coverage is a partial inventory of supported active report schemas; "
                       "missing prop records do not prove missing geometry. No access or safety approval.")


def svg(report):
    left = min(c["bounds_xz"][0] for c in report["cells"])
    top = min(c["bounds_xz"][1] for c in report["cells"])
    right = max(c["bounds_xz"][2] for c in report["cells"])
    bottom = max(c["bounds_xz"][3] for c in report["cells"])
    width, height = right-left, bottom-top
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{left-10} {top-90} {width+20} {height+130}">',
             f'<rect x="{left-10}" y="{top-90}" width="{width+20}" height="{height+130}" fill="#17212b"/>',
             f'<text x="{left}" y="{top-65}" fill="white" font-size="15">Spatial detail inventory — north up</text>']
    for index, (status, color) in enumerate(COLORS.items()):
        parts.append(f'<text x="{left}" y="{top-48+index*11}" fill="{color}" font-size="10">'
                     f'{status}: {report["counts"]["cells"].get(status, 0)} cells</text>')
    for cell in report["cells"]:
        x, z, x2, z2 = cell["bounds_xz"]
        title = escape(f'{cell["id"]}: {cell["status"]}; '
                       f'{len(cell["missing_buildings"])} blockouts; {len(cell["detail_ids"])} detail records')
        parts.append(f'<rect x="{x}" y="{z}" width="{x2-x}" height="{z2-z}" '
                     f'fill="{COLORS[cell["status"]]}" stroke="#17212b" stroke-width="1"><title>{title}</title></rect>')
    for record in report["features"]:
        points = " ".join(f"{p[0]},{p[1]}" for p in record["footprint"])
        color = "#ffb7a7" if record["status"] == "blockout" else "#d5e5dd"
        if record.get("geometry"):
            from tools.river_layout import polygons
            commands = []
            for polygon in polygons(shape(record["geometry"])):
                for ring in [polygon.exterior, *polygon.interiors]:
                    commands.append("M"+" L".join(f"{x},{z}" for x, z in ring.coords)+" Z")
            element = f'path d="{" ".join(commands)}" fill-rule="evenodd"'
            tag = "path"
        else:
            element, tag = f'polygon points="{points}"', "polygon"
        parts.append(f'<{element} fill="{color}" fill-opacity=".45" stroke="{color}" '
                     f'stroke-width=".4"><title>{escape(record["id"]+": "+record.get("reason", ""))}</title></{tag}>')
    parts.append(f'<text x="{left}" y="{bottom+18}" fill="white" font-size="9">'
                 'Detail presence is not completion. Grey = unassessed, not safe empty space.</text></svg>')
    return "\n".join(parts)


def publish(city_path, folder="coverage", cell_size=50, *, compact=False):
    """Attach data-only tracking to a NEW candidate before its final validation/selection."""
    city_path = Path(city_path)
    city = validate(city_path)
    data = read_json(asset_path(city_path, city["map"]))
    records, sources = inventory(city_path, city, data)
    report = spatial_report(data, records, cell_size)
    report.update(source_map_sha256=digest(asset_path(city_path, city["map"])),
                  report_sources=sources, collision_changed=False, network_used=False)
    directory = city_path.parent / folder
    if directory.exists():
        raise ValueError("Coverage destination already exists; use a new candidate/report folder.")
    directory.mkdir(parents=True)
    if compact:
        from tools.map_generator import atomic_json
        atomic_json(directory / "report.json", report, compact=True)
    else:
        write_json(directory / "report.json", report)
    (directory / "map.svg").write_text(svg(report), encoding="utf-8")
    for path in directory.iterdir():
        city["files"][folder+"/"+path.name] = digest(path)
    city["detail_coverage"] = folder+"/report.json"
    write_json(city_path, city)
    validate(city_path)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cell-size", type=float, default=50)
    args = parser.parse_args()
    from tools.city_pipeline import copy_package
    source = args.city.resolve().parent
    if args.output.exists() or args.output.resolve().is_relative_to(source) or source.is_relative_to(args.output.resolve()):
        raise ValueError("Choose a new, separate coverage package.")
    candidate = copy_package(args.city, args.output)
    report = publish(candidate, "coverage/"+digest(args.city)[:16], args.cell_size)
    print(report["counts"])


if __name__ == "__main__":
    main()
