"""Continue lettering and the static layers whose complete lineage it proves."""
import copy
import json
from pathlib import PurePosixPath
import re

import numpy as np

from tools.city_elevation import embedded_buffers, migrated_scene_name
from tools.city_facade_relief import indexed_geometry
from tools.city_package import digest, vector
from tools.city_typography import FONT_NAME, FONT_PATH, LICENSE_PATH, lettering_updates
from tools.city_wayfinding import street_label
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.reconstruct import ROOT, read_json

FIELD = "typography"
FIELDS = {FIELD, "building_details", "wayfinding"}
CAPABILITY = "inherited_lettering_expansion_v1"
ROLES = {"wayfinding": "Wayfinding_letter", "intersections": "Traffic_letter",
         "building_details": "Detail_0_89_0_84_0_69"}
OWNER_KINDS = {"wayfinding": "ORIGINAL_VECTOR_WAYFINDING",
               "intersections": "SOURCE_LINKED_OR_EXPLICITLY_INFERRED_INTERSECTION_VISUALS",
               "building_details": "ARTIST_INFERRED_ADDITIVE_BUILDING_DETAILS"}
REPORT = "typography/report.json"
ATTRIBUTION = "typography/ATTRIBUTION.md"


def capture_view(job, document, entry, sign, detail):
    role = job["role"]
    points = indexed_geometry(document, embedded_buffers(document))[(role, 0)]
    faces = points.reshape(-1, 3, 3)
    if detail:
        center = (np.asarray(detail["bounds_min"])+detail["bounds_max"])/2
        face = faces[np.argmin(np.linalg.norm(faces.mean(axis=1)-center, axis=1))]
    else:
        center = (points.min(axis=0)+points.max(axis=0))/2
        face = faces[0]
    normal = np.cross(face[1]-face[0], face[2]-face[0])
    if sign:
        tangent = (sign["blades"][0] if sign["kind"] == "street_names" else sign)["tangent"]
        normal = np.asarray([tangent[1], 0, -tangent[0]])
        center[1] = 3.12 if sign["kind"] == "street_names" else sign["height_m"]
    normal = normal/np.linalg.norm(normal)
    target = center+entry["translation"]
    return dict(name="typography_"+signature(job["target"])[:16], fov=52,
                target=target.tolist(), position=(target+normal*2.7+[0, .25, 0]).tolist())


def check_wayfinding(item, entry, roads, buildings):
    x, z = item["position"]
    if entry["translation"] != [x, item["base_y"], z]:
        raise ValueError("Wayfinding moved away from the original sign position.")
    if item["kind"] == "street_names":
        for blade in item["blades"]:
            name = roads[blade["road_id"]]["properties"].get("name")
            if (blade["source_name"] != name or blade["label_basis"] != ("mapped_name" if name else "artist_authored") or
                    (name and blade["label"] != street_label(name))):
                raise ValueError("Wayfinding lost its stable source street-name binding.")
    elif item["kind"] != "wall_marker" or item["building_id"] not in buildings:
        raise ValueError("Wayfinding lost its stable source building binding.")


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Lettering needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        result = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return result

    if city.get(FIELD) != REPORT:
        raise ValueError("Building details and wayfinding need their complete lettering-only lineage for expansion.")
    report = read_json(pinned(REPORT))
    source = report.get("source_manifest_sha256")
    if (not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{64}", source) or
            report.get("kind") != "REAL_FONT_LETTERING_ONLY_UPDATE" or report.get("font") != FONT_NAME or
            report.get("font_sha256") != digest(FONT_PATH) or report.get("font_license") != "SIL-OFL-1.1" or
            any(report.get(key) is not False for key in ("sign_boards_changed", "sign_positions_changed",
                "collision_changed", "source_map_changed", "imagery_used", "network_used", "inference_ran")) or
            pinned("typography/OFL.txt").read_bytes() != LICENSE_PATH.read_bytes()):
        raise ValueError("Unsupported lettering producer or bundled font evidence.")
    pinned(ATTRIBUTION)
    jobs = report["jobs"]
    if (not isinstance(jobs, list) or not 1 <= len(jobs) <= limits["maximum_jobs"] or
            any(job["target"] != f"typography/asset_{index}.gltf" or
                not isinstance(job["source"], str) or "/" not in job["source"] or
                ROLES.get(job["source"].split("/", 1)[0]) != job["role"] or
                any(type(job[k]) is not int or not 0 < job[k] <= limits["maximum_triangles"]
                    for k in ("old_triangles", "new_triangles"))
                for index, job in enumerate(jobs)) or len({job["source"] for job in jobs}) != len(jobs) or
            sum(job["new_triangles"] for job in jobs) > limits["maximum_triangles"]):
        raise ValueError("Lettering needs a bounded complete job inventory.")
    staged = {key for key in ROLES if city.get(key) == f"typography/{key}_report.json"}
    if (set(job["source"].split("/", 1)[0] for job in jobs) != staged or
            any(city.get(key) and key not in staged for key in FIELDS-{FIELD})):
        raise ValueError("An active wayfinding or building detail batch is outside the lettering lineage.")
    expected_files = {REPORT, ATTRIBUTION, "typography/OFL.txt",
                      *(f"typography/{key}_report.json" for key in staged), *(job["target"] for job in jobs)}
    if {path for path in city["files"] if path.startswith("typography/")} != expected_files:
        raise ValueError("Lettering report does not account for its entire archived batch.")

    archive_city, archive_data = city, data
    if city.get("terrain_migration"):
        from tools.map_terrain_migration_archive import inventory as migration_inventory
        migration = migration_inventory(parent, city, data)
        baseline_path = next(path for path in migration["files"] if PurePosixPath(path).name == "baseline_city.json")
        archive_city = read_json(pinned(baseline_path))
        archive_data = read_json(pinned(archive_city["map"]))
        if any(archive_city.get(key) != city.get(key) for key in {*staged, FIELD}):
            raise ValueError("Lettering reports disagree with the archived terrain migration baseline.")
    old_city = copy.deepcopy(archive_city)
    for field in ROLES:
        old_city.pop(field, None)
    old_layers, bindings = [], []
    buildings, roads = ({row["id"]: row for row in data[key]} for key in ("buildings", "roads"))
    old_buildings = {row["id"]: row for row in archive_data["buildings"]}
    old_overrides = {row.get("building_id"): row for row in archive_city["visual_overrides"]}
    overrides = {row.get("building_id"): row for row in city["visual_overrides"]}
    coverage = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))["coverage"]
    archived_reports = {}
    for field in sorted(staged):
        old_city[field] = field+"/report.json"
        old = read_json(pinned(old_city[field]))
        archived_reports[field] = old
        if (old["kind"] != OWNER_KINDS[field] or old.get("inference_ran", False) is not False or
                any(old.get(key) is not False for key in ("collision_changed", "network_used", "imagery_used"))):
            raise ValueError("Lettering needs the unchanged static source reports.")
    detail_rows = archived_reports.get("building_details", {}).get("buildings", [])
    signs = {row["scene"]: row for row in archived_reports.get("wayfinding", {}).get("instances", [])}
    host_ids = {row["building_id"] for row in detail_rows} | {row["building_id"] for row in signs.values()
                                                           if row["kind"] == "wall_marker"}
    for identity in sorted(host_ids):
        host, old_host = overrides[identity], old_overrides[identity]
        if (host["scene"] != old_host["scene"] or host.get("translation") != old_host.get("translation") or
                any(buildings[identity][key] != old_buildings[identity][key] for key in ("footprint", "height_m"))):
            raise ValueError("Lettering or details lost the archived host building and rigid transform.")
        pinned(host["scene"], scene=True)
    for row in detail_rows:
        design = (PurePosixPath(overrides[row["building_id"]]["scene"]).parent/"design.json").as_posix()
        pinned(design)
        if row["source_report_sha256"] != evidence[design]:
            raise ValueError("Archived detail source shell design hash changed.")

    targets, active_scenes = {}, set()
    for job in jobs:
        source, target = job["source"], job["target"]
        pinned(source, scene=True)
        targets[target] = read_json(pinned(target, scene=True))
        earlier, = [row for row in archive_city.get("visual_layers", []) if row["scene"] == target]
        path = target
        if archive_city is not city:
            path = (PurePosixPath(baseline_path).parent/migrated_scene_name(earlier)).as_posix()
            pinned(path, scene=True)
            if evidence[path] != evidence[target]:
                raise ValueError("Lettering terrain successor is not a byte-identical copy.")
        entry, = [row for row in city.get("visual_layers", []) if row["scene"] == path]
        if (entry != dict(earlier, scene=path) or entry["attribution"] != ATTRIBUTION or
                not vector(entry.get("translation"))):
            raise ValueError("Active lettering transform or credit changed.")
        active_scenes.add(path)
        old_layers.append(dict(earlier, scene=source))
        if source in signs:
            check_wayfinding(signs[source], entry, roads, buildings)
        clean, = [row for row in coverage if row["scene"] == path and row["mesh"] == job["role"]]
        if clean["status"] != "intentional_clean" or clean["material_name"] != job["role"]:
            raise ValueError("Active lettering lost its intentionally clean material role.")
        bindings.append(dict(scene=path, source=source, target=target, role=job["role"], triangles=job["new_triangles"],
                             descriptor_sha256=signature(entry), material=clean))
    if (set(signs) != {j["source"] for j in jobs if j["role"] == ROLES["wayfinding"]} or
            {row["scene"] for row in city.get("visual_layers", []) if row.get("attribution") == ATTRIBUTION} != active_scenes or
            any(row["scene"] in {j["source"] for j in jobs} | active_scenes
                for row in city["visual_overrides"]+[
                    row for row in city.get("visual_layers", []) if row.get("attribution") != ATTRIBUTION])):
        raise ValueError("Active lettering does not account for its full sign and detail batch.")
    old_city["visual_layers"] = old_layers
    _, expected, labels, reports = lettering_updates(parent, old_city, archive_data)
    if (labels != report["labels"] or len(expected) != len(jobs) or set(reports) != staged or
            any(job.pop("gltf") != targets[job["target"]] for job in expected) or expected != jobs):
        raise ValueError("Lettering or protected non-letter geometry differs from the archived inputs and bundled font.")
    for field, value in reports.items():
        if json.loads(json.dumps(dict(value, font=FONT_NAME))) != read_json(pinned(city[field])):
            raise ValueError("Updated lettering owner report differs from its original: "+field)

    # Give each owner a close-up before filling the rest of the bounded budget.
    owners = {}
    for binding in bindings:
        owners.setdefault(binding["role"], []).append(binding)
    ordered = sorted(bindings, key=lambda binding: (owners[binding["role"]].index(binding), binding["target"]))
    labels = [detail for row in reports.get("building_details", {}).get("buildings", [])
              for detail in row["details"] if detail["kind"] == "generic_entrance_label"]
    layers = {entry["scene"]: entry for entry in city.get("visual_layers", [])}
    views = [capture_view(binding, targets[binding["target"]], layers[binding["scene"]], signs.get(binding["source"]),
                          labels[0] if binding["role"] == ROLES["building_details"] else None)
             for binding in ordered[:limits["capture_budget"]]]
    return dict(capability=CAPABILITY, report=REPORT, evidence=evidence, bindings=bindings,
                capture_views=views, uncaptured_assets=len(bindings)-len(views), historical_verification_reused=False)
