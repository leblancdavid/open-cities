"""Freeze explicit analytic-glazing selectors and their shared shader profile."""
import re

from tools.city_glazing import named_surfaces
from tools.city_package import asset_path, material_names, validate_glazing
from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json

CAPABILITY = "analytic_glazing_preservation_v1"


def policy():
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False or
            cfg["maximum_overrides"] != 256 or cfg["maximum_surfaces"] != 4096 or
            cfg["maximum_json_bytes"] != 16777216):
        raise ValueError("Glazing preservation requires its bounded reviewed selector policy.")
    return cfg


def inventory(parent, city, data):
    cfg = policy()

    def document(relative):
        if relative not in city["files"]:
            raise ValueError("Glazing preservation requires hashed report/profile/scene dependencies.")
        path = asset_path(parent, relative)
        if path.stat().st_size > cfg["maximum_json_bytes"]:
            raise ValueError("Glazing dependency exceeds its byte budget.")
        value = read_json(path)
        if not isinstance(value, dict):
            raise ValueError("Glazing report/profile/scene must be an object.")
        return value

    if not city.get("glazing") or not city.get("presentation"):
        raise ValueError("Glazing selectors require an explicit frozen report and presentation profile.")
    report, presentation = document(city["glazing"]), document(city["presentation"])
    if (report.get("kind") != "ARTIST_DESIGNED_ANALYTIC_GLAZING" or
            not isinstance(report.get("source_manifest_sha256"), str) or
            not re.fullmatch(r"[0-9a-f]{64}", report["source_manifest_sha256"]) or
            any(report.get(key) is not False for key in
                ("collision_changed", "geometry_changed", "imagery_used", "inference_ran", "network_used"))):
        raise ValueError("Unsupported inherited glazing report/provenance contract.")
    allowed_report = {"kind", "source_manifest_sha256", "profile", "selected", "skipped", "surface_count",
                      "collision_changed", "geometry_changed", "imagery_used", "inference_ran", "network_used", "note"}
    if set(report)-allowed_report:
        raise ValueError("Unknown glazing report fields require a dedicated adapter.")
    profile = report.get("profile", {})
    if (not isinstance(profile, dict) or profile.get("schema_version") != 1 or
            set(profile)-{"schema_version", "description", "material_names", "excluded_facade_programs", "render"} or
            not material_names(profile.get("material_names")) or
            not isinstance(profile.get("excluded_facade_programs"), list) or
            any(not isinstance(v, str) or not v for v in profile["excluded_facade_programs"])):
        raise ValueError("Unsupported frozen glazing selection profile.")
    validate_glazing(profile.get("render"))
    if presentation.get("architectural_glazing") != profile["render"]:
        raise ValueError("Glazing presentation uniforms differ from the frozen report profile.")
    selected, skipped = report.get("selected"), report.get("skipped")
    if (not isinstance(selected, list) or not selected or not isinstance(skipped, list) or
            len(selected)+len(skipped) > cfg["maximum_overrides"] or type(report.get("surface_count")) is not int):
        raise ValueError("Glazing needs complete explicit selected/skipped inventories.")
    decisions = {}
    for row in selected:
        if (not isinstance(row, dict) or set(row) != {"building_id", "materials", "surfaces"} or
                not material_names(row["materials"]) or type(row["surfaces"]) is not int or row["surfaces"] < 1):
            raise ValueError("Invalid inherited glazing surface selection.")
        identity = row["building_id"]
        if not isinstance(identity, str) or identity in decisions:
            raise ValueError("Duplicate or invalid glazing building identity.")
        decisions[identity] = ("selected", row)
    for row in skipped:
        if (not isinstance(row, dict) or set(row) != {"building_id", "program"} or
                row["program"] not in profile["excluded_facade_programs"] or
                not isinstance(row["building_id"], str) or row["building_id"] in decisions):
            raise ValueError("Glazing exclusions must remain explicit and duplicate-free.")
        decisions[row["building_id"]] = ("skipped", row)
    overrides = city["visual_overrides"]
    if len(overrides) > cfg["maximum_overrides"]:
        raise ValueError("Glazing override scan budget exceeded; inherited instances cannot be dropped.")
    buildings = {row["id"] for row in data["buildings"]}
    seen, slots, surfaces, unannotated = set(), [], 0, []
    for entry in overrides:
        identity = entry.get("building_id")
        if not identity:
            if "glazing_materials" in entry:
                raise ValueError("Glazing cannot own a non-building descriptor.")
            continue
        if identity not in buildings or identity in seen:
            raise ValueError("Glazing requires unambiguous inherited building ownership.")
        seen.add(identity)
        if not entry["scene"].endswith(".gltf"):
            raise ValueError("Glazing preservation supports embedded generated glTF only.")
        scene = document(entry["scene"])
        names, count = named_surfaces(scene, profile["material_names"])
        decision = decisions.get(identity)
        if decision and decision[0] == "selected":
            row = decision[1]
            if entry.get("glazing_materials") != row["materials"] or row["materials"] != names or row["surfaces"] != count:
                raise ValueError("Inherited glazing selector/material slots or surface count changed: "+identity)
        elif decision and decision[0] == "skipped":
            if "glazing_materials" in entry:
                raise ValueError("Excluded facade program must not acquire glazing: "+identity)
            continue
        elif "glazing_materials" in entry:
            # The package descriptor is the runtime selection. Keep explicit
            # selectors outside the historical batch separate from its counts.
            if not names or entry["glazing_materials"] != names:
                raise ValueError("Glazing descriptor outside the historical batch differs from named slots: "+identity)
        else:
            unannotated.append(identity)
            continue
        slots.append(dict(building_id=identity, scene=entry["scene"], scene_sha256=city["files"][entry["scene"]],
                          descriptor_sha256=signature(entry), materials=names, surfaces=count,
                          basis="historical_report" if decision else "explicit_package_descriptor"))
        surfaces += count
    report_surfaces = sum(row["surfaces"] for row in slots if row["basis"] == "historical_report")
    if set(decisions)-seen or report_surfaces != report["surface_count"] or surfaces > cfg["maximum_surfaces"]:
        raise ValueError("Glazing report coverage/surface inventory is incomplete or exceeds its budget.")
    return dict(capability=CAPABILITY, report=city["glazing"], report_sha256=city["files"][city["glazing"]],
                presentation=city["presentation"], presentation_sha256=city["files"][city["presentation"]],
                render_sha256=signature(profile["render"]), slots=sorted(slots, key=lambda row: row["building_id"]),
                excluded_building_ids=sorted(row["building_id"] for row in skipped),
                unannotated_building_ids=sorted(unannotated), archive_scope="historical_glazing_selection_only",
                surface_count=surfaces, historical_surface_count=report_surfaces,
                scan_complete=True, geometry_changed=False, collision_changed=False,
                new_area_glazing="not_generated", reconstruction_approved=False, review_required=True)
