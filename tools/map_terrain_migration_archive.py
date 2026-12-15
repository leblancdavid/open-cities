"""Preserve the evidence of an earlier terrain migration as package history."""
from pathlib import PurePosixPath

from tools.city_elevation import migrated_scene_name
from tools.city_package import asset_path
from tools.map_expansion import source_overlap
from tools.reconstruct import ROOT, read_json
from tools.terrain_conform import CONSTRAINED_CAPABILITY, CONFORMANCE_METHOD, lift
from tools.terrain_elevation import SupportGrid, load_city_state

FIELD = "terrain_migration"
CAPABILITY = "historical_terrain_migration_archive_v1"


def archived_context(parent, city, data, pinned):
    """Return the proved pre-migration frame, or the current frame for unmigrated assets."""
    if not city.get(FIELD):
        return None, city, data
    record = inventory(parent, city, data)
    baseline_path = next(path for path in record["files"] if PurePosixPath(path).name == "baseline_city.json")
    baseline = read_json(pinned(baseline_path))
    return baseline_path, baseline, read_json(pinned(baseline["map"]))


def static_layer(city, archived_city, baseline_path, scene, attribution, pinned):
    """Resolve an unchanged visual-only layer through the known terrain rename."""
    earlier, = [row for row in archived_city.get("visual_layers", []) if row["scene"] == scene]
    path = scene
    if baseline_path:
        path = (PurePosixPath(baseline_path).parent/migrated_scene_name(earlier)).as_posix()
        if (archived_city["files"].get(scene) != city["files"].get(scene) or
                city["files"].get(path) != city["files"].get(scene)):
            raise ValueError("Static layer terrain successor is not a byte-identical copy: "+scene)
        pinned(path, scene=True)
    entry, = [row for row in city.get("visual_layers", []) if row["scene"] == path]
    if entry != dict(earlier, scene=path) or entry["attribution"] != attribution:
        raise ValueError("Active static layer transform or credit changed: "+scene)
    return entry


def inventory(parent, city, data):
    from tools.map_finish_preservation import document

    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False:
        raise ValueError("Terrain migration archive requires its review-limited capability.")
    relative = city[FIELD]
    folder = PurePosixPath(relative).parent
    paths = {name: (folder/name).as_posix() for name in
             ("baseline_city.json", "map.json", "base.gltf", "source_elevation.json", "support.json")}
    if relative != (folder/"report.json").as_posix() or not set(paths.values()) <= city["files"].keys():
        raise ValueError("Terrain migration archive needs its original manifest, map, scene, DEM and support.")
    report = document(parent, city, relative, cfg)
    baseline = document(parent, city, paths["baseline_city.json"], cfg)
    archived_map = document(parent, city, paths["map.json"], cfg)
    if (type(report.get("schema_version")) is not int or report["schema_version"] != 1 or
            report.get("kind") != "CITY_TERRAIN_MIGRATION" or
            report.get("source_city_sha256") != city["files"][paths["baseline_city.json"]] or
            report.get("source_assets_preserved") is not True or report.get("collision_changed") is not True or
            report.get("horizontal_geometry_changed") is not False or report.get("water_profile_preserved") is not True or
            report.get("support") != paths["support.json"] or
            report.get("terrain_height_range") != archived_map.get("terrain_height_range")):
        raise ValueError("Terrain migration report does not bind to the archived migration inputs and outputs.")
    files = baseline.get("files")
    if (baseline.get("id") != city["id"] or not isinstance(files, dict) or
            not {baseline["map"], baseline["scene"], baseline["attribution"]} <= files.keys() or
            not files.items() <= city["files"].items()):
        raise ValueError("Terrain migration archive lost original baseline assets or city identity.")
    flat = document(parent, city, baseline["map"], cfg)
    terrain = archived_map.get("terrain", {})
    if (flat.get("terrain", {}).get("status") == "applied" or
            terrain.get("status") != "applied" or terrain.get("capability") != CONSTRAINED_CAPABILITY or
            terrain.get("source") != paths["source_elevation.json"] or terrain.get("support") != paths["support.json"] or
            data.get("terrain", {}).get("capability") != CONSTRAINED_CAPABILITY or
            archived_map["georeference"] != data["georeference"] or
            flat["georeference"]["origin_lon_lat"] != data["georeference"]["origin_lon_lat"]):
        raise ValueError("Terrain migration archive does not match the active coordinate and terrain contract.")

    elevation, support = (document(parent, city, paths[name], cfg)
                          for name in ("source_elevation.json", "support.json"))
    SupportGrid(elevation)
    field = SupportGrid(support)
    active_source, _ = load_city_state(parent)
    if (support["processing"].get("conformance") != CONFORMANCE_METHOD or
            terrain.get("processing") != support["processing"] or terrain.get("provenance") != elevation["provenance"] or
            any(support[key] != elevation[key] or active_source[key] != elevation[key]
                for key in ("origin_lon_lat", "vertical_origin_m")) or
            elevation["processing"] != active_source["processing"] or not source_overlap(elevation, active_source)):
        raise ValueError("Terrain migration archive does not match the historical support frame or inherited DEM samples.")
    tiles = {}
    for tile in elevation["provenance"].get("source_tiles", []):
        target = (folder/tile["path"]).as_posix()
        if city["files"].get(target) != tile["sha256"]:
            raise ValueError("Terrain migration archive lost a hashed DEM tile.")
        asset_path(parent, target)
        tiles[target] = tile["sha256"]

    # Keep the historical feature batch bound to both the flat inputs and the
    # current map. Ground tessellation can belong to later reviewed refinements.
    for kind, geometry in (("buildings", "footprint"), ("roads", "centerline")):
        original = flat[kind]
        migrated = archived_map[kind]
        current = {row["id"]: row for row in data[kind]}
        ids = {row["id"] for row in migrated}
        if (len(original) != len(migrated) or len(ids) != len(migrated) or len(current) != len(data[kind]) or
                any(before["id"] != after["id"] or before["source_feature_id"] != after["source_feature_id"] or
                    [point[::2] for point in before[geometry]] != [point[::2] for point in after[geometry]] or
                    current.get(after["id"]) != after for before, after in zip(original, migrated))):
            raise ValueError("Terrain migration archive has a changed inherited "+kind+" binding.")
        for before, after in zip(original, migrated):
            points = before[geometry]
            if kind == "buildings":
                x, _, z = points[0]
                delta = field.height(x, z)
                lifted = [[x, y+delta, z] for x, y, z in points]
            else:
                lifted = [lift(point, field) for point in points]
            if any(abs(expected[1]-point[1]) > .0001 for expected, point in zip(lifted, after[geometry])):
                raise ValueError("Historic support does not match migration heights: "+after["id"])
    if report.get("buildings") != len(archived_map["buildings"]) or any(
            archived_map.get(key) != data.get(key) for key in
            ("water", "bridge_rails", "bridge_assumptions", "bridge_collision_faces")):
        raise ValueError("Terrain migration archive has changed building counts or water/bridge profiles.")
    return dict(capability=CAPABILITY, report=relative,
                files={path: city["files"][path] for path in sorted({relative, *paths.values(), *tiles})},
                building_count=len(archived_map["buildings"]), road_count=len(archived_map["roads"]),
                migration_replayed=False, historical_verification_reused=False, review_required=True)
