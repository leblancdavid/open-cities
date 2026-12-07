"""Export invented open-structure omissions and expansion; no live sources or selection."""
import argparse
import re
import shutil
import unittest

from tests.test_map_expansion_build import open_structure_fixture
from tools.map_expansion_build import build
from tools.reconstruct import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    parent = ROOT / ("cities/open_structure_parent_" + args.suffix)
    candidate = ROOT / ("cities/open_structure_expanded_" + args.suffix)
    sources = ROOT / ("work/open_structure_sources_" + args.suffix)
    if any(path.exists() for path in (parent, candidate, sources)):
        raise ValueError("Choose new fixture outputs; existing packages are preserved.")
    owner = unittest.TestCase()
    try:
        case, cache = open_structure_fixture(owner)
        shutil.copytree(case.parent.parent, parent)
        shutil.copytree(cache.parent, sources)
        report = build(parent / "city.json", sources / "expansion_cache.json", candidate)
        print(report["open_structure_preservation"])
        print("Invented roof/carport/canopy omissions, not generated roof geometry. Selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
