"""Export a durable mocked-provider expansion job and unselected native preview."""
import argparse
import re
import shutil
import unittest
from unittest.mock import patch

from tests.test_map_expansion_build import fixture, BOUNDS
from tools import map_acquisition as acquisition, map_generator as generator
from tools.reconstruct import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--no-road-continuation", action="store_true",
                        help="Retain a playable blockout with missing seam-drive coverage for handoff failure tests.")
    parser.add_argument("--reviewed", action="store_true", help="Preserve static synthetic reviewed building/furniture assets.")
    parser.add_argument("--finished", action="store_true", help="Preserve synthetic generic-pipeline state and static presentation.")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    parent = ROOT / ("cities/generator_job_parent_"+args.suffix)
    expanded = ROOT / ("cities/generator_job_expanded_"+args.suffix)
    job = ROOT / ("work/generator_expansion_job_"+args.suffix)
    if any(path.exists() for path in (parent, expanded, job)):
        raise ValueError("Fixture outputs must be new; existing previews are preserved.")
    owner = unittest.TestCase()
    try:
        from tests.export_reviewed_expansion_fixture import add_finished_assets, add_reviewed_assets
        case, _ = fixture(owner, extend_roads=not args.no_road_continuation,
                          decorate_parent=add_finished_assets if args.finished else add_reviewed_assets if args.reviewed else None)
        shutil.copytree(case.parent.parent, parent)
        with patch.object(acquisition, "download_bbox", side_effect=case.download), \
                patch.object(acquisition, "acquire_for_area", side_effect=case.elevation):
            state = generator.expand(parent / "city.json", BOUNDS, job, allow_download=True,
                                     preserve_reviewed=args.reviewed or args.finished)
        generator.export(job, expanded)
        print(state["status"], expanded / "city.json")
        print("Mocked providers only. Native/visual review pending; selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
