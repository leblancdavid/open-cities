"""Mapped road facts. Missing/ambiguous tags stay unknown; never infer from mesh."""
import re


CONTROL_HIGHWAYS = {"traffic_signals", "stop", "give_way", "crossing"}


def is_control(tags):
    return tags.get("highway") in CONTROL_HIGHWAYS or "crossing" in tags or "traffic_sign" in tags


def road_facts(tags, reversed_geometry=False):
    warnings = []

    def count(key):
        value = tags.get(key)
        if value is None:
            return None
        minimum = 1 if key == "lanes" else 0
        if isinstance(value, bool) or not re.fullmatch(r"(0|[1-9][0-9]?)", str(value)) or not minimum <= int(value) <= 30:
            warnings.append("Unparsed "+key+": "+str(value))
            return None
        return int(value)

    raw_direction = str(tags.get("source_oneway", tags.get("oneway", ""))).lower()
    if raw_direction in ("yes", "1", "true"):
        direction, basis = ("reverse" if reversed_geometry else "forward"), "mapped_tag"
    elif raw_direction == "-1":
        direction, basis = ("forward" if reversed_geometry else "reverse"), "mapped_tag"
    elif raw_direction in ("no", "0", "false"):
        direction, basis = "both", "mapped_tag"
    elif not raw_direction and tags.get("junction") == "roundabout":
        direction, basis = ("reverse" if reversed_geometry else "forward"), "osm_roundabout_default"
    else:
        direction, basis = "unknown", "missing" if not raw_direction else "unparsed_tag"
    lanes = {key: count("lanes"+suffix) for key, suffix in
             (("total", ""), ("forward", ":forward"), ("backward", ":backward"), ("both_ways", ":both_ways"))}
    turns = {key: tags.get("turn:lanes"+suffix) for key, suffix in
             (("all", ""), ("forward", ":forward"), ("backward", ":backward"))}
    if reversed_geometry:
        lanes["forward"], lanes["backward"] = lanes["backward"], lanes["forward"]
        turns["forward"], turns["backward"] = turns["backward"], turns["forward"]
        # OSM turn lanes are ordered left-to-right in their travel direction,
        # not in the way's geometry direction. Swap keys, never mirror lanes.
    if lanes["total"] is not None and lanes["forward"] is not None and lanes["backward"] is not None:
        known_sum = lanes["forward"]+lanes["backward"]+(lanes["both_ways"] or 0)
        if known_sum > lanes["total"] or (lanes["both_ways"] is not None and known_sum != lanes["total"]):
            warnings.append("Directional lane counts disagree with total.")
    return dict(direction=direction, direction_basis=basis, coordinate_reference="generated_centerline",
                geometry_reversed_from_source=bool(reversed_geometry), lanes=lanes,
                turn_lanes=turns, maxspeed=tags.get("maxspeed"),
                source_tags={k: v for k, v in tags.items() if
                             k.startswith(("lanes", "turn:", "oneway", "maxspeed", "change:", "destination:"))
                             or k in ("junction", "access", "vehicle", "motor_vehicle", "source_oneway")},
                warnings=warnings)


def traffic_controls(features, project):
    result = []
    for f in features:
        tags = f.get("properties", {})
        if f.get("geometry", {}).get("type") != "Point" or not is_control(tags):
            continue
        p = project(f["geometry"]["coordinates"])
        result.append(dict(id=str(f["id"]), source_feature_id=str(f["id"]),
                           position=[float(p[0]), .025, float(p[1])], kind=tags.get("highway", "traffic_sign"),
                           properties=tags, source_way_ids=tags.get("source_way_ids", []),
                           association_basis="source_node_membership" if tags.get("source_way_ids") else "unresolved",
                           placement_basis="mapped_node", direction=tags.get("direction"),
                           traffic_signals_direction=tags.get("traffic_signals:direction")))
    return sorted(result, key=lambda item: item["id"])
