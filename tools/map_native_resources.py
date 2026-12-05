"""Bounded data-only resource profile for native snapshots, not game installation."""
import json
from pathlib import Path, PurePosixPath
import shutil
import struct
import tempfile

from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json

MAX_RESOURCE_BYTES = 128 * 1024**2
MAX_JSON_BYTES = 16 * 1024**2
MAX_PACKAGE_BYTES = 2 * 1024**3
ALLOWED = {".json", ".geojson", ".gltf", ".glb", ".bin", ".png", ".jpg", ".jpeg",
           ".md", ".txt", ".svg"}


def gltf_document(path):
    """Read only glTF 2.0 JSON and the optional bounded GLB BIN chunk."""
    if path.suffix.lower() != ".glb":
        if path.stat().st_size > MAX_JSON_BYTES:
            raise ValueError("Native glTF JSON exceeds its byte budget.")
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


def inspect_package(manifest):
    manifest = Path(manifest)
    if manifest.stat().st_size > MAX_JSON_BYTES:
        raise ValueError("Native manifest exceeds its byte budget.")
    data = read_json(manifest)
    if not isinstance(data, dict):
        raise ValueError("Native manifest must be an object.")
    files = data.get("files", {})
    if not isinstance(files, dict) or len(files) > 8192 or manifest.stat().st_size > MAX_JSON_BYTES:
        raise ValueError("Native package exceeds its file/byte budget.")
    paths = {relative: asset_path(manifest, relative) for relative in files}
    sizes = [path.stat().st_size for path in paths.values()]
    if (any(size > MAX_RESOURCE_BYTES for size in sizes) or
            sum(sizes) + manifest.stat().st_size > MAX_PACKAGE_BYTES):
        raise ValueError("Native resource/package exceeds its byte budget.")
    for relative, path in paths.items():
        if path.suffix.lower() not in ALLOWED:
            raise ValueError("Unsupported native resource type: "+relative)
        if path.suffix.lower() not in (".gltf", ".glb"):
            continue
        document, binary = gltf_document(path)
        if not isinstance(document, dict) or document.get("asset", {}).get("version") != "2.0":
            raise ValueError("Native snapshot requires glTF 2.0.")
        if restricted(document):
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
    return validate(manifest)


def copy_snapshot(manifest, output):
    """Copy manifest-listed bytes only; never copy import sidecars or scripts."""
    manifest, output = Path(manifest).resolve(), Path(output).resolve()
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
        if digest(temporary / "city.json") != digest(manifest) or inspect_package(temporary / "city.json") != city:
            raise ValueError("Package changed during native snapshot.")
        if output.exists():
            raise ValueError("Native snapshot destination appeared during copy.")
        temporary.rename(output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)  # Only this call's private staging directory.
    return output / "city.json"
