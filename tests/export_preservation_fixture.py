"""Export paired offline expansions for native landscape, approval and base scene checks."""
import argparse
import re
import unittest

from tests import test_map_approved_overrides as buildings, test_map_expansion_capacity as dense
from tests import test_map_landscape_preservation as water
from tools.map_expansion_build import build
from tools.map_generator import copy_package
from tools.map_native_resources import MAX_JSON_BYTES
from tools.map_native_validation import layer_proof
from tools.reconstruct import ROOT


def export(owner, profile, folder):
    folder.mkdir(parents=True)
    if profile == "dense":
        case, cache = dense.fixture(owner, bounds=dense.FIRST,
                                    decorate_parent=lambda parent: dense.dense_parent(parent, full=True))
    else:
        case = buildings.approved_fixture(owner) if profile == "approved" else water.landscape_fixture(owner)
        bounds = buildings.BOUNDS if profile == "approved" else water.BOUNDS
        cache = water.capture(case, case.parent, bounds)
    parent = copy_package(case.parent, folder/"parent")
    first = None
    for name in ("first", "repeat"):
        if name == "repeat":
            if profile == "dense":
                dense.repeat_source(case)
                bounds = dense.REPEAT
            elif profile == "approved":
                buildings.repeat_source(case)
                bounds = buildings.REPEAT_BOUNDS
            else:
                bounds = water.expand_again(case)
            cache = water.capture(case, parent, bounds, "more")
        result = build(parent, cache, folder/name, preserve_reviewed=True)
        if profile == "dense":
            if (folder/name/result["combined_scene"]).stat().st_size <= MAX_JSON_BYTES:
                raise ValueError("Dense expansion did not cross the indexing threshold.")
        else:
            proof = layer_proof(result, "approved_overrides" if profile == "approved" else "landscape")
            if not proof or first and proof != first:
                raise ValueError("Missing or changed "+profile+" evidence.")
            first = proof
        parent = folder/name/"city.json"
        print(parent, result["counts"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("dense", "approved", "water"))
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        parser.error("Use a simple lowercase suffix.")
    owner = unittest.TestCase()
    try:
        export(owner, args.profile, ROOT/"work"/f"{args.profile}_expansion_{args.suffix}")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
