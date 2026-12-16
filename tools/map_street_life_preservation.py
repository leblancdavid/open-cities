"""Carry inherited opaque displays and visual-only street wear through expansion."""
from collections import defaultdict
from pathlib import Path, PurePosixPath
import re
import tempfile

import numpy as np
import shapely
from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree

from tools.city_elevation import conform_scene, embedded_buffers, migrated_scene_name
from tools.city_facade_relief import indexed_geometry, scene_geometry
from tools.city_street_life import MAX_TRIANGLES, PALETTE, display_geometry
from tools.map_frontage_preservation import verify_overlay_materials
from tools.map_paving_preservation import street_owner
from tools.map_rendering_preservation import hashed_asset
from tools.map_terrain_migration_archive import archived_context, static_layer
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, gltf_document, read_json
from tools.terrain_elevation import SupportGrid

FIELD = "street_life"
CAPABILITY = "inherited_street_life_expansion_v1"
REPORT = "street_life/report.json"
ATTRIBUTION = "street_life/ATTRIBUTION.md"
PREFIXES = {role+"_": "StreetLife_"+role for role in PALETTE}
TOLERANCE = .00025
# Role to height above the visual treatment base. The asphalt itself is
# below this base; neither the covers nor the drains contribute collision.
ROAD_ROLES = {"patch": {"patch": 0, "seam": 0}, "cover": {"seam": 0, "cover": .008, "slot": .016},
              "drain": {"slot": 0, "cover": .012}, "dirt": {"dirt": 0}}
BOTTOM_ROLES = {"patch": {"seam", "patch"}, "cover": {"seam"}, "drain": {"slot"}, "dirt": {"dirt"}}


def street_layer(city, baseline_path, prior, pinned):
    scene = prior["scene"]
    folder = PurePosixPath(baseline_path).parent
    path = (folder/migrated_scene_name(prior)).as_posix()
    entry, = [row for row in city["visual_layers"] if row["scene"] == path]
    if entry != dict(prior, scene=path):
        raise ValueError("Street-life terrain layer transform or attribution changed.")
    source = pinned(scene, scene=True)
    installed = read_json(pinned(path, scene=True))
    if read_json(source) != installed:
        field = SupportGrid(read_json(pinned((folder/"support.json").as_posix())))
        # Some batches were conformed during terrain migration. Reproduce
        # only the archived transform in scratch space to check its bytes.
        with tempfile.TemporaryDirectory(prefix="street-life-check-") as temp:
            expected = Path(temp)/"expected.gltf"
            conform_scene(source, expected, field, entry["translation"], triangle_budget=MAX_TRIANGLES)
            if read_json(expected) != installed:
                raise ValueError("Street-life terrain output differs from its archived support transform.")
    return entry, installed


def report_chain(city, pinned, limit):
    path = city[FIELD]
    records = []
    while path:
        if len(records) >= limit or (path != REPORT and
                not re.fullmatch(r"street_life/extensions/[0-9a-f]{16}/report\.json", path)):
            raise ValueError("Unsupported street-life extension chain or verification budget exceeded.")
        report = read_json(pinned(path))
        if (report["kind"] != "INFERRED_STOREFRONT_AND_STREET_LIFE" or
                not re.fullmatch(r"[0-9a-f]{64}", report["source_city_sha256"]) or
                any(report.get(key) is not False for key in ("collision_changed", "source_map_changed",
                       "source_shells_changed", "network_used", "imagery_used", "interiors_modeled")) or
                type(report["triangles"]) is not int or not 0 < report["triangles"] <= MAX_TRIANGLES):
            raise ValueError("Unsupported inherited street-life report.")
        if path != REPORT and PurePosixPath(path).parent.name != report["source_city_sha256"][:16]:
            raise ValueError("Street-life extension does not match its source lineage.")
        records.append((PurePosixPath(path).parent.as_posix(), report))
        path = report.get("previous_report")
    records.reverse()
    if records[0][0] != "street_life" or not records[0][1]["details"]:
        raise ValueError("Street-life chain needs its original street wear batch.")
    for (_, before), (_, after) in zip(records, records[1:]):
        retained = len(before["displays"])
        if (after["displays"][:retained] != before["displays"] or after["details"] != before["details"] or
                not 0 < after["added_displays"] == len(after["displays"])-retained or
                not 0 < after["added_triangles"] == after["triangles"]-before["triangles"] or
                after.get("retained_displays", retained) != retained):
            raise ValueError("Street-life extension changed inherited displays or street wear.")
    return records


def display_scene(building, design, rows, document, translation, modern):
    center = np.asarray(building["footprint"]).mean(0)
    center[1] = 0
    if not np.allclose(center, translation, rtol=0, atol=TOLERANCE):
        raise ValueError("Street-life display scene moved from its original building frame.")
    geometry, panes = [], set()
    for row in rows:
        parts, expected = display_geometry(building, design, theme_choices=[row["theme"]], retained_pane=row)
        key = (row["side"], *row["pane_bounds"])
        if len(expected) != 1 or key in panes:
            raise ValueError("Inherited storefront display lost its original pane association.")
        recipe = expected[0]
        fields = {"building_id", "side", "theme", "bounds_min", "bounds_max", "pane_bounds",
                  "depth_range", "local_boxes", "camera"}
        if modern:
            fields |= {"anchor_id", "kit", "kit_version", "placement", "support", "mode", "choice_basis"}
        footprint = Polygon(row["footprint"])
        if (not fields <= row.keys() or any(row[k] != recipe[k] for k in fields) or
                not footprint.is_valid or footprint.hausdorff_distance(Polygon(recipe["footprint"])) > TOLERANCE):
            raise ValueError("Inherited storefront record differs from its shared pane geometry.")
        panes.add(key)
        geometry.extend((name, (np.asarray(face)-center).tolist(), color, inferred)
                        for name, face, color, inferred in parts)
    expected = gltf_document(geometry, batch_prefixes=PREFIXES)
    a = indexed_geometry(expected, embedded_buffers(expected))
    b = indexed_geometry(document, embedded_buffers(document))
    if a.keys() != b.keys() or any(a[key].shape != b[key].shape or not np.allclose(
            a[key], b[key], rtol=0, atol=TOLERANCE) for key in a):
        raise ValueError("Inherited storefront geometry differs from its recorded opaque display recipe.")


def verify_road_details(rows, data, street, batches):
    roads = {road["id"]: road for road in data["roads"]}
    asphalt = street["asphalt", 0].reshape(-1, 3, 3)
    pavement = TriangleSurface(asphalt)
    footprints = [Polygon(row["footprint"]) for row in rows]
    shapes = [foot.buffer(TOLERANCE) for foot in footprints]
    index = STRtree(shapes)
    bottom = [[] for _ in rows]
    for geometry, position in batches:
        for (name, surface), points in geometry.items():
            role = name.removeprefix("StreetLife_")
            if surface != 0 or name != "StreetLife_"+role:
                raise ValueError("Unsupported inherited street-life mesh role.")
            world = (points + position).reshape(-1, 3, 3)
            projections = shapely.polygons(world[:, :, [0, 2]])
            for face, projection in zip(world, projections):
                matches = index.query(projection, predicate="covered_by")
                if len(matches) != 1 or not projection.is_valid or projection.area <= 0:
                    raise ValueError("Street-life triangle falls outside its recorded street footprint.")
                owner = int(matches[0])
                row = rows[owner]
                offset = ROAD_ROLES[row["kind"]].get(role)
                if offset is None or not np.allclose(face[:, 1], row["surface_y"]+offset, rtol=0, atol=TOLERANCE):
                    raise ValueError("Street-life treatment lost its assigned role or original height.")
                if role in BOTTOM_ROLES[row["kind"]]:
                    bottom[owner].append(projection)
    for row, foot, triangles in zip(rows, footprints, bottom):
        road = roads[row["road_id"]]
        center = Point(row["position"])
        line = shapely.LineString(np.asarray(road["centerline"])[:, [0, 2]])
        if (row["placement"] != "artist_inferred" or road.get("is_bridge") or
                not foot.is_valid or not foot.covers(center) or
                line.distance(center) > road["width_m"]/2 or
                not shapely.union_all(triangles).buffer(TOLERANCE).covers(foot)):
            raise ValueError("Inherited street-life treatment lost its source road or complete visible footprint.")
        support = pavement.qualify(foot, support_policy())
        y = row["surface_y"]-.022
        if any(abs(support[field]-y) > TOLERANCE for field in ("elevation_m", "maximum_elevation_m")):
            raise ValueError("Inherited street-life treatment lost its original flat asphalt support.")


def inventory(parent, city, data):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Street-life preservation needs its review-limited capability.")
    evidence = {}

    def pinned(path, *, scene=False):
        file = hashed_asset(parent, city, path, limits["maximum_scene_bytes" if scene else "maximum_json_bytes"])
        evidence[path] = city["files"][path]
        return file

    baseline_path, baseline, source = archived_context(parent, city, data, pinned)
    if (not baseline_path or baseline.get(FIELD) != city[FIELD] or
            not city.get("rendering_repairs", {}).get("paving_uv")):
        raise ValueError("Street-life preservation requires the archived producer and verified street paving.")
    chain = report_chain(city, pinned, limits["maximum_passes"])
    final = chain[-1][1]
    if len(final["displays"]) > limits["maximum_displays"] or len(final["details"]) > limits["maximum_details"]:
        raise ValueError("Street-life preservation batch exceeds its complete verification budget.")
    buildings = {row["id"]: row for row in source["buildings"]}
    old_hosts = {row["building_id"]: row for row in baseline["visual_overrides"] if "building_id" in row}
    hosts = {row["building_id"]: row for row in city["visual_overrides"] if "building_id" in row}
    original_layers = [row for row in baseline["visual_layers"] if row["attribution"].startswith("street_life/")]
    current_layers = [row for row in city["visual_layers"] if row["attribution"].startswith("street_life/")]
    material_rows = defaultdict(list)
    coverage = read_json(hashed_asset(parent, city, city["scenery_finish"], limits["maximum_json_bytes"]))
    for row in coverage["assignments"]:
        material_rows[row["scene"]].append(row)
    verified, bindings, views, wear, total, retained = [], [], {}, [], 0, 0
    prior_hosts = set()
    for folder, report in chain:
        credit = folder+"/ATTRIBUTION.md"
        pinned(credit)
        display_rows = {}
        for row in report["displays"][retained:]:
            display_rows.setdefault(row["building_id"], []).append(row)
        if prior_hosts.intersection(display_rows):
            raise ValueError("Street-life extension attempts to replace an inherited storefront.")
        prior_hosts.update(display_rows)
        entries = [row for row in original_layers if row["attribution"] == credit]
        if not entries:
            raise ValueError("Street-life batch is missing its original scene descriptors.")
        displayed = set()
        for entry in entries:
            scene = entry["scene"]
            is_wear = re.fullmatch(r"street_life/street_\d+\.gltf", scene)
            if is_wear:
                layer, doc = street_layer(city, baseline_path, entry, pinned)
            else:
                layer = static_layer(city, baseline, baseline_path, scene, credit, pinned)
                doc = read_json(pinned(scene, scene=True))
            verified.append(layer)
            positions = indexed_geometry(doc, embedded_buffers(doc))
            translation = np.asarray(layer["translation"])
            if re.fullmatch(re.escape(folder)+r"/display_\d+\.gltf", scene):
                center = translation[[0, 2]]
                matches = [key for key in display_rows if np.allclose(
                    np.asarray(buildings[key]["footprint"]).mean(0)[[0, 2]], center, rtol=0, atol=TOLERANCE)]
                identity, = matches
                if identity in displayed or old_hosts[identity] != hosts[identity]:
                    raise ValueError("Street-life display lost its original rigid host.")
                displayed.add(identity)
                host = old_hosts[identity]["scene"]
                pinned(host, scene=True)
                design = read_json(pinned((PurePosixPath(host).parent/"design.json").as_posix()))
                rows = display_rows[identity]
                display_scene(buildings[identity], design, rows, doc, translation, folder != "street_life")
                views[identity] = rows[0]["camera"]
            elif is_wear:
                wear.append((positions, translation))
            else:
                raise ValueError("Unexpected layer in the inherited street-life batch.")
            assignments = verify_overlay_materials(material_rows[layer["scene"]], doc, "Street life")
            surfaces = {mesh: len(points)//3 for (mesh, slot), points in positions.items() if slot == 0}
            if len(surfaces) != len(positions):
                raise ValueError("Street-life layer needs one material surface per named mesh.")
            total += sum(surfaces.values())
            bindings.append(dict(scene=layer["scene"], surfaces=surfaces, materials=assignments))
        if displayed != display_rows.keys() or total != report["triangles"]:
            raise ValueError("Street-life report does not account for all installed displays and treatments.")
        retained = len(report["displays"])
    if verified != current_layers:
        raise ValueError("Active street-life layer list differs from the archived batches.")
    street = scene_geometry(pinned(street_owner(city)["scene"], scene=True))
    verify_road_details(final["details"], source, street, wear)
    captures = [dict(name=f"street_life_{i:02d}", **views[key])
                for i, key in enumerate(sorted(views)[:limits["capture_budget"]-1])]
    detail = sorted(final["details"], key=lambda row: (row["kind"] != "cover", row["road_id"], row["position"]))[0]
    x, z = detail["position"]
    captures.append(dict(name="street_life_road", position=[x+3, 2.4, z+3], target=[x, .025, z], fov=55))
    return dict(capability=CAPABILITY, report=city[FIELD], evidence=evidence, bindings=bindings,
                host_ids=sorted(prior_hosts), triangles=total, capture_views=captures,
                details=[dict(type="Polygon", coordinates=[[*row["footprint"], row["footprint"][0]]])
                         for row in final["details"]],
                display_count=len(final["displays"]), historical_verification_reused=False)
