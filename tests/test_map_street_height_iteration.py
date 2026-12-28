"""Selected tree publications through offline, preservation-only expansion."""
import copy
from contextlib import contextmanager
import unittest
from unittest.mock import patch

from tests.test_map_natural_preservation import BOUNDS, REPEAT_BOUNDS, capture, natural_fixture, repeat_source
from tools import city_iterate, map_expansion_build as assembly, map_iteration_preservation as state
from tools import map_native_validation as native, natural_bulk
from tools.city_package import asset_path, digest, selected_manifest, validate
from tools.map_generator import atomic_json
from tools.reconstruct import read_json, write_json


@contextmanager
def altered(path, relative=None):
    """Change and rehash evidence inside the synthetic package, then restore its exact bytes."""
    manifest = path.read_bytes()
    city = read_json(path)
    target = asset_path(path, relative) if relative else path
    original = target.read_bytes()
    doc = read_json(target)

    def save():
        write_json(target, doc)
        if relative:
            city["files"][relative] = digest(target)
            write_json(path, city)

    try:
        yield doc, save
    finally:
        target.write_bytes(original)
        path.write_bytes(manifest)


def inventory(path):
    city = read_json(path)
    return state.inventory(path, city, read_json(asset_path(path, city["map"])))


class StreetHeightIterationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        cls.case = natural_fixture(owner, iterations=True)
        cls.parent = cls.case.parent
        cls.anatomy = selected_manifest(cls.case.folder)
        cls.city = validate(cls.parent)
        cls.original = digest(cls.parent)
        cls.proof = inventory(cls.parent)["street_height"]

    def test_reconstructs_only_the_exact_published_anatomy_manifest(self):
        proof = self.proof
        self.assertEqual(proof["anatomy_manifest_sha256"], digest(self.anatomy))
        self.assertEqual(proof["build_manifest_sha256"], self.original)
        self.assertEqual(proof["anatomy_iteration"], validate(self.anatomy)["iteration"])
        height = read_json(asset_path(self.parent, self.city["natural_street_height"]))
        self.assertEqual(sorted(proof["scene_bindings"]), height["profile"]["affected_ids"])
        self.assertEqual(proof["retained"], 2)
        self.assertFalse(proof["historical_verification_reused"])
        self.assertEqual({r["previous"]: r["scene"] for r in proof["scene_bindings"].values()}, height["scenes"])
        # Replacing either asset order or a single field breaks the historical byte proof.
        for key in ("name", "files", "descriptor", "duplicate", "superseded"):
            with self.subTest(key=key), altered(self.parent) as (city, save):
                binding = next(iter(proof["scene_bindings"].values()))
                layer = next(row for row in city["visual_layers"] if row["scene"] == binding["scene"])
                if key == "name":
                    city["name"] += " edited"
                elif key == "files":
                    city["files"] = dict(reversed(city["files"].items()))
                elif key == "descriptor":
                    layer["foliage_wind"]["phase"] += .001
                elif key == "duplicate":
                    city["visual_layers"].append(copy.deepcopy(layer))
                else:
                    layer["scene"] = binding["previous"]
                save()
                with self.assertRaisesRegex(ValueError, "anatomy manifest|street-height layer"):
                    inventory(self.parent)
        self.assertEqual(digest(self.parent), self.original)

    def test_unsupported_modes_forged_sources_coverage_and_review_claims_are_rejected(self):
        for key, change in (
                ("iteration", lambda d: d["enabled"].update(tree_scale=True)),
                ("iteration", lambda d: d.update(source_map_sha256="1"*64)),
                ("iteration", lambda d: d.update(source_selection="res://../city.json")),
                ("iteration", lambda d: d.update(candidate_created=False)),
                ("iteration", lambda d: d.update(visual_review="approved")),
                ("iteration", lambda d: d.update(network_used=True)),
                ("iteration", lambda d: d.update(changed_framework_files=[])),
                ("natural_tree_anatomy", lambda d: d.update(source_manifest_sha256="0"*64)),
                ("natural_street_height", lambda d: d.update(source_manifest_sha256="0"*64)),
                ("natural_street_height", lambda d: d["scenes"].popitem()),
                ("natural_street_height", lambda d: d["profile"]["affected_ids"].pop()),
                ("detail_coverage", lambda d: d["features"].pop()),
                ("detail_coverage", lambda d: d["report_sources"].popitem())):
            with self.subTest(key=key, edit=change), altered(self.parent, self.city[key]) as (doc, save):
                change(doc)
                save()
                with self.assertRaises(ValueError):
                    inventory(self.parent)
        with altered(self.parent, self.proof["anatomy_iteration"]) as (prior, save):
            prior["enabled"]["tree_anatomy"] = False
            save()
            with self.assertRaisesRegex(ValueError, "Unsupported parent"):
                inventory(self.parent)
        self.assertEqual(digest(self.parent), self.original)

    def test_two_publications_survive_reordered_expansion_without_replaying_tree_generators(self):
        with patch.object(natural_bulk, "build", side_effect=AssertionError("tree regeneration")), \
                patch.object(city_iterate, "build", side_effect=AssertionError("historical build replay")):
            parent = self.parent
            for name, bounds in (("first", BOUNDS), ("repeat", REPEAT_BOUNDS)):
                if name == "repeat":
                    repeat_source(self.case)
                old = validate(parent)
                cache = capture(self.case, parent, bounds, name+"_sources")
                if name == "first":
                    with self.assertRaises(ValueError):
                        assembly.build(parent, cache, self.case.folder/"without_reviewed")
                    self.assertFalse((self.case.folder/"without_reviewed").exists())
                out = self.case.folder/name
                result = assembly.build(parent, cache, out, preserve_reviewed=True)
                self.assertEqual(native.layer_proof(result, "iteration")["street_height"], self.proof)
                water = native.layer_proof(result, "landscape")
                self.assertTrue(water["legacy_backdrop"])
                self.assertEqual(water["native"]["backdrop"], "basin")
                path = out/"city.json"
                city = validate(path)
                self.assertTrue(old["files"].items() <= city["files"].items())
                self.assertEqual(old["visual_layers"], city["visual_layers"])
                archives = [k for k in city["files"] if k.endswith("/iteration_state/source_city.json")]
                self.assertEqual(len(archives), 1)
                self.assertEqual(asset_path(path, archives[0]).read_bytes(), self.parent.read_bytes())
                self.assertEqual(inventory(path)["street_height"], self.proof)
                run = read_json(asset_path(path, city["iteration"]))
                self.assertEqual(run["framework_files"], read_json(asset_path(self.parent, self.city["iteration"]))["framework_files"])
                self.assertEqual(run["source_city_sha256"], digest(parent))
                self.assertEqual(run["inherited_iteration"]["report"], old["iteration"])
                self.assertTrue(run["added_building_ids"])
                self.assertTrue(run["added_road_ids"])
                self.assertEqual(run["new_area_status"], state.STATUS)
                self.assertEqual(run["enabled"], {})
                self.assertEqual((run["verification"], run["visual_review"]), ("pending", "pending"))
                self.assertFalse(city_iterate.plan(path, self.case.folder)["initial_framework_inventory"])
                native.preservation(parent, path)
                parent = path

        receipt = self.case.folder/"pretend_approval.json"
        write_json(receipt, {"passed": True})
        with self.assertRaisesRegex(ValueError, "Historical"):
            city_iterate.promote(path, receipt, True, self.case.folder)
        self.assertEqual(selected_manifest(self.case.folder), self.anatomy)
        with altered(path, city["iteration"]) as (doc, save):
            inherited = doc["inherited_iteration"]
            inherited["inherited_building_ids"].append(doc["added_building_ids"].pop())
            inherited["inherited_building_ids"].sort()
            save()
            with altered(path, city["expansion"]) as (expansion, update):
                native.layer_proof(expansion, "iteration").update(inherited)
                expansion["counts"]["added_buildings"] -= 1
                update()
                with self.assertRaisesRegex(ValueError, "map prefix"):
                    inventory(path)
        for relative, edit in (
                (archives[0], lambda doc: doc.update(name="unrelated build")),
                (city["iteration"], lambda doc: doc.update(source_city_sha256="0"*64)),
                (city["iteration"], lambda doc: doc.update(added_building_ids=[])),
                (city["iteration"], lambda doc: doc["inherited_iteration"]["street_height"].update(retained=1)),
                (city["iteration"], lambda doc: doc["inherited_iteration"].pop("street_height")),
                (city["expansion"], lambda doc: doc.update(inherited_map_sha256="0"*64))):
            with self.subTest(key=relative, edit=edit), altered(path, relative) as (doc, save):
                edit(doc)
                save()
                with self.assertRaises(ValueError):
                    inventory(path)
        with altered(path, archives[0]):
            # Canonical serialization preserves all fields but loses the publication bytes.
            atomic_json(asset_path(path, archives[0]), self.city)
            with self.assertRaisesRegex(ValueError, "bytes changed"):
                inventory(path)
        with patch.object(state, "policy", return_value=dict(state.policy(), maximum_chain_depth=2)):
            with self.assertRaisesRegex(ValueError, "depth budget"):
                inventory(path)
        self.assertEqual(self.original, digest(self.parent))


if __name__ == "__main__":
    unittest.main()
