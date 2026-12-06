"""Durable unselected mocked-provider sidewalk-preserving DEM expansion."""
import argparse
import shutil
import unittest

from tests.test_map_sidewalk_preservation import fixture
from tools.city_pipeline import copy_package
from tools.map_expansion_build import build
from tools.reconstruct import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--pipeline", action="store_true")
    parser.add_argument("--no-tiles", action="store_true", help="Exercise an empty review-required sidewalk report.")
    args = parser.parse_args()
    if not args.suffix or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    parent = ROOT / ("cities/sidewalk_expansion_parent_"+args.suffix)
    output = ROOT / ("cities/sidewalk_expansion_candidate_"+args.suffix)
    sources = ROOT / ("work/sidewalk_expansion_sources_"+args.suffix)
    if any(path.exists() for path in (parent, output, sources)):
        raise ValueError("Use new fixture paths; preserve earlier outputs.")
    owner = unittest.TestCase()
    try:
        case, cache = fixture(owner, pipeline=args.pipeline, with_tiles=not args.no_tiles)
        manifest = copy_package(case.parent, parent)
        # Acquisition caches are already portable, immutable data.
        shutil.copytree(cache.parent, sources)
        report = build(manifest, sources / cache.name, output, preserve_reviewed=True)
        print(report["counts"])
        print(output / "city.json")
        print("Existing sidewalks preserved; added geography unassessed. Mocked providers; selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
