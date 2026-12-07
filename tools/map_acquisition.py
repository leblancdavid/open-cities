"""Bounded, opt-in source acquisition for the offline generator; no retry loop."""
from datetime import datetime, timezone
import math
from pathlib import Path
import re
import shutil
import tempfile

from tools.city_package import asset_path, digest, validate
from tools.fetch_osm import bbox_query, download_bbox, normalize
from tools.map_generator import (atomic_json, signature, stage_names, toolchain, tree_hashes,
                                 validate_lane_markings, validate_scenery_passes)
from tools.reconstruct import ROOT, read_json
from tools.terrain_elevation import acquire_for_area


def initialize(job, bbox, city_id, name, config=None, seed="open-corners-v1", *, parent=None,
               quality="blockout", lane_markings=None, scenery_passes=None):
    stage_names(quality)
    validate_lane_markings(quality, lane_markings)
    if scenery_passes is not None:
        validate_scenery_passes(quality, scenery_passes)
    if parent is not None and quality != "blockout":
        raise ValueError("Parent-aware acquisition uses the separate expansion pipeline.")
    if (not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or any(
            isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) for v in bbox)):
        raise ValueError("Acquisition requires four finite WGS84 bbox values.")
    bbox_query(bbox)  # Existing 1 km / 0.5 km² provider limits, before any network.
    if (not isinstance(city_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", city_id) or
            not isinstance(name, str) or not name.strip() or not isinstance(seed, str) or not seed):
        raise ValueError("Acquisition requires a valid city id, display name and seed.")
    job = Path(job)
    folder = job / "acquisition"
    folder.mkdir()
    parent_record = None
    origin = [(bbox[0]+bbox[2])/2, (bbox[1]+bbox[3])/2]
    if parent is not None:
        parent = Path(parent).resolve()
        if not parent.is_relative_to(job.resolve()) or config is not None:
            raise ValueError("Parent-aware acquisition requires a frozen job-local parent and inherited settings.")
        city = validate(parent)
        data = read_json(asset_path(parent, city["map"]))
        origin = data["georeference"]["origin_lon_lat"]
        atomic_json(folder / "map_config.json", data["config"])
        parent_record = dict(manifest=parent.relative_to(job.resolve()).as_posix(),
                             sha256=digest(parent), files_sha256=signature(city["files"]))
    else:
        config = Path(config) if config else ROOT / "config/map.json"
        if config.stat().st_size > 128 * 1024 * 1024:
            raise ValueError("Acquisition configuration is oversized.")
        read_json(config)
        shutil.copyfile(config, folder / "map_config.json")
    request = dict(bbox=list(bbox), origin_lon_lat=origin,
                   recipe=dict(schema_version=1, id=city_id, name=name, quality=quality, seed=seed),
                   config_sha256=digest(folder / "map_config.json"), toolchain=toolchain())
    if lane_markings is not None:
        request["recipe"]["lane_markings"] = lane_markings
    if scenery_passes is not None:
        request["recipe"]["scenery_passes"] = scenery_passes
    if parent_record:
        request["parent"] = parent_record
    atomic_json(folder / "request.json", request)
    state = dict(schema_version=1, kind="MAP_GENERATOR_ACQUISITION", status="awaiting_download",
                 **request, request_sha256=signature(request),
                 stages={key: dict(status="pending", attempts=0) for key in ("osm", "elevation", "source")})
    atomic_json(job / "acquisition.json", state)


def load(job):
    job = Path(job)
    state = read_json(job / "acquisition.json")
    if state.get("schema_version") != 1 or state.get("kind") != "MAP_GENERATOR_ACQUISITION":
        raise ValueError("Unsupported acquisition journal.")
    request = read_json(job / "acquisition/request.json")
    if (signature(request) != state.get("request_sha256") or
            any(state.get(key) != value for key, value in request.items())):
        raise ValueError("Frozen acquisition request changed.")
    if state["toolchain"] != toolchain():
        raise ValueError("Acquisition toolchain changed; start a new job revision.")
    if digest(job / "acquisition/map_config.json") != state["config_sha256"]:
        raise ValueError("Acquisition configuration changed.")
    if state.get("parent"):
        parent = asset_path(job / "acquisition.json", state["parent"]["manifest"])
        city = validate(parent)
        if (digest(parent) != state["parent"]["sha256"] or
                signature(city["files"]) != state["parent"]["files_sha256"]):
            raise ValueError("Frozen acquisition parent changed.")
    return state


def checkpoint(job, entry):
    for relative, expected in entry["files"].items():
        if digest(asset_path(job / "acquisition.json", relative)) != expected:
            raise ValueError("Acquisition checkpoint changed: " + relative)
    folder = (job / entry["folder"]).resolve()
    if not folder.is_relative_to(job.resolve()) or tree_hashes(folder) != {
            Path(key).relative_to(entry["folder"]).as_posix(): value for key, value in entry["files"].items()}:
        raise ValueError("Acquisition checkpoint inventory changed.")
    return folder


def prepare(job, allow_download=False):
    """Resume capture; completed raw OSM is reused when elevation needs retry."""
    job = Path(job)
    state = load(job)

    def step(name, action, network=True):
        entry = state["stages"][name]
        if entry["status"] == "succeeded":
            return checkpoint(job, entry)
        if network and not allow_download:
            state["status"] = "awaiting_download"
            atomic_json(job / "acquisition.json", state)
            raise ValueError("Acquisition needs --allow-download; no network request was made.")
        attempts = job / "acquisition/attempts"
        attempts.mkdir(exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix=name + "-", dir=attempts))
        entry.update(status="running", attempts=entry["attempts"] + 1)
        entry.pop("error", None)
        state["status"] = "running"
        atomic_json(job / "acquisition.json", state)
        try:
            action(output)
            entry.update(status="succeeded", folder=output.relative_to(job).as_posix(),
                         files={(output.relative_to(job) / key).as_posix(): value
                                for key, value in tree_hashes(output).items()})
        except (Exception, KeyboardInterrupt) as error:
            entry.update(status="failed", error=type(error).__name__)
            state["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
            atomic_json(job / "acquisition.json", state)
            raise
        atomic_json(job / "acquisition.json", state)
        return output

    def osm(output):
        query, payload, raw = download_bbox(state["bbox"], allow_download=True)
        data, warnings = normalize(raw, state["bbox"])
        if not data["features"]:
            raise ValueError("No usable OSM features in response.")
        (output / "overpass.json").write_bytes(payload)
        atomic_json(output / "layout.geojson", data)
        atomic_json(output / "manifest.json", dict(
            schema_version=1, source_type="openstreetmap",
            contributor="OpenStreetMap contributors", attribution="© OpenStreetMap contributors",
            license="ODbL-1.0", license_url="https://opendatacommons.org/licenses/odbl/1-0/",
            source_url="https://www.openstreetmap.org/copyright",
            endpoint="https://overpass-api.de/api/interpreter", http_method="GET",
            query=query, bbox=state["bbox"], origin_lon_lat=state["origin_lon_lat"],
            retrieved_utc=datetime.now(timezone.utc).isoformat(),
            raw_sha256=digest(output / "overpass.json"),
            feature_ids=sorted(feature["id"] for feature in data["features"]),
            normalization_warnings=warnings))

    raw_source = step("osm", osm)
    data = read_json(raw_source / "layout.geojson")
    inherited = (dict(previous_city=asset_path(job / "acquisition.json", state["parent"]["manifest"]))
                 if state.get("parent") else {})
    elevation = step("elevation", lambda output: acquire_for_area(
        data, state["bbox"], state["origin_lon_lat"], output / "elevation", **inherited))

    def source(output):
        for filename in ("overpass.json", "layout.geojson"):
            shutil.copyfile(raw_source / filename, output / filename)
        # Only allow validated local dependencies, never copy a provider/cache folder.
        elevation_path = elevation / "elevation/elevation.json"
        dem = read_json(elevation_path)
        for relative in ("elevation.json", *(tile["path"] for tile in dem["provenance"]["source_tiles"])):
            target = output / "elevation" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_path(elevation_path, relative), target)
        manifest = read_json(raw_source / "manifest.json")
        manifest["elevation"] = "elevation/elevation.json"
        if state.get("parent"):
            shutil.copyfile(asset_path(elevation_path, "previous_support.json"),
                            output / "elevation/previous_support.json")
            manifest["terrain_state"] = "elevation/previous_support.json"
        (output / "elevation/ATTRIBUTION.md").write_text(
            dem["provenance"]["attribution"] + "\n", encoding="utf-8")
        atomic_json(output / "manifest.json", manifest)
        recipe = dict(state["recipe"], input="layout.geojson", manifest="manifest.json",
                      config=(job / "acquisition/map_config.json").resolve().as_posix())
        atomic_json(output / "request.json", recipe)

    ready = step("source", source, network=False)
    state["status"] = "captured"
    atomic_json(job / "acquisition.json", state)
    return ready / "request.json"
