"""Export an invented, mocked-provider parent/expanded pair; never select it."""
import argparse
import re
import shutil
import unittest

from tools.map_expansion_build import build
from tools.reconstruct import ROOT
from tests.test_map_expansion_build import fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", default="")
    road = parser.add_mutually_exclusive_group()
    road.add_argument("--no-road-continuation", action="store_true",
                      help="Export terrain expansion without a traversable road seam (review-required).")
    road.add_argument("--curved-seam", dest="curve", action="store_const", const="gentle",
                      help="Export an eastward road continuation with a gentle bend.")
    road.add_argument("--bend-join", dest="curve", action="store_const", const="bevel",
                      help="Export the outside bend that needs the joined road strips.")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]*", args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    suffix = "_"+args.suffix if args.suffix else ""
    parent = ROOT / ("cities/generator_assembly_parent_preview"+suffix)
    expanded = ROOT / ("cities/generator_assembly_expanded_preview"+suffix)
    sources = ROOT / ("work/generator_assembly_sources"+suffix)
    if any(path.exists() for path in (parent, expanded, sources)):
        raise ValueError("Fixture output must be new; existing previews are preserved.")
    owner = unittest.TestCase()
    try:
        case, cache = fixture(owner, extend_roads=not args.no_road_continuation, curve=args.curve)
        shutil.copytree(case.parent.parent, parent)
        shutil.copytree(cache.parent, sources)
        report = build(parent / "city.json", sources / "expansion_cache.json", expanded)
        print(report["counts"])
        print("Mocked OSM-shaped fixture, not real coverage. Local selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
