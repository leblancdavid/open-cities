"""Unselected mocked-provider DEM package with explicit sidewalk sides and widths."""
import argparse
import unittest

from tests.test_terrain_sidewalks import source_fixture
from tools import city_iterate, city_terrain_sidewalks
from tools.city_package import digest, validate
from tools.city_pipeline import copy_package
from tools.reconstruct import ROOT, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not args.suffix or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    source = ROOT / ("cities/terrain_sidewalks_source_"+args.suffix)
    output = ROOT / ("cities/terrain_sidewalks_candidate_"+args.suffix)
    if source.exists() or output.exists():
        raise ValueError("Keep prior packages; use a new fixture suffix.")
    owner = unittest.TestCase()
    try:
        case = source_fixture(owner)
        manifest = copy_package(case.parent, source)
        report = city_terrain_sidewalks.build(manifest, output)
        assert report["added_tiles"] > 0
        # Bind native iteration checks without selecting the synthetic source.
        recipe = city_iterate.plan(manifest)
        recipe.update(kind="CITY_ITERATION_BUILD", source_selection="res://"+manifest.relative_to(ROOT).as_posix(),
            source_city_sha256=digest(manifest), enabled=dict(terrain_sidewalks=True),
            build_review_required=True, selection_changed_during_build=False, verification="pending",
            visual_review="pending", fixture_only="Mocked providers, not actual acquisition or selected-map application.")
        relative = "iteration/terrain_sidewalks_fixture.json"
        write_json(output / relative, recipe)
        city = validate(output / "city.json")
        city["files"][relative] = digest(output / relative)
        city["iteration"] = relative
        write_json(output / "city.json", city)
        validate(output / "city.json")
        print("Mapped-width DEM sidewalk tiles:", report["added_tiles"])
        print(output / "city.json")
        print("Native/visual review pending; selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
