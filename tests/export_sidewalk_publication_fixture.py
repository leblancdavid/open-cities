"""Durable synthetic additive-sidewalk preview, with no local selection."""
import argparse
import unittest

from tests.test_map_sidewalk_preservation import fixture
from tools.city_pipeline import copy_package
from tools import city_sidewalk_expansion as planner, sidewalk_expansion_publication as publication
from tools.map_expansion_build import build
from tools.reconstruct import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--no-tiles", action="store_true", help="Keep evidence gaps; exercise empty additive state.")
    args = parser.parse_args()
    if not args.suffix or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    parent = ROOT / ("cities/sidewalk_publication_parent_"+args.suffix)
    source = ROOT / ("cities/sidewalk_publication_source_"+args.suffix)
    output = ROOT / ("cities/sidewalk_publication_candidate_"+args.suffix)
    plan = ROOT / ("work/sidewalk_publication_plan_"+args.suffix+".json")
    if any(path.exists() for path in (parent, source, output, plan)):
        raise ValueError("Use new fixture paths; preserve earlier outputs.")
    owner = unittest.TestCase()
    try:
        case, cache = fixture(owner, pipeline=True, with_tiles=not args.no_tiles)
        build(case.parent, cache, case.folder / "expanded", preserve_reviewed=True)
        parent_city = copy_package(case.parent, parent)
        source_city = copy_package(case.folder / "expanded/city.json", source)
        planner.write_plan(parent_city, source_city, plan)
        report = publication.build(parent_city, source_city, plan, output)
        print("Retained:", report["expansion_publication"]["retained_tiles"], "; added:", report["added_tiles"])
        print(output / "city.json")
        print("Mocked providers; native verification and visual review required; selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
