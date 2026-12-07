"""Source-pinned retrofit of covered roads and overhead spans in an inherited city."""
import argparse
from pathlib import Path, PurePosixPath
import tempfile

import numpy as np

from tools.building_passages import BATCHES, MIN_HEADROOM_M, apply
from tools.city_coverage import publish
from tools.city_elevation import accessor, load_scene
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.reconstruct import export_gltf, read_json, write_json
from tools.scenery_materials import audit, rebase_scene_paths
from tools.terrain_foundations import passage_foundation


def entries(plan, source_hash):
    if (plan.get("schema_version") != 1 or plan.get("source_city_sha256") != source_hash
            or not isinstance(plan.get("passages"), dict) or not 1 <= len(plan["passages"]) <= 8):
        raise ValueError("Expected a fresh source-pinned plan for one to eight building passages.")
    for row in plan["passages"].values():
        if (not isinstance(row, dict) or row.get("mode") not in ("split_blockout", "mapped_span")
                or not isinstance(row.get("building_id"), str)
                or not isinstance(row.get("basis"), str) or not row["basis"].strip()):
            raise ValueError("Passage entries need a building ID, mode and evidence basis.")
        ranges = {"clearance_m": (MIN_HEADROOM_M, 12), "span_height_m": (2, 8)}
        if row["mode"] == "split_blockout":
            ranges["side_margin_m"] = (.35, 5)
        for key, (low, high) in ranges.items():
            value = row.get(key)
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError("Invalid building passage dimension: "+key)
    return plan["passages"]


def inherited_passage_entries(parent, city, data, *, replay_split=False):
    """Read the archived dimensions for a single reviewed retrofit."""
    passages = data.get("building_passages", [])
    if any(row.get("mode") != "mapped_span" and row.get("basis") == "mapped_polygon_and_dimensions"
           for row in passages):
        raise ValueError("Unsupported source-derived passage mode.")
    local = [row for row in passages
             if row.get("basis") != "mapped_polygon_and_dimensions"]
    relative = city.get("building_passages")
    if not local and relative is None:
        return {}
    if (not local or not isinstance(relative, str) or relative not in city["files"] or
            any(row.get("basis") != "local_inferred_dimensions" for row in local)):
        raise ValueError("Expansion of locally modeled passages requires a reviewed retrofit.")
    report = read_json(asset_path(parent, relative))
    plan_path = report.get("plan")
    source_hash = report.get("source_city_sha256")
    if (report.get("kind") != "BUILDING_PASSAGE_RETROFIT" or report.get("schema_version") != 1 or
            report.get("placements") != local or not isinstance(report.get("replaced_meshes"), list) or
            not isinstance(source_hash, str) or not isinstance(plan_path, str) or plan_path not in city["files"]):
        raise ValueError("Inherited passage retrofit report or plan binding changed.")
    prefix = f"building_passages/{source_hash[:16]}"
    if relative != prefix+"/report.json" or plan_path != prefix+"/plan.json":
        raise ValueError("Unexpected inherited passage retrofit namespace.")
    selection = entries(read_json(asset_path(parent, plan_path)), source_hash)
    if ({row["source_feature_id"] for row in local} != selection.keys() or
            any(selection[row["source_feature_id"]]["mode"] != row.get("mode") or
                selection[row["source_feature_id"]]["building_id"] != row["building_id"] for row in local)):
        raise ValueError("Inherited passage dimensions do not cover the reviewed passages.")
    layer = (PurePosixPath(relative).parent / "connectors.gltf").as_posix()
    if sum(entry.get("scene") == layer and entry.get("translation") == [0, 0, 0]
           for entry in city.get("visual_layers", [])) != 1:
        raise ValueError("Inherited passage retrofit lost its original visual layer.")
    if any(row["mode"] == "split_blockout" for row in selection.values()):
        archive = prefix+"/source_city.json"
        if report.get("source_city", archive) != archive or city["files"].get(archive) != source_hash:
            raise ValueError("Split-blockout expansion needs the exact archived retrofit source manifest.")
        if replay_split:
            before = read_json(asset_path(parent, archive))
            verify_archived_retrofit(parent, city, before, report, prefix)
    elif report["replaced_meshes"]:
        raise ValueError("A mapped-span-only retrofit cannot replace inherited meshes.")
    return selection


def owned_foundation_node(data, building, scene, buffers):
    _, _, faces = passage_foundation(data, building)
    name = building["foundation"]["scene_mesh"]
    nodes = [node for node in scene["nodes"] if node["name"] == name and "mesh" in node]
    if (len(nodes) != 1 or set(nodes[0]) - {"name", "mesh", "extras"} or
            sum(node.get("mesh") == nodes[0]["mesh"] for node in scene["nodes"]) != 1):
        raise ValueError("The passage foundation mesh is missing, shared or transformed.")
    primitives = scene["meshes"][nodes[0]["mesh"]]["primitives"]
    if len(primitives) != 1 or primitives[0].get("mode", 4) != 4:
        raise ValueError("Unexpected passage foundation primitive layout.")
    primitive = primitives[0]
    positions = accessor(scene, buffers, primitive["attributes"]["POSITION"])
    indices = accessor(scene, buffers, primitive["indices"]).ravel()
    expected_positions = np.asarray([point for _, face, _, _ in faces for point in face], dtype=np.float32)
    expected_indices = (np.arange(len(faces))[:, None]*4 + np.array([0, 1, 2, 0, 2, 3])).ravel()
    if not np.array_equal(positions, expected_positions) or not np.array_equal(indices, expected_indices):
        raise ValueError("The passage foundation mesh does not match the building's generated foundation.")
    return nodes[0]


def revision(source, city, plan, *, source_manifest_sha256=None):
    selection = entries(plan, source_manifest_sha256 or digest(source))
    source_layout = "sources/source_layout.geojson"
    if source_layout not in city["files"]:
        raise ValueError("Building passages require the hashed normalized source layout.")
    data = read_json(asset_path(source, city["map"]))
    scene_path = asset_path(source, city["scene"])
    if scene_path.suffix != ".gltf":
        raise ValueError("Building passage migration needs the original generated blockout glTF.")
    scene, buffers = load_scene(scene_path)
    if not scene.get("asset", {}).get("generator", "").startswith("Open Corners"):
        raise ValueError("Unknown scene owner; cannot replace inherited building blockouts.")
    locked = {r.get("building_id") for r in city["visual_overrides"]}
    if city.get("frontage"):
        frontage = read_json(asset_path(source, city["frontage"]))
        locked.update(r["building_id"] for r in frontage["placements"])
    if city.get("pipeline"):
        pipeline = read_json(asset_path(source, city["pipeline"]))
        if pipeline.get("choices"):
            choices = read_json(asset_path(source, pipeline["choices"]))
            locked.update(row["id"] for row in choices.get("buildings", []) if row.get("reservation"))
    result, replacements, geometry = apply(data, read_json(asset_path(source, source_layout)), selection, locked)
    if not geometry:
        raise ValueError("All requested building passages are already applied.")
    names = set()
    claimed = {name for row in city["visual_overrides"] for name in row["original_visual_names"]}
    buildings = {row["id"]: row for row in data["buildings"]}
    for identity, prefixes in replacements.items():
        matches = [node for node in scene["nodes"] if "mesh" in node and node["name"].startswith(prefixes)]
        if (not any(n["name"].startswith(prefixes[0]) for n in matches)
                or not any(n["name"].startswith(prefixes[1]) for n in matches)
                or any(n["name"] in claimed or n["name"].startswith(prefixes[2]) for n in matches)):
            raise ValueError("Legacy building meshes or foundations are protected or incomplete.")
        building = buildings[identity]
        if building.get("foundation"):
            node = owned_foundation_node(data, building, scene, buffers)
            if node["name"] in claimed:
                raise ValueError("The passage foundation mesh is protected by a reviewed visual override.")
            matches.append(node)
        for node in matches:
            names.add(node["name"])
            del node["mesh"]
    return result, scene, geometry, sorted(names)


def build(source, plan_path, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    original = validate(source)
    if output.exists() or output.is_relative_to(source.parent) or source.parent.is_relative_to(output):
        raise ValueError("Choose a new separate building passage output.")
    plan = read_json(plan_path)
    data, scene, geometry, removed = revision(source, original, plan)
    source_hash = digest(source)
    prefix = "building_passages/"+source_hash[:16]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".passages-", dir=output.parent) as temp:
        staged = Path(temp)/"city"
        manifest = copy_package(source, staged)
        city = read_json(manifest)
        folder = staged/prefix
        folder.mkdir(parents=True)
        credit = prefix+"/ATTRIBUTION.md"
        (staged/credit).write_text("Building passages based on attributed source map features. "
            "Connector dimensions, shell and finish are inferred; no survey, imagery textures, "
            "public access or interiors are represented.\n", encoding="utf-8")
        result = dict(city, map=prefix+"/map.json", scene=prefix+"/blockout.gltf",
                      building_passages=prefix+"/report.json", redistribution_approved=False)
        write_json(staged/result["map"], data)
        write_json(staged/result["scene"], scene)
        write_json(folder/"plan.json", plan)
        archive = folder/"source_city.json"
        archive.write_bytes(source.read_bytes())
        if digest(archive) != source_hash:
            raise ValueError("The passage retrofit source changed during the build.")
        placements = [r for r in data["building_passages"] if r["source_feature_id"] in plan["passages"]]
        report = dict(schema_version=1, kind="BUILDING_PASSAGE_RETROFIT", source_city_sha256=source_hash,
                      source_city=prefix+"/source_city.json", plan=prefix+"/plan.json",
                      placements=placements, replaced_meshes=removed)
        write_json(staged/result["building_passages"], report)
        layer = prefix+"/connectors.gltf"
        export_gltf(geometry, staged/layer, batch_prefixes=BATCHES)
        rebase_scene_paths(staged, city, result, prefix+"/inherited_materials.json")
        result["visual_layers"] = [*city.get("visual_layers", []),
                                   dict(scene=layer, attribution=credit, translation=[0, 0, 0])]
        for path in folder.iterdir():
            result["files"][path.relative_to(staged).as_posix()] = digest(path)
        write_json(manifest, result)
        finish = prefix+"/scenery_finish.json"
        inherited_scenes = set(original["files"]) | {result["scene"]}
        write_json(staged/finish, audit(manifest, inherited_scenes=inherited_scenes, preserve_inherited=True))
        result["files"][finish] = digest(staged/finish)
        result["scenery_finish"] = finish
        write_json(manifest, result)
        publish(manifest, prefix+"/coverage")
        staged.rename(output)
    return report


def verify_preservation(source, candidate, original, city):
    """Replay the bounded source change and compare the active scene and data."""
    report = read_json(asset_path(candidate, city["building_passages"]))
    plan = read_json(asset_path(candidate, report["plan"]))
    data, scene, geometry, removed = revision(source, original, plan)
    source_hash = digest(source)
    if "source_city" in report:
        archive = f"building_passages/{source_hash[:16]}/source_city.json"
        if report["source_city"] != archive or city["files"].get(archive) != source_hash:
            raise ValueError("Passage retrofit did not archive the exact source manifest.")
    if (report["source_city_sha256"] != source_hash or removed != report["replaced_meshes"]
            or read_json(asset_path(candidate, city["map"])) != data
            or read_json(asset_path(candidate, city["scene"])) != scene):
        raise ValueError("Candidate changes exceed the planned road and overhead geometry.")
    layers = city.get("visual_layers", [])[len(original.get("visual_layers", [])):]
    if len(layers) != 1 or layers[0].get("translation") != [0, 0, 0]:
        raise ValueError("Expected exactly one new passage visual layer.")
    verify_connector_geometry(candidate, layers[0]["scene"], geometry)


def verify_connector_geometry(candidate, layer, geometry):
    with tempfile.TemporaryDirectory(prefix="passage_replay_") as temp:
        expected = Path(temp)/"connectors.gltf"
        export_gltf(geometry, expected, batch_prefixes=BATCHES)
        if digest(expected) != digest(asset_path(candidate, layer)):
            raise ValueError("Passage visuals differ from the source-pinned geometry.")


def verify_archived_retrofit(parent, city, before, report, prefix):
    """Check the original retrofit in place, even if later layers were added."""
    if not before["files"].items() <= city["files"].items():
        raise ValueError("Passage retrofit lost original source assets.")
    archived_map, archived_scene, layer = (prefix+suffix for suffix in
                                           ("/map.json", "/blockout.gltf", "/connectors.gltf"))
    if any(path not in city["files"] for path in (archived_map, archived_scene, layer)):
        raise ValueError("Passage retrofit lost original generated assets.")
    plan = read_json(asset_path(parent, report["plan"]))
    replayed, scene, geometry, removed = revision(
        parent, before, plan, source_manifest_sha256=report["source_city_sha256"])
    requested = [row for row in replayed["building_passages"] if row["source_feature_id"] in plan["passages"]]
    if (removed != report["replaced_meshes"] or requested != report["placements"] or
            replayed != read_json(asset_path(parent, archived_map)) or
            scene != read_json(asset_path(parent, archived_scene))):
        raise ValueError("The inherited passage retrofit no longer replays from its original source.")
    if sum(entry.get("scene") == layer and entry.get("translation") == [0, 0, 0]
           for entry in city.get("visual_layers", [])) != 1:
        raise ValueError("The original passage layer is missing, duplicated or moved.")
    verify_connector_geometry(parent, layer, geometry)


def recover_source_archive(parent, source, output):
    """Publish a copy with the exact legacy source manifest and no geometry changes."""
    parent, source, output = (Path(path).resolve() for path in (parent, source, output))
    if output.exists() or any(output.is_relative_to(path.parent) or path.parent.is_relative_to(output)
                              for path in (parent, source)):
        raise ValueError("Choose a new archive recovery output separate from both input packages.")
    city, before = validate(parent), validate(source)
    parent_hash, source_hash = digest(parent), digest(source)
    prefix = f"building_passages/{source_hash[:16]}"
    relative, archive = prefix+"/report.json", prefix+"/source_city.json"
    if city.get("building_passages") != relative or relative not in city["files"]:
        raise ValueError("Source manifest does not match the inherited passage retrofit.")
    report = read_json(asset_path(parent, relative))
    if (report.get("kind") != "BUILDING_PASSAGE_RETROFIT" or report.get("schema_version") != 1 or
            report.get("source_city_sha256") != source_hash or report.get("plan") != prefix+"/plan.json" or
            report["plan"] not in city["files"] or report.get("source_city", archive) != archive):
        raise ValueError("Source manifest does not match the inherited passage retrofit.")
    if archive in city["files"]:
        raise ValueError("The passage retrofit already has a source archive.")
    verify_archived_retrofit(parent, city, before, report, prefix)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".passage-archive-", dir=output.parent) as folder:
        staged = Path(folder)/"package"
        candidate = copy_package(parent, staged)
        target = staged/archive
        target.write_bytes(source.read_bytes())
        result = dict(city, files=dict(city["files"], **{archive: source_hash}))
        write_json(candidate, result)
        validate(candidate)
        if digest(parent) != parent_hash or digest(source) != source_hash or output.exists():
            raise ValueError("Archive recovery inputs or destination changed.")
        staged.rename(output)
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Recover an exact missing passage retrofit source manifest.")
    parser.add_argument("--city", type=Path, required=True, help="Current legacy retrofit city manifest.")
    parser.add_argument("--source", type=Path, required=True, help="Exact pre-retrofit city manifest.")
    parser.add_argument("--output", type=Path, required=True, help="New package directory.")
    args = parser.parse_args()
    recovered = recover_source_archive(args.city, args.source, args.output)
    print(f"Archived {recovered} in {args.output / 'city.json'}")
