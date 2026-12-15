"""Explicit additive relief for verified shared low-rise templates; never select a city."""
import argparse
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np

from tools.building_templates import generate
from tools.city_elevation import accessor, embedded_buffers, load_scene, node_offsets
from tools.city_package import asset_path, digest, validate
from tools.reconstruct import export_gltf, gltf_document, read_json, write_json
from tools.scenery_materials import audit


def scene_geometry(path):
    """Compare actual indexed triangles, including node translations, not just bounds."""
    return indexed_geometry(*load_scene(path))


def indexed_geometry(gltf, buffers):
    offsets = node_offsets(gltf)
    geometry = {}
    for index, node in enumerate(gltf["nodes"]):
        if "mesh" not in node:
            continue
        for surface, primitive in enumerate(gltf["meshes"][node["mesh"]]["primitives"]):
            if primitive.get("mode", 4) != 4 or "indices" not in primitive:
                raise ValueError("Relief requires indexed shared triangle geometry.")
            points = accessor(gltf, buffers, primitive["attributes"]["POSITION"])+offsets[index]
            indices = accessor(gltf, buffers, primitive["indices"]).ravel()
            key = (node["name"], surface)
            if key in geometry:
                raise ValueError("Ambiguous shared mesh identity.")
            geometry[key] = points[indices]
    return geometry


def verified_lowrise(city_path, entry, building, old):
    """Regenerate the opening catalog and check it against the installed shell."""
    variant = dict(generator="lowrise", roof=old["roof"], layout=old["layout"],
                   palette=old["palette_name"])
    if any("kind" in d for d in old.get("facade_details", [])):
        variant["facade_detail"] = "framed"
    b = copy.deepcopy(building)
    points = np.asarray(b["footprint"], dtype=float)
    if not np.allclose(points[:, 1], points[0, 1]):
        raise ValueError("Relief requires an upright rigid-support building.")
    for p in b["footprint"]:
        p[1] = 0
    plain, baseline = generate(b, variant, old["front_edge"])
    if baseline["openings"] != old["openings"] or baseline["palette"] != old["palette"]:
        raise ValueError("Template openings/palette changed; manual review required.")
    expected_scene = gltf_document(plain, batch_prefixes={r+"_": r for r in baseline["palette"]})
    expected = indexed_geometry(expected_scene, embedded_buffers(expected_scene))
    actual = scene_geometry(asset_path(city_path, entry["scene"]))
    if (expected.keys() != actual.keys() or any(
            expected[k].shape != actual[k].shape or
            not np.allclose(expected[k], actual[k], atol=.001, rtol=0) for k in expected)):
        raise ValueError("Existing geometry differs from the shared template; preserve it for review.")
    return b, variant, plain, baseline


def relief_for(city_path, entry, building):
    report_path = (Path(entry["scene"]).parent / "design.json").as_posix()
    city = read_json(city_path)
    if report_path not in city["files"] or not entry["scene"].startswith("templates/"):
        raise ValueError("Not an inspectable shared low-rise template.")
    old = read_json(asset_path(city_path, report_path))
    if old.get("generator") != "lowrise":
        raise ValueError("Not a shared low-rise design.")
    if any("kind" in d for d in old.get("facade_details", [])):
        raise ValueError("Template already contains architectural relief.")
    b, variant, plain, _ = verified_lowrise(city_path, entry, building, old)
    decorated, report = generate(b, {**variant, "facade_detail": "framed"}, old["front_edge"])
    # Surface names change as relief is interleaved; subtract exact geometry/material payloads.
    def key(surface):
        return json.dumps(surface[1:], separators=(",", ":"))
    remaining = Counter(key(s) for s in plain)
    relief = []
    for surface in decorated:
        k = key(surface)
        if remaining[k]:
            remaining[k] -= 1
        else:
            relief.append(surface)
    if any(remaining.values()) or not relief:
        raise ValueError("Detail generation must be strictly additive.")
    return relief, [d for d in report["facade_details"] if "kind" in d]


def relief_asset_name(building_id):
    return hashlib.sha256(building_id.encode()).hexdigest()[:20]+".gltf"


def build(city_path, output):
    city_path, output = Path(city_path), Path(output)
    original = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Choose a new and separate relief package.")
    if original.get("facade_relief"):
        raise ValueError("Relief already applied; preserve existing placements.")
    data = read_json(asset_path(city_path, original["map"]))
    lookup = {b["id"]: b for b in data["buildings"]}
    additions, skipped = [], []
    for entry in sorted(original["visual_overrides"], key=lambda e: e.get("building_id", "")):
        identity = entry.get("building_id")
        try:
            if identity not in lookup:
                raise ValueError("No associated source building.")
            surfaces, details = relief_for(city_path, entry, lookup[identity])
        except (ValueError, KeyError) as error:
            skipped.append(dict(building_id=identity, reason=str(error)))
            continue
        triangles = sum(len(face)-2 for _, face, _, _ in surfaces)
        if sum(a["triangles"] for a in additions)+triangles > 20000:
            skipped.append(dict(building_id=identity, reason="Finite 20,000-triangle relief budget exhausted."))
            continue
        additions.append(dict(building_id=identity, entry=entry, surfaces=surfaces,
                              details=details, triangles=triangles))
    if not additions:
        raise ValueError("No verified undecorated shared low-rise templates; existing assets preserved.")
    city = copy.deepcopy(original)
    folder = "facade_relief/"+digest(city_path)[:16]
    output.mkdir(parents=True)
    for relative in original["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    attribution = folder+"/ATTRIBUTION.md"
    (output / folder).mkdir(parents=True)
    (output / attribution).write_text(
        "Original shared inferred facade relief. Not observed reconstruction; no access, "
        "interiors, collision or lighting added. Existing architecture retained.\n", encoding="utf-8")
    records = []
    for addition in additions:
        identity = addition["building_id"]
        scene = folder+"/"+relief_asset_name(identity)
        export_gltf(addition["surfaces"], output / scene, batch_prefixes={"trim_": "trim"})
        translation = addition["entry"].get("translation", [0, 0, 0])
        city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=attribution,
                                                        translation=copy.deepcopy(translation)))
        points = np.asarray([p for _, face, _, _ in addition["surfaces"] for p in face])+translation
        records.append(dict(building_id=identity, anchor_id=identity+"/facade/framed",
                            scene=scene, kit_version=1, basis="artist_inferred",
                            support=dict(basis="verified existing rigid template transform",
                                         translation=translation),
                            bounds_min=points.min(axis=0).tolist(), bounds_max=points.max(axis=0).tolist(),
                            triangles=addition["triangles"], details=addition["details"]))
    report = dict(schema_version=1, kind="ADDITIVE_LOWRISE_FACADE_RELIEF",
                  source_city_sha256=digest(city_path), placements=records, skipped=skipped,
                  collision_changed=False, map_changed=False, inherited_assets_preserved=True,
                  network_used=False, automatic_pipeline_adapter="review_required_existing_templates_only")
    report_path = folder+"/report.json"
    write_json(output / report_path, report)
    for path in (output / folder).iterdir():
        city["files"][folder+"/"+path.name] = digest(path)
    city["facade_relief"] = report_path
    write_json(output / "city.json", city)
    validate(output / "city.json")
    # Default whole-scene coverage, preserving all pinned inherited assignments.
    coverage = audit(output / "city.json", inherited_scenes=set(original["files"]))
    coverage_path = folder+"/scenery_finish.json"
    write_json(output / coverage_path, coverage)
    city["files"][coverage_path] = digest(output / coverage_path)
    city["scenery_finish"] = coverage_path
    write_json(output / "city.json", city)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--all-eligible-lowrise", action="store_true", required=True,
                        help="Explicitly approve inferred additive trim on verified low-rise templates.")
    args = parser.parse_args()
    report = build(args.city, args.output)
    print("Added facade relief:", len(report["placements"]), "buildings;", len(report["skipped"]), "preserved/skipped")


if __name__ == "__main__":
    main()
