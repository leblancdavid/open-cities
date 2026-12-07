"""Visual-only flat roof shells from explicit mapped dimensions; no invented supports."""
import argparse
import copy
from pathlib import Path
import re
import tempfile

import numpy as np
from shapely.geometry import Polygon, shape
from shapely.ops import transform, unary_union

from tools.building_templates import classify
from tools.city_coverage import publish
from tools.city_finish import existing_prop_footprints, gltf_triangles
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import projection
from tools.city_urban_surfaces import ground_faces
from tools.map_expansion import features, source_evidence, source_paths
from tools.map_generator import signature
from tools.map_layout import open_structure_review
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit
from tools.visual_primitives import box_faces


FIELD = "mapped_open_roofs"
NODE = "OpenRoof_membrane"
CAPABILITY = "mapped_flat_open_roof_visuals_v1"
POLICY = read_json(ROOT/"config/open_roofs.json")
RECIPE = POLICY["recipe"]
SUPPORT = RECIPE["support"]
MAX_NEW = POLICY["maximum_new_roofs"]
MAX_SCAN = POLICY["maximum_scanned_sources"]
MAX_TRIANGLES = POLICY["maximum_cumulative_triangles"]


class RoofReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped, deferred):
        super().__init__(reason)
        self.counts, self.skipped, self.deferred = counts, skipped, deferred


def metric(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+(?:\.\d+)?(?:\s*m)?", value.strip()):
        raise ValueError("Explicit metric height and min_height are required; levels and defaults are not dimensions.")
    return float(value.strip().removesuffix("m").strip())


def shell(feature, project, surface):
    tags, geometry = feature["properties"], feature["geometry"]
    if (classify(tags)[0] != "roof_only" or tags.get("roof:shape") != "flat" or
            any(tags.get(key) not in (None, "no", "0", 0) for key in ("bridge", "tunnel", "layer"))):
        raise ValueError("Mapped flat open roof at grade only; complex shapes and grade separation need review.")
    if geometry["type"] != "Polygon" or len(geometry["coordinates"]) != 1:
        raise ValueError("One rectangular roof polygon without holes is required.")
    area = transform(project, shape(geometry))
    points = np.asarray(area.exterior.coords[:-1], dtype=float)
    if (not area.is_valid or len(points) != 4 or
            not RECIPE["minimum_area_m2"] <= area.area <= RECIPE["maximum_area_m2"]):
        raise ValueError("Roof footprint is outside the four-corner area limits.")
    a, b, c, d = points
    u, v = b-a, d-a
    width, depth = np.linalg.norm(u), np.linalg.norm(v)
    if (min(width, depth) < 1 or max(width, depth) > RECIPE["maximum_span_m"] or
            abs(np.dot(u, v)) > width*depth*1e-6 or not np.allclose(c, b+d-a, atol=1e-6, rtol=0)):
        raise ValueError("Only bounded rectangular roof footprints are supported.")
    low, high = metric(tags.get("min_height")), metric(tags.get("height"))
    if not (1.8 <= low < high <= RECIPE["maximum_height_m"] and high-low <= RECIPE["maximum_thickness_m"]):
        raise ValueError("Mapped roof clearance/thickness is outside the supported limits.")
    support = surface.qualify(area, SUPPORT)
    # Source heights are above ground; the local highest support is an explicit inference.
    ground = support["maximum_elevation_m"]
    center = (a+c)/2
    origin = np.array([center[0], ground+(low+high)/2, center[1]])
    axis_u, axis_v = u/width, v/depth
    parts = []
    for face in box_faces([0, 0, 0], [width, high-low, depth]):
        transformed = [[origin[0]+x*axis_u[0]+z*axis_v[0], origin[1]+y,
                        origin[2]+x*axis_u[1]+z*axis_v[1]] for x, y, z in face]
        # A mirrored local X/Z basis reverses the winding.
        if np.linalg.det(np.array([axis_u, axis_v])) < 0:
            transformed.reverse()
        parts.append((NODE, transformed, RECIPE["color"], True))
    vertices = np.asarray([point for _, face, _, _ in parts for point in face])
    row = dict(source_feature_id=feature["id"], anchor_id=feature["id"]+"/flat-roof/v1",
               kit="mapped_flat_open_roof", kit_version=1, recipe_sha256=signature(RECIPE),
               source_evidence_sha256=source_evidence(feature),
               geometry=dict(type="Polygon", coordinates=[[list(p) for p in area.exterior.coords]]),
               footprint=[list(p) for p in area.exterior.coords],
               bounds_min=vertices.min(axis=0).tolist(), bounds_max=vertices.max(axis=0).tolist(),
               mapped_height_m=high, mapped_min_height_m=low, support=support,
               basis="mapped_flat_roof_dimensions_with_inferred_palette_and_highest_local_ground_reference",
               supports_verified=False, access_verified=False, collision_changed=False)
    return row, parts, area


def triangles(parts, origin):
    return np.asarray([tri for _, face, _, _ in parts
                       for tri in ([face[:3], [face[0], face[2], face[3]]])])-origin


def review_views(report):
    result = []
    for index, row in enumerate(report["placements"][report["retained_roofs"]:]):
        low, high = np.array(row["bounds_min"]), np.array(row["bounds_max"])
        target = (low+high)/2
        span = max(8, high[0]-low[0], high[2]-low[2])
        result.append(dict(name=f"open_roof_{index}", target=target.tolist(),
                           position=(target+[span, span*.65, span]).tolist(), fov=60))
    return result


def roof_report(city_path, city):
    """Read the bounded immutable producer report, not a new placement decision."""
    relative = city.get(FIELD)
    if not relative:
        return {}
    if relative not in city["files"]:
        raise ValueError("Existing open-roof report must be present and hashed.")
    path = asset_path(city_path, relative)
    if path.stat().st_size > 16*1024*1024:
        raise ValueError("Existing open-roof report exceeds its byte budget.")
    prior = read_json(path)
    rows = prior.get("placements") if isinstance(prior, dict) else None
    if (not isinstance(rows, list) or not rows or len(rows)*12 > MAX_TRIANGLES or
            any(not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key]
                                                    for key in ("source_feature_id", "scene")) for row in rows) or
            prior.get("kind") != "MAPPED_FLAT_OPEN_ROOF_VISUALS" or prior.get("schema_version") != 1 or
            prior.get("capability") != CAPABILITY or prior.get("triangles") != len(rows)*12 or
            any(prior.get(key) is not False for key in ("collision_changed", "access_verified", "supports_verified")) or
            prior.get("review_required") is not True):
        raise ValueError("Existing open-roof state requires migration review.")
    return prior


def retained_roofs(city_path, city, data, source, *, surface=None, prior=None):
    """Replay the shared roof contract without changing assets, rows or support."""
    prior = roof_report(city_path, city) if prior is None else prior
    retained = copy.deepcopy(prior.get("placements", []))
    if not retained:
        return [], set()
    terrain = data.get("terrain", {})
    from tools.terrain_elevation import settings
    if (terrain.get("status") != "applied" or terrain.get("capability") != settings()["capability"] or
            data.get("water") or data.get("bridge_rails")):
        raise ValueError("Inherited open-roof support needs unconstrained at-grade DEM terrain.")
    surface = TriangleSurface(ground_faces(city_path, city)) if surface is None else surface
    project = projection(data["georeference"]["origin_lon_lat"])
    layers = {row["scene"]: row for row in city.get("visual_layers", [])}
    omissions = {row["id"] for row in data.get("skipped", []) if row == open_structure_review(row["id"])}
    built = {row["source_feature_id"] for row in data["buildings"]}
    seen, owned = set(), set()
    for row in retained:
        identity, scene = row["source_feature_id"], row["scene"]
        if (identity in seen or scene in owned or identity not in source or scene not in layers or
                identity not in omissions or identity in built):
            raise ValueError("Inherited open-roof inventory lost its unique source/layer/omission binding.")
        try:
            expected, parts, _ = shell(source[identity], project, surface)
        except ValueError as error:
            raise ValueError("Inherited open-roof evidence/support requires review: "+str(error)) from error
        origin = np.array(expected["bounds_min"])
        descriptor = dict(scene=scene, attribution=(Path(scene).parent/"ATTRIBUTION.md").as_posix(),
                          translation=origin.tolist())
        if (row != dict(expected, scene=scene, scene_sha256=city["files"][scene]) or layers[scene] != descriptor or
                sum(layer["scene"] == scene for layer in city.get("visual_layers", [])) != 1):
            raise ValueError("Inherited open-roof evidence, recipe or support changed; retain and review, never regenerate.")
        actual = np.asarray(gltf_triangles(asset_path(city_path, scene), NODE))
        if actual.shape != (12, 3, 3) or not np.allclose(actual, triangles(parts, origin), atol=1e-5, rtol=0):
            raise ValueError("Inherited open-roof shell geometry changed.")
        seen.add(identity)
        owned.add(scene)
    if prior.get("source_layout_sha256") not in city["files"].values():
        raise ValueError("Inherited open-roof producer source archive is no longer hashed.")
    return retained, owned


def assess(source, identities, data, surface, obstacles, *, used=0, retained_count=0, triangle_limit=None):
    """One bounded placement pass shared by ordinary finish and expansion."""
    project = projection(data["georeference"]["origin_lon_lat"])
    identities = sorted(identities)
    omissions = {row["id"] for row in data.get("skipped", []) if row == open_structure_review(row["id"])}
    built = {row["source_feature_id"] for row in data["buildings"]}
    areas = {key: transform(project, shape(value["geometry"])) for key, value in source.items()
             if classify(value["properties"])[0] == "roof_only" and
             value["geometry"]["type"] in ("Polygon", "MultiPolygon")}
    placements, geometry, skipped, deferred = [], [], [], []
    triangle_limit = MAX_TRIANGLES if triangle_limit is None else min(MAX_TRIANGLES, triangle_limit)
    for identity in identities[:MAX_SCAN]:
        if len(placements) >= MAX_NEW or used+12 > triangle_limit:
            deferred.append(dict(source_feature_id=identity,
                                 reason="Per-pass or cumulative roof budget reached; rerun this candidate or review capacity."))
            continue
        try:
            if identity not in omissions or identity in built:
                raise ValueError("Existing building/legacy roof blockout or missing source omission must be retained.")
            row, parts, area = shell(source[identity], project, surface)
            if obstacles.intersects(area.buffer(.25)) or any(
                    key != identity and area.buffer(.25).intersects(other) for key, other in areas.items()):
                raise ValueError("Roof envelope conflicts with inherited objects or another mapped open structure.")
        except ValueError as error:
            skipped.append(dict(source_feature_id=identity, reason=str(error)))
            continue
        placements.append(row)
        geometry.append(parts)
        used += 12
    counts = dict(candidate_count=len(identities), retained_roofs=retained_count, added_roofs=len(placements),
                  scanned_count=min(len(identities), MAX_SCAN), unscanned_count=max(0, len(identities)-MAX_SCAN),
                  deferred_count=len(deferred), scan_complete=len(identities) <= MAX_SCAN and not deferred,
                  source_discovery_complete=True,
                  next_source_feature_id=identities[MAX_SCAN] if len(identities) > MAX_SCAN else None)
    return placements, geometry, skipped, deferred, counts


def write_shells(root, city, prefix, placements, geometry):
    """Export the shared kit in local coordinates, preserving all inherited files."""
    folder = root/prefix
    folder.mkdir(parents=True)
    credit = prefix+"/ATTRIBUTION.md"
    (root/credit).write_text("Mapped flat roof outlines and dimensions; inferred palette and ground reference. "
        "Visual shells only, no supports, collision, access or photographic reconstruction.\n", encoding="utf-8")
    for row, parts in zip(placements, geometry):
        scene = prefix+"/"+signature(row["anchor_id"])[:16]+".gltf"
        origin = np.array(row["bounds_min"])
        local = [(name, (np.asarray(face)-origin).tolist(), color, inferred)
                 for name, face, color, inferred in parts]
        export_gltf(local, root/scene)
        row.update(scene=scene, scene_sha256=digest(root/scene))
        city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=origin.tolist()))
    for path in folder.iterdir():
        city["files"][path.relative_to(root).as_posix()] = digest(path)


def build(city_path, output):
    capability = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if capability["status"] != "available_with_review_limits" or capability["automatic_selection"] is not False:
        raise ValueError("Open-roof visuals require their declared review-limited capability.")
    city_path, output = map(lambda p: Path(p).resolve(), (city_path, output))
    city = validate(city_path)
    source_hash = digest(city_path)
    inherited_files = dict(city["files"])
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate open-roof output.")
    data = read_json(asset_path(city_path, city["map"]))
    undiscovered = dict(candidate_count=0, retained_roofs=0, added_roofs=0, scanned_count=0,
                        unscanned_count=0, deferred_count=0, scan_complete=False, source_discovery_complete=False)
    try:
        layout, _ = source_paths(city)
        source = features(read_json(asset_path(city_path, layout)))
    except ValueError as error:
        raise RoofReviewRequired("Open-roof candidate discovery requires valid hashed source archives: "+str(error),
                                 undiscovered, [], []) from error
    candidates = {key: value for key, value in source.items() if classify(value["properties"])[0] == "roof_only"}
    prior = roof_report(city_path, city)
    retained = copy.deepcopy(prior.get("placements", []))
    counts = dict(candidate_count=len(candidates)-len(retained), retained_roofs=len(retained), added_roofs=0,
                  scanned_count=0, unscanned_count=0, deferred_count=0,
                  scan_complete=False, source_discovery_complete=True)
    skipped, deferred = [], []
    if not candidates and not retained:
        counts["scan_complete"] = True
        raise RoofReviewRequired("No mapped open structures in the archived sources.", counts, [], [])
    terrain = data.get("terrain", {})
    from tools.terrain_elevation import settings
    if (terrain.get("status") != "applied" or terrain.get("capability") != settings()["capability"] or
            data.get("water") or data.get("bridge_rails")):
        skipped = [dict(source_feature_id=key, reason="Unconstrained applied DEM support is required.")
                   for key in sorted(candidates)]
        raise RoofReviewRequired("Open roofs require supported at-grade DEM terrain.", counts, skipped, [])
    try:
        surface = TriangleSurface(ground_faces(city_path, city))
    except ValueError as error:
        skipped = [dict(source_feature_id=key, reason=str(error)) for key in sorted(candidates)]
        raise RoofReviewRequired("Open roofs require inspectable exported ground.", counts, skipped, []) from error
    layers = {row["scene"]: row for row in city.get("visual_layers", [])}
    retained, owned = retained_roofs(city_path, city, data, source, surface=surface, prior=prior)
    seen = {row["source_feature_id"] for row in retained}
    remaining = sorted(set(candidates)-seen)
    counts["candidate_count"] = len(remaining)
    counts["unscanned_count"] = max(0, len(remaining)-MAX_SCAN)
    counts["next_source_feature_id"] = remaining[MAX_SCAN] if counts["unscanned_count"] else None
    if city["visual_overrides"] or set(layers)-owned:
        skipped = [dict(source_feature_id=identity, reason="Reviewed or unrelated visual content needs envelope-aware roof placement review.")
                   for identity in remaining[:MAX_SCAN]]
        raise RoofReviewRequired("Open roofs retain reviewed/unowned visuals.", counts, skipped, [])
    obstacles = unary_union([existing_prop_footprints(city_path, city, reserve_open_structures=False),
                             *[Polygon([(p[0], p[2]) for p in row["footprint"]]) for row in data["buildings"]]])
    placements, geometry, skipped, deferred, counts = assess(source, remaining, data, surface, obstacles,
                                                            used=len(retained)*12, retained_count=len(retained))
    used = (len(retained)+len(placements))*12
    if not placements:
        raise RoofReviewRequired("No eligible mapped open-roof shells; retain existing content.", counts, skipped, deferred)
    prefix = "mapped_open_roofs/"+source_hash[:16]
    inherited = set(city["files"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".open-roofs-", dir=output.parent) as directory:
        staged = Path(directory)/"city"
        manifest = copy_package(city_path, staged)
        write_shells(staged, city, prefix, placements, geometry)
        folder = staged/prefix
        summary = dict(schema_version=1, kind="MAPPED_FLAT_OPEN_ROOF_VISUALS", capability=CAPABILITY,
                       source_city_sha256=source_hash, source_layout_sha256=city["files"][layout],
                       previous_report=city.get(FIELD), placements=retained+placements, skipped=skipped, deferred=deferred,
                       triangles=used, collision_changed=False, access_verified=False, supports_verified=False,
                       review_required=True,
                       continuation="Rerun this candidate for per-pass work without unowned layers; scan/cumulative caps "
                                    "need reviewed config/open_roofs.json budgets or source review at next_source_feature_id.",
                       **counts)
        write_json(folder/"report.json", summary)
        for path in folder.iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(mapped_open_roofs=prefix+"/report.json", redistribution_approved=False)
        write_json(manifest, city)
        finish = prefix+"/scenery_finish.json"
        write_json(staged/finish, audit(manifest, inherited_scenes=inherited, preserve_inherited=True))
        city["files"][finish] = digest(staged/finish)
        city["scenery_finish"] = finish
        write_json(manifest, city)
        publish(manifest, prefix+"/coverage")
        final = validate(manifest)
        if not inherited_files.items() <= final["files"].items():
            raise ValueError("Open-roof build would change inherited asset hashes.")
        validate(city_path)
        if digest(city_path) != source_hash:
            raise ValueError("Open-roof source changed during assembly; retain selection and rebuild.")
        staged.rename(output)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        report = build(args.city, args.output)
        print("Added", report["added_roofs"], "visual roof shells; supports/collision/access remain unverified.")
    except RoofReviewRequired as error:
        print(str(error))
        print(dict(counts=error.counts, skipped=error.skipped, deferred=error.deferred))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
