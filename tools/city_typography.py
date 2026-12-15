"""Update only lettering meshes in a NEW city; retain sign boards/positions and all scenery."""
import argparse
import copy
from pathlib import Path
import shutil

import numpy as np

from tools.city_building_details import detail_geometry
from tools.city_finish import gltf_triangles
from tools.city_intersections import fixture_geometry
from tools.city_package import asset_path, digest, validate
from tools.city_wayfinding import signage_geometry
from tools.gltf_mesh import set_mesh_faces
from tools.reconstruct import ROOT, read_json, write_json
from tools.sign_lettering import FONT_PATH

FONT_NAME = "Barlow Semi Condensed SemiBold"
LICENSE_PATH = ROOT/"assets/fonts/OFL.txt"


def triangles(surfaces, prefix):
    result = []
    for name, points, _, _ in surfaces:
        if name.startswith(prefix):
            result.extend([[points[0], points[i], points[i+1]] for i in range(1, len(points)-1)])
    return result


def available_board_widths(scene, item):
    role = "Wayfinding_street" if item["kind"] == "street_names" else "Wayfinding_marker"
    points = np.asarray(gltf_triangles(scene, role)).reshape(-1, 3)
    boards = [(b["label"], b["tangent"], 3.04+i*.42, .37) for i, b in enumerate(item["blades"])] \
        if item["kind"] == "street_names" else [
            (item["label"], item["tangent"], item["height_m"], item.get("panel_height_m", .37))]
    result = {}
    for label, tangent, y, height in boards:
        selected = points[np.abs(points[:, 1]-y) <= height/2+.002]
        if len(selected) < 3:
            raise ValueError("Cannot find existing sign-board bounds.")
        projected = selected[:, [0, 2]] @ np.asarray(tangent)
        result[label] = float(np.ptp(projected))-.14
        if result[label] <= 0:
            raise ValueError("Existing sign board has no room for lettering.")
    return result


def lettering_updates(manifest_path, city, data):
    """Calculate the existing lettering-only edits entirely in memory."""
    jobs, labels, reports = [], [], {}
    result = copy.deepcopy(city)

    def patch_letters(relative, role, faces):
        if not faces:
            raise ValueError("No replacement lettering for "+relative)
        gltf = read_json(asset_path(manifest_path, relative))
        if sum(n.get("name") == role for n in gltf["nodes"]) != 1:
            raise ValueError("Lettering requires a unique named mesh role: "+role)
        old_count = len(gltf_triangles(asset_path(manifest_path, relative), role))
        set_mesh_faces(gltf, role, faces)
        target = f"typography/asset_{len(jobs)}.gltf"
        jobs.append(dict(source=relative, target=target, role=role, gltf=gltf,
                         old_triangles=old_count, new_triangles=len(faces)))
        layers = [e for e in result.get("visual_layers", []) if e["scene"] == relative]
        if len(layers) != 1:
            raise ValueError("Expected exactly one active sign/detail layer: "+relative)
        layers[0]["scene"] = target
        # Every replacement references the bundled license via this new credit.
        layers[0]["attribution"] = "typography/ATTRIBUTION.md"
        return target, len(faces)-old_count

    if city.get("wayfinding"):
        report = read_json(asset_path(manifest_path, city["wayfinding"]))
        for item in report["instances"]:
            relative = item["scene"]
            widths = available_board_widths(asset_path(manifest_path, relative), item)
            faces = triangles(signage_geometry(item, report["profile"], widths), "letter_")
            item["scene"], delta = patch_letters(relative, "Wayfinding_letter", faces)
            report["triangles"] += delta
            labels.extend(widths)
        if report["triangles"] > report["profile"]["triangle_budget"]:
            raise ValueError("Updated wayfinding exceeds its existing triangle budget.")
        report["lettering"] = FONT_NAME+" real font outlines, fitted within unchanged boards."
        reports["wayfinding"] = report

    if city.get("intersections"):
        report = read_json(asset_path(manifest_path, city["intersections"]))
        changed = False
        for junction in report["junctions"]:
            for item in junction["fixtures"]:
                if item["kind"] != "stop":
                    continue
                faces = triangles(fixture_geometry(item, report["profile"]), "letter_")
                item["scene"], delta = patch_letters(item["scene"], "Traffic_letter", faces)
                report["fixture_triangles"] += delta
                labels.append("STOP")
                changed = True
        if changed:
            if report["fixture_triangles"] > report["profile"]["triangle_budget"]:
                raise ValueError("Updated controls exceed their existing triangle budget.")
            reports["intersections"] = report

    if city.get("building_details"):
        report = read_json(asset_path(manifest_path, city["building_details"]))
        buildings = {b["id"]: b for b in data["buildings"]}
        faces = []
        for item in report["buildings"]:
            if not any(d["kind"] == "generic_entrance_label" for d in item["details"]):
                continue
            entry = next(e for e in city["visual_overrides"] if e.get("building_id") == item["building_id"])
            relative = (Path(entry["scene"]).parent/"design.json").as_posix()
            design = read_json(asset_path(manifest_path, relative))
            building = copy.deepcopy(buildings[item["building_id"]])
            building["properties"]["building:levels"] = str(design["levels"])
            # Existing retail backing is retained, not resized. Fit the actual font
            # inside it without distorting letter proportions.
            maximum = None
            backing = next((d for d in item["details"] if d["kind"] == "entrance_label_backing"), None)
            if backing:
                ring = np.asarray(building["footprint"])[:, [0, 2]]
                side = design["config"]["front_edge"]
                tangent = ring[(side+1) % len(ring)]-ring[side]
                tangent /= np.linalg.norm(tangent)
                maximum = float(np.ptp(np.asarray(backing["footprint"]) @ tangent))-.06
            surfaces, details = detail_geometry(building, design, label_maximum_width=maximum)
            faces.extend(triangles(surfaces, "lettering_"))
            new_label = next(d for d in details if d["kind"] == "generic_entrance_label")
            item["details"] = [new_label if d["kind"] == "generic_entrance_label" else d
                               for d in item["details"]]
            labels.append({"heritage_shopfront": "MARKET", "framed_office": "OFFICES",
                           "warm_residential": "RESIDENCES"}[design["style"]])
        if faces:
            old_scene = next(e["scene"] for e in city["visual_layers"]
                             if e["scene"].endswith("building_details/details.gltf"))
            _, delta = patch_letters(old_scene, "Detail_0_89_0_84_0_69", faces)
            report["added_triangles"] += delta
            if report["added_triangles"] > 30000:
                raise ValueError("Updated building kit exceeds its existing triangle budget.")
            reports["building_details"] = report

    if not jobs:
        raise ValueError("No supported existing lettering layers to update.")
    return result, jobs, labels, reports


def run(manifest_path, output):
    manifest_path, output = Path(manifest_path), Path(output)
    city = validate(manifest_path)
    source = manifest_path.resolve().parent
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new/empty typography output; existing cities are never overwritten.")
    if source.is_relative_to(output.resolve()) or output.resolve().is_relative_to(source):
        raise ValueError("Typography output must be separate from source.")
    if city.get("typography"):
        raise ValueError("Typography update already applied.")
    data = read_json(asset_path(manifest_path, city["map"]))
    result, jobs, labels, reports = lettering_updates(manifest_path, city, data)
    output.mkdir(parents=True, exist_ok=True)
    for relative in city["files"]:
        target = output/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(manifest_path, relative), target)
    folder = output/"typography"
    folder.mkdir()
    for job in jobs:
        write_json(output/job["target"], job.pop("gltf"))
    for key, report in reports.items():
        relative = f"typography/{key}_report.json"
        report["font"] = FONT_NAME
        write_json(output/relative, report)
        result[key] = relative
    shutil.copyfile(LICENSE_PATH, folder/"OFL.txt")
    summary = dict(kind="REAL_FONT_LETTERING_ONLY_UPDATE", source_manifest_sha256=digest(manifest_path),
                   font=FONT_NAME, font_sha256=digest(FONT_PATH), font_license="SIL-OFL-1.1",
                   jobs=jobs, labels=labels, sign_boards_changed=False, sign_positions_changed=False,
                   collision_changed=False, source_map_changed=False, imagery_used=False,
                   network_used=False, inference_ran=False)
    write_json(folder/"report.json", summary)
    (folder/"ATTRIBUTION.md").write_text(
        "# Sign typography update\n\n"+data.get("attribution", "")+
        "\n\nLettering: Barlow Semi Condensed SemiBold. Copyright 2017 The Barlow Project Authors "
        "(https://github.com/jpt/barlow). SIL Open Font License 1.1; see OFL.txt. Real font "
        "outlines are converted offline into capped meshes, with proportional spacing. "
        "Only letter meshes change. Existing sign wording, boards, placement, building detail, "
        "scenery, traffic signals and collision are retained. Original private-package "
        "attribution/redistribution restrictions remain.\n", encoding="utf-8")
    for path in folder.iterdir():
        result["files"]["typography/"+path.name] = digest(path)
    result["typography"] = "typography/report.json"
    result["credits"] = city.get("credits", "")+"\nTypography: Barlow by The Barlow Project Authors, SIL OFL 1.1."
    result["name"] = city["name"].split(" / ")[0]+" / readable typography"
    write_json(output/"city.json", result)
    validate(output/"city.json")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run(args.city, args.output)
        print(f"Typography: {len(result['jobs'])} assets / {len(result['labels'])} labels; boards and collision unchanged.")
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
