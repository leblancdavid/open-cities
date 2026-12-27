"""Bounded package resources, shared large-scene checks and native snapshots."""
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import tempfile

from tools.city_package import asset_path, digest, validate
from tools.embedded_geometry import EmbeddedGeometry, MAX_PACKED_BYTES, exporter_header
from tools.reconstruct import ROOT, read_json

MAX_RESOURCE_BYTES = 128 * 1024**2
MAX_JSON_BYTES = 16 * 1024**2
MAX_PACKAGE_BYTES = 2 * 1024**3
LARGE_CAPABILITY = "large_embedded_scene_import_v1"
ALLOWED = {".json", ".geojson", ".gltf", ".glb", ".bin", ".png", ".jpg", ".jpeg",
           ".md", ".txt", ".svg"}


def archived_occupancy_asset(city, relative):
    """Only historical exporter evidence; these paths cannot be runtime assets."""
    return (relative in {"occupancy/cars.glb", "occupancy/export.log"} and
            bool(city.get("terrain_migration") and city.get("occupancy")) and
            city.get("scene") != relative and
            all(row.get("scene") != relative for field in ("visual_overrides", "visual_layers")
                for row in city.get(field, [])))


def resource_document(city, relative, doc):
    """Ignore the known Godot wrapper marker during validation, never on disk."""
    archived = "occupancy/cars.glb"
    identity = hashlib.sha256((archived+"[0, 0, 0]").encode()).hexdigest()[:20]
    active = (relative == f"terrain/{identity}.gltf" and city.get("terrain_migration") and city.get("occupancy") and
              {"scene": relative, "attribution": "occupancy/ATTRIBUTION.md"} in city.get("visual_layers", []))
    if ((active or relative == archived and archived_occupancy_asset(city, relative)) and
            isinstance(doc, dict) and "Godot" in doc.get("asset", {}).get("generator", "") and
            doc.get("extensionsUsed") == ["GODOT_single_root"]):
        nodes = doc.get("nodes", [])
        if (doc.get("scenes") == [{"nodes": [0]}] and len(nodes) > 1 and
                nodes[0] == dict(name="ParkedCars", children=list(range(1, len(nodes)))) and
                all(node.get("name") == f"ParkedCars_{i:02d}" and "mesh" in node
                    for i, node in enumerate(nodes[1:]))):
            return {key: value for key, value in doc.items() if key != "extensionsUsed"}
    return doc


def combined_document(manifest, city, relative):
    """Check a large expansion base by replaying the merge on indexed buffer fingerprints."""
    from tools.map_expansion_build import CAPABILITY, expansion_key, merge_scene
    from tools.map_generator import signature

    limits = read_json(ROOT/"config/map_generator.json")["capabilities"]["indexed_expansion_base_v1"]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Indexed expansion bases require the bounded assembly capability.")
    prefix = relative.removesuffix("/combined.gltf")

    def pinned(name, maximum):
        if name not in city["files"]:
            raise ValueError("Missing indexed expansion base evidence: "+name)
        path = asset_path(manifest, name)
        if path.stat().st_size > maximum or digest(path) != city["files"][name]:
            raise ValueError("Changed or over-budget indexed expansion base evidence: "+name)
        return path

    def index(name):
        path = pinned(name, min(MAX_RESOURCE_BYTES, limits["maximum_scene_bytes"]))
        return EmbeddedGeometry(path, MAX_JSON_BYTES, mesh_limit=limits["maximum_meshes"],
                                accessor_limit=limits["maximum_accessors"]).doc

    report = read_json(pinned(prefix+"/report.json", MAX_JSON_BYTES))
    hashes = ("parent_manifest_sha256", "source_cache_sha256", "framework_sha256")
    if not isinstance(report, dict) or any(not re.fullmatch("[0-9a-f]{64}", str(report.get(k))) for k in hashes):
        raise ValueError("Missing indexed expansion base lineage.")
    key = expansion_key(*(report[k] for k in hashes))
    previous, added = report.get("parent_scene"), report.get("added_scene")
    if (not isinstance(previous, str) or not previous.endswith(".gltf") or
            report.get("kind") != "MAP_GENERATOR_BLOCKOUT_EXPANSION" or report.get("capability") != CAPABILITY or
            prefix != "expansions/"+key or report.get("combined_scene") != relative or
            added != prefix+"/additions.gltf" or previous in (relative, added) or
            report["source_cache_sha256"] != city["files"].get(prefix+"/sources/expansion_cache.json") or
            (relative == city["scene"] and city.get("expansion") != prefix+"/report.json") or
            any(row["scene"] == relative for field in ("visual_overrides", "visual_layers")
                for row in city.get(field, []))):
        raise ValueError("Invalid indexed expansion base ownership or assembly evidence.")
    current = index(relative)
    expected = merge_scene(index(previous), index(added), "expansion_"+key+"_")
    if signature(current) != signature(expected):
        raise ValueError("Indexed expansion base differs from the exact archived scene merge.")
    return current


def gltf_document(path, *, manifest=None, city=None, relative=None):
    """Read only glTF 2.0 JSON and the optional bounded GLB BIN chunk."""
    if path.suffix.lower() != ".glb":
        if path.stat().st_size > MAX_JSON_BYTES:
            # The offline exporter's append-only mesh buffers are independently
            # bounded. Only the indexed metadata enters the dependency scan.
            if path.stat().st_size > MAX_RESOURCE_BYTES:
                raise ValueError("Native glTF exceeds its resource byte budget.")
            if manifest is not None and re.fullmatch(r"expansions/[0-9a-f]{16}/combined\.gltf", relative):
                return combined_document(manifest, city, relative), None
            return EmbeddedGeometry(path, MAX_JSON_BYTES).doc, None
        return read_json(path), None
    raw = path.read_bytes()
    if len(raw) < 20 or struct.unpack_from("<4sII", raw) != (b"glTF", 2, len(raw)):
        raise ValueError("Invalid GLB header/version/length.")
    offset, chunks = 12, []
    while offset < len(raw):
        if offset + 8 > len(raw):
            raise ValueError("Truncated GLB chunk.")
        length, kind = struct.unpack_from("<II", raw, offset)
        offset += 8
        if length % 4 or offset + length > len(raw):
            raise ValueError("Invalid GLB chunk length.")
        chunks.append((kind, raw[offset:offset+length]))
        offset += length
    if ([kind for kind, _ in chunks] not in ([0x4e4f534a], [0x4e4f534a, 0x004e4942]) or
            len(chunks[0][1]) > MAX_JSON_BYTES):
        raise ValueError("Unsupported GLB chunks or JSON budget.")
    return json.loads(chunks[0][1]), chunks[1][1] if len(chunks) == 2 else None


def restricted(value):
    if isinstance(value, dict):
        extras = value.get("extras", {})
        known = (isinstance(extras, dict) and set(extras) <= {"inferred", "surface_roles"} and
                 ("inferred" not in extras or type(extras["inferred"]) is bool) and
                 ("surface_roles" not in extras or isinstance(extras["surface_roles"], list) and
                  all(isinstance(role, str) for role in extras["surface_roles"])))
        return (not known or any(k in value for k in ("extensions", "extensionsUsed", "extensionsRequired")) or
                any(restricted(item) for item in value.values()))
    return isinstance(value, list) and any(restricted(item) for item in value)


def large_policy():
    policy = read_json(ROOT / "config/map_generator.json")["capabilities"][LARGE_CAPABILITY]
    if policy["status"] != "available_with_review_limits" or policy["automatic_selection"] is not False:
        raise ValueError("Large scene import requires its review-limited capability.")
    return policy


def large_scene_inventory(city, paths, sizes):
    """Charge all large assets, including archives, before decoding any geometry."""
    large = sorted(key for key, size in sizes.items() if size > MAX_RESOURCE_BYTES)
    if not large:
        return {}
    limits = large_policy()
    if len(large) > limits["maximum_scenes"]:
        raise ValueError("Large scene count exceeds its package budget.")
    # This runs before general manifest validation. Never let a document
    # reader treat one of these large files as a map, report or base scene.
    ordinary = {value for value in city.values() if isinstance(value, str)}
    instances = Counter()
    for field in ("visual_overrides", "visual_layers"):
        entries = city.get(field, [])
        if not isinstance(entries, list):
            raise ValueError("Expected an array of visual descriptors: "+field)
        for row in entries:
            if not isinstance(row, dict) or not isinstance(row.get("scene"), str):
                raise ValueError("Missing visual scene reference: "+field)
            instances[row["scene"]] += 1
            if isinstance(row.get("attribution"), str):
                ordinary.add(row["attribution"])
    batches, records = {}, {}
    decoded = imported = instanced = 0
    for relative in large:
        path = paths[relative]
        if (relative in ordinary or Path(relative).suffix != ".gltf" or path.suffix != ".gltf" or
                sizes[relative] > MAX_PACKED_BYTES or not exporter_header(path)):
            raise ValueError("Native resource exceeds its ordinary byte budget: "+relative)
        try:
            batch = EmbeddedGeometry(path, MAX_JSON_BYTES)
            if restricted(batch.doc):
                raise ValueError("Unsupported large scene extras or extensions.")
            meshes = batch.batch_triangles()
        except (KeyError, IndexError, TypeError, AttributeError, ValueError, RecursionError) as error:
            raise ValueError(f"Unsupported large scene {relative}: {error}") from error
        amount = sum(span[2] for span in batch.spans)
        triangles = sum(meshes.values())
        decoded += amount
        imported += triangles
        instanced += instances[relative]*triangles
        if decoded > limits["maximum_decoded_bytes"]:
            raise ValueError("Large scene decoded history exceeds its package byte budget.")
        if triangles > limits["maximum_scene_triangles"] or imported > limits["maximum_import_triangles"]:
            raise ValueError("Large scene import exceeds its triangle budget.")
        if instanced > limits["maximum_instanced_triangles"]:
            raise ValueError("Large scene instances exceed their triangle budget.")
        records[relative] = dict(sha256=city["files"][relative], meshes=meshes, instances=instances[relative],
                                 bytes=sizes[relative], decoded_bytes=amount)
        batches[relative] = batch
    for batch in batches.values():
        batch.check_batch_payloads()
    return records


def resource_inventory(manifest):
    """Apply file and package budgets before general validation or copying."""
    manifest = Path(manifest)
    if manifest.stat().st_size > MAX_JSON_BYTES:
        raise ValueError("Native manifest exceeds its byte budget.")
    data = read_json(manifest)
    if not isinstance(data, dict):
        raise ValueError("Native manifest must be an object.")
    files = data.get("files", {})
    if not isinstance(files, dict) or len(files) > 8192:
        raise ValueError("Native package exceeds its file/byte budget.")
    paths = {relative: asset_path(manifest, relative) for relative in files}
    sizes = {key: path.stat().st_size for key, path in paths.items()}
    if sum(sizes.values()) + manifest.stat().st_size > MAX_PACKAGE_BYTES:
        raise ValueError("Native resource/package exceeds its byte budget.")
    return data, paths, large_scene_inventory(data, paths, sizes)


def inspect_snapshot(manifest):
    data, paths, large = resource_inventory(manifest)
    for relative, path in paths.items():
        if relative in large:
            continue  # The narrower profile has already checked all URI and metadata fields.
        if path.suffix.lower() not in ALLOWED and not archived_occupancy_asset(data, relative):
            raise ValueError("Unsupported native resource type: "+relative)
        if path.suffix.lower() not in (".gltf", ".glb"):
            continue
        document, binary = gltf_document(path, manifest=manifest, city=data, relative=relative)
        if not isinstance(document, dict) or document.get("asset", {}).get("version") != "2.0":
            raise ValueError("Native snapshot requires glTF 2.0.")
        if restricted(resource_document(data, relative, document)):
            raise ValueError("Native glTF requires known extras and no extensions.")
        buffers = document.get("buffers", [])
        for index, entry in enumerate(buffers + document.get("images", [])):
            uri = entry.get("uri")
            is_buffer = index < len(buffers)
            if uri is None:
                if is_buffer and (index != 0 or binary is None or
                                  type(entry.get("byteLength")) is not int or
                                  not 0 <= len(binary) - entry["byteLength"] <= 3):
                    raise ValueError("Missing/invalid GLB binary buffer.")
                if not is_buffer and "bufferView" not in entry:
                    raise ValueError("Native glTF image requires URI or bufferView.")
                continue
            if not isinstance(uri, str):
                raise ValueError("Invalid native dependency URI.")
            if uri.startswith("data:"):
                if not uri.startswith(("data:application/octet-stream;base64,",
                                       "data:application/gltf-buffer;base64,",
                                       "data:image/png;base64,", "data:image/jpeg;base64,")):
                    raise ValueError("Unsupported embedded native dependency.")
                continue
            # Deliberately no URL decoding, parent traversal, query strings or aliases.
            if any(c in uri for c in ("%", "?", "#", "\\", ":")) or any(
                    p in ("", ".", "..") for p in uri.split("/")) or uri.startswith("/"):
                raise ValueError("Unsafe native dependency URI: "+uri)
            dependency = str(PurePosixPath(relative).parent / uri)
            suffixes = {".bin"} if is_buffer else {".png", ".jpg", ".jpeg"}
            if Path(dependency).suffix.lower() not in suffixes:
                raise ValueError("Unsupported native dependency type: "+dependency)
            if dependency not in paths:
                raise ValueError("Missing/unhashed native dependency: "+dependency)
            if is_buffer and paths[dependency].stat().st_size != entry.get("byteLength"):
                raise ValueError("Native buffer byteLength mismatch.")
    if validate(manifest) != data:
        raise ValueError("Package changed during native inspection.")
    return data, large


def inspect_package(manifest):
    return inspect_snapshot(manifest)[0]


def copy_snapshot(manifest, output):
    """Copy manifest-listed bytes only; never copy import sidecars or scripts."""
    manifest, output = Path(manifest).resolve(), Path(output).resolve()
    original = digest(manifest)
    city = inspect_package(manifest)
    if (output.exists() or output.is_relative_to(manifest.parent) or
            manifest.parent.is_relative_to(output)):
        raise ValueError("Native snapshot destination must be new and separate.")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".native-resources-", dir=output.parent))
    try:
        for relative in ("city.json", *city["files"]):
            target = temporary / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(manifest if relative == "city.json" else asset_path(manifest, relative), target)
        if (digest(temporary / "city.json") != original or digest(manifest) != original or
                inspect_package(temporary / "city.json") != city):
            raise ValueError("Package changed during native snapshot.")
        if output.exists():
            raise ValueError("Native snapshot destination appeared during copy.")
        temporary.rename(output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)  # Only this call's private staging directory.
    return output / "city.json"
