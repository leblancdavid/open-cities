"""Synthetic terrain expansions with an archived glTF and a twice-instanced large batch."""
import argparse
import re
import unittest

import numpy as np

from tests.export_reviewed_expansion_fixture import add_reviewed_assets
from tests.test_map_constrained_expansion import capture
from tests.test_map_expansion_build import fixture
from tools.city_coverage import publish
from tools.city_elevation import accessor, embedded_buffers
from tools.city_package import asset_path, digest, validate
from tools.gltf_mesh import set_mesh
from tools.map_expansion_build import build
from tools.map_generator import copy_package
from tools.reconstruct import ROOT, read_json, write_json
from tools.terrain_elevation import SupportGrid

ACTIVE = "reviewed_fixture/bench.gltf"
ARCHIVE = "reviewed_fixture/history.gltf"
FIRST = [-.0011, -.0007, .0018, .0015]
REPEAT = [-.0016, -.0009, .0024, .0018]


def subdivide(doc, levels):
    """Retessellate the fixture's existing shared kit without moving its faces."""
    buffers = embedded_buffers(doc)
    for mesh in doc["meshes"]:
        primitive, = mesh["primitives"]
        indices = accessor(doc, buffers, primitive["indices"]).ravel()
        points, normals = (accessor(doc, buffers, primitive["attributes"][key])[indices].reshape(-1, 3, 3)
                           for key in ("POSITION", "NORMAL"))
        for _ in range(levels):
            a, b, c = points.transpose(1, 0, 2)
            ab, bc, ca = (a+b)/2, (b+c)/2, (c+a)/2
            points = np.stack([a, ab, ca, ab, b, bc, ca, bc, c, ab, bc, ca], axis=1).reshape(-1, 3, 3)
            normals = np.repeat(normals, 4, axis=0)
        yield mesh["name"], points, normals


def decorate(parent, levels=5):
    add_reviewed_assets(parent)
    city = validate(parent)
    doc = read_json(asset_path(parent, ACTIVE))
    surfaces = list(subdivide(doc, levels))
    for revision in range(8):
        for name, points, normals in surfaces:
            # Append revisions in different triangle orders, exactly like the
            # shared editor retaining superseded buffers in its output.
            p, n = (np.roll(values, revision, axis=0).reshape(-1, 3) for values in (points, normals))
            set_mesh(doc, name, p, n, np.arange(len(p)))
        if revision >= 6:
            key = ARCHIVE if revision == 6 else ACTIVE
            write_json(parent.parent/key, doc)
            city["files"][key] = digest(parent.parent/key)
    data = read_json(asset_path(parent, city["map"]))
    grid = SupportGrid(data["terrain"]["support_grid"])
    city["visual_layers"].append(dict(city["visual_layers"][0], id="fixture/second-bench",
                                      anchor_id="fixture/second", translation=[-35, grid.height(-35, -20), -20]))
    write_json(parent, city)
    publish(parent, "reviewed_fixture/large_coverage")


def repeat_source(case):
    road = next(row for row in case.raw["elements"] if row["id"] == 100)
    road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = REPEAT[0], REPEAT[2]
    case.raw["elements"].append(dict(type="way", id=103, tags={"building": "yes"}, geometry=[
        dict(lon=x, lat=y) for x, y in [(.0021, .0011), (.00218, .0011), (.00218, .00118),
                                       (.0021, .00118), (.0021, .0011)]]))
    case.raw["elements"].reverse()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        parser.error("Use a simple lowercase suffix.")
    folder = ROOT/("work/large_expansion_"+args.suffix)
    folder.mkdir(parents=True, exist_ok=False)
    owner = unittest.TestCase()
    try:
        case, cache = fixture(owner, decorate_parent=decorate, bounds=FIRST)
        parent = copy_package(case.parent, folder/"parent")
        previous = None
        for name in ("first", "repeat"):
            if name == "repeat":
                repeat_source(case)
                cache = capture(case, parent, REPEAT, "more")
            report = build(parent, cache, folder/name, preserve_reviewed=True)
            proof = report["reviewed_preservation"]
            if (len(proof["large_scenes"]) != 2 or proof["large_scenes"][ACTIVE]["instances"] != 2 or
                    proof["large_scenes"][ARCHIVE]["instances"] or previous and previous != proof):
                raise ValueError("Incomplete or changed inherited large batches.")
            previous = proof
            parent = folder/name/"city.json"
            print(parent, report["counts"], proof["vertices"], proof["triangles"], flush=True)
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
