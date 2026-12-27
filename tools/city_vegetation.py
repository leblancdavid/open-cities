"""Vary existing planter trees and add bounded foliage-only wind, in a NEW city."""
import argparse
import copy
import hashlib
import math
from pathlib import Path
import shutil

import numpy as np
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import unary_union

from tools.city_design import footprint
from tools.city_finish import PALETTE, furniture_geometry
from tools.city_package import asset_path, bounded_number, digest, validate, vector
from tools.city_wayfinding import scene_constraints
from tools.street_network import flat_graph
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.visual_primitives import box_faces, ellipsoid_faces


VARIANTS = ("rounded", "columnar", "tiered")
ROLES = ("stone", "soil", "bark", "leaf", "leaf_light", "leaf_dark", "ground_leaf", "flower", "flower_center")


def load_profile(path):
    return validate_profile(read_json(path))


def validate_profile(cfg):
    if not isinstance(cfg, dict) or cfg.get("schema_version") != 1:
        raise ValueError("Unsupported vegetation profile.")
    if not isinstance(cfg.get("variants"), list) or set(cfg["variants"]) != set(VARIANTS) or len(cfg["variants"]) != 3:
        raise ValueError("Choose the three shared vegetation variants in preferred cycle order.")
    for key, low, high in (("maximum_trees", 1, 32), ("triangle_budget", 1000, 60000)):
        if type(cfg.get(key)) is not int or not low <= cfg[key] <= high:
            raise ValueError("Invalid vegetation budget: "+key)
    wind = cfg.get("wind")
    if not isinstance(wind, dict) or set(wind) != {"amplitude_m", "speed"}:
        raise ValueError("Invalid vegetation wind profile.")
    if not bounded_number(wind["amplitude_m"], 0, .06) or not bounded_number(wind["speed"], .1, 1.2):
        raise ValueError("Vegetation wind out of bounds.")
    coverage = cfg.get("coverage")
    if not isinstance(coverage, dict) or type(coverage.get("enabled")) is not bool:
        raise ValueError("Vegetation coverage must be explicitly enabled/disabled.")
    if type(coverage.get("maximum_new_trees")) is not int or not 1 <= coverage["maximum_new_trees"] <= 24:
        raise ValueError("Invalid vegetation coverage budget.")
    for key, low, high in (("minimum_tree_spacing_m", 8, 24), ("junction_clearance_m", 10, 20),
                           ("building_clearance_m", .5, 2), ("road_clearance_m", .5, 2)):
        if not bounded_number(coverage.get(key), low, high):
            raise ValueError("Vegetation coverage setting out of bounds: "+key)
    colors = cfg.get("leaf_palettes")
    if not isinstance(colors, list) or len(colors) != 3 or any(not isinstance(p, list) or len(p) != 3 for p in colors):
        raise ValueError("Vegetation needs three bounded leaf palettes.")
    flowers = cfg.get("flower_colors")
    if not isinstance(flowers, list) or len(flowers) != 3:
        raise ValueError("Vegetation needs three flower colors.")
    for color in [c for palette in colors for c in palette]+flowers+[cfg.get("bark")]:
        if not vector(color) or any(not 0 <= v <= 1 for v in color):
            raise ValueError("Invalid vegetation color.")
    return cfg


def tree_geometry(variant, palette, flower_color, bark, base_kind="planter"):
    """Local-coordinate solids. Only leaf/flower roles opt in to motion."""
    colors = dict(stone=PALETTE["stone"], soil=PALETTE["soil"], bark=bark,
                  leaf=palette[0], leaf_light=palette[1], leaf_dark=palette[2],
                  ground_leaf=palette[2], flower=flower_color, flower_center=[.79, .69, .41])
    surfaces = []

    def face(points, role):
        surfaces.append((role+"_"+str(len(surfaces)), points, colors[role], True))

    def crown(center, radii, role, sides=10, bands=6):
        for points in ellipsoid_faces(center, radii, sides, bands):
            face(points, role)

    # Reuse the exact original base and soil geometry, not a second planter kit.
    old = furniture_geometry([dict(kind="planter", position=[0, 0], tangent=[1, 0], outward=[0, 1])], 0)
    for name, points, _, _ in old:
        role = name.split("_")[0]
        if role in ("stone", "soil") and base_kind == "planter":
            face(points, role)
        elif role == "wood":
            face([[x, y-.5 if base_kind == "well" and y < 1.6 else y, z] for x, y, z in points], "bark")
    if base_kind == "well":
        for role, center, size in (("stone", [0, .025, 0], [.64, .05, .64]),
                                   ("soil", [0, .054, 0], [.55, .008, .55])):
            for points in box_faces(center, size):
                face(points, role)
    elif base_kind != "planter":
        raise ValueError("Unknown vegetation base.")
    if variant == "rounded":
        crown([0, 3.36, 0], [.88, .94, .73], "leaf")
        crown([-.28, 3.52, .08], [.48, .54, .48], "leaf_light")
    elif variant == "columnar":
        crown([0, 3.35, 0], [.55, 1.16, .54], "leaf_dark")
        crown([.08, 3.63, -.05], [.45, .80, .43], "leaf")
        crown([-.10, 3.83, .04], [.32, .54, .31], "leaf_light")
    elif variant == "tiered":
        for center, radii, role in [
                ([-.24, 2.94, 0], [.53, .54, .54], "leaf_dark"),
                ([.24, 3.33, .03], [.53, .60, .55], "leaf"),
                ([-.10, 3.85, -.03], [.48, .64, .45], "leaf_light")]:
            crown(center, radii, role)
    else:
        raise ValueError("Unknown vegetation silhouette.")
    # Flowers stay within the original one-metre planter, below walking height.
    for x, z in (() if base_kind == "well" else ((-.27, -.27), (.27, -.27), (-.27, .27), (.27, .27))):
        crown([x, .64, z], [.14, .10, .14], "ground_leaf", 8, 4)
        for petal in range(5):
            angle = petal*math.tau/5
            crown([x+math.cos(angle)*.048, .755, z+math.sin(angle)*.048],
                  [.045, .018, .045], "flower", 6, 4)
        crown([x, .775, z], [.027, .018, .027], "flower_center", 6, 4)
    return surfaces


def place_tree_wells(manifest_path, manifest, map_data, cfg):
    """Visible street coverage using actual paving and full shared clearances."""
    if not cfg["enabled"]:
        return [], dict(enabled=False, rejected_candidates=0)
    c = scene_constraints(manifest_path, manifest, map_data)
    sections, graph = flat_graph(map_data)
    junctions = unary_union([Point(node).buffer(cfg["junction_clearance_m"])
                            for node, edges in graph.items() if len({e[0] for e in edges}) >= 3])
    crossing_areas = []
    if manifest.get("intersections"):
        report = read_json(asset_path(manifest_path, manifest["intersections"]))
        crossing_areas = [shape(crossing["area"]).buffer(3) for j in report["junctions"] for crossing in j["crossings"]]
    crossings = unary_union(crossing_areas)
    slopes = []
    for road in map_data["roads"]:
        for a, b in zip(road["centerline"], road["centerline"][1:]):
            if road.get("is_bridge") or not np.allclose([a[1], b[1]], .025, atol=.005):
                slopes.append(LineString([(a[0], a[2]), (b[0], b[2])]).buffer(road["width_m"]/2+3))
    forbidden = unary_union([c["walking"], c["apron"].buffer(.5), junctions, crossings, *slopes])
    spawn = np.asarray(map_data["spawn"])[[0, 2]]
    candidates = []
    for road in sections:
        line = LineString(np.asarray(road["centerline"])[:, [0, 2]])
        for along in np.arange(7, line.length-7, 8):
            p = np.array(line.interpolate(along).coords[0])
            t = np.array(line.interpolate(along+.1).coords[0])-np.array(line.interpolate(along-.1).coords[0])
            t /= np.linalg.norm(t)
            for side in (-1, 1):
                n = np.array([-t[1], t[0]])*side
                for extra in (1.2, .95, 1.6, 2.45, 4.35):
                    anchor = p+n*(road["width_m"]/2+extra)
                    foot = Polygon([anchor+t*x+n*z for x, z in [(-.36, -.36), (.36, -.36), (.36, .36), (-.36, .36)]])
                    candidates.append((float(np.linalg.norm(anchor-spawn)), road["source_road_id"], along, side, extra,
                                       anchor, t, n, foot))
    items, footprints, rejected = [], [], 0
    for _, rid, along, side, extra, anchor, t, n, foot in sorted(candidates, key=lambda item: item[:5]):
        if len(items) >= cfg["maximum_new_trees"]:
            break
        if (not c["paving"].covers(foot.buffer(.08)) or foot.intersects(forbidden) or
                foot.distance(c["roads"]) < cfg["road_clearance_m"] or
                foot.distance(c["buildings"]) < cfg["building_clearance_m"] or
                (not c["water"].is_empty and foot.distance(c["water"]) < 1) or
                (not c["occupied"].is_empty and foot.distance(c["occupied"]) < 2) or
                any(foot.distance(old) < cfg["minimum_tree_spacing_m"] for old in footprints)):
            rejected += 1
            continue
        footprints.append(foot)
        items.append(dict(kind="planter", base_kind="well", position=anchor.tolist(), tangent=t.tolist(), outward=n.tolist(),
                          footprint=list(map(list, foot.exterior.coords)), base_y=c["paving_y"], source_road_id=rid,
                          road_clearance_m=float(foot.distance(c["roads"])),
                          building_clearance_m=float(foot.distance(c["buildings"])), walking_strip_overlap_m2=0,
                          distance_from_spawn_m=float(np.linalg.norm(anchor-spawn))))
    if not items:
        raise ValueError("No clear paved tree-well coverage slots; no clearances were weakened.")
    return items, dict(enabled=True, rejected_candidates=rejected, settings=cfg)


def source_groups(manifest_path, manifest, allow_empty=False):
    groups = []
    adapters = [("finish", "finish/report.json", "instances_data", "finish/furniture.gltf"),
                ("pedestrian", manifest.get("pedestrian"), "planter_instances", "pedestrian/planting.gltf")]
    for name, relative, key, scene in adapters:
        if not relative or relative not in manifest["files"]:
            continue
        layers = [i for i, layer in enumerate(manifest.get("visual_layers", [])) if layer["scene"] == scene]
        report = read_json(asset_path(manifest_path, relative))
        instances = report.get(key, [])
        if not any(item["kind"] == "planter" for item in instances):
            continue
        if len(layers) != 1:
            raise ValueError("Existing vegetation requires exactly one active, reported source layer: "+scene)
        layer = manifest["visual_layers"][layers[0]]
        if layer.get("translation", [0, 0, 0]) != [0, 0, 0]:
            raise ValueError("Vegetation adapter requires existing world-coordinate furniture.")
        y = report["source_paving_y"] if name == "finish" else report["settings"]["curb_height_m"]
        if not bounded_number(y, .04, .2):
            raise ValueError("Invalid source planter base height.")
        groups.append(dict(name=name, report=relative, instances=instances, layer_index=layers[0], base_y=y))
    if not groups and not allow_empty:
        raise ValueError("No existing reported planter trees to vary.")
    return groups


def run(manifest_path, output, profile_path=ROOT / "config/vegetation_profile.json"):
    manifest_path, output = Path(manifest_path), Path(output)
    data = validate(manifest_path)
    if output.exists():
        raise ValueError("Vegetation output must be new; existing cities are never overwritten.")
    source = manifest_path.resolve().parent
    if output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Vegetation output must be separate from source.")
    if data.get("vegetation"):
        raise ValueError("Vegetation pass already applied.")
    cfg = load_profile(profile_path)
    groups = source_groups(manifest_path, data, cfg["coverage"]["enabled"])
    map_data = read_json(asset_path(manifest_path, data["map"]))
    buildings = unary_union([footprint(b) for b in map_data["buildings"]])
    new_items, coverage = place_tree_wells(manifest_path, data, map_data, cfg["coverage"])
    all_groups = [*groups]
    if new_items:
        all_groups.append(dict(name="street_coverage", report=None, instances=new_items, base_y=new_items[0]["base_y"]))
    trees = []
    for group in all_groups:
        for index, item in enumerate(group["instances"]):
            if item["kind"] != "planter":
                continue
            number = len(trees)
            seed = int(hashlib.sha256(f"{group['name']}:{index}".encode()).hexdigest()[:8], 16)
            variant = cfg["variants"][number%3]
            base_kind = item.get("base_kind", "planter")
            surfaces = tree_geometry(variant, cfg["leaf_palettes"][number%3], cfg["flower_colors"][number%3], cfg["bark"], base_kind)
            points = np.array([p for s in surfaces for p in s[1]])
            if np.max(np.abs(points[:, 0]))+.06 > 1.0 or np.max(np.abs(points[:, 2]))+.06 > .85:
                raise ValueError("Vegetation exceeds the previous tree's conservative canopy envelope.")
            t, n = np.asarray(item["tangent"]), np.asarray(item["outward"])
            if (t.shape != (2,) or n.shape != (2,) or not np.isfinite([t, n]).all() or
                    not np.isclose(np.linalg.norm(t), 1) or not np.isclose(np.linalg.norm(n), 1) or
                    abs(t @ n) > .0001):
                raise ValueError("Existing planter requires an orthonormal placement frame.")
            transformed = []
            for name, vertices, color, enabled in surfaces:
                world = [[float(t[0]*x+n[0]*z), y, float(t[1]*x+n[1]*z)] for x, y, z in vertices]
                if np.linalg.det(np.stack([t, n])) < 0:
                    world.reverse()
                transformed.append((name, world, color, enabled))
            points = np.array([p for s in transformed for p in s[1]])
            trees.append(dict(group=group["name"], source_report=group["report"], source_index=index,
                              position=item["position"], base_y=group["base_y"], footprint=item["footprint"],
                              base_kind=base_kind, placement="new_artist_inferred" if group["name"] == "street_coverage" else "existing",
                              tangent=item["tangent"], outward=item["outward"],
                              variant=variant, palette_index=number%3, phase=seed/0xffffffff*math.tau,
                              bounds=dict(minimum=points.min(axis=0).tolist(), maximum=points.max(axis=0).tolist()),
                              surfaces=transformed))
            if group["name"] == "street_coverage":
                trees[-1]["placement_checks"] = {k: v for k, v in item.items() if k not in ("kind", "position", "tangent", "outward", "footprint")}
    count = sum(sum(len(s[1])-2 for s in t["surfaces"]) for t in trees)
    if len(trees) > cfg["maximum_trees"] or count > cfg["triangle_budget"]:
        raise ValueError("Vegetation tree/triangle budget exceeded.")
    output.mkdir(parents=True)
    for relative in data["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output / "vegetation"
    folder.mkdir()
    result = copy.deepcopy(data)
    result.setdefault("visual_layers", [])
    removed_indices = []
    for group in groups:
        remaining = [item for item in group["instances"] if item["kind"] != "planter"]
        if not remaining:
            removed_indices.append(group["layer_index"])
            continue
        relative = f"vegetation/{group['name']}_furniture.gltf"
        export_gltf(furniture_geometry(remaining, group["base_y"]), output / relative,
                    batch_prefixes={role+"_": "Furniture_"+role for role in PALETTE})
        result["visual_layers"][group["layer_index"]]["scene"] = relative
        result["visual_layers"][group["layer_index"]]["attribution"] = "vegetation/ATTRIBUTION.md"
    result["visual_layers"] = [layer for i, layer in enumerate(result["visual_layers"]) if i not in removed_indices]
    views = []
    for i, tree in enumerate(trees):
        relative = f"vegetation/tree_{i}.gltf"
        export_gltf(tree.pop("surfaces"), output / relative,
                    batch_prefixes={r+"_": "Vegetation_"+r for r in sorted(ROLES, key=len, reverse=True)})
        tree["scene"] = relative
        result["visual_layers"].append(dict(scene=relative, attribution="vegetation/ATTRIBUTION.md",
            translation=[tree["position"][0], tree["base_y"], tree["position"][1]],
            foliage_wind={**cfg["wind"], "phase": tree["phase"]}))
        x, z = tree["position"]
        for dx, dz in ((4, 5), (-4, 5), (4, -5), (-4, -5), (0, 6), (0, -6)):
            if not LineString([(x+dx, z+dz), (x, z)]).intersects(buildings):
                views.append(dict(name=f"vegetation_{i}", position=[x+dx, 2.4, z+dz], target=[x, 2.5, z], fov=55))
                break
    (folder / "ATTRIBUTION.md").write_text(
        "# Original scenery vegetation\n\n"+map_data.get("attribution", "")+
        "\n\nArtist-designed compact trees, flower clusters, street tree wells and foliage motion; not mapped species or "
        "surveyed planting. Existing planter positions/ground footprints are preserved; added wells are artist-inferred and clearance checked. No imagery, "
        "downloaded models, fonts or textures. No collision, source-data or redistribution-right changes.\n", encoding="utf-8")
    report = dict(kind="ORIGINAL_VARIANT_PLANTER_VEGETATION", source_manifest_sha256=digest(manifest_path),
                  profile=cfg, trees=trees, triangles=count, new_placements=len(new_items), coverage=coverage,
                  ground_footprints_changed=bool(new_items), existing_footprints_changed=False, collision_changed=False, source_map_changed=False,
                  imagery_used=False, network_used=False, non_planter_furniture_changed=False,
                  maximum_wind_displacement_m=cfg["wind"]["amplitude_m"],
                  canopy_policy="Crown plus maximum wind fits the previous tree's conservative 1.0 x 0.85 m half-extents.")
    write_json(folder / "report.json", report)
    for path in folder.iterdir():
        result["files"]["vegetation/"+path.name] = digest(path)
    result["vegetation"] = "vegetation/report.json"
    result["design_views"] = [*data.get("design_views", []), *views]
    result["name"] = data["name"].split(" / ")[0]+" / living vegetation"
    result["credits"] = data.get("credits", "")+"\nVegetation silhouettes, flowers and gentle wind: original artist design."
    result["redistribution_approved"] = False
    write_json(output / "city.json", result)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=ROOT / "config/vegetation_profile.json")
    args = parser.parse_args()
    try:
        report = run(args.city, args.output, args.profile)
        print(f"Vegetation: {len(report['trees'])} trees / {report['triangles']} triangles; "
              f"{report['new_placements']} new clearance-checked tree wells; collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
