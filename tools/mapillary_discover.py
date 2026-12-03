"""Bounded Mapillary metadata discovery, offline planning and candidate ranking.

Never downloads image pixels, approves imagery rights, runs inference or edits
the generated map. One small bbox query; no pagination, scraping or retries.
"""
import argparse
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from shapely.geometry import LineString, Point, Polygon

from tools.reconstruct import ROOT, read_json, write_json


API = "https://graph.mapillary.com/images"
DOCS = "https://www.mapillary.com/developer/api-documentation"
TERMS = "https://www.mapillary.com/terms"
TOKEN_ENV = "MAPILLARY_ACCESS_TOKEN"
FIXTURE_KIND = "SYNTHETIC_MAPILLARY_METADATA_FIXTURE"
FIELDS = ("id", "geometry", "computed_geometry", "compass_angle", "computed_compass_angle",
          "captured_at", "creator", "sequence", "is_pano", "camera_type",
          "quality_score", "width", "height", "exif_orientation")


class DiscoveryError(ValueError):
    """Safe to print: never includes response bodies, URLs or credentials."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # urllib can otherwise forward Authorization to a redirected host.
        return None


def redact(value, secret=None):
    """Defense in depth; only allowlisted metadata is ever persisted."""
    if isinstance(value, dict):
        return {k: redact(v, secret) for k, v in value.items()
                if str(k).lower() not in ("access_token", "authorization", "client_secret", "token", "paging")}
    if isinstance(value, list):
        return [redact(v, secret) for v in value]
    if isinstance(value, str):
        if secret:
            value = value.replace(secret, "[REDACTED]")
        return re.sub(r"(?i)(access_token|client_secret|authorization|token)=[^&\s]+",
                      r"\1=[REDACTED]", value)
    return value


def finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def positive_int(value):
    number = finite_number(value)
    return int(number) if number is not None and number > 0 and number.is_integer() else None


def point_coordinates(value):
    if not isinstance(value, dict) or value.get("type") != "Point":
        return None
    xy = value.get("coordinates")
    if not isinstance(xy, list) or len(xy) < 2:
        return None
    lon, lat = finite_number(xy[0]), finite_number(xy[1])
    if lon is None or lat is None or not (-180 <= lon <= 180 and -80 <= lat <= 80):
        return None
    return [lon, lat]


def validate_config(cfg):
    for key in ("search_margin_m", "max_route_distance_m", "max_camera_distance_m",
                "max_capture_gap_seconds", "max_neighbor_distance_m", "min_baseline_m",
                "preferred_baseline_m", "max_heading_error_deg"):
        value = finite_number(cfg.get(key))
        if value is None or value <= 0:
            raise DiscoveryError("Discovery tuning values must be finite and positive.")
    for key in ("request_limit", "max_response_bytes", "timeout_seconds",
                "max_candidates_per_building", "min_sequence_views", "max_sequence_views",
                "max_review_groups_per_building"):
        if not isinstance(cfg.get(key), int) or positive_int(cfg.get(key)) is None:
            raise DiscoveryError("Discovery limits must be positive integers.")
    if cfg["request_limit"] > 2000 or cfg["max_response_bytes"] > 16*1024*1024:
        raise DiscoveryError("Request limits exceed this adapter's small-area safety caps.")
    if cfg["max_sequence_views"] > 20 or cfg["min_sequence_views"] < 2 or cfg["min_sequence_views"] > cfg["max_sequence_views"]:
        raise DiscoveryError("Review groups must contain between 2 and 20 views.")


def validate_bbox(bbox):
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise DiscoveryError("Invalid query bbox.")
    if any(finite_number(v) is None for v in bbox):
        raise DiscoveryError("Invalid query bbox coordinates.")
    west, south, east, north = bbox
    if not (-180 <= west < east <= 180 and -80 <= south < north <= 80):
        raise DiscoveryError("Use WGS84 bbox WEST SOUTH EAST NORTH within ±80 latitude.")
    if (east-west)*(north-south) >= .01:
        raise DiscoveryError("Mapillary bbox must be smaller than 0.01 degrees square.")
    width = (east-west)*111320*math.cos(math.radians((south+north)/2))
    if max(width, (north-south)*111320) > 1000:
        raise DiscoveryError("Choose one block; maximum query dimension is 1 km.")


def frame(map_data):
    reference = map_data.get("georeference", {})
    origin = reference.get("origin_lon_lat")
    if (reference.get("crs") != "EPSG:4326" or not isinstance(origin, list)
            or len(origin) != 2 or point_coordinates(dict(type="Point", coordinates=origin)) is None):
        raise DiscoveryError("A geographic OSM map with a valid lon/lat origin is required.")
    if reference.get("axes") != dict(x="east", y="up", z="south"):
        raise DiscoveryError("Only the map export's east/up/south frame is supported.")
    lon0, lat0 = origin
    scale_z = 6378137*math.pi/180
    scale_x = scale_z*math.cos(math.radians(lat0))
    def project(p):
        return [(p[0]-lon0)*scale_x, -(p[1]-lat0)*scale_z]
    def unproject(p):
        return [lon0+p[0]/scale_x, lat0-p[1]/scale_z]
    return project, unproject


def make_plan(targets, map_data, cfg, building_ids=None):
    validate_config(cfg)
    project, unproject = frame(map_data)
    if targets.get("georeference") != map_data.get("georeference"):
        raise DiscoveryError("Enrichment targets and active map georeferences do not match.")
    buildings = {b["id"]: b for b in map_data.get("buildings", [])}
    requested = set(building_ids or [])
    target_ids = [t["building_id"] for t in targets.get("buildings", [])]
    if len(set(target_ids)) != len(target_ids) or requested-set(target_ids):
        raise DiscoveryError("Unknown/duplicate target building IDs.")
    route_points = map_data.get("reference_route", {}).get("points", [])
    route = LineString([[p[0], p[2]] for p in route_points]) if len(route_points) > 1 else None
    chosen = []
    for target in targets.get("buildings", []):
        ident = target["building_id"]
        if ident not in buildings:
            raise DiscoveryError("Target building is missing from the active map.")
        if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9_./:-]{1,256}", ident):
            raise DiscoveryError("Invalid stable building ID.")
        if target["source_feature_id"] != buildings[ident]["source_feature_id"]:
            raise DiscoveryError("Target and map source feature IDs do not match.")
        if requested and ident not in requested:
            continue
        footprint = buildings[ident].get("footprint", [])
        if len(footprint) < 3:
            raise DiscoveryError("A target has no usable footprint.")
        polygon = Polygon([[p[0], p[2]] for p in footprint])
        if not polygon.is_valid or polygon.area < 1:
            raise DiscoveryError("A target has an invalid footprint.")
        route_distance = float(route.distance(polygon)) if route is not None else None
        if not requested and route_distance is not None and route_distance > cfg["max_route_distance_m"]:
            continue
        chosen.append(dict(building_id=ident, source_feature_id=target["source_feature_id"],
                           source_url=(f"https://www.openstreetmap.org/{ident.split('/')[1]}/{ident.split('/')[2]}"
                                       if re.fullmatch(r"osm/(way|relation)/\d+", ident) else None),
                           centroid_lon_lat=unproject(polygon.centroid.coords[0]),
                           route_distance_m=route_distance,
                           footprint_xz=[list(p) for p in polygon.exterior.coords[:-1]]))
    if not chosen:
        raise DiscoveryError("No buildings match this route/selection.")
    region = route if route is not None and not requested else None
    if region is None:
        from shapely.ops import unary_union
        region = unary_union([Polygon(b["footprint_xz"]) for b in chosen])
    minx, minz, maxx, maxz = region.buffer(cfg["search_margin_m"]).bounds
    west, north = unproject([minx, minz])
    east, south = unproject([maxx, maxz])
    bbox = [west, south, east, north]
    validate_bbox(bbox)
    return dict(
        schema_version=1, kind="MAPILLARY_QUERY_PLAN_NOT_COVERAGE",
        status="PLANNED_NOT_QUERIED", coverage_known=False,
        endpoint=API, bbox=bbox, fields=list(FIELDS), limit=cfg["request_limit"],
        georeference=map_data["georeference"], buildings=chosen,
        target_selection="explicit_buildings" if requested else "near_reference_route",
        metadata_only=True, image_pixels_requested=False, network_used=False,
        token_environment_variable=TOKEN_ENV,
        attribution_and_rights_review_required=True,
        api_documentation=DOCS, terms_url=TERMS)


def fetch_metadata(plan, cfg, token, open_request=None):
    validate_config(cfg)
    validate_bbox(plan["bbox"])
    if not token:
        raise DiscoveryError("MAPILLARY_ACCESS_TOKEN is not configured. Set it locally; do not paste it into chat.")
    if len(token) > 8192 or any(not 33 <= ord(c) <= 126 for c in token):
        raise DiscoveryError("MAPILLARY_ACCESS_TOKEN contains invalid characters.")
    parameters = dict(fields=",".join(FIELDS), bbox=",".join(map(str, plan["bbox"])),
                      limit=cfg["request_limit"])
    request = Request(API+"?"+urlencode(parameters),
                      headers={"Authorization": "OAuth "+token, "Accept": "application/json",
                               "User-Agent": "OpenCorners/0.1"})
    opener = open_request or build_opener(NoRedirect()).open
    try:
        with opener(request, timeout=cfg["timeout_seconds"]) as response:
            if response.headers.get_content_type() != "application/json":
                raise DiscoveryError("Mapillary returned a non-JSON response; nothing was cached.")
            payload = response.read(cfg["max_response_bytes"]+1)
    except HTTPError as error:
        if error.code in (401, 403):
            message = "Mapillary rejected authentication/permissions. Check the locally configured token."
        elif error.code == 429:
            message = "Mapillary rate limit reached. No retry was attempted."
        elif 300 <= error.code < 400:
            message = "Mapillary redirected the request. Redirect blocked to protect credentials."
        else:
            message = f"Mapillary metadata request failed (HTTP {int(error.code)}). No retry was attempted."
        raise DiscoveryError(message) from None
    except (URLError, TimeoutError, OSError, HTTPException):
        raise DiscoveryError("Mapillary connection failed. No response details or credentials were logged.") from None
    if len(payload) > cfg["max_response_bytes"]:
        raise DiscoveryError("Mapillary response exceeds the configured byte cap.")
    try:
        raw = json.loads(payload)
    except (ValueError, UnicodeError):
        raise DiscoveryError("Mapillary returned invalid JSON; nothing was cached.") from None
    if not isinstance(raw, dict) or "error" in raw:
        raise DiscoveryError("Mapillary returned an API error response. Check token permissions and service status.")
    return raw


def normalize_metadata(raw, cfg, fixture=False, secret=None):
    if not isinstance(raw, dict):
        raise DiscoveryError("Metadata input must be a JSON object.")
    marked_fixture = raw.get("kind") == FIXTURE_KIND
    if marked_fixture != fixture:
        raise DiscoveryError("Synthetic metadata requires both its fixture marker and explicit --fixture.")
    records = raw.get("data", raw.get("images"))
    if not isinstance(records, list) or "error" in raw:
        raise DiscoveryError("Metadata input has no valid image collection.")
    if len(records) > 2000:
        raise DiscoveryError("Metadata exceeds the 2000-image small-area cap.")
    cache_mode = raw.get("kind") == "SANITIZED_MAPILLARY_METADATA_CACHE" or (
        marked_fixture and "images" in raw)
    images, seen, skipped = [], set(), 0
    for record in records:
        if not isinstance(record, dict):
            skipped += 1
            continue
        if cache_mode:
            # Rehydrate only known fields. Cached pages/URLs are never followed.
            position_key = record.get("position_source")
            heading_key = record.get("heading_source")
            record = {**record,
                      (position_key if position_key in ("geometry", "computed_geometry") else "geometry"):
                          dict(type="Point", coordinates=record.get("position_lon_lat")),
                      (heading_key if heading_key in ("compass_angle", "computed_compass_angle") else "compass_angle"):
                          record.get("heading_deg"),
                      "sequence": record.get("sequence_id"),
                      "license": record.get("reported_license")}
        ident = str(record.get("id", ""))
        valid_id = bool(re.fullmatch(r"fixture_image_\d+", ident) if fixture else re.fullmatch(r"\d{1,30}", ident))
        position = point_coordinates(record.get("computed_geometry"))
        position_source = "computed_geometry"
        if position is None:
            position = point_coordinates(record.get("geometry"))
            position_source = "geometry"
        if not valid_id or position is None or ident in seen:
            skipped += 1
            continue
        seen.add(ident)
        creator = record.get("creator")
        creator = creator if isinstance(creator, dict) else {}
        sequence = record.get("sequence")
        sequence = str(sequence) if isinstance(sequence, (str, int)) and not isinstance(sequence, bool) else None
        if sequence and not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", sequence):
            sequence = None
        heading = finite_number(record.get("computed_compass_angle"))
        heading_source = "computed_compass_angle"
        if heading is None:
            heading = finite_number(record.get("compass_angle"))
            heading_source = "compass_angle"
        quality = finite_number(record.get("quality_score"))
        camera = record.get("camera_type")
        camera = camera if camera in ("perspective", "fisheye", "equirectangular", "spherical") else None
        pano = record.get("is_pano") if isinstance(record.get("is_pano"), bool) else None
        creator_id = str(creator.get("id", ""))
        creator_id = creator_id if re.fullmatch(r"\d{1,30}", creator_id) else None
        username = creator.get("username")
        reported_license = record.get("license")
        orientation = positive_int(record.get("exif_orientation"))
        images.append(dict(
            id=ident, position_lon_lat=position, position_source=position_source,
            heading_deg=heading % 360 if heading is not None else None,
            heading_source=heading_source if heading is not None else None,
            captured_at=positive_int(record.get("captured_at")),
            creator=dict(id=creator_id, username=username[:256] if isinstance(username, str) else None),
            sequence_id=sequence, is_pano=pano, camera_type=camera,
            quality_score=quality if quality is not None and 0 <= quality <= 1 else None,
            width=positive_int(record.get("width")), height=positive_int(record.get("height")),
            exif_orientation=orientation if orientation is not None and orientation <= 8 else None,
            source_url=None if fixture else f"https://www.mapillary.com/app/?pKey={ident}",
            terms_url=TERMS, license=None, permission_to_process=False,
            reported_license=reported_license[:256] if isinstance(reported_license, str) else None,
            rights_status="NOT_REVIEWED",
            requires_rectification=pano is True or camera in ("fisheye", "equirectangular", "spherical")))
    previous = raw.get("summary", {}) if cache_mode else {}
    previous = previous if isinstance(previous, dict) else {}
    summary = dict(returned_records=len(records), usable_records=len(images),
                   skipped_invalid_or_duplicate=skipped,
                   paging_observed=bool(raw.get("paging")) or bool(previous.get("paging_observed")),
                   truncation_suspected=(bool(raw.get("paging")) or len(records) >= cfg["request_limit"]
                                         or bool(previous.get("truncation_suspected"))),
                   pagination_followed=False, exhaustive_coverage_claimed=False)
    return redact(sorted(images, key=lambda image: image["id"]), secret), summary


def angle_spread(angles):
    angles = sorted(a % 360 for a in angles)
    if len(angles) < 2:
        return 0.0
    gaps = [b-a for a, b in zip(angles, angles[1:])] + [angles[0]+360-angles[-1]]
    return 360-max(gaps)


def review_groups(candidates, cfg):
    sequences = {}
    for image in candidates:
        if image["sequence_id"] and image["captured_at"] is not None:
            identity = image["creator"]["id"] or image["creator"]["username"]
            sequences.setdefault((image["sequence_id"], identity), []).append(image)
    groups = []
    for (sequence, _), entries in sorted(sequences.items(), key=lambda item: str(item[0])):
        entries.sort(key=lambda im: (im["captured_at"], im["id"]))
        runs = [[]]
        for image in entries:
            if runs[-1]:
                previous = runs[-1][-1]
                gap = (image["captured_at"]-previous["captured_at"])/1000
                distance = math.dist(image["camera_xz"], previous["camera_xz"])
                if gap > cfg["max_capture_gap_seconds"] or distance > cfg["max_neighbor_distance_m"]:
                    runs.append([])
            runs[-1].append(image)
        best = None
        for run in runs:
            if len(run) < cfg["min_sequence_views"]:
                continue
            for start in range(max(1, len(run)-cfg["max_sequence_views"]+1)):
                window = run[start:start+cfg["max_sequence_views"]]
                baseline = max(math.dist(a["camera_xz"], b["camera_xz"])
                               for i, a in enumerate(window) for b in window[i+1:])
                if baseline < cfg["min_baseline_m"]:
                    continue
                spread = angle_spread([im["bearing_to_building_deg"] for im in window])
                score = sum(im["score"] for im in window)/len(window)
                score += min(baseline/cfg["preferred_baseline_m"], 1)*10 + min(spread/60, 1)*10
                proposal = dict(
                    sequence_id=sequence, image_ids=[im["id"] for im in window],
                    baseline_m=baseline, bearing_spread_deg=spread, score=round(score, 3),
                    requires_rectification=any(im["requires_rectification"] for im in window),
                    status="NEEDS_VISUAL_AND_RIGHTS_REVIEW",
                    two_facades_visually_confirmed=False, permission_to_process=False,
                    note="Time/distance-coherent subset only; original sequence adjacency and overlap are unverified.")
                if best is None or proposal["score"] > best["score"]:
                    best = proposal
        if best:
            groups.append(best)
    return sorted(groups, key=lambda g: (-g["score"], g["sequence_id"]))[:cfg["max_review_groups_per_building"]]


def rank_candidates(plan, images, summary, cfg, fixture=False):
    project, _ = frame(dict(georeference=plan["georeference"]))
    camera_points = [(im, project(im["position_lon_lat"])) for im in images]
    results = []
    for building in plan["buildings"]:
        polygon = Polygon(building["footprint_xz"])
        centroid = polygon.centroid
        candidates = []
        for image, camera in camera_points:
            position = Point(camera)
            distance = float(polygon.distance(position))
            if distance > cfg["max_camera_distance_m"] or polygon.covers(position):
                continue
            dx, dz = centroid.x-camera[0], centroid.y-camera[1]
            bearing = math.degrees(math.atan2(dx, -dz)) % 360
            heading = image["heading_deg"]
            error = abs((heading-bearing+180) % 360-180) if heading is not None else None
            panorama = image["is_pano"] is True or image["camera_type"] in ("spherical", "equirectangular")
            if not panorama and error is not None and error > cfg["max_heading_error_deg"]:
                continue
            flags = ["occlusion_and_facade_visibility_unverified", "rights_not_reviewed"]
            if heading is None:
                flags.append("heading_unknown")
            if image["sequence_id"] is None:
                flags.append("sequence_unknown")
            if image["captured_at"] is None:
                flags.append("capture_time_unknown")
            if image["quality_score"] is None:
                flags.append("quality_unknown")
            if image["camera_type"] is None:
                flags.append("projection_unknown")
            if not image["creator"]["username"]:
                flags.append("contributor_name_missing")
            if image["requires_rectification"]:
                flags.append("perspective_rectification_required_before_DA3")
            if image["exif_orientation"] not in (None, 1):
                flags.append("bake_exif_orientation_before_DA3")
            distance_score = 50*max(0, 1-distance/cfg["max_camera_distance_m"])
            facing_score = 20 if panorama else (20*max(0, 1-error/180) if error is not None else 5)
            quality_score = 15*image["quality_score"] if image["quality_score"] is not None else 5
            candidates.append({**image, "camera_xz": camera, "distance_to_footprint_m": distance,
                               "bearing_to_building_deg": bearing, "heading_error_deg": error,
                               "score": round(distance_score+facing_score+quality_score, 3),
                               "flags": flags})
        candidates.sort(key=lambda im: (-im["score"], im["id"]))
        total = len(candidates)
        candidates = candidates[:cfg["max_candidates_per_building"]]
        groups = review_groups(candidates, cfg)
        results.append({**building, "candidate_count": total, "candidate_images": candidates,
                        "candidates_truncated": total > len(candidates), "review_groups": groups,
                        "status": "CANDIDATES_NEED_REVIEW" if candidates else "NO_CANDIDATES_IN_THIS_INPUT",
                        "building_visibility_confirmed": False})
    results.sort(key=lambda b: (-len(b["review_groups"]),
                               -max((g["score"] for g in b["review_groups"]), default=0),
                               b["route_distance_m"] or 0, b["building_id"]))
    recommended = next((b["building_id"] for b in results if b["review_groups"]), None)
    return dict(
        schema_version=1,
        kind="SYNTHETIC_DISCOVERY_FIXTURE_NOT_REAL_COVERAGE" if fixture else "MAPILLARY_METADATA_CANDIDATES_ONLY",
        image_pixels_downloaded=False, inference_ran=False, map_modified=False,
        coverage_summary=summary, buildings=results, recommended_building_for_manual_review=recommended,
        recommendations_are_not_processing_permission=True,
        limitations=["Positions/headings do not establish visibility, overlap, pose calibration or two visible facades.",
                     "BBox results may be truncated; pagination is not followed.",
                     "Projection correction, image download, rights approval and OSM/DA3 alignment are separate steps."],
        rights_policy=dict(status="NOT_REVIEWED", terms_url=TERMS,
                           note="Ordinary user imagery is generally CC BY-SA unless otherwise specified; no per-image license was supplied by this metadata API. Review the actual source and service terms."),
        api_documentation=DOCS)


def markdown_report(report):
    lines = ["# Mapillary metadata discovery", "", f"**{report['kind']}**", "",
             "No image pixels downloaded. No inference. No map/gameplay changes.",
             "All candidates require visual and rights review; no two-façade visibility is confirmed.",
             "Top 10 buildings shown here; discovery.json contains the full selected target list.", ""]
    if report["coverage_summary"]["truncation_suspected"]:
        lines += ["**Response may be truncated. This is not an exhaustive coverage inventory.**", ""]
    for building in report["buildings"][:10]:
        lines += [f"## {building['building_id']}", "",
                  f"{building['candidate_count']} metadata candidates; {len(building['review_groups'])} review groups.", ""]
        if building["source_url"]:
            lines += [f"[OSM building footprint]({building['source_url']})", ""]
        for group in building["review_groups"]:
            lines += [f"- Sequence `{group['sequence_id']}`: {len(group['image_ids'])} views; "
                      f"baseline {group['baseline_m']:.1f} m; bearing spread {group['bearing_spread_deg']:.1f}°.",
                      f"  - Status: {group['status']}; rectification required: {group['requires_rectification']}."]
            by_id = {im["id"]: im for im in building["candidate_images"]}
            for ident in group["image_ids"]:
                image = by_id[ident]
                reference = f"[{ident}]({image['source_url']})" if image["source_url"] else f"`{ident}` (synthetic)"
                # JSON quoting prevents untrusted contributor names becoming Markdown markup.
                contributor = json.dumps(image["creator"], ensure_ascii=True)
                contributor = contributor.replace("<", "&lt;").replace(">", "&gt;").replace("`", "'")
                lines.append(f"  - {reference}; contributor metadata `{contributor}`; captured_at {image['captured_at']}.")
        lines.append("")
    lines += [f"Source/service terms: {TERMS}", f"API reference: {DOCS}", ""]
    return "\n".join(lines)


def run(args):
    cfg = read_json(args.config)
    targets, map_data = read_json(args.targets), read_json(args.map)
    plan = make_plan(targets, map_data, cfg, args.building_id)
    secret = os.environ.get(TOKEN_ENV, "")
    if args.output.exists() and any(args.output.iterdir()):
        raise DiscoveryError("Output folder is nonempty. Choose a new folder; existing reports are not overwritten.")
    if args.fixture and not args.input:
        raise DiscoveryError("--fixture requires an explicitly synthetic --input file.")
    if not args.input and not args.allow_network:
        plan["token_configured"] = bool(secret)
        plan["blocker"] = None if secret else "MAPILLARY_ACCESS_TOKEN_NOT_CONFIGURED"
        args.output.mkdir(parents=True, exist_ok=True)
        write_json(args.output / "query_plan.json", redact(plan, secret))
        print(f"PLANNED_NOT_QUERIED: {len(plan['buildings'])} buildings. Coverage remains unknown.")
        if not secret:
            print("Live discovery blocked: MAPILLARY_ACCESS_TOKEN is not configured.")
        return plan
    if args.allow_network:
        if str(map_data.get("provenance", {}).get("kind", "")).startswith("SYNTHETIC"):
            raise DiscoveryError("Live queries are disabled for synthetic map fixtures.")
        raw = fetch_metadata(plan, cfg, secret)
        input_kind = "LIVE_MAPILLARY_API_METADATA"
        digest = None
    else:
        try:
            payload = args.input.read_bytes()
            raw = json.loads(payload)
        except (ValueError, UnicodeError):
            raise DiscoveryError("Input file is not valid JSON metadata.") from None
        input_kind = FIXTURE_KIND if args.fixture else "USER_SUPPLIED_CACHED_API_METADATA"
        digest = hashlib.sha256(payload).hexdigest()
    images, summary = normalize_metadata(raw, cfg, args.fixture, secret)
    report = rank_candidates(plan, images, summary, cfg, args.fixture)
    record = dict(input_kind=input_kind, network_used=bool(args.allow_network),
                  processed_utc=datetime.now(timezone.utc).isoformat(),
                  input_sha256=digest, query_performed=bool(args.allow_network),
                  targets_sha256=hashlib.sha256(args.targets.read_bytes()).hexdigest(),
                  map_sha256=hashlib.sha256(args.map.read_bytes()).hexdigest())
    cached_query = None
    if args.allow_network:
        cached_query = dict(endpoint=API, bbox=plan["bbox"], fields=list(FIELDS), limit=cfg["request_limit"])
    elif raw.get("kind") in ("SANITIZED_MAPILLARY_METADATA_CACHE", FIXTURE_KIND):
        parent = raw.get("provenance", {})
        if isinstance(parent, dict):
            record["upstream_cache"] = {k: parent[k] for k in
                                        ("input_kind", "processed_utc", "network_used", "query_performed",
                                         "targets_sha256", "map_sha256") if k in parent}
        query = raw.get("query")
        if isinstance(query, dict) and query.get("endpoint") == API:
            validate_bbox(query.get("bbox"))
            cached_query = dict(endpoint=API, bbox=query["bbox"])
    report["query_source"] = cached_query
    plan["status"] = "QUERIED_METADATA_ONLY" if args.allow_network else "OFFLINE_METADATA_RANKED_NO_LIVE_QUERY"
    plan["network_used"] = bool(args.allow_network)
    report["provenance"] = record
    report["config"] = cfg
    cache = dict(kind=FIXTURE_KIND if args.fixture else "SANITIZED_MAPILLARY_METADATA_CACHE",
                 images=images, summary=summary, provenance=record, query=cached_query)
    args.output.mkdir(parents=True, exist_ok=True)
    write_json(args.output / "query_plan.json", redact(plan, secret))
    write_json(args.output / "metadata.json", redact(cache, secret))
    write_json(args.output / "discovery.json", redact(report, secret))
    (args.output / "review.md").write_text(markdown_report(redact(report, secret)), encoding="utf-8")
    print(f"{report['kind']}: {len(images)} image metadata records, "
          f"{sum(bool(b['review_groups']) for b in report['buildings'])} buildings with review groups.")
    if not images:
        print("No usable image metadata in this bounded response; broader coverage is not established.")
    return report


def main():
    from tools.city_package import selected_asset, selected_manifest
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", type=Path, help="Defaults to selected city's sources/enrichment_targets.json")
    parser.add_argument("--map", type=Path, help="Defaults to selected city's map")
    parser.add_argument("--config", type=Path, default=ROOT / "config/mapillary.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--building-id", action="append")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--plan", action="store_true", help="Offline query plan (default)")
    source.add_argument("--input", type=Path, help="Cached API JSON; no network")
    source.add_argument("--allow-network", action="store_true", help="One live metadata query; no image pixels")
    parser.add_argument("--fixture", action="store_true", help="Require synthetic input marker")
    args = parser.parse_args()
    try:
        args.map = args.map or selected_asset("map")
        args.targets = args.targets or selected_manifest().parent / "sources/enrichment_targets.json"
        run(args)
    except (DiscoveryError, OSError, ValueError) as error:
        # Never print arbitrary transport exceptions, request headers or API bodies.
        message = str(error) if isinstance(error, DiscoveryError) else "Cannot read/write the requested local files."
        parser.exit(2, "Mapillary discovery: "+message+"\n")


if __name__ == "__main__":
    main()
