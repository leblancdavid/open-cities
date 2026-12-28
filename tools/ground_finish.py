"""Surface-only ground art and terrain-preserving sidewalk alignment in a NEW city."""
import argparse
import copy
from pathlib import Path
import shutil
import tempfile

from tools.city_package import asset_path, digest, validate, validate_presentation
from tools.paving_uv import align_preserving_surface
from tools.reconstruct import ROOT, read_json, write_json
from tools.scenery_materials import rebase_scene_paths, validate_report
from tools.surface_materials import validate_selection
from tools.surface_policy import signature


def profile():
    cfg = read_json(ROOT / "config/ground_finish.json")
    if cfg.get("schema_version") != 1 or cfg.get("version") != 1:
        raise ValueError("Unsupported ground finish profile.")
    for material in cfg["materials"].values():
        validate_selection({"ground": dict(material=material, strength=cfg["strength"])})
    for color in cfg["paving_colors"].values():
        if (not isinstance(color, list) or len(color) != 3 or
                any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in color)):
            raise ValueError("Invalid inferred paving palette.")
    return cfg


def paving_context(city_path, city, street):
    candidates = [(Path(street["scene"]).parent / "design.json").as_posix()]
    previous = city.get("rendering_repairs", {}).get("paving_uv")
    if previous:
        candidates.append((Path(previous).parent / "design.json").as_posix())
    for relative in candidates:
        if relative not in city["files"]:
            continue
        report = read_json(asset_path(city_path, relative))
        if report.get("paving_chart_map") in city["files"]:
            data = read_json(asset_path(city_path, report["paving_chart_map"]))
            return data, [r["id"] for r in data["roads"] if not r.get("is_bridge")], report
        if report.get("decorated_road_ids"):
            return read_json(asset_path(city_path, city["map"])), report["decorated_road_ids"], report
    data = read_json(asset_path(city_path, city["map"]))
    return data, [r["id"] for r in data["roads"] if not r.get("is_bridge")], {}


def apply_materials(coverage, cfg, eligible):
    """Update only the eligible assignment rows and their corresponding audit entries."""
    changes = []
    updated = {}
    for row in coverage["assignments"]:
        target = cfg["materials"].get(row["material_name"])
        if row["scene"] not in eligible or target is None or row["selection"]["material"] == target:
            continue
        old = copy.deepcopy(row["selection"])
        row["selection"] = dict(material=target, strength=cfg["strength"])
        row["definition_sha256"] = signature(row["selection"])
        row["basis"] = "explicit_ground_finish_policy_v1"
        key = (row["scope"], row["scene"], row["mesh"], row["surface"])
        updated[key] = target
        changes.append(dict(scope=row["scope"], scene=row["scene"], mesh=row["mesh"],
                            previous=old, selected=row["selection"]))
    for row in coverage["coverage"]:
        key = (row["scope"], row["scene"], row["mesh"], row["surface"])
        if key in updated:
            row["texture"] = updated[key]
            row["ground_finish_revision"] = 1
    return changes


def build(city_path, output, retrofit=False, inherited_scenes=None):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Ground finish output must be new and separate.")
    if not city.get("scenery_finish"):
        raise ValueError("Ground finish requires the shared scenery material coverage stage first.")
    cfg = profile()
    inherited_scenes = set(city["files"]) if inherited_scenes is None else set(inherited_scenes)
    coverage = read_json(asset_path(city_path, city["scenery_finish"]))
    eligible = {r["scene"] for r in coverage["assignments"] if retrofit or r["scene"] not in inherited_scenes}
    # A first raw/map build has no inherited reviewed material plan. Its base
    # geometry may receive the declared ground finish without retemplating it.
    if not inherited_scenes:
        eligible.update(r["scene"] for r in coverage["assignments"])
    folder = "ground_finish/"+digest(city_path)[:16]
    with tempfile.TemporaryDirectory(prefix="ground_finish_") as temporary:
        candidate = Path(temporary) / "candidate"
        candidate.mkdir()
        for relative in city["files"]:
            target = candidate / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_path(city_path, relative), target)
        result = copy.deepcopy(city)
        streets = [e for e in result["visual_overrides"] if
                   any(n == "mapped_roads" or n.startswith("road_") for n in e["original_visual_names"])]
        paving = None
        paving_inputs = None
        if len(streets) > 1:
            raise ValueError("Ambiguous street replacement; review its paving ownership.")
        if streets and streets[0]["scene"] in eligible:
            street = streets[0]
            if street.get("translation", [0, 0, 0]) != [0, 0, 0]:
                raise ValueError("Paving recharting requires an untranslated street batch.")
            data, road_ids, design = paving_context(city_path, city, street)
            chart_map = design.get("paving_chart_map")
            if chart_map not in city["files"]:
                chart_map = city["map"]
            paving_inputs = dict(scene=street["scene"], map=city["map"], chart_map=chart_map,
                                 road_ids=road_ids, hashes={path: city["files"][path]
                                                           for path in (street["scene"], city["map"], chart_map)})
            scene_path = folder+"/streets.gltf"
            paving = align_preserving_surface(asset_path(city_path, street["scene"]), candidate / scene_path,
                data, road_ids, cfg["junction_margin_m"], cfg["maximum_edge_m"], cfg["triangle_budget"])
            eligible.add(scene_path)
            street["scene"] = scene_path
            write_json(candidate / folder / "design.json", dict(design, paving_uv=folder+"/paving_uv.json"))
            write_json(candidate / folder / "paving_uv.json", paving)
            result["rendering_repairs"] = dict(result.get("rendering_repairs", {}), paving_uv=folder+"/paving_uv.json")
            if city.get("presentation"):
                presentation = read_json(asset_path(city_path, city["presentation"]))
                for role, color in cfg["paving_colors"].items():
                    if role in presentation.get("materials", {}):
                        presentation["materials"][role]["color"] = color
                        presentation["materials"][role]["variation"] = cfg["paving_variation"]
                if "sidewalk" in presentation.get("materials", {}):
                    presentation["materials"]["sidewalk"]["coordinates"] = "road_uv"
                validate_presentation(presentation)
                write_json(candidate / folder / "presentation.json", presentation)
                result["presentation"] = folder+"/presentation.json"
        # Reattach all the existing assignments to the derived street scene,
        # keeping other materials and all original report bytes intact.
        rebase_scene_paths(candidate, city, result, folder+"/coverage.json")
        coverage = read_json(candidate / result["scenery_finish"])
        changes = apply_materials(coverage, cfg, eligible)
        coverage["source_manifest_sha256"] = digest(city_path)
        validate_report(coverage, result)
        write_json(candidate / result["scenery_finish"], coverage)
        report = dict(schema_version=1, kind="INFERRED_GROUND_FINISH_V1", profile=cfg, changed_surfaces=changes,
                      paving=paving, terrain_preserved=True, collision_changed=False, source_files_preserved=True,
                      network_used=False, imagery_used=False, source_manifest_sha256=digest(city_path),
                      note="Material art and piecewise-surface-preserving paving UVs; no land-use or access inference.")
        if paving_inputs is not None:
            report["paving_inputs"] = paving_inputs
        else:
            source_coverage = city["scenery_finish"]
            report["source_coverage"] = dict(path=source_coverage, sha256=city["files"][source_coverage])
        write_json(candidate / folder / "report.json", report)
        for path in (candidate / folder).iterdir():
            if path.is_file():
                result["files"][folder+"/"+path.name] = digest(path)
        result["ground_finish"] = folder+"/report.json"
        write_json(candidate / "city.json", result)
        validate(candidate / "city.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(candidate, output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--retrofit", action="store_true")
    args = parser.parse_args()
    report = build(args.city, args.output, args.retrofit)
    print("Ground finishes:", len(report["changed_surfaces"]), "surfaces; paving:", bool(report["paving"]))


if __name__ == "__main__":
    main()
