"""Bounded access to the offline exporter's flat, embedded triangle batches.

Later revisions append buffers while retaining old geometry. Index the encoded
payloads in place; never turn the complete revision history into Python strings
or decode all of its buffers to inspect a single mesh.
"""
import base64
import hashlib
import json
import mmap
from pathlib import Path
import re

import numpy as np

from tools.city_elevation import accessor
from tools.reconstruct import read_json

MAX_PACKED_BYTES = 384 * 1024**2
MAX_BUFFER_BYTES = 40 * 1024**2
MAX_METADATA_BYTES = 16 * 1024**2
MAX_BUFFERS = 64
PREFIX = "data:application/octet-stream;base64,"
START = ('"'+PREFIX).encode()
BASE64 = re.compile(rb"[A-Za-z0-9+/]+={0,2}")
WIDTHS = {(5126, "VEC3"): 12, (5126, "VEC2"): 8, (5123, "SCALAR"): 2, (5125, "SCALAR"): 4}


def inspection_metadata(path):
    """Dependency/material scans can skip payloads in large generated histories.

    General city packages also allow other glTF layouts. The narrower native
    importer calls EmbeddedGeometry directly and never uses this fallback.
    """
    if MAX_METADATA_BYTES < path.stat().st_size <= MAX_PACKED_BYTES:
        with path.open("rb") as source:
            generated = b'"Open Corners offline pipeline"' in source.read(256)
        if generated:
            try:
                return EmbeddedGeometry(path).doc
            except (ValueError, KeyError, TypeError, IndexError):
                # General package validation also handles non-flat exports.
                pass
    return read_json(path)


def distinct(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field in embedded geometry metadata.")
    return obj


def index_payloads(raw, budget):
    metadata, spans, cursor = bytearray(), [], 0
    while True:
        offset = raw.find(START, cursor)
        if offset < 0:
            if len(metadata)+len(raw)-cursor > budget:
                raise ValueError("Embedded geometry metadata exceeds its byte budget.")
            metadata.extend(raw[cursor:])
            break
        start = offset+len(START)
        end = raw.find(b'"', start)
        if (len(metadata)+start-cursor+64 > budget or len(spans) >= MAX_BUFFERS or
                end <= start or (end-start) % 4 or end-start > 4*((MAX_BUFFER_BYTES+2)//3) or
                not BASE64.fullmatch(raw, start, end)):
            raise ValueError("Malformed or over-budget embedded geometry payload.")
        size = (end-start)//4*3-raw[end-2:end].count(b"=")
        if not 0 < size <= MAX_BUFFER_BYTES:
            raise ValueError("Embedded geometry buffer exceeds its byte budget.")
        sha = hashlib.sha256(memoryview(raw)[start:end]).hexdigest()
        metadata.extend(raw[cursor:start])
        metadata.extend(sha.encode())
        spans.append((start, end, size, sha))
        cursor = end
    doc = json.loads(metadata, object_pairs_hook=distinct)
    # A matched string must be a buffer URI. Disallow substitution into other
    # fields, including escaped spellings of a marker and duplicate keys.
    if (not isinstance(doc, dict) or not spans or not isinstance(doc.get("buffers"), list) or
            len(doc["buffers"]) != len(spans) or
            any(entry != dict(byteLength=size, uri=PREFIX+sha) or type(entry["byteLength"]) is not int
                for entry, (_, _, size, sha) in zip(doc["buffers"], spans)) or
            PREFIX in json.dumps({k: v for k, v in doc.items() if k != "buffers"})):
        raise ValueError("Embedded geometry needs one indexed data URI per buffer.")
    return doc, spans


def check_layout(doc):
    if (set(doc) != {"asset", "scene", "scenes", "nodes", "meshes", "materials",
                     "buffers", "bufferViews", "accessors"} or
            doc["asset"] != dict(version="2.0", generator="Open Corners offline pipeline") or
            type(doc["scene"]) is not int or doc["scene"] != 0 or
            not 1 <= len(doc["nodes"]) == len(doc["meshes"]) <= 128 or
            doc["scenes"] != [dict(nodes=list(range(len(doc["nodes"]))))] or
            not 1 <= len(doc["materials"]) <= 128 or
            not 1 <= len(doc["accessors"]) == len(doc["bufferViews"]) <= 2048):
        raise ValueError("Unsupported packed scene; expected flat offline triangle geometry.")
    for i, (spec, view) in enumerate(zip(doc["accessors"], doc["bufferViews"])):
        width = WIDTHS.get((spec["componentType"], spec["type"]))
        idx, offset, count = view["buffer"], view["byteOffset"], spec["count"]
        if (not width or type(spec["componentType"]) is not int or spec["bufferView"] != i or
                set(spec)-{"bufferView", "componentType", "count", "type", "min", "max"} or
                set(view) != {"buffer", "byteOffset", "byteLength", "target"} or
                any(type(v) is not int for v in (idx, offset, count, view["byteLength"], spec["bufferView"])) or
                view["target"] != (34963 if spec["type"] == "SCALAR" else 34962) or
                not 0 <= idx < len(doc["buffers"]) or count <= 0 or offset < 0 or offset % min(width, 4) or
                view["byteLength"] != width*count or offset+width*count > doc["buffers"][idx]["byteLength"]):
            raise ValueError("Embedded geometry accessor exceeds its declared buffer or view.")
    for i, node in enumerate(doc["nodes"]):
        mesh = doc["meshes"][i]
        primitive, = mesh["primitives"]
        attrs = primitive["attributes"]
        ids = [*attrs.values(), primitive["indices"]]
        if (type(node["mesh"]) is not int or node["mesh"] != i or set(node)-{"name", "mesh", "extras"} or
                set(mesh) != {"name", "primitives"} or node["name"] != mesh["name"] or
                set(primitive) != {"attributes", "indices", "material"} or
                type(primitive["material"]) is not int or not 0 <= primitive["material"] < len(doc["materials"]) or
                set(attrs) not in ({"POSITION", "NORMAL"}, {"POSITION", "NORMAL", "TEXCOORD_0"}) or
                any(type(a) is not int or not 0 <= a < len(doc["accessors"]) for a in ids) or
                doc["accessors"][primitive["indices"]]["type"] != "SCALAR" or
                doc["accessors"][primitive["indices"]]["count"] % 3 or
                any(doc["accessors"][a]["type"] != ("VEC2" if k == "TEXCOORD_0" else "VEC3") or
                    doc["accessors"][a]["count"] != doc["accessors"][attrs["POSITION"]]["count"]
                    for k, a in attrs.items())):
            raise ValueError("Unsupported embedded triangle mesh or attribute layout.")


class EmbeddedGeometry:
    """Read-only metadata with payload fingerprints and lazy individual buffers."""

    def __init__(self, path, metadata_budget=MAX_METADATA_BYTES):
        self.path = Path(path)
        with self.path.open("rb") as source:
            if not 0 < source.seek(0, 2) <= MAX_PACKED_BYTES:
                raise ValueError("Packed geometry exceeds its byte budget.")
            with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as raw:
                self.doc, self.spans = index_payloads(raw, min(metadata_budget, MAX_METADATA_BYTES))
        check_layout(self.doc)

    def buffer(self, index, maximum=MAX_BUFFER_BYTES):
        start, end, size, sha = self.spans[index]
        if size > maximum:
            raise ValueError("Selected geometry buffer exceeds its byte budget.")
        with self.path.open("rb") as source:
            source.seek(start)
            payload = source.read(end-start)
        if len(payload) != end-start or hashlib.sha256(payload).hexdigest() != sha:
            raise ValueError("Embedded geometry changed after indexing.")
        return base64.b64decode(payload, validate=True)

    def mesh(self, index, *, sequential=False):
        doc = self.doc
        primitive, = doc["meshes"][index]["primitives"]
        attrs = primitive["attributes"]
        buffers = [None]*len(self.spans)

        def read(key):
            spec = doc["accessors"][key]
            buffer = doc["bufferViews"][spec["bufferView"]]["buffer"]
            if buffers[buffer] is None:
                buffers[buffer] = self.buffer(buffer)
            return accessor(doc, buffers, key)

        points = read(attrs["POSITION"])
        ids = read(primitive["indices"]).ravel()
        if (not np.isfinite(points).all() or not np.isfinite(read(attrs["NORMAL"])).all() or
                ids.max() >= len(points) or
                sequential and not np.array_equal(ids, np.arange(len(points), dtype=np.uint32))):
            raise ValueError("Invalid embedded positions, normals or triangle ownership.")
        return points if sequential else points[ids]
