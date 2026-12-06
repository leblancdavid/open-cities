"""Invented selected-publication metadata continued through DEM expansion; no real selection."""
import argparse
import unittest

from tests.test_sidewalk_publication_iteration import project_fixture
from tests.test_map_sidewalk_preservation import capture
from tools import city_iterate, map_expansion_build as assembly, map_native_validation as native
from tools.city_package import asset_path, validate
from tools.reconstruct import ROOT, read_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--godot")
    args = parser.parse_args()
    if not args.suffix or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    root = ROOT / ("work/iteration_state_fixture_"+args.suffix)
    if root.exists():
        raise ValueError("Use a new fixture directory.")
    owner = unittest.TestCase()
    try:
        case, previous, source, plan = project_fixture(owner, root)
        output = root / "cities/published"
        city_iterate.build(output, root=root, publish_expansion_sidewalks=True,
                           expansion_parent=previous, sidewalk_plan=plan)
        parent = output / "city.json"
        cache = capture(case, parent, [-.0013, -.0009, .0022, .0018], "state")
        output = root / "cities/expanded"
        assembly.build(parent, cache, output, preserve_reviewed=True)
        candidate = output / "city.json"
        city = validate(candidate)
        report = read_json(asset_path(candidate, city["iteration"]))
        print("Historical kind:", report["kind"], "; verification:", report["verification"], flush=True)
        if args.godot:
            native.verify(candidate, args.godot, root / "work/native", parent, root=root)
            native.check(candidate, args.godot, root / "work/native/verification.json", parent, root=root)
            print("Native expansion checks passed; receipt current; visual review still separate.", flush=True)
        print(candidate)
        print("Only the invented project has a source selection; real city.local.json untouched. No promotion.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
