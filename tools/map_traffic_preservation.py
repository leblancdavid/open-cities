"""Preserve a historical mapped traffic archive without merging source authority."""
import copy
from pathlib import PurePosixPath

from tools.city_package import asset_path
from tools.city_traffic_data import projector, replay
from tools.map_expansion import features, source_evidence, source_paths
from tools.map_generator import signature
from tools.reconstruct import ROOT, read_json
from tools.road_metadata import road_facts, traffic_controls

CAPABILITY = "archived_traffic_preservation_v1"


def policy():
    cfg = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (cfg["status"] != "available_with_review_limits" or cfg["automatic_selection"] is not False or
            cfg["maximum_source_features"] != 100000 or cfg["maximum_horizontal_error_m"] != .0001 or
            cfg["maximum_json_bytes"] != 67108864):
        raise ValueError("Traffic preservation requires its bounded reviewed archive policy.")
    return cfg


def archive(parent, city):
    cfg = policy()
    relative = city["traffic_data"]
    folder = PurePosixPath(relative).parent
    layout, manifest = [(folder/name).as_posix() for name in ("source_layout.geojson", "source_manifest.json")]
    values = []
    for path in (relative, layout, manifest):
        if path not in city["files"] or asset_path(parent, path).stat().st_size > cfg["maximum_json_bytes"]:
            raise ValueError("Traffic archive dependencies must be complete, hashed and within the byte budget.")
        values.append(read_json(asset_path(parent, path)))
    report, raw, metadata = values
    if not all(isinstance(value, dict) for value in values):
        raise ValueError("Traffic archive report, layout and manifest must be JSON objects.")
    source = features(raw)
    if (len(source) > cfg["maximum_source_features"] or
            metadata.get("source_type") not in ("openstreetmap", "synthetic_map_fixture") or
            not all(metadata.get(key) for key in ("license", "attribution")) or
            report.get("source_layout_sha256") != city["files"][layout] or
            report.get("source_manifest_sha256") != city["files"][manifest]):
        raise ValueError("Traffic archive source evidence, attribution or complete scan budget changed.")
    return report, source, (relative, layout, manifest)


def equal_control(actual, expected, tolerance):
    a, b = actual.get("position"), expected["position"]
    if not isinstance(a, list) or len(a) != 3:
        return False
    import math
    if not all(type(v) in (int, float) and math.isfinite(v) for v in a):
        return False
    return (math.hypot(a[0]-b[0], a[2]-b[2]) <= tolerance and
            {k: v for k, v in actual.items() if k != "position"} ==
            {k: v for k, v in expected.items() if k != "position"})


def historical_facts(actual, expected):
    """Allow one known old diagnostic, never changed lane/direction facts."""
    if actual == expected:
        return False
    legacy = "Directional lane counts disagree with total."
    lanes = expected["lanes"]
    known = [lanes["forward"], lanes["backward"]]
    if (not isinstance(actual, dict) or
            {k: v for k, v in actual.items() if k != "warnings"} !=
            {k: v for k, v in expected.items() if k != "warnings"} or
            lanes["total"] is None or lanes["both_ways"] is not None or any(v is None for v in known) or
            sum(known) >= lanes["total"] or legacy in expected["warnings"] or
            actual.get("warnings") != expected["warnings"]+[legacy]):
        raise ValueError("Inherited mapped traffic facts or unsupported diagnostics changed.")
    return True


def inventory(parent, city, data):
    cfg = policy()
    report, source, paths = archive(parent, city)
    if any(not isinstance(report.get(key), list) or any(not isinstance(v, str) for v in report[key])
           for key in ("matched_road_ids", "missing_road_ids")):
        raise ValueError("Historical traffic road inventories must be explicit identity lists.")
    historical_ids = report["matched_road_ids"]+report["missing_road_ids"]
    if len(set(historical_ids)) != len(historical_ids) or not report.get("matched_road_ids"):
        raise ValueError("Historical traffic road ownership is missing or duplicated.")
    roads = {row["id"]: row for row in data["roads"]}
    if len(roads) != len(data["roads"]):
        raise ValueError("Inherited traffic road identities are duplicated.")
    if not set(historical_ids) <= roads.keys():
        raise ValueError("Historical traffic roads are missing from the inherited map.")
    original = copy.deepcopy(data)
    original["roads"] = [row for row in original["roads"] if row["id"] in set(historical_ids)]
    expected = replay(original, source, projector(data["georeference"]["origin_lon_lat"]),
                      maximum_horizontal_error_m=cfg["maximum_horizontal_error_m"])
    expected.update(source_layout_sha256=city["files"][paths[1]], source_manifest_sha256=city["files"][paths[2]])
    if expected != report:
        raise ValueError("Traffic archive report/counts or original source associations cannot be replayed.")
    historical_warnings = []
    for row in original["roads"]:
        if row["id"] in report["matched_road_ids"]:
            if historical_facts(roads[row["id"]].get("traffic"), row["traffic"]):
                historical_warnings.append(row["id"])
    controls = {row["id"]: row for row in data.get("traffic_controls", [])}
    if len(controls) != len(data.get("traffic_controls", [])):
        raise ValueError("Inherited traffic control identities are duplicated.")
    inherited = {row["id"]: row for row in original["traffic_controls"]}
    for identity, row in inherited.items():
        if identity not in controls or not equal_control(controls[identity], row, cfg["maximum_horizontal_error_m"]):
            raise ValueError("Inherited traffic control source/anchor/association changed: "+identity)
    extra = sorted(controls.keys()-inherited.keys())
    if extra:
        # Later expansion controls use their explicitly active base archive,
        # never a nearest-road match or an invented extension of the old report.
        layout, _ = source_paths(city)
        active = features(read_json(asset_path(parent, layout)))
        mapped = {row["id"]: row for row in traffic_controls(list(active.values()),
                  projector(data["georeference"]["origin_lon_lat"]))}
        for identity in extra:
            if identity not in mapped or not equal_control(controls[identity], mapped[identity], cfg["maximum_horizontal_error_m"]):
                raise ValueError("Additional control lacks active base-source evidence: "+identity)
    return dict(capability=CAPABILITY, report=paths[0], report_sha256=city["files"][paths[0]],
                source_layout=paths[1], source_layout_sha256=city["files"][paths[1]],
                source_manifest=paths[2], source_manifest_sha256=city["files"][paths[2]],
                source_count=len(source), scan_complete=True, historical_road_ids=historical_ids,
                archived_control_ids=sorted(inherited), additional_base_control_ids=extra,
                control_rows_sha256=signature(data.get("traffic_controls", [])),
                historical_road_facts_sha256=signature({key: roads[key].get("traffic") for key in sorted(historical_ids)}),
                retained_historical_warning_road_ids=sorted(historical_warnings),
                geometry_changed=False, associations_rebuilt=False, vertical_support_verified=False,
                archive_scope="historical_enrichment_only", review_required=True)


def carry_over(parent, city, data, incoming, identities):
    """Recognize exact archived control evidence reappearing in a new base capture."""
    proof = inventory(parent, city, data)
    _, source, _ = archive(parent, city)
    retained = set(proof["archived_control_ids"])
    known = sorted(set(identities) & retained)
    unchanged = [key for key in known if key in source and
                 source_evidence(source[key]) == source_evidence(incoming[key])]
    return dict(retained=unchanged, changed=sorted(set(known)-set(unchanged)))


def check_additions(parent, city, before, after):
    report, source, _ = archive(parent, city)
    matched = set(report["matched_road_ids"])
    archived_roads = {row["source_feature_id"] for row in before["roads"] if row["id"] in matched}
    for row in after["roads"][len(before["roads"]):]:
        if row["source_feature_id"] not in archived_roads:
            continue
        tags = row.get("properties", {})
        reverse = str(tags.get("source_oneway", tags.get("oneway"))) == "-1"
        expected = road_facts(source[row["source_feature_id"]]["properties"], reverse)
        if row.get("traffic") != expected:
            raise ValueError("New road continuation conflicts with the frozen traffic archive; review source authority.")


def check_preserved(parent, candidate, old, city, before, after, proof):
    if city.get("traffic_data") != old.get("traffic_data") or proof != inventory(parent, old, before):
        raise ValueError("Inherited traffic archive preservation inventory or reference changed.")
    inventory(candidate, city, after)
    check_additions(parent, old, before, after)
