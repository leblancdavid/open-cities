"""Reviewed-lot parked cars and a varied replacement for static scenery trees."""
import argparse
import copy
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import json

import numpy as np
from shapely.geometry import box, mapping, shape
from shapely.ops import unary_union

from tools.city_package import asset_path, digest, validate
from tools.city_scenery import KINDS, constraints, scenery_geometry
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.visual_primitives import box_faces, ellipsoid_faces


PAINTS = ["#667d89", "#a75a49", "#d8d3c6", "#567665", "#b19b69", "#515a69"]
TREE_PALETTES = [[.24, .37, .22], [.32, .43, .25], [.28, .40, .31]]
TREE_FORMS = [([1.4, 1.45, 1.3], 3.4), ([.95, 1.95, .9], 3.7), ([1.55, 1.2, 1.35], 3.1)]


def park_tree_geometry(position, form):
    """Shared static park tree; position is the trunk's ground contact."""
    x, y, z = position
    radii, height = TREE_FORMS[form]
    bark = box_faces([x, y+1.3, z], [.22, 2.6, .22])
    leaves = list(ellipsoid_faces([x, y+height, z], radii, 10, 6))
    if form == 2:
        leaves.extend(ellipsoid_faces([x, y+height+1, z], [.95, .9, .85], 10, 5))
    return [("bark_", face, [.28, .22, .15], True) for face in bark] + [
        (f"leaf{form}_", face, TREE_PALETTES[form], True) for face in leaves]


def canonicalize_glb(path):
    """Godot may leave alignment padding uninitialized; zero only unreferenced bytes."""
    path = Path(path)
    blob = bytearray(path.read_bytes())
    if len(blob) < 20 or struct.unpack_from("<III", blob) != (0x46546C67, 2, len(blob)):
        raise ValueError("Invalid parked-car GLB.")
    json_size, json_kind = struct.unpack_from("<II", blob, 12)
    if json_kind != 0x4E4F534A:
        raise ValueError("Parked-car GLB requires a JSON chunk.")
    document = json.loads(blob[20:20+json_size])
    offset = 20+json_size
    if offset == len(blob):  # Valid geometry-free synthetic fixture.
        return
    size, kind = struct.unpack_from("<II", blob, offset)
    if kind != 0x004E4942 or offset+8+size != len(blob):
        raise ValueError("Expected one embedded parked-car binary chunk.")
    used = np.zeros(size, dtype=bool)
    for view in document.get("bufferViews", []):
        start, count = view.get("byteOffset", 0), view["byteLength"]
        if view.get("buffer", 0) != 0 or start < 0 or count < 0 or start+count > size:
            raise ValueError("Invalid parked-car buffer view.")
        used[start:start+count] = True
    binary = np.frombuffer(blob, dtype=np.uint8, count=size, offset=offset+8)
    binary[~used] = 0
    path.write_bytes(blob)


def parking_slots(items, allowed, max_cars=18):
    """Use pairs of existing stripes, never infer curb parking or driveway access."""
    if type(max_cars) is not int or not 1 <= max_cars <= 32:
        raise ValueError("Parked-car budget must be between 1 and 32.")
    vehicles, occupied = [], unary_union([])
    for item in items:
        if item["kind"] != "parking":
            continue
        area = shape(item["geometry"])
        inset = area.buffer(-1)
        if inset.is_empty:
            continue
        x0, z0, x1, z1 = inset.bounds
        lot_count = 0
        for column, x in enumerate(np.arange(x0+2.6, x1-2.6, 2.6)):
            for row, z in enumerate(np.arange(z0, z1-5, 16)):
                # Sparse deterministic occupancy, with unoccupied stalls retained.
                if (column+row) % 3 == 1 or lot_count >= 4 or len(vehicles) >= max_cars:
                    continue
                stall = box(x, z, x+2.6, z+5)
                footprint = box(x+.22, z+.35, x+2.38, z+4.65)
                if (not inset.covers(stall) or not allowed.covers(footprint) or
                        occupied.intersects(footprint.buffer(.35))):
                    continue
                index = len(vehicles)
                vehicles.append(dict(candidate_id=item["id"], position=[float(x+1.3), .495, float(z+2.5)],
                                     yaw_deg=180 if index % 3 == 0 else 0,
                                     paint=PAINTS[index % len(PAINTS)],
                                     scale=[.96, 1.0, 1.04][index % 3],
                                     footprint=list(footprint.exterior.coords)[:-1],
                                     stall=mapping(stall), placement="artist_inferred"))
                occupied = occupied.union(footprint)
                lot_count += 1
    return vehicles


def varied_trees(items, inherited, allowed):
    """Jitter inherited anchors; check whole crowns against their approved areas."""
    lookup = {item["id"]: item for item in items}
    trees, surfaces, occupied = [], [], unary_union([])
    for index, previous in enumerate(inherited):
        item = lookup.get(previous["candidate_id"])
        if not item or item["kind"] not in ("park", "woodland"):
            raise ValueError("Scenery tree has no approved park/woodland footprint.")
        area = shape(item["geometry"]).intersection(allowed)
        radii, height = TREE_FORMS[index % 3]
        seed = hashlib.sha256(f"{item['id']}:{index}".encode()).digest()
        dx, dz = (seed[0]/255-.5)*3.2, (seed[1]/255-.5)*3.2
        ox, oz = previous["position"]
        for x, z in ((ox+dx, oz+dz), (ox+dx*.4, oz+dz*.4), (ox, oz)):
            envelope = box(x-radii[0]-.08, z-radii[2]-.08,
                           x+radii[0]+.08, z+radii[2]+.08)
            if area.covers(envelope) and not occupied.intersects(envelope.buffer(1)):
                break
        else:
            # Never loosen a clearance to retain an inherited count.
            continue
        occupied = occupied.union(envelope)
        tree = dict(candidate_id=item["id"], position=[x, z], silhouette=["round", "columnar", "layered"][index % 3],
                    footprint=list(envelope.exterior.coords)[:-1], radii=radii, crown_center_y=height,
                    palette=index % 3, placement="artist_inferred")
        trees.append(tree)
        for prefix, face, color, inferred in park_tree_geometry((x, 0, z), index % 3):
            surfaces.append((prefix+str(len(surfaces)), face, color, inferred))
    return surfaces, trees


def build(city_path, output, godot, max_cars=18, *, portable_materials=False):
    city_path, output, godot = Path(city_path), Path(output), Path(godot)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Occupancy output must be new and separate.")
    if city.get("occupancy") or not city.get("scenery"):
        raise ValueError("Occupancy requires an unoccupied reviewed-scenery package.")
    if not godot.is_file():
        raise ValueError("Provide the installed Godot console executable.")
    scenery = read_json(asset_path(city_path, city["scenery"]))
    layers = [entry for entry in city["visual_layers"] if entry["scene"] == "scenery/scenery.gltf"]
    if len(layers) != 1:
        raise ValueError("Expected one original reviewed scenery layer.")
    data = read_json(asset_path(city_path, city["map"]))
    # We replace these trees, so only non-scenery inherited props are obstacles.
    base = copy.deepcopy(city)
    base.pop("scenery")
    allowed = constraints(city_path, base, data)["allowed"]
    vehicles = parking_slots(scenery["selections"], allowed, max_cars)
    if not vehicles:
        raise ValueError("No safe striped parking stalls; no cars forced into gaps.")
    original_surfaces, _ = scenery_geometry(scenery["selections"])
    surfaces = [s for s in original_surfaces if not s[0].startswith(("bark_", "leaf_"))]
    foliage, trees = varied_trees(scenery["selections"], scenery["trees"], allowed)
    surfaces.extend(foliage)
    triangles = sum(len(s[1])-2 for s in surfaces)
    if triangles > 40000:
        raise ValueError("Replacement scenery exceeds its 40,000 triangle budget.")
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    folder = output / "occupancy"
    folder.mkdir()
    write_json(folder / "vehicles.json", dict(vehicles=vehicles))
    args = [str(godot.resolve()), "--headless", "--quit-after", "120", "--path", str(ROOT),
            "--script", "res://tools/export_parked_cars.gd", "--",
            "--plan="+str((folder / "vehicles.json").resolve()), "--output="+str((folder / "cars.glb").resolve())]
    if portable_materials:
        args.append("--portable-materials")
    result = subprocess.run(args,
                             capture_output=True, text=True, timeout=120)
    if result.returncode or not (folder / "cars.glb").is_file() or "PARKED_CARS_EXPORTED" not in result.stdout:
        raise ValueError("Parked-car export failed:\n"+result.stdout+result.stderr)
    canonicalize_glb(folder / "cars.glb")
    (folder / "export.log").write_text(result.stdout+result.stderr, encoding="utf-8")
    export_gltf(surfaces, folder / "scenery.gltf", batch_prefixes={
        **{role+"_": "Scenery_"+role for role in (*KINDS, "marking", "bark")},
        **{f"leaf{i}_": f"Scenery_leaf{i}" for i in range(3)}})
    scenery = copy.deepcopy(scenery)
    scenery.update(trees=trees, triangles=triangles)
    write_json(folder / "scenery_report.json", scenery)
    report = dict(kind="INFERRED_PARKED_CARS_AND_PARK_TREES", source_city_sha256=digest(city_path),
                  vehicles=vehicles, trees=trees, scenery_triangles=triangles,
                  collision_changed=False, source_map_changed=False, network_used=False,
                  access_verified=False, vehicles_drivable=False,
                  policy="Visual-only parked cars in existing approved stripes. No road parking or inferred driveway access.")
    write_json(folder / "report.json", report)
    (folder / "ATTRIBUTION.md").write_text(
        "# Parked cars and park trees\n\nOriginal Open Corners compact-car visual, exported offline from "
        "game/car_visual.gd. Original procedural trees. Positions, colours and occupancy are artist-inferred, "
        "not observed vehicles or species. Inherited mapped-scenery attribution applies.\n"
        "No collision, traffic AI, public-access claim or verified driveways.\n", encoding="utf-8")
    city = copy.deepcopy(city)
    for path in folder.iterdir():
        city["files"]["occupancy/"+path.name] = digest(path)
    for entry in city["visual_layers"]:
        if entry["scene"] == "scenery/scenery.gltf":
            entry.update(scene="occupancy/scenery.gltf", attribution="occupancy/ATTRIBUTION.md")
    city["visual_layers"].append(dict(scene="occupancy/cars.glb", attribution="occupancy/ATTRIBUTION.md"))
    city["scenery"] = "occupancy/scenery_report.json"
    city["occupancy"] = "occupancy/report.json"
    city["name"] += " / parked cars & varied park trees"
    city["credits"] += "\nOriginal parked compact cars and inferred park planting."
    write_json(output / "city.json", city)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--godot", required=True, type=Path)
    parser.add_argument("--max-cars", type=int, default=18)
    parser.add_argument("--portable-materials", action="store_true",
                        help="Export base car materials for the shared scenery-material coverage pass.")
    args = parser.parse_args()
    report = build(args.city, args.output, args.godot, args.max_cars, portable_materials=args.portable_materials)
    print(f"Occupancy preview: {len(report['vehicles'])} parked cars, {len(report['trees'])} varied trees.")


if __name__ == "__main__":
    main()
