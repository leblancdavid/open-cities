"""Run supported additive scenery adapters in dependency order."""
from pathlib import Path
import tempfile

from tools.city_package import validate


def validate_pass_limit(value):
    if type(value) is not int or not 1 <= value <= 8:
        raise ValueError("Scenery pass limit must be an integer from 1 to 8.")
    return value


def build(source, output, lane_profile=None):
    from tools.city_blockout_frontage import build as frontage
    from tools.city_bridge_finish import BridgeReviewRequired, build as bridges
    from tools.city_graded_furniture import FurnitureReviewRequired, build as furniture
    from tools.city_graded_wayfinding import WayfindingReviewRequired, build as wayfinding
    from tools.city_lamp_props import FixtureReviewRequired, build as lamps, sidewalk_faces
    from tools.city_lane_markings import LaneReviewRequired, build as lanes
    from tools.city_mapped_crossings import CrossingReviewRequired, build as crossings
    from tools.city_mapped_paving import GroundReviewRequired, build as ground
    from tools.city_mapped_woodland import WoodlandReviewRequired, build as woodland
    from tools.city_open_roofs import RoofReviewRequired, build as open_roofs
    from tools.city_street_life import StorefrontReviewRequired, extend_displays
    from tools.city_terrain_sidewalks import build as sidewalks, review_evidence

    stages = []
    applied = set()
    current = source
    city = validate(source)

    output = Path(output).resolve()
    source_root = Path(source).resolve().parent
    if output.exists() or output.is_relative_to(source_root) or source_root.is_relative_to(output):
        raise ValueError("Choose a new separate scenery batch output.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".scenery-batch-", dir=output.parent) as folder:
        temporary = Path(folder)

        def run(key, adapter, expected, *, continuation=False, unavailable=None, requires_tiles=False):
            nonlocal city, current
            if city.get(key) and not continuation:
                stages.append(dict(stage=key, status="retained", report=city[key]))
                return
            if unavailable:
                stages.append(dict(stage=key, status="review_required", reason=unavailable))
                return
            target = temporary/key
            try:
                report = adapter(current, target)
            except FixtureReviewRequired as error:
                status = "retained" if city.get(key) and error.review and not any(
                    error.review[name] for name in ("skipped", "deferred")) else "review_required"
                stages.append(dict(stage=key, status=status, reason=str(error), **error.review))
                if city.get(key):
                    stages[-1]["report"] = city[key]
                return
            except (BridgeReviewRequired, CrossingReviewRequired, FurnitureReviewRequired, GroundReviewRequired,
                    LaneReviewRequired, WoodlandReviewRequired, StorefrontReviewRequired, WayfindingReviewRequired,
                    RoofReviewRequired) as error:
                if (not error.counts["candidate_count"] and not error.skipped and city.get(key) and
                        error.counts.get("source_discovery_complete", True)):
                    stages.append(dict(stage=key, status="retained", report=city[key], **error.counts))
                else:
                    stages.append(dict(stage=key, status="review_required", reason=str(error),
                                        skipped=error.skipped, **error.counts))
                    if isinstance(error, (BridgeReviewRequired, FurnitureReviewRequired, StorefrontReviewRequired,
                                          WayfindingReviewRequired, RoofReviewRequired)):
                        stages[-1]["deferred"] = error.deferred
                return
            except ValueError as error:
                if not str(error).startswith(expected):
                    raise
                stages.append(dict(stage=key, status="review_required", reason=str(error)))
                return
            if requires_tiles and not report["added_tiles"]:
                stages.append(dict(stage=key, status="review_required", reason="No completely supported sidewalk tiles.",
                                    skipped=report["skipped"], deferred=report["deferred"],
                                    separate_path_candidates=report["separate_path_candidates"],
                                   added_path_tiles=0))
                return
            current = target/"city.json"
            city = validate(current)
            status = ("applied_with_review" if report.get("review_required") or any(
                report.get(name) for name in ("skipped", "unscanned_count", "deferred"))
                      else "applied")
            row = dict(stage=key, status=status, report=city[key])
            if key == "terrain_sidewalks":
                row.update({name: report[name] for name in ("added_tiles", "separate_path_candidates",
                                                             "added_path_tiles", "skipped", "deferred")})
            elif key == "mapped_crossings":
                row.update({name: report[name] for name in ("candidate_count", "scanned_count", "unscanned_count",
                                                            "retained_crossings", "added_crossings")})
            elif key == "lane_markings":
                row.update({name: report[name] for name in ("candidate_count", "retained_roads", "added_roads")})
            elif key in ("mapped_paving", "mapped_grass", "mapped_plaza"):
                row.update({name: report[name] for name in ("candidate_count", "retained_areas", "added_areas",
                                                            "unscanned_count")})
            elif key == "mapped_woodland":
                row.update({name: report[name] for name in ("candidate_count", "retained_woodlands", "retained_trees",
                                                            "added_trees", "unscanned_count")})
            elif key == "street_life":
                row.update({name: report[name] for name in ("candidate_count", "retained_displays", "added_displays",
                                                            "added_buildings", "skipped", "deferred", "deferred_count")})
            elif key == "bridge_finish":
                row.update({name: report[name] for name in ("candidate_count", "retained_bridges", "added_bridges",
                                                             "skipped", "deferred", "deferred_count")})
            elif key == "mapped_open_roofs":
                row.update({name: report[name] for name in ("candidate_count", "retained_roofs", "added_roofs",
                                                            "scanned_count", "unscanned_count", "skipped",
                                                            "deferred", "deferred_count", "scan_complete",
                                                            "source_discovery_complete", "next_source_feature_id")})
            elif key == "lamp_props":
                row.update({name: report[name] for name in ("considered_street_slots", "retained_instances",
                                                            "added_street_count", "added_wall_count", "deferred_count",
                                                            "skipped", "deferred")})
            elif key == "graded_furniture":
                row.update({name: report[name] for name in ("candidate_count", "retained_furniture", "added_furniture",
                                                            "skipped", "deferred", "deferred_count")})
            elif key == "graded_wayfinding":
                row.update({name: report[name] for name in ("candidate_count", "retained_signs", "added_signs",
                                                            "skipped", "deferred", "deferred_count")})
            stages.append(row)
            applied.add(key)

        run("mapped_open_roofs", open_roofs,
            ("Existing open-roof", "Inherited open-roof"), continuation=True)
        run("mapped_crossings", lambda src, dst: crossings(src, None, dst),
            ("Existing crossing work", "Crossing paint requires", "Crossing evidence requires"), continuation=True)
        run("lane_markings", lambda src, dst: lanes(src, dst, lane_profile),
            ("Lane paint needs", "Existing road visuals", "Existing lane paint"), continuation=bool(lane_profile),
            unavailable=None if lane_profile else "Select a regional lane paint profile explicitly.")
        run("terrain_sidewalks", sidewalks, ("Mapped terrain sidewalks require inherited applied DEM support.",
             "Constrained water/bridge/ramp terrain requires a dedicated sidewalk adapter.",
             "Constrained sidewalk", "Constrained terrain sidewalk",
             "No inspectable shared bare ground", "Sidewalk scenery-material coverage requires review."),
            requires_tiles=True)
        if stages[-1]["status"] == "review_required":
            stages[-1]["evidence"] = review_evidence(current, city)
        for key, cover in (("mapped_paving", "parking"), ("mapped_grass", "grass"), ("mapped_plaza", "plaza")):
            run(key, lambda src, dst: ground(src, dst, cover=cover),
                ("Existing mapped ground finish", "Mapped ground finish requires", "No inspectable shared bare ground"),
                continuation=True)
        run("mapped_woodland", woodland,
            ("Woodland requires", "Inherited woodland", "No inspectable shared bare ground"), continuation=True)
        run("frontage", lambda src, dst: frontage(src, None, dst, automatic=True),
            ("No supported frontage walls", "Only existing blockout wall frontage can be extended",
             "Automatic frontage review requires"), continuation=True)
        run("bridge_finish", bridges, ("Existing bridge finish",), continuation=True)
        run("lamp_props", lambda src, dst: lamps(src, dst, bulk=True), ("Fixture triangle budget exceeded",),
            continuation=True,
            unavailable=("Street lights need exported sidewalk support; wall fittings need reviewed openings."
                         if not city.get("lamp_props") and not city.get("visual_overrides")
                          and not len(sidewalk_faces(current, city, road_only=True)) else None))
        if city.get("furniture_extension") or "finish/report.json" in city["files"]:
            stages.append(dict(stage="graded_furniture", status="retained",
                               report=city.get("furniture_extension", "finish/report.json")))
        else:
            run("graded_furniture", furniture, ("Graded furniture needs", "Existing graded furniture"),
                continuation=True)
        if city.get("wayfinding"):
            stages.append(dict(stage="graded_wayfinding", status="retained", report=city["wayfinding"]))
        else:
            run("graded_wayfinding", wayfinding, ("Graded wayfinding needs", "Existing graded wayfinding"),
                continuation=True)

        run("street_life", lambda src, dst: extend_displays(src, dst, automatic=True), (), continuation=True)
        entry = city.get("presentation")
        stages.append(dict(stage="presentation", status="retained", report=entry) if entry else
                      dict(stage="presentation", status="review_required",
                           reason="River and lighting presentation are handled in separate review passes."))
        if not applied:
            return stages, applied
        final = Path(current).parent
        original = validate(source)
        if (not original["files"].items() <= city["files"].items()
                or any(original.get(key) != city.get(key) for key in ("map", "scene", "presentation", "visual_overrides"))
                or city.get("visual_layers", [])[:len(original.get("visual_layers", []))] != original.get("visual_layers", [])):
            raise ValueError("Scenery batch would replace inherited content.")
        final.rename(output)
    return stages, applied
