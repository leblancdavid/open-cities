"""Preserve wholly inherited water/bridge islands during land-only expansion."""
import copy
import math
from shapely.geometry import LineString, Polygon, shape
from shapely.ops import transform, unary_union

from tools.city_package import asset_path, digest
from tools.city_scenery import projection
from tools.map_expansion import features, source_evidence, source_overlap, source_paths
from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json
from tools.terrain_conform import CONFORMANCE_METHOD, CONSTRAINED_CAPABILITY, lift, water_support_areas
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


def footbridges(source, data, envelope, maximum):
    """Keep archived pedestrian bridge lines as evidence only. Never infer a deck or access."""
    ids = sorted(key for key, row in source.items() if row["properties"].get("highway") == "footway"
                 and row["properties"].get("bridge") not in (None, "no"))
    if not ids:
        return None
    if len(ids) > maximum:
        raise ValueError(f"Review all {len(ids)} inherited footbridges; source inventory limit is {maximum}.")
    project = projection(data["georeference"]["origin_lon_lat"])
    evidence = {}
    for key in ids:
        tags = source[key]["properties"]
        line = shape(source[key]["geometry"])
        if ("footway" in data["config"]["drivable_highways"] or tags["bridge"] != "yes" or
                str(tags.get("layer", "0")) not in ("0", "1") or
                any(tags.get(k) not in (None, "no") for k in ("building", "building:part", "tunnel", "area")) or
                tags.get("natural") == "water" or tags.get("waterway") == "riverbank" or
                line.geom_type not in ("LineString", "MultiLineString") or not line.is_simple or
                not envelope.covers(transform(project, line))):
            raise ValueError("Unsupported inherited footbridge; review tags, extent and deck geometry: "+key)
        evidence[key] = source_evidence(source[key])
    return dict(source_evidence=evidence, retained=len(ids), geometry_generated=False, review_required=True,
                required_action="Review pedestrian bridge geometry, clearance and access before modeling.")


def check_unmodeled(record, data):
    evidence = record.get("unmodeled_footbridges", {}).get("source_evidence", {})
    if not evidence:
        return
    for group in ("roads", "buildings", "building_passages"):
        for row in data.get(group, []):
            if row["source_feature_id"] in evidence:
                raise ValueError("Unmodeled footbridge became a road or structure: "+row["source_feature_id"])


def inventory(parent, city, data):
    from tools.bridge_approaches import check_package as approach_joins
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
    joins = approach_joins(parent, city, data)
    if joins:
        record["approach_joins"] = dict(retained=joins["counts"]["applied"], evidence_sha256=signature(joins),
                                        geometry_generated=False, review_required=True)
    omitted = footbridges(source, data, envelope.buffer(-.25), cfg["maximum_unmodeled_footbridges"])
    if omitted:
        record["unmodeled_footbridges"] = omitted
        check_unmodeled(record, data)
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
    omitted = record.get("unmodeled_footbridges", {}).get("source_evidence", {})
    retained = record["source_evidence"] | omitted
    for identity, evidence in retained.items():
        if identity not in source or source_evidence(source[identity]) != evidence:
            raise ValueError("Inherited water/bridge/approach source changed: "+identity)
    for identity, feature in sorted(source.items()):
        tags = feature["properties"]
        constrained = (tags.get("natural") == "water" or tags.get("waterway") == "riverbank" or
                       tags.get("highway") and tags.get("bridge") not in (None, "no"))
        if constrained and identity not in retained:
            raise ValueError("New water/bridge sources require a reconstruction adapter: "+identity)
    return {key: source[key] for key in omitted}


def refined_approach(old, new, original, active):
    """Prove both evaluations of an at-grade sample, including subtraction of the vertical datum."""
    if (old.get("is_bridge") or dict(old, centerline=new["centerline"]) != new or
            len(old["centerline"]) != len(new["centerline"])):
        return False
    for a, b in zip(old["centerline"], new["centerline"]):
        if a == b:
            continue
        base = [a[0], .025, a[2]]
        if (a != lift(base, original) or b != lift(base, active) or
                abs(a[1]-b[1]) > math.ulp(original.data["vertical_origin_m"])):
            return False
    return True


def check_replay(record, before, generated, *, traffic_road_ids=(), original_grid=None):
    check_unmodeled(record, generated)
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
    if old == new:
        return
    if original_grid is not None and len(old) == len(new):
        active = SupportGrid(generated["terrain"]["support_grid"])
        if (original_grid.spacing > active.spacing and all(
                original_grid.data[k] == active.data[k] for k in ("vertical_origin_m", "origin_lon_lat")) and
                all(a == b or refined_approach(a, b, original_grid, active) for a, b in zip(old, new))):
            return
    raise ValueError("Inherited bridge/approach road profile could not be replayed exactly.")


def footbridge_reservation(data, unmodeled):
    """Protect mapped pedestrian lines without assuming a deck width."""
    project = projection(data["georeference"]["origin_lon_lat"])
    lines = [transform(project, shape(unmodeled[key]["geometry"])) for key in sorted(unmodeled)]
    return unary_union(lines).buffer(.25)


def scenery_reservation(source, data, record):
    """A missing or shortened exclusion list must not release pedestrian bridge lines."""
    from tools.map_expansion_build import ground_box

    if not active(data) and record is None:
        return None
    if not active(data) or not isinstance(record, dict) or not isinstance(record.get("source_evidence"), dict):
        raise ValueError("Missing or unexpected water/bridge preservation evidence.")
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    expected = footbridges(source, data, ground_box(data).buffer(-.25), cfg["maximum_unmodeled_footbridges"])
    if signature(expected) != signature(record.get("unmodeled_footbridges")):
        raise ValueError("Changed unmodeled footbridge reservation evidence.")
    lines = check_sources(record, source)
    if lines:
        check_unmodeled(record, data)
        return footbridge_reservation(data, lines)
    return None


def check_additions(before, ground, roads, buildings, tails=(), *, support=None, unmodeled=None):
    from tools.map_expansion_build import union_faces

    area = protected(before, support)
    if unmodeled:
        area = area.union(footbridge_reservation(before, unmodeled))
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
    unmodeled = check_sources(expected, features(read_json(asset_path(candidate, source_paths(city)[0]))))
    check_unmodeled(expected, after)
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
                    after["roads"][len(before["roads"]):], support=before_support, unmodeled=unmodeled)
    if expected.get("coverage_precision"):
        from tools.map_terrain_coverage import check_new_ground, conservative_reservation
        from tools.map_expansion_build import ground_box
        if not ground_box(after).buffer(1e-8, join_style="mitre").covers(conservative_reservation(before)):
            raise ValueError("Expanded metadata envelope lost inherited native terrain ownership.")
        check_new_ground(before, after["ground_collision_faces"][len(before["ground_collision_faces"]):])


def check_bridge_drive(report, data):
    """Require all 41 stations, nine car-envelope rays per station and both drive directions."""
    retained = [row for row in data["roads"] if row.get("is_bridge")]
    bridges = {row["id"]: row for row in retained}
    if not isinstance(report, dict) or len(bridges) != len(retained):
        raise ValueError("Missing or ambiguous inherited bridge drive records.")
    cases = report.get("cases", [])
    support = report.get("support")
    if (not 1 <= len(bridges) <= 16 or report.get("kind") != "INHERITED_CONSTRAINED_BRIDGE_DRIVE" or
            report.get("passed") is not True or report.get("failures") != [] or
            type(report.get("bridge_count")) is not int or report["bridge_count"] != len(bridges) or
            report.get("deferred_bridge_ids") != [] or not isinstance(support, list) or
            len(support) != len(bridges) or not isinstance(cases, list) or len(cases) != len(bridges)*2):
        raise ValueError("Missing/failed complete inherited bridge drive evidence.")
    for identity, probes in zip(sorted(bridges), support):
        if (not isinstance(probes, dict) or probes.get("bridge_id") != identity or
                type(probes.get("ray_count")) is not int or probes["ray_count"] != 41*9 or
                probes.get("shape_issues") != [] or probes.get("misses") != [] or
                type(probes.get("maximum_height_error_m")) not in (int, float) or
                not 0 <= probes["maximum_height_error_m"] <= .9):
            raise ValueError("Incomplete/failed inherited bridge drive support: "+identity)
    expected = {(identity, direction) for identity in bridges for direction in (False, True)}
    actual = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("bridge_id"), str):
            raise ValueError("Invalid inherited bridge drive case.")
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
