"""Build two synthetic planting expansions for isolated Godot verification."""
import argparse
from pathlib import Path
import re
import unittest

from tests.test_map_natural_preservation import BOUNDS, REPEAT_BOUNDS, capture, natural_fixture, repeat_source
from tools.map_expansion_build import build
from tools.map_generator import copy_package
from tools.map_native_validation import layer_proof
from tools.reconstruct import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", type=Path, required=True, help="Godot console executable for parked-car export.")
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--iterations", action="store_true",
                        help="Publish anatomy and street height with the isolated selected-map workflow.")
    parser.add_argument("--bridge-finish", action="store_true",
                        help="Include the tree publications and a scoped bridge finish over the fixture pond.")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix) or not args.godot.is_file():
        parser.error("Supply a simple lowercase suffix and an existing Godot executable.")
    folder = ROOT/("work/natural_expansion_"+args.suffix)
    folder.mkdir(parents=True, exist_ok=False)
    owner = unittest.TestCase()
    try:
        if args.bridge_finish:
            from tests.test_map_bridge_publication import publication
            case = publication(owner, trees=True, godot=args.godot)
        else:
            case = natural_fixture(owner, args.godot, iterations=args.iterations)
        parent = copy_package(case.parent, folder/"parent")
        prior = None
        for name, bounds in (("first", BOUNDS), ("repeat", REPEAT_BOUNDS)):
            if name == "repeat":
                repeat_source(case)
            cache = capture(case, parent, bounds, name+"_sources")
            report = build(parent, cache, folder/name, preserve_reviewed=True)
            proof = layer_proof(report, "natural_planting")
            if not proof or prior is not None and proof != prior:
                raise ValueError("Missing or changed natural planting inventory.")
            history = layer_proof(report, "iteration")
            if args.bridge_finish:
                history = history["bridge_finish"]
                if history["retained"] != 1 or layer_proof(report, "bridge_finish")["retained"] != 1:
                    raise ValueError("Missing bridge publication history.")
            if (args.iterations or args.bridge_finish) and history["street_height"]["retained"] != 2:
                raise ValueError("Missing street-height publication history.")
            prior = proof
            parent = folder/name/"city.json"
            print(parent, report["counts"], flush=True)
        print("Synthetic packages only. Verify each candidate against its immediate parent.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
