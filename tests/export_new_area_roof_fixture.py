"""Invented multi-roof expansion with preserved assets and unsupported reservations."""
import argparse
import re
import shutil
import unittest

from tests.test_new_area_roofs import fixture
from tests.test_map_roof_preservation import capture
from tools.map_expansion_build import build
from tools.reconstruct import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    parent = ROOT/("cities/new_roof_parent_"+args.suffix)
    candidate = ROOT/("cities/new_roof_expanded_"+args.suffix)
    sources = ROOT/("work/new_roof_sources_"+args.suffix)
    if any(path.exists() for path in (parent, candidate, sources)):
        raise ValueError("Choose new outputs; existing packages are preserved.")
    owner = unittest.TestCase()
    try:
        case = fixture(owner, pipeline=True, cameras=True)
        cache = capture(case, case.parent)
        shutil.copytree(case.parent.parent, parent)
        shutil.copytree(cache.parent, sources)
        report = build(parent/"city.json", sources/"expansion_cache.json", candidate, preserve_reviewed=True)
        print(report["new_area_roofs"])
        print(report["counts"])
        print("Invented data, two old/two new roof shells and three unbuilt new reservations. Selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
