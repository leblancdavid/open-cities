"""Export invented static roof preservation through DEM expansion; never select it."""
import argparse
import re
import shutil
import unittest

from tests.test_map_roof_preservation import capture, fixture
from tools.map_expansion_build import build
from tools.reconstruct import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--pipeline", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    parent = ROOT/("cities/roof_preservation_parent_"+args.suffix)
    candidate = ROOT/("cities/roof_preservation_expanded_"+args.suffix)
    sources = ROOT/("work/roof_preservation_sources_"+args.suffix)
    if any(path.exists() for path in (parent, candidate, sources)):
        raise ValueError("Choose new fixture outputs; existing packages are preserved.")
    owner = unittest.TestCase()
    try:
        case = fixture(owner, pipeline=args.pipeline, cameras=True)
        cache = capture(case, case.parent)
        shutil.copytree(case.parent.parent, parent)
        shutil.copytree(cache.parent, sources)
        report = build(parent/"city.json", sources/"expansion_cache.json", candidate, preserve_reviewed=True)
        print(report["reviewed_preservation"]["finish_contracts"]["mapped_open_roofs"])
        print("Invented source/roof fixtures; no new roof geometry or structural approval. Selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
