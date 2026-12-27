"""Build/validate portable, data-only city packages; never changes gameplay.

python -m tools.city_package build --input work/my_layout --output cities/my_city --id my_city --name "My City"
python -m tools.city_package select cities/my_city/city.json
"""
import argparse
import hashlib
import math
from pathlib import Path, PurePosixPath
import re
import shutil

from tools.reconstruct import ROOT, read_json, write_json

SCHEMA_VERSION = 1


def digest(path):
    # Historical mesh batches can be much larger than their active geometry.
    # Hash the original file in bounded chunks during every copy and recheck.
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def asset_path(manifest, relative):
    """Reject traversal, absolute paths and symlinks escaping the package."""
    if (not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative or
            any(part in ("", ".", "..") for part in relative.split("/")) or
            PurePosixPath(relative).is_absolute()):
        raise ValueError(f"Unsafe city asset path: {relative}")
    root = Path(manifest).resolve().parent
    result = (root / relative).resolve()
    if not result.is_relative_to(root) or not result.is_file():
        raise ValueError(f"Missing/escaping city asset: {relative}")
    return result


def vector(value):
    return (isinstance(value, list) and len(value) == 3 and
             all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value))


def bounded_number(value, low, high):
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and
             math.isfinite(value) and low <= value <= high)


def validate_inspection_views(views):
    if not isinstance(views, list) or len(views) > 16:
        raise ValueError("Expected at most 16 named inspection views.")
    names = set()
    for view in views:
        if (not isinstance(view, dict) or not isinstance(view.get("name"), str)
                or not 1 <= len(view["name"].strip()) <= 80 or not view["name"].isprintable()
                or not vector(view.get("position")) or not vector(view.get("target"))
                or not .1 <= math.dist(view["position"], view["target"]) <= 450
                or not bounded_number(view.get("fov"), 1, 179)
                or view["name"] in names):
            raise ValueError("Invalid or duplicate named inspection view.")
        names.add(view["name"])


def valid_foliage_wind(value):
    return (isinstance(value, dict) and set(value) == {"amplitude_m", "speed", "phase"} and
            bounded_number(value["amplitude_m"], 0, .06) and bounded_number(value["speed"], .1, 1.2) and
            bounded_number(value["phase"], 0, math.tau))


def validate_glazing(data):
    bounds = dict(reflection_strength=(0, 0.45), roughness=(0.18, 0.65), specular=(0.1, 0.65),
                  interior_band_strength=(0, 0.08), band_spacing_m=(0.25, 0.75))
    colors = ("sky_color", "horizon_color", "ground_color")
    if (not isinstance(data, dict) or data.get("schema_version") != 1 or
            set(data) != {"schema_version", *bounds, *colors}):
        raise ValueError("Invalid architectural glazing profile.")
    for key, (low, high) in bounds.items():
        value = data[key]
        if not bounded_number(value, low, high):
            raise ValueError("Architectural glazing out of bounds: "+key)
    for key in colors:
        if not vector(data[key]) or any(not 0 <= c <= 1 for c in data[key]):
            raise ValueError("Invalid architectural glazing color.")
    return data


def material_names(value):
    return (isinstance(value, list) and 0 < len(value) <= 8 and
            all(isinstance(n, str) and 0 < len(n) <= 64 for n in value) and len(set(value)) == len(value))


def validate_presentation(data):
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("Unsupported presentation profile.")
    lighting = data.get("lighting", {})
    if not isinstance(lighting, dict) or not isinstance(data.get("materials", {}), dict):
        raise ValueError("Invalid presentation lighting/materials.")
    for key, low, high in (("sun_energy", 0.1, 2), ("ambient_energy", 0, 1), ("shadow_distance_m", 30, 250)):
        if key in lighting:
            value = lighting[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError("Presentation lighting out of bounds: " + key)
    for key in ("sun_color", "ambient_color"):
        if key in lighting and (not vector(lighting[key]) or any(not 0 <= c <= 1 for c in lighting[key])):
            raise ValueError("Invalid presentation color.")
    for material in data.get("materials", {}).values():
        if not isinstance(material, dict) or material.get("kind") not in ("asphalt", "concrete", "curb"):
            raise ValueError("Invalid presentation material kind.")
        if material.get("coordinates", "world") not in ("world", "road_uv"):
            raise ValueError("Invalid presentation coordinate mode.")
        if not vector(material.get("color")) or any(not 0 <= c <= 1 for c in material["color"]):
            raise ValueError("Invalid presentation material color.")
        for key, low, high in (("variation", 0, 0.12), ("joint_spacing_m", 0.5, 4), ("joint_width_m", 0.003, 0.03)):
            value = material.get(key, {"variation": 0.04, "joint_spacing_m": 1.6, "joint_width_m": 0.012}[key])
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError("Presentation material out of bounds: " + key)
    if "paving_axis" in data:
        axis = data["paving_axis"]
        if (not isinstance(axis, list) or len(axis) != 2 or
                any(isinstance(c, bool) or not isinstance(c, (int, float)) or not -1 <= c <= 1 for c in axis) or
                math.hypot(*axis) < 0.1):
            raise ValueError("Invalid paving axis.")
    if "architectural_glazing" in data:
        validate_glazing(data["architectural_glazing"])
    if "landscape" in data:
        spec = data["landscape"]
        if (not isinstance(spec, dict) or spec.get("schema_version") != 1 or
                not isinstance(spec.get("shoreline"), str) or
                Path(spec["shoreline"]).suffix != ".png" or
                spec.get("backdrop", "basin") not in ("none", "basin")):
            raise ValueError("Invalid landscape presentation.")
        bounds = spec.get("water_bounds")
        if (not isinstance(bounds, list) or len(bounds) != 4 or
                any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                    for v in bounds) or min(bounds[2:]) <= 0):
            raise ValueError("Invalid landscape water bounds.")
    return data


def validate(manifest):
    manifest = Path(manifest)
    data = read_json(manifest)
    if (not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION or
            (data.get("units"), data.get("up"), data.get("forward")) != ("meters", "+Y", "-Z")):
        raise ValueError("Unsupported city schema/coordinate system.")
    for key in ("id", "name", "map", "scene", "attribution"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise ValueError("City requires string: " + key)
    if not isinstance(data.get("files"), dict) or not isinstance(data.get("visual_overrides"), list):
        raise ValueError("City requires files and visual_overrides.")
    for relative, expected in data["files"].items():
        path = asset_path(manifest, relative)
        if digest(path) != expected:
            raise ValueError("City asset hash mismatch: " + relative)
    for key in ("map", "scene", "attribution"):
        if data[key] not in data["files"]:
            raise ValueError("City asset has no hash: " + key)
    if Path(data["scene"]).suffix not in (".gltf", ".glb"):
        raise ValueError("City scene must be glTF/GLB.")
    map_data = read_json(asset_path(manifest, data["map"]))
    if not isinstance(map_data, dict) or not vector(map_data.get("spawn")) or not isinstance(map_data.get("provenance"), dict):
        raise ValueError("City map requires finite spawn and provenance.")
    claimed = set()
    for entry in data["visual_overrides"]:
        if not isinstance(entry, dict) or not vector(entry.get("translation")):
            raise ValueError("Visual override requires finite translation.")
        names = entry.get("original_visual_names")
        if not isinstance(names, list) or not names or any(not isinstance(n, str) or not n for n in names):
            raise ValueError("Visual override requires mesh names.")
        if claimed.intersection(names) or len(set(names)) != len(names):
            raise ValueError("Duplicate override mesh selection.")
        claimed.update(names)
        if "glazing_materials" in entry and not material_names(entry["glazing_materials"]):
            raise ValueError("Invalid glazing material selection.")
        if "surface_materials" in entry:
            from tools.surface_materials import validate_selection
            validate_selection(entry["surface_materials"])
            if set(entry["surface_materials"]).intersection(entry.get("glazing_materials", [])):
                raise ValueError("Surface materials must not replace glazing.")
        for key in ("scene", "attribution"):
            if not isinstance(entry.get(key), str) or entry[key] not in data["files"]:
                raise ValueError("Visual override requires hashed " + key)
        if Path(entry["scene"]).suffix not in (".gltf", ".glb"):
            raise ValueError("Visual override scene must be glTF/GLB.")
        if "inspection_camera" in entry:
            view = entry["inspection_camera"]
            if (not isinstance(view, dict) or not vector(view.get("position")) or not vector(view.get("target")) or
                    not isinstance(view.get("fov"), (int, float)) or not 1 <= view["fov"] <= 179):
                raise ValueError("Invalid inspection camera.")
    validate_inspection_views(data.get("inspection_views", []))
    layers = data.get("visual_layers", [])
    if not isinstance(layers, list):
        raise ValueError("visual_layers must be an array.")
    for entry in layers:
        if not isinstance(entry, dict) or not vector(entry.get("translation", [0, 0, 0])):
            raise ValueError("Visual layer requires finite translation.")
        for key in ("scene", "attribution"):
            if not isinstance(entry.get(key), str) or entry[key] not in data["files"]:
                raise ValueError("Visual layer requires hashed " + key)
        if Path(entry["scene"]).suffix not in (".gltf", ".glb"):
            raise ValueError("Visual layers must be glTF/GLB.")
        if "signal_axis" in entry and (type(entry["signal_axis"]) is not int or entry["signal_axis"] not in (0, 1)):
            raise ValueError("Visual signal axis must be integer 0 or 1.")
        if "foliage_wind" in entry and not valid_foliage_wind(entry["foliage_wind"]):
            raise ValueError("Invalid bounded foliage wind settings.")
        if "leaf_sprays" in entry and (type(entry["leaf_sprays"]) is not bool or "foliage_wind" not in entry):
            raise ValueError("Leaf-spray rendering requires explicit bounded wind ownership.")
    if "presentation" in data:
        relative = data["presentation"]
        if not isinstance(relative, str) or relative not in data["files"]:
            raise ValueError("Presentation profile must be hashed.")
        profile = validate_presentation(read_json(asset_path(manifest, relative)))
        if "landscape" in profile:
            texture = profile["landscape"]["shoreline"]
            asset_path(manifest, texture)
            if texture not in data["files"]:
                raise ValueError("Landscape shoreline requires a hashed asset.")
    if "scenery_finish" in data:
        relative = data["scenery_finish"]
        if not isinstance(relative, str) or relative not in data["files"]:
            raise ValueError("Scenery finish requires a hashed report.")
        from tools.scenery_materials import validate_report
        validate_report(read_json(asset_path(manifest, relative)), data)
    # Every external glTF dependency must be present and hashed too.
    from tools.embedded_geometry import inspection_metadata
    for relative in data["files"]:
        if Path(relative).suffix == ".gltf":
            gltf = inspection_metadata(asset_path(manifest, relative))
            for entry in gltf.get("buffers", []) + gltf.get("images", []):
                uri = entry.get("uri", "")
                if uri and not uri.startswith("data:"):
                    dependency = str(PurePosixPath(relative).parent / uri)
                    asset_path(manifest, dependency)
                    if dependency not in data["files"]:
                        raise ValueError("Unhashed glTF dependency: " + dependency)
    return data


def approved_descriptor(entry, folder):
    """The packaged, flat-map visual fields of a reviewed building approval."""
    return dict(
        building_id=entry["building_id"], scene=folder + "/building.gltf",
        attribution=folder + "/ATTRIBUTION.md",
        original_visual_names=entry["original_visual_names"],
        translation=entry["replacement_translation"],
        front_edge_world=entry["front_edge_world"],
        inspection_camera=entry["inspection_camera"],
        collision_policy="Original map collision, unchanged.",
        inferred=entry.get("approximation_inferred", []))


def build(source, output, city_id, name, overrides=()):
    """Package a map_layout export and approved visual overrides; refuse overwrite."""
    source, output = Path(source), Path(output)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", city_id) or not name.strip():
        raise ValueError("Choose a lowercase city id and nonempty display name.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty city package folder.")
    if output.resolve() == source.resolve() or source.resolve().is_relative_to(output.resolve()):
        raise ValueError("City output must not contain the source folder.")
    map_data = read_json(source / "map.json")
    if not isinstance(map_data, dict) or not vector(map_data.get("spawn")) or not isinstance(map_data.get("provenance"), dict):
        raise ValueError("City map requires finite spawn and provenance.")
    copies = {"map.json": source / "map.json", "corner.gltf": source / "corner.gltf"}
    for name_in in ("source_manifest.json", "source_layout.geojson", "source_hashes.json", "enrichment_targets.json"):
        if (source / name_in).is_file():
            copies["sources/" + name_in] = source / name_in
    if map_data.get("terrain", {}).get("status") == "applied":
        elevation_path = asset_path(source / "map.json", map_data["terrain"]["source"])
        elevation = read_json(elevation_path)
        copies["elevation/elevation.json"] = elevation_path
        for tile in elevation["provenance"].get("source_tiles", []):
            path = asset_path(elevation_path, tile["path"])
            if digest(path) != tile["sha256"]:
                raise ValueError("Cached elevation tile hash mismatch")
            copies["elevation/"+tile["path"]] = path
            copies["sources/elevation/"+tile["path"]] = path
        # Keep the source manifest's elevation path usable from its archived folder.
        copies["sources/elevation/elevation.json"] = elevation_path
        if (elevation_path.parent/"previous_support.json").is_file():
            copies["elevation/previous_support.json"] = elevation_path.parent/"previous_support.json"
            copies["sources/elevation/previous_support.json"] = elevation_path.parent/"previous_support.json"
    visual = []
    for index, manifest in enumerate(overrides):
        manifest = Path(manifest)
        entry = read_json(manifest)
        if entry.get("active_scene_replacement_approved") is not True:
            raise ValueError("Visual override requires explicit integration approval.")
        if entry["baseline_source_hashes"]["map_sha256"] != digest(source / "map.json"):
            raise ValueError("Visual override belongs to a different map.")
        if digest(manifest.parent / "building.gltf") != entry["replacement_gltf_sha256"]:
            raise ValueError("Visual override hash mismatch.")
        folder = f"buildings/{index}"
        for filename in ("building.gltf", "ATTRIBUTION.md", "building_preview.json"):
            if (manifest.parent / filename).is_file():
                copies[f"{folder}/{filename}"] = manifest.parent / filename
        copies[f"{folder}/approval.json"] = manifest
        visual.append(approved_descriptor(entry, folder))
    # Current generators emit embedded-buffer glTF. Fail before copy if dependencies
    # would otherwise be silently omitted; supplied packages may have hashed binaries.
    for relative, path in copies.items():
        if not path.is_file():
            raise ValueError("Missing source asset: " + str(path))
        if relative.endswith(".gltf"):
            gltf = read_json(path)
            for entry in gltf.get("buffers", []) + gltf.get("images", []):
                if entry.get("uri") and not entry["uri"].startswith("data:"):
                    raise ValueError("Build requires self-contained glTF; embed its buffers/images first.")
    output.mkdir(parents=True, exist_ok=True)
    for relative, path in copies.items():
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    attribution = "# " + name + "\n\n" + str(map_data.get("attribution", "")) + "\n"
    attribution += str(map_data.get("license", "")) + "\n" + str(map_data.get("license_url", "")) + "\n"
    attribution += "\nProvenance: " + str(map_data["provenance"]["kind"]) + "\n"
    attribution += "Heights, roof forms and road widths may be inferred; see map.json.\n"
    for entry in visual:
        attribution += "\n## Building visual\n\n" + (output / entry["attribution"]).read_text(encoding="utf-8") + "\n"
    (output / "ATTRIBUTION.md").write_text(attribution, encoding="utf-8")
    copies["ATTRIBUTION.md"] = output / "ATTRIBUTION.md"
    data = dict(schema_version=SCHEMA_VERSION, id=city_id, name=name,
                units="meters", up="+Y", forward="-Z", map="map.json", scene="corner.gltf",
                attribution="ATTRIBUTION.md", provenance=map_data["provenance"],
                georeference=map_data.get("georeference"), visual_overrides=visual,
                credits=str(map_data.get("attribution", "")) + (
                    " · Artist-inferred building details; see attribution." if visual else ""),
                redistribution_approved=False,
                files={relative: digest(output / relative) for relative in copies})
    write_json(output / "city.json", data)
    validate(output / "city.json")
    return data


def select(manifest, root=ROOT):
    manifest, root = Path(manifest).resolve(), Path(root).resolve()
    if not manifest.is_relative_to(root):
        raise ValueError("City must be inside the Godot project; copy it into cities/ and import.")
    validate(manifest)
    write_json(root / "city.local.json", {"city": "res://" + manifest.relative_to(root).as_posix()})


def selected_manifest(root=ROOT):
    """Offline tools share the game's local selection, falling back to the demo."""
    root = Path(root).resolve()
    selection = root / "city.local.json"
    if selection.is_file():
        settings = read_json(selection)
        if not isinstance(settings, dict):
            raise ValueError("Invalid city.local.json selection.")
        value = settings.get("city", "")
        if not isinstance(value, str) or not value.startswith("res://"):
            raise ValueError("Invalid city.local.json selection.")
        path = (root / value.removeprefix("res://")).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Selected city escapes project.")
        return path
    return root / "examples/demo_city/city.json"


def selected_asset(key, root=ROOT):
    manifest = selected_manifest(root)
    data = validate(manifest)
    return asset_path(manifest, data[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("build")
    create.add_argument("--input", type=Path, required=True)
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--id", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--override", type=Path, action="append", default=[])
    for command in ("validate", "select"):
        commands.add_parser(command).add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "build":
            build(args.input, args.output, args.id, args.name, args.override)
            print("City package built:", args.output)
        elif args.command == "select":
            select(args.manifest)
            print("Local city selected:", args.manifest)
        else:
            validate(args.manifest)
            print("City package validated:", args.manifest)
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
