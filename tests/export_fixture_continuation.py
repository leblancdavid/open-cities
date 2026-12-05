"""Unselected synthetic fixture continuation, bound to the ordinary iteration verifier."""
import argparse

from tests import test_city_lamp_props as fixtures
from tests.export_graded_fixture_support import extend_paving, make_source
from tools import city_iterate, city_lamp_props
from tools.city_package import digest, validate
from tools.reconstruct import ROOT, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()
    if not args.suffix or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.suffix):
        raise ValueError("Use a simple lowercase fixture suffix.")
    source = ROOT / ("cities/fixture_continuation_source_"+args.suffix)
    output = ROOT / ("cities/fixture_continuation_candidate_"+args.suffix)
    work = ROOT / ("work/fixture_continuation_build_"+args.suffix)
    if any(path.exists() for path in (source, output, work)):
        raise ValueError("Use new paths; prior fixture packages are preserved.")
    fixtures.CityLampPropsTests.setUpClass()
    try:
        partial = make_source(fixtures.CityLampPropsTests.source, work / "partial_paving", support_end_x=0)
        city_lamp_props.build(partial, work / "initial_fixtures")
        upstream = extend_paving(work / "initial_fixtures/city.json", source)
        report = city_lamp_props.build(upstream, output, extend_existing=True)
        # Bind the synthetic source explicitly; never select it in city.local.json.
        recipe = city_iterate.plan(upstream)
        recipe.update(kind="CITY_ITERATION_BUILD", source_selection="res://"+upstream.relative_to(ROOT).as_posix(),
                      source_city_sha256=digest(upstream), enabled=dict(extend_street_props=True),
                      build_review_required=True, selection_changed_during_build=False,
                      verification="pending", visual_review="pending",
                      fixture_only="Synthetic iteration-verifier binding, not a selected-map build.")
        relative = "iteration/fixture_continuation.json"
        write_json(output / relative, recipe)
        city = validate(output / "city.json")
        city["files"][relative] = digest(output / relative)
        city["iteration"] = relative
        write_json(output / "city.json", city)
        validate(output / "city.json")
        print("Preserved", report["retained_instances"], "fixtures; added", report["added_street_count"], "street slots.")
        print(output / "city.json")
        print("Native/visual review pending; no local selection changed.")
    finally:
        fixtures.CityLampPropsTests.tearDownClass()


if __name__ == "__main__":
    main()
