"""Invented dimensioned roof shells and matched-camera source; never selects a package."""
import argparse
from pathlib import Path
import re
import shutil
import unittest

from tests.test_city_open_roofs import fixture
from tools import city_open_roofs as roofs
from tools.city_package import asset_path, validate
from tools.map_expansion import source_paths
from tools.reconstruct import ROOT, read_json, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    source = ROOT/("cities/open_roof_visual_source_"+args.suffix)
    candidate = ROOT/("cities/open_roof_visual_candidate_"+args.suffix)
    if source.exists() or candidate.exists():
        raise ValueError("Choose new fixture outputs; inherited packages are preserved.")
    owner = unittest.TestCase()
    try:
        case = fixture(owner)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        layout, _ = source_paths(city)
        features = read_json(asset_path(case.parent, layout))["features"]
        surface = roofs.TriangleSurface(roofs.ground_faces(case.parent, city))
        project = roofs.projection(data["georeference"]["origin_lon_lat"])
        rows = [roofs.shell(feature, project, surface)[0] for feature in features
                if feature["id"] in ("osm/way/301", "osm/way/302")]
        city["inspection_views"] = [
            dict(view, name=f"Roof fixture {index+1}")
            for index, view in enumerate(roofs.review_views(dict(placements=rows, retained_roofs=0)))]
        write_json(case.parent, city)
        shutil.copytree(case.parent.parent, source)
        report = roofs.build(source/"city.json", candidate)
        print(dict(added=report["added_roofs"], skipped=report["skipped"],
                   collision_changed=report["collision_changed"], supports_verified=report["supports_verified"]))
        print("Invented data. Match the same inspection cameras in source/candidate; selection unchanged.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
