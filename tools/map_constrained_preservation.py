"""Preserve wholly inherited water/bridge islands during land-only expansion."""
import copy
import math
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from tools.city_package import asset_path, digest
from tools.map_expansion import features, source_evidence, source_overlap, source_paths
from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json
from tools.terrain_conform import CONFORMANCE_METHOD, CONSTRAINED_CAPABILITY, water_support_areas
from tools.terrain_elevation import SupportGrid, load_city_state

CAPABILITY = "inherited_constrained_expansion_v1"
FIELDS = ("water", "bridge_rails", "bridge_collision_faces", "bridge_assumptions", "reference_route")


class ConstrainedReviewRequired(ValueError):
    def __init__(self, reason, coverage):
        self.assessment = coverage
        super().__init__(reason)


def active(data):
    return bool(data.get("water") or data.get("bridge_rails") or
                data.get("terrain", {}).get("capability") == CONSTRAINED_CAPABILITY)


def protected(data, support=None):
    grid = SupportGrid(data["terrain"]["support_grid"] if support is None else support)
    return unary_union(list(water_support_areas(data, grid.spacing)))


def inventory(parent, city, data):
    from tools.map_expansion_build import ground_box
    from tools.map_terrain_coverage import require as require_coverage

    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False:
        raise ValueError("Inherited constrained-support expansion requires its bounded capability.")
    terrain = data.get("terrain", {})
    _, support = load_city_state(parent)
    if (terrain.get("status") != "applied" or terrain.get("capability") != CONSTRAINED_CAPABILITY or
            support.get("processing", {}).get("conformance") != CONFORMANCE_METHOD or not data.get("water")):
        raise ValueError("Inherited constrained support requires an explicit water-aware DEM contract.")
    envelope = ground_box(data)
    coverage = require_coverage(data)
    area = protected(data, support)
    if area.is_empty or not envelope.buffer(-.25).covers(area):
        raise ConstrainedReviewRequired(
            "Inherited water/bridge support reaches the expansion boundary; reconstruction required.", coverage)
    source = features(read_json(asset_path(parent, source_paths(city)[0])))
    ids = set(data["water"]["source_feature_ids"])
    roads = []
    field = SupportGrid(support)
    for road in data["roads"]:
        line = LineString([(p[0], p[2]) for p in road["centerline"]])
        if (road.get("is_bridge") or line.buffer(road["width_m"]).intersects(area) or
                any(abs(p[1]-field.height(p[0], p[2])-.025) > .001 for p in road["centerline"])):
            ids.add(road["source_feature_id"])
            roads.append(road)
    if not ids <= source.keys():
        raise ValueError("Inherited water/bridge evidence is missing from archived sources.")
    record = dict(capability=CAPABILITY, source_evidence={key: source_evidence(source[key]) for key in sorted(ids)},
                retained_road_ids=sorted(row["id"] for row in roads),
                fields_sha256=signature({key: data.get(key) for key in FIELDS}),
                retained_roads_sha256=signature(sorted(roads, key=lambda row: row["id"])),
                protected_area_sha256=signature(area.wkb_hex), geometry_generated=False,
                support_policy="exact_inherited_overlap", review_required=True)
    if terrain.get("support"):
        record["archived_support"] = dict(path=terrain["support"],
                                          sha256=digest(asset_path(parent, terrain["support"])),
                                          resolved_support_sha256=signature(support))
    # The refinement exporter stores ground in float32 even when the whole
    # inherited surface already met the authored area budget. Reserve both
    # precision forms on subsequent expansions, including old join fringes.
    refined = "terrain_surface" in city.get("rendering_repairs", {})
    if refined and coverage["maximum_coordinate_rounding_m"] > coverage["policy"]["maximum_coordinate_rounding_m"]:
        raise ConstrainedReviewRequired("Refined terrain exceeds the bounded native rounding budget.", coverage)
    if coverage["mode"] == "native_float32" or refined:
        record["coverage_precision"] = coverage
    return record


def check_sources(record, source):
    for identity, evidence in record["source_evidence"].items():
        if identity not in source or source_evidence(source[identity]) != evidence:
            raise ValueError("Inherited water/bridge/approach source changed: "+identity)
    retained = set(record["source_evidence"])
    for identity, feature in source.items():
        tags = feature["properties"]
        constrained = (tags.get("natural") == "water" or tags.get("waterway") == "riverbank" or
                       tags.get("highway") and tags.get("bridge") not in (None, "no"))
        if constrained and identity not in retained:
            raise ValueError("New water/bridge sources require a reconstruction adapter: "+identity)


def check_replay(record, before, generated, *, traffic_road_ids=()):
    replayed = copy.deepcopy(generated.get("water"))
    inherited = copy.deepcopy(before.get("water"))
    for water in (replayed, inherited):
        water["source_feature_ids"] = sorted(water["source_feature_ids"])
    if inherited != replayed or any(before.get(key) != generated.get(key)
                                    for key in FIELDS if key not in ("reference_route", "water")):
        raise ValueError("Inherited water/bridge geometry or assumptions could not be replayed exactly.")
    ids = set(record["retained_road_ids"])
    old = sorted((row for row in before["roads"] if row["id"] in ids), key=lambda row: row["id"])
    new = sorted((row for row in generated["roads"] if row["id"] in ids), key=lambda row: row["id"])
    if traffic_road_ids:
        # A separately validated archive owns these facts, not the base layout
        # replay. Keep every geometric/profile/property field exact.
        old, new = copy.deepcopy(old), copy.deepcopy(new)
        for rows in (old, new):
            for row in rows:
                if row["id"] in traffic_road_ids:
                    row.pop("traffic", None)
    if old != new:
        raise ValueError("Inherited bridge/approach road profile could not be replayed exactly.")


def check_additions(before, ground, roads, buildings, tails=(), *, support=None):
    from tools.map_expansion_build import union_faces

    area = protected(before, support)
    if (union_faces(ground).intersection(area).area > 1e-6 or
            union_faces(roads).intersection(area).area > 1e-6 or
            any(Polygon([(p[0], p[2]) for p in row["footprint"]]).buffer(.25).intersects(area)
                for row in buildings) or
            any(LineString([(p[0], p[2]) for p in row["centerline"]]).buffer(row["width_m"]/2+.25).intersects(area)
                for row in tails)):
        raise ValueError("New land, paving or buildings conflict with inherited water/bridge support.")


def check_preserved(parent, candidate, old, city, before, after, record):
    expected = inventory(parent, old, before)
    if record != expected:
        raise ValueError("Inherited constrained-support preservation inventory is missing or changed.")
    check_sources(expected, features(read_json(asset_path(candidate, source_paths(city)[0]))))
    _, before_support = load_city_state(parent)
    _, after_support = load_city_state(candidate)
    if (any(before.get(key) != after.get(key) for key in FIELDS) or
            after.get("terrain", {}).get("capability") != CONSTRAINED_CAPABILITY or
            not source_overlap(before_support, after_support)):
        raise ValueError("Inherited water/bridge collision, support or metadata changed.")
    check_additions(before,
                    after["ground_collision_faces"][len(before["ground_collision_faces"]):],
                    after["road_collision_faces"][len(before["road_collision_faces"]):],
                    after["buildings"][len(before["buildings"]):],
                    after["roads"][len(before["roads"]):], support=before_support)
    if expected.get("coverage_precision"):
        from tools.map_terrain_coverage import check_new_ground, conservative_reservation
        from tools.map_expansion_build import ground_box
        if not ground_box(after).buffer(1e-8, join_style="mitre").covers(conservative_reservation(before)):
            raise ValueError("Expanded metadata envelope lost inherited native terrain ownership.")
        check_new_ground(before, after["ground_collision_faces"][len(before["ground_collision_faces"]):])


def check_bridge_drive(report, data):
    """Require every retained bridge/direction, not a generic passed flag."""
    bridges = {row["id"]: row for row in data["roads"] if row.get("is_bridge")}
    cases = report.get("cases", [])
    if (not 1 <= len(bridges) <= 16 or report.get("kind") != "INHERITED_CONSTRAINED_BRIDGE_DRIVE" or
            report.get("passed") is not True or report.get("failures") != [] or
            report.get("bridge_count") != len(bridges) or len(cases) != len(bridges)*2):
        raise ValueError("Missing/failed complete inherited bridge drive evidence.")
    expected = {(identity, direction) for identity in bridges for direction in (False, True)}
    actual = set()
    for case in cases:
        identity, reverse = case.get("bridge_id"), case.get("reverse")
        if identity not in bridges or type(reverse) is not bool or (identity, reverse) in actual:
            raise ValueError("Inherited bridge drive directions are missing, duplicated or changed.")
        actual.add((identity, reverse))
        row = bridges[identity]
        a, b = row["centerline"][0], row["centerline"][-1]
        length = math.hypot(b[0]-a[0], b[2]-a[2])+6
        distance, lateral = case.get("driven_m"), case.get("maximum_lateral_error_m")
        if (case.get("passed") is not True or case.get("contacts") is not False or
                any(type(case.get(key)) is not int or case[key] != 0
                    for key in ("airborne_frames", "off_road_frames", "resets")) or
                type(distance) not in (int, float) or not math.isfinite(distance) or distance < length or
                type(lateral) not in (int, float) or not math.isfinite(lateral) or not 0 <= lateral <= .5):
            raise ValueError("Incomplete/failed inherited bridge drive metrics.")
    if actual != expected:
        raise ValueError("Inherited bridge drive batch coverage is incomplete.")
    return report
