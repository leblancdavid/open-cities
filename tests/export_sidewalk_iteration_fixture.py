"""Isolated invented selected-map publication loop; never touches the real local selection."""
import argparse
import unittest

from tests.test_sidewalk_publication_iteration import project_fixture
from tools import city_iterate
from tools.city_package import asset_path, validate
from tools.reconstruct import ROOT, read_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--godot", help="Optional actual native verification; no promotion.")
    args = parser.parse_args()
    if not args.suffix or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    root = ROOT / ("work/sidewalk_iteration_fixture_"+args.suffix)
    if root.exists():
        raise ValueError("Use a new fixture directory.")
    owner = unittest.TestCase()
    try:
        _, parent, source, plan = project_fixture(owner, root)
        output = root / "cities/candidate"
        city_iterate.build(output, root=root, publish_expansion_sidewalks=True,
                           expansion_parent=parent, sidewalk_plan=plan)
        candidate = output / "city.json"
        city = validate(candidate)
        report = read_json(asset_path(candidate, city["terrain_sidewalks"]))
        print("Added:", report["added_tiles"], "; total:", len(report["placements"]), flush=True)
        if args.godot:
            city_iterate.verification(candidate, args.godot, root / "work/review", root)
            print("Native and matched selected-source checks passed; inspect captures.", flush=True)
        print(candidate)
        print("Only the invented project has a selection; real city.local.json is untouched. No promotion.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
