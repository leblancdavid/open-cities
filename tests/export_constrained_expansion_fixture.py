"""Export an invented two-water/two-bridge land-only expansion for native review."""
import argparse
import re
import shutil
import unittest

from tests.test_map_constrained_expansion import fixture, capture
from tools.city_package import asset_path, validate
from tools.map_expansion_build import build
from tools.reconstruct import ROOT, read_json, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    parser.add_argument("--archived-support", action="store_true",
                        help="Use the same support samples in a hashed package sidecar.")
    parser.add_argument("--native-precision", action="store_true",
                         help="Exercise bounded authored/native envelope rounding without altering old scene/collision.")
    parser.add_argument("--angled-approach", action="store_true",
                        help="Negative native fixture: one angled approach leaves a road-support gap.")
    parser.add_argument("--source-baseline", choices=("at-grade", "constrained"),
                        help="Use a genuine standalone imported parent, without coordinator provenance.")
    parser.add_argument("--traffic-archive", choices=("at-grade", "constrained"),
                        help="Preserve a separate later traffic snapshot and exact control carry-over.")
    parser.add_argument("--migration-archive", action="store_true",
                        help="Use an actual flat-to-DEM migration as the inherited parent.")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", args.suffix):
        raise ValueError("Use a simple lowercase suffix.")
    if args.angled_approach and (args.migration_archive or args.traffic_archive or args.source_baseline):
        parser.error("--angled-approach needs the synthetic bridge parent.")
    parent = ROOT/("cities/constrained_parent_"+args.suffix)
    candidate = ROOT/("cities/constrained_expanded_"+args.suffix)
    sources = ROOT/("work/constrained_sources_"+args.suffix)
    if any(path.exists() for path in (parent, candidate, sources)):
        raise ValueError("Use fresh outputs; existing packages are preserved.")
    owner = unittest.TestCase()
    try:
        if args.migration_archive:
            if args.traffic_archive or args.source_baseline or args.archived_support or args.native_precision:
                parser.error("--migration-archive uses its own historical terrain assets.")
            from tests.test_terrain_migration_archive import fixture as migration_fixture
            case = migration_fixture(owner)
        elif args.traffic_archive:
            if args.source_baseline and args.source_baseline != args.traffic_archive:
                raise ValueError("Traffic and source-baseline fixture shapes must match.")
            from tests.test_traffic_preservation import fixture as traffic_fixture
            case = traffic_fixture(owner, constrained=args.traffic_archive == "constrained",
                                   imported=bool(args.source_baseline))
        elif args.source_baseline:
            from tests.test_source_baseline import fixture as import_fixture
            case = import_fixture(owner, constrained=args.source_baseline == "constrained")
        else:
            case = fixture(owner, double=True, angled_approach=args.angled_approach)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        city["inspection_views"] = []
        for road in data["roads"]:
            if road.get("is_bridge"):
                a, b = road["centerline"][0], road["centerline"][-1]
                target = [(x+y)/2 for x, y in zip(a, b)]
                city["inspection_views"].append(dict(name="Inherited "+road["id"], target=target,
                    position=[target[0]+16, target[1]+12, target[2]+20], fov=60))
        write_json(case.parent, city)
        if args.archived_support:
            from tests.test_archived_terrain_support import externalize
            case.parent = externalize(case.parent, case.folder/"archived_parent")
        if args.native_precision:
            from tests.test_terrain_coverage import precision_parent
            case.parent = precision_parent(case.parent, case.folder/"precision_parent")
        cache = capture(case, case.parent)
        shutil.copytree(case.parent.parent, parent)
        shutil.copytree(cache.parent, sources)
        print(build(parent/"city.json", sources/"expansion_cache.json", candidate, preserve_reviewed=True)["counts"])
        print("Synthetic fixture only; no selection or approval.")
    finally:
        owner.doCleanups()


if __name__ == "__main__":
    main()
