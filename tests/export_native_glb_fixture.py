"""Network-free GLB-bearing package fixture for isolated native verification."""
import argparse
import base64
import json
from pathlib import Path
import struct

from tools.city_package import digest
from tools.reconstruct import read_json, write_json


def encode_glb(document, binary=None):
    payload = json.dumps(document, separators=(",", ":")).encode()
    payload += b" " * (-len(payload) % 4)
    chunks = struct.pack("<II", len(payload), 0x4e4f534a) + payload
    if binary is not None:
        binary += b"\0" * (-len(binary) % 4)
        chunks += struct.pack("<II", len(binary), 0x004e4942) + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def convert_scene(manifest, external=False):
    """Only mutate a newly generated, test-owned fixture."""
    city = read_json(manifest)
    source = manifest.parent / city["scene"]
    document = read_json(source)
    binary = base64.b64decode(document["buffers"][0].pop("uri").split(",", 1)[1])
    target = source.with_suffix(".glb")
    if external:
        dependency = source.with_suffix(".bin")
        dependency.write_bytes(binary)
        document["buffers"][0]["uri"] = dependency.name
        city["files"][dependency.name] = digest(dependency)
    target.write_bytes(encode_glb(document, None if external else binary))
    city["scene"] = target.name
    city["files"][target.name] = digest(target)
    write_json(manifest, city)
    return target


def main():
    from tools import map_generator as generator
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    generator.run(Path("examples/generator_fixture/request.json"), args.job)
    manifest = generator.export(args.job, args.output)
    convert_scene(manifest)
    print(manifest)


if __name__ == "__main__":
    main()
