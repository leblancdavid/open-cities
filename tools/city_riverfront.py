"""Offline entrance grounding and artist-inferred low riverbank landscaping.

Reuses pedestrian/UV and furniture helpers. Does not invent parks, river paths,
public access, terrain elevations or collision.
"""
import argparse
import copy
import hashlib
import math
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import nearest_points, unary_union

from tools.city_design import flat_road_sections, land_geometry
from tools.city_finish import furniture_geometry, prop_footprint
from tools.city_package import asset_path, bounded_number, digest, validate
from tools.city_pedestrian import curb_faces, entrance, geometry, horizontal_area, profile, surface_faces
from tools.city_wayfinding import scene_constraints
from tools.gltf_mesh import set_mesh_faces
from tools.paving_uv import bake_scene
from tools.reconstruct import export_gltf, read_json, write_json
from tools.river_layout import polygons
from tools.street_network import flat_graph
from tools.visual_primitives import ellipsoid_faces


def bank_profile(settings):
    expected = {"bounds_xz", "maximum_clusters", "spacing_m", "bank_width_m"}
    if not isinstance(settings, dict) or set(settings) != expected:
        raise ValueError("Riverfront requires bounds and bounded cluster/spacing/width settings.")
    bounds = settings["bounds_xz"]
    if (not isinstance(bounds, list) or len(bounds) != 4 or
            any(not bounded_number(v, -10000, 10000) for v in bounds) or
            not 0 < bounds[2]-bounds[0] <= 1000 or not 0 < bounds[3]-bounds[1] <= 1000):
        raise ValueError("Invalid local riverfront bounds.")
    if type(settings["maximum_clusters"]) is not int or not 1 <= settings["maximum_clusters"] <= 96:
        raise ValueError("Riverfront cluster budget must be 1–96.")
    if not bounded_number(settings["spacing_m"], 3, 12) or not bounded_number(settings["bank_width_m"], 2, 12):
        raise ValueError("Riverfront spacing/width out of bounds.")
    return copy.deepcopy(settings)


def ground_constraints(map_data, constraints, walking):
    slopes = []
    for road in map_data["roads"]:
        for a, b in zip(road["centerline"], road["centerline"][1:]):
            if road.get("is_bridge") or not np.allclose([a[1], b[1]], .025, atol=.005):
                slopes.append(LineString([(a[0], a[2]), (b[0], b[2])]).buffer(road["width_m"]/2+5))
    _, graph = flat_graph(map_data)
    junctions = unary_union([Point(node).buffer(10) for node, edges in graph.items()
                            if len({e[0] for e in edges}) >= 3])
    forbidden = unary_union([constraints["roads"].buffer(3), constraints["buildings"].buffer(1.2),
                             constraints["water"].buffer(1.2), constraints["apron"].buffer(1),
                             constraints["occupied"].buffer(1), walking.buffer(.3), junctions, *slopes])
    return land_geometry(map_data, flat_only=True).difference(forbidden), forbidden


def place_banks(map_data, constraints, paving, walking, settings):
    cfg = bank_profile(settings)
    water = constraints["water"]
    if water.is_empty:
        raise ValueError("Riverfront landscaping requires existing mapped water.")
    allowed, forbidden = ground_constraints(map_data, constraints, walking)
    allowed = (allowed.intersection(box(*cfg["bounds_xz"]))
               .intersection(water.buffer(cfg["bank_width_m"]))
               .difference(paving.buffer(.35)))
    x0, z0, x1, z1 = cfg["bounds_xz"]
    candidates = []
    for x in np.arange(math.floor(x0/cfg["spacing_m"])*cfg["spacing_m"], x1, cfg["spacing_m"]):
        for z in np.arange(math.floor(z0/cfg["spacing_m"])*cfg["spacing_m"], z1, cfg["spacing_m"]):
            seed = hashlib.sha256(f"bank/{x:.4f}/{z:.4f}".encode()).digest()
            p = np.array([x+(seed[0]/255-.5)*1.2, z+(seed[1]/255-.5)*1.2])
            # Full conservative envelope, not only the anchor, stays on flat land.
            footprint = Point(p).buffer(1.15, quad_segs=8)
            if allowed.covers(footprint):
                candidates.append((seed.hex(), p, footprint, int(seed[2] % 3)))
    items, footprints = [], []
    for key, p, footprint, variant in sorted(candidates, key=lambda c: c[0]):
        if len(items) >= cfg["maximum_clusters"]:
            break
        if any(footprint.distance(old) < .75 for old in footprints):
            continue
        footprints.append(footprint)
        items.append(dict(kind=("grass", "shrub", "stones")[variant], position=p.tolist(),
                          seed=key, footprint=list(map(list, footprint.exterior.coords)),
                          water_clearance_m=float(footprint.distance(water)),
                          road_clearance_m=float(footprint.distance(constraints["roads"])),
                          walking_overlap_m2=float(footprint.intersection(walking).area)))
    if not items:
        raise ValueError("No safe flat riverbank slots; clearances were not weakened.")
    return items, allowed, forbidden


def bank_geometry(items):
    colors = dict(earth=[.32, .29, .20], grass=[.37, .43, .23], gold=[.55, .51, .30],
                  shrub=[.26, .37, .22], leaf=[.37, .45, .27],
                  rock=[.47, .46, .39], rock_light=[.58, .55, .46])
    surfaces = []
    for item in items:
        x, z = item["position"]
        seed = bytes.fromhex(item["seed"])
        angle = seed[3]/255*math.tau

        def solid(center, radii, role, sides=8, bands=4, lean=0):
            for face in ellipsoid_faces(center, radii, sides, bands):
                points = []
                for u, y, v in face:
                    u += lean*max(0, y)
                    points.append([x+u*math.cos(angle)-v*math.sin(angle), y,
                                   z+u*math.sin(angle)+v*math.cos(angle)])
                surfaces.append((f"{role}_{len(surfaces)}", points, colors[role], True))

        solid([0, .04, 0], [.90, .035, .73], "earth")
        if item["kind"] == "grass":
            for index in range(9):
                a = index*math.tau/9
                h = .55+(seed[(index+4) % 32]/255)*.35
                solid([math.cos(a)*.38, h/2+.06, math.sin(a)*.32],
                      [.075, h/2, .055], "gold" if index % 3 == 0 else "grass", 6, 3,
                      .16*math.cos(a))
        elif item["kind"] == "shrub":
            for index, (u, v, h) in enumerate([(-.32, -.10, .43), (.30, -.08, .52), (0, .27, .38)]):
                solid([u, h/2+.05, v], [.42, h/2, .38], "leaf" if index == 1 else "shrub")
        elif item["kind"] == "stones":
            for index, (u, v, h) in enumerate([(-.35, -.10, .29), (.30, .10, .22), (0, .30, .16)]):
                solid([u, h/2+.03, v], [.38, h/2, .27], "rock_light" if index == 1 else "rock")
        else:
            raise ValueError("Unknown riverbank cluster kind.")
    return surfaces


def place_benches(map_data, constraints, paving, walking, forbidden):
    """Optional seating on real exported paving only; never imply a new river path."""
    water = constraints["water"]
    items, footprints = [], []
    zone = paving.intersection(water.buffer(18)).difference(forbidden).difference(walking.buffer(.3))
    if zone.is_empty:
        return items
    x0, z0, x1, z1 = zone.bounds
    for x in np.arange(x0, x1, 2):
        for z in np.arange(z0, z1, 2):
            p = np.array([x, z])
            q = np.array(nearest_points(Point(p), water)[1].coords[0])
            outward = (q-p)/max(np.linalg.norm(q-p), .001)
            tangent = np.array([outward[1], -outward[0]])
            foot = prop_footprint("bench", p, tangent, outward)
            if (not zone.covers(foot.buffer(.15)) or
                    any(foot.distance(old) < 10 for old in footprints)):
                continue
            footprints.append(foot)
            items.append(dict(kind="bench", position=p.tolist(), tangent=tangent.tolist(),
                              outward=outward.tolist(), footprint=list(map(list, foot.exterior.coords)),
                              walking_strip_overlap_m2=0))
            if len(items) == 3:
                return items
    return items


def run(manifest_path, plan_path, output, acknowledge=False):
    if not acknowledge:
        raise ValueError("--allow-private-design is required for inferred approaches and planting.")
    manifest_path, output = Path(manifest_path), Path(output)
    city = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty riverfront output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Riverfront output must be separate from the source.")
    if city.get("riverfront"):
        raise ValueError("Riverfront pass already applied.")
    plan = read_json(plan_path)
    if plan.get("schema_version") != 1 or not plan.get("connections"):
        raise ValueError("Choose a riverfront plan with entrance connections.")
    bank_profile(plan.get("riverfront"))
    if not city.get("presentation"):
        raise ValueError("Entrance grounding requires a finished city with a presentation profile.")
    data = read_json(asset_path(manifest_path, city["map"]))
    c = scene_constraints(manifest_path, city, data)
    street = next(e for e in city["visual_overrides"] if not e.get("building_id") and
                  any(n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"]))
    scene = asset_path(manifest_path, street["scene"])
    cfg = profile(plan.get("settings"))
    if abs(c["paving_y"]-cfg["curb_height_m"]) > .002:
        raise ValueError("New approaches must match existing paving height.")
    connections, seen = [], set()
    if city.get("pedestrian"):
        previous = read_json(asset_path(manifest_path, city["pedestrian"]))
        seen.update(c["building_id"] for c in previous["connections"])
    for spec in plan["connections"]:
        if set(spec)-{"building_id", "road_id", "kind", "width_m", "landing_width_m", "landing_depth_m"}:
            raise ValueError("Connections select buildings/roads, not geometry overrides or extra props.")
        if spec.get("kind") != "pedestrian" or spec["building_id"] in seen:
            raise ValueError("Choose one pedestrian connection per building.")
        seen.add(spec["building_id"])
        connections.append({**entrance(manifest_path, city, data, spec), **spec})
    paved, curb, _, stats = geometry(data, plan["road_ids"], connections, c["paving"],
                                    # The inherited driveway stays excluded and its mesh is untouched.
                                    horizontal_area(scene, "curb"),
                                    cfg, c["occupied"], c["apron"])
    walks = unary_union([c["walking"], *[shape(r["centerline"]).buffer(r["width_m"]/2+.2, cap_style="flat")
                                      for r in stats["connections"]]])
    items, allowed, forbidden = place_banks(data, c, paved, walks, plan["riverfront"])
    benches = place_benches(data, c, paved, walks, forbidden)
    # Connected ground cover ties small solids together instead of scattering
    # isolated brown discs. Clip the entire bed to the same safe flat-land mask.
    envelopes = [Polygon(i["footprint"]) for i in items]
    meadow = unary_union([part for part in polygons(allowed)
                          if any(part.intersects(foot) for foot in envelopes)])
    meadow_surfaces = [(f"meadow_{i}", points, [.32, .41, .30], True)
                       for i, points in enumerate(surface_faces(meadow, .018))]
    surfaces = meadow_surfaces+bank_geometry(items)+furniture_geometry(benches, c["paving_y"])
    triangle_count = sum(len(points)-2 for _, points, _, _ in surfaces)
    if triangle_count > 40000:
        raise ValueError("Riverfront landscaping exceeds its 40,000 triangle budget.")
    gltf = read_json(scene)
    set_mesh_faces(gltf, "sidewalk", surface_faces(paved, c["paving_y"]))
    set_mesh_faces(gltf, "curb", curb_faces(paved, curb, c["paving_y"]))
    old_ids = []
    for relative in ("design/streets/design.json", city.get("pedestrian")):
        if relative and relative in city["files"]:
            old_ids.extend(read_json(asset_path(manifest_path, relative)).get("decorated_road_ids", []))
    road_ids = list(dict.fromkeys([*old_ids, *plan["road_ids"]]))
    charts = flat_road_sections(data, road_ids)
    output.mkdir(parents=True, exist_ok=True)
    for relative in city["files"]:
        target = output/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output/"riverfront"
    folder.mkdir()
    write_json(folder/"unbaked.gltf", gltf)
    write_json(folder/"charts.json", dict(roads=charts))
    uv = bake_scene(folder/"unbaked.gltf", folder/"streets.gltf", dict(roads=charts),
                    [r["id"] for r in charts], triangle_budget=cfg["paving_triangle_budget"])
    write_json(folder/"paving_uv.json", uv)
    export_gltf(surfaces, folder/"landscaping.gltf",
                batch_prefixes={role+"_": "Riverfront_"+role for role in
                                ("meadow", "earth", "grass", "gold", "shrub", "leaf", "rock_light", "rock",
                                 "wood", "metal", "stone", "soil", "foliage", "lamp_glass")})
    stats.update(kind="ARTIST_INFERRED_ENTRANCE_GROUNDING_AND_RIVERFRONT",
                 source_manifest_sha256=digest(manifest_path), source_map_changed=False,
                 settings=cfg, decorated_road_ids=road_ids, paving_chart_map="riverfront/charts.json",
                 paving_uv="riverfront/paving_uv.json", clusters=items, benches=benches,
                 meadow_geometry=mapping(meadow), meadow_area_m2=float(meadow.area),
                 allowed_bank_geometry=mapping(allowed), added_triangles=triangle_count,
                 old_driveway_overlap_m2=float(paved.intersection(c["apron"]).area),
                 network_used=False, imagery_used=False, inference_ran=False, redistribution_approved=False)
    write_json(folder/"design.json", stats)
    write_json(folder/"plan.json", plan)
    (folder/"ATTRIBUTION.md").write_text(
        "# Artist-inferred entrance grounding and riverfront planting\n\n"+data.get("attribution", "")+
        "\n\nEntrances, paving, low grass/shrub/stone clusters and any seating are invented visual "
        "landscaping, not surveyed species, real park boundaries, a public-access claim or an "
        "accessibility/navigation guarantee. Planting uses only existing flat land outside mapped "
        "water, roads, buildings, bridge approaches and reserved walking space. Source terrain, "
        "water elevations, road markings, architecture and collision are unchanged. "
        "Original attribution and private redistribution restrictions remain.\n", encoding="utf-8")
    result = copy.deepcopy(city)
    target = result["visual_overrides"][city["visual_overrides"].index(street)]
    target.update(scene="riverfront/streets.gltf", attribution="riverfront/ATTRIBUTION.md")
    result.setdefault("visual_layers", []).append(dict(scene="riverfront/landscaping.gltf",
        attribution="riverfront/ATTRIBUTION.md", translation=[0, 0, 0]))
    for path in folder.iterdir():
        result["files"]["riverfront/"+path.name] = digest(path)
    result["riverfront"] = "riverfront/design.json"
    result["rendering_repairs"] = {**city.get("rendering_repairs", {}), "paving_uv": "riverfront/paving_uv.json"}
    result["design_views"] = [*city.get("design_views", []), *plan.get("capture_views", [])]
    result["name"] = city["name"].split(" / ")[0]+" / grounded entrances & riverfront"
    result["credits"] = city.get("credits", "")+"\nEntrance approaches / riverfront planting: artist-inferred, visual-only."
    result["redistribution_approved"] = False
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-private-design", action="store_true")
    args = parser.parse_args()
    try:
        stats = run(args.city, args.plan, args.output, args.allow_private_design)
        print(f"Grounding: {stats['new_paving_area_m2']:.1f} m2 paving, {len(stats['clusters'])} bank clusters, "
              f"{len(stats['benches'])} benches; collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
