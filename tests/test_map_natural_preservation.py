import copy
from contextlib import contextmanager
import shutil
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Polygon, box

from tests import test_map_expansion_acquisition as source_fixture
from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tests.test_map_occupancy_preservation import synthetic_car_export
from tests.test_map_riverfront_preservation import flat_finish as bank_finish
from tests.test_map_scenery_preservation import mapped_area
from tools import city_atmosphere, city_finish, city_iterate, city_occupancy, city_scenery, city_vegetation, ground_finish
from tools import map_expansion_build as assembly, map_native_resources as resources
from tools import map_native_validation as native, map_natural_preservation as natural
from tools import map_reviewed_preservation as reviewed, natural_bulk, natural_planting, natural_props
from tools.city_package import asset_path, digest, select, validate
from tools.reconstruct import ROOT, read_json, write_json


def natural_fixture(owner, godot=None, *, iterations=False):
    """Build a real revision history on a small, terrain-migrated source."""
    def flat_finish(parent, output):
        root = output.parent
        if iterations:
            # Exercise a pre-migration landscape from before the explicit
            # backdrop selector. The source report identifies the styling.
            city_atmosphere.build(parent, root/"river", backdrop="basin")
            parent = root/"river/city.json"
            city = validate(parent)
            path = asset_path(parent, city["presentation"])
            presentation = read_json(path)
            del presentation["landscape"]["backdrop"]
            write_json(path, presentation)
            city["files"][city["presentation"]] = digest(path)
            write_json(parent, city)
        bank_finish(parent, root/"bank", spacing=3.)
        profile = read_json(ROOT/"config/vegetation_profile.json")
        profile["coverage"]["maximum_new_trees"] = 2 if iterations else 1
        write_json(root/"wells.json", profile)
        city_vegetation.run(root/"bank/city.json", root/"street_trees", root/"wells.json")
        source = root/"street_trees/city.json"
        review = root/"review"
        plan = city_scenery.plan(source, review)
        selected = [dict(kind=r["kind"], id=r["id"]) for r in plan["candidates"]
                    if r.get("source_id") in {"osm/way/108", "osm/way/109", "osm/way/110"}]
        approval = review/"approval.json"
        write_json(approval, dict(schema_version=1, plan_sha256=digest(review/"plan.json"), selections=selected))
        city_scenery.apply(source, review/"plan.json", approval, root/"scenery")
        if godot:
            city_occupancy.build(root/"scenery/city.json", output, godot, max_cars=2, portable_materials=True)
        else:
            with patch.object(city_occupancy.subprocess, "run", side_effect=synthetic_car_export):
                city_occupancy.build(root/"scenery/city.json", output, ROOT/"project.godot", max_cars=2)

    raw = copy.deepcopy(source_fixture.RAW)
    next(row for row in raw["elements"] if row["id"] == 101)["tags"]["height"] = "13"
    raw["elements"].extend([
        mapped_area(108, .00025, -.00052, .00051, -.00030, amenity="parking", parking="surface"),
        mapped_area(109, -.00043, .00021, -.00029, .00033, leisure="park"),
        mapped_area(110, .00038, .00012, .00051, .00024, natural="wood"),
        mapped_area(111, -.00026, -.00051, -.00011, -.00035, landuse="grass"),
    ])
    with patch.object(source_fixture, "RAW", raw), patch.object(
            ground_finish, "profile", return_value=dict(ground_finish.profile(), maximum_edge_m=3.)):
        case = fixture(owner, flat_finish=flat_finish)
    for revision, build, options in [
            (2, natural_props.build, {}), (3, natural_props.build, dict(branching=True)),
            (4, natural_planting.build, {}), (5, natural_bulk.build, {}),
            *[(i, natural_bulk.build, {name: True}) for i, name in enumerate(
                ("canopy", "scale_trees", "structure_trees", "tip_foliage", "resize_crowns",
                 "anatomy_trees", "street_height"), 6)]]:
        root = case.folder
        out = (root/"cities" if iterations and revision >= 10 else root)/f"revision_{revision}"
        if iterations and revision >= 11:
            # Only this temporary project has a synthetic selection and framework.
            if revision == 11:
                (root/"config").mkdir()
                shutil.copyfile(ROOT/"config/mapillary.json", root/"config/mapillary.json")
            else:
                shutil.copyfile(ROOT/"config/natural_planting.json", root/"config/natural_planting.json")
            select(case.parent, root)
            city_iterate.build(out, root=root, tree_anatomy=revision == 11, street_height=revision == 12)
        else:
            build(case.parent, out, **options)
        case.parent = out/"city.json"
    return case


class ParkTreeReservationTests(unittest.TestCase):
    def test_new_geometry_must_clear_a_protruding_root_or_branch(self):
        whole = box(-1, -1, 1, 1)
        tree = dict(identity="mapped/anchor", footprint=list(whole.exterior.coords),
                    ground_footprint=list(box(-1.01, -.2, .3, .2).exterior.coords),
                    canopy_footprint=list(box(-.8, -.9, 1.01, .9).exterior.coords))
        self.assertTrue(city_finish.park_tree_reservation(dict(footprint=tree["footprint"])).equals(whole))
        record = dict(instances=[], finish_contracts={natural.FIELD: dict(trees=[tree])})
        for x in (-1.005, 1.005):
            face = [[x, 0, 0], [x+.001, 0, 0], [x, 0, .001]]
            self.assertFalse(whole.intersects(Polygon([p[::2] for p in face])))
            with self.assertRaisesRegex(ValueError, "inherited park tree"):
                reviewed.check_additions(record, [face], [], 0)
            with self.assertRaisesRegex(ValueError, "inherited park tree"):
                reviewed.check_additions(record, [], [dict(footprint=face)], 0)
        reviewed.check_additions(record, [], [dict(footprint=[[4, 0, 0], [5, 0, 0], [4, 0, 1]])], 1)


class NaturalPreservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = unittest.TestCase()
        cls.addClassCleanup(source.doCleanups)
        cls.case = natural_fixture(source)
        cls.parent = cls.case.parent
        cls.city = validate(cls.parent)
        cls.data = read_json(asset_path(cls.parent, cls.city["map"]))
        cls.owners = {}
        for module in (natural.occupancy, natural.street, natural.river):
            cls.owners[module.FIELD] = module.inventory(cls.parent, cls.city, cls.data)
        cls.owners["scenery"] = natural.scenery.inventory(cls.parent, cls.city, cls.data, cls.owners["occupancy"])
        cls.proof = natural.inventory(cls.parent, cls.city, cls.data, cls.owners)

    def audit(self, city=None):
        return natural.inventory(self.parent, city or self.city, self.data, self.owners)

    @contextmanager
    def changed(self, relative, edit, *, rehash=True):
        file = asset_path(self.parent, relative)
        original = file.read_bytes()
        city = copy.deepcopy(self.city)
        try:
            doc = read_json(file)
            edit(doc)
            write_json(file, doc)
            if rehash:
                city["files"][relative] = digest(file)
            yield city
        finally:
            file.write_bytes(original)

    def test_complete_static_and_wind_batches_survive_reordered_expansion(self):
        proof = self.proof
        self.assertEqual({r["source_id"] for r in proof["trees"]}, {"osm/way/109", "osm/way/110"})
        self.assertEqual({r["kind"] for r in proof["clusters"]}, {"grass", "stones", "shrub"})
        self.assertEqual((proof["retained"], proof["street_trees"]), (8, 1))
        self.assertEqual([r["revision"] for r in proof["revisions"]], list(range(2, 13)))
        self.assertFalse(proof["historical_verification_reused"])
        self.assertEqual(len(proof["capture_views"]), 5)
        self.assertEqual(proof, self.audit(dict(self.city, visual_layers=self.city["visual_layers"][::-1])))
        self.assertTrue(all(row["roots"] > 0 for row in proof["trees"]))
        self.assertGreater(asset_path(self.parent, proof["bindings"][0]["scene"]).stat().st_size,
                           resources.MAX_JSON_BYTES)
        with patch.object(natural_props, "build", side_effect=AssertionError("variation replay")), \
                patch.object(natural_planting, "build", side_effect=AssertionError("placement replay")), \
                patch.object(natural_bulk, "build", side_effect=AssertionError("growth replay")):
            parent = self.parent
            for name, bounds in (("first", BOUNDS), ("repeat", REPEAT_BOUNDS)):
                if name == "repeat":
                    repeat_source(self.case)
                old = validate(parent)
                before = read_json(asset_path(parent, old["map"]))
                output = self.case.folder/name
                cache = capture(self.case, parent, bounds, name+"_sources")
                record = assembly.build(parent, cache, output, preserve_reviewed=True)
                self.assertEqual(native.layer_proof(record, natural.FIELD), proof)
                candidate = output/"city.json"
                current = validate(candidate)
                self.assertLessEqual(record["reviewed_preservation"]["vertices"], reviewed.policy()["maximum_vertices"])
                self.assertTrue(old["files"].items() <= current["files"].items())
                self.assertEqual(old["visual_layers"], current["visual_layers"])
                reserved = city_finish.existing_prop_footprints(candidate, current)
                for row in proof["trees"]:
                    for ring in ("footprint", "ground_footprint", "canopy_footprint"):
                        self.assertTrue(reserved.covers(Polygon(row[ring])))
                self.assertFalse(read_json(asset_path(candidate, current["scenery_finish"]))["review_required"])
                after = read_json(asset_path(candidate, current["map"]))
                for field in ("ground_collision_faces", "road_collision_faces"):
                    self.assertEqual(after[field][:len(before[field])], before[field])
                native.preservation(parent, candidate)
                parent = candidate

    def test_missing_rehashed_and_unowned_revision_evidence(self):
        for name in ("natural_props", "natural_canopy", "natural_tree_anatomy", "riverfront"):
            city = dict(self.city)
            del city[name]
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, "complete"):
                self.audit(city)
        city = copy.deepcopy(self.city)
        city["files"].pop("natural_tip_foliage/inherited_finish.json")
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.audit(city)
        with self.changed("natural_tree_scale/planting.json", lambda doc: doc.update(visual_revision=0),
                          rehash=False) as city, self.assertRaisesRegex(ValueError, "changed"):
            self.audit(city)
        for name, edit in (
                ("natural_props/report.json", lambda doc: doc["objects"].pop()),
                ("natural_branching/report.json", lambda doc: doc["scenes"].popitem()),
                ("natural_planting/report.json", lambda doc: doc["trees"][-1].update(source_id="other")),
                ("natural_bulk/planting.json", lambda doc: doc["clusters"][0].update(kind="other")),
                ("natural_tree_scale/report.json", lambda doc: doc["objects"].pop()),
                ("natural_tree_structure/report.json", lambda doc: doc.update(natural_triangles=1)),
                ("natural_crown_resize/occupancy.json", lambda doc: doc["trees"][0].update(candidate_id="elsewhere")),
                ("natural_tree_anatomy/report.json", lambda doc: doc["objects"][-1].update(root_vertex_count=1)),
                ("natural_tree_anatomy/planting.json", lambda doc: doc["trees"][-1]["geometry_ranges"]
                    ["Scenery_bark"].update(start_vertex=0)),
                ("natural_street_height/planting.json", lambda doc: doc["trees"][-1]["position"].reverse()),
                ("natural_street_height/coverage.json", lambda doc: next(row for row in doc["assignments"]
                    if row["mesh"] == "Scenery_bark")["selection"].update(strength=.1))):
            with self.subTest(name=name), self.changed(name, edit) as city, self.assertRaises((ValueError, KeyError)):
                self.audit(city)
        canopy = read_json(asset_path(self.parent, "natural_canopy/planting.json"))
        earlier = canopy["scenes"][next(r["source_scene"] for r in canopy["trees"] if r["source_id"])]
        alias = dict(scene=earlier, attribution=self.city["attribution"])
        with self.assertRaisesRegex(ValueError, "superseded"):
            self.audit(dict(self.city, visual_layers=self.city["visual_layers"]+[alias]))
        with self.changed(earlier, lambda doc: doc["materials"][-1].update(doubleSided=False)) as city, \
                self.assertRaisesRegex(ValueError, "material|sidedness"):
            self.audit(city)

        def change_buffer(doc):
            buffer = doc["buffers"][-1]
            prefix, payload = buffer["uri"].split(",")
            buffer["uri"] = prefix+","+("B" if payload[0] == "A" else "A")+payload[1:]

        # A legitimate data URI and a matching package hash still have to
        # agree with the next revision's unchanged buffer prefix.
        with self.changed(earlier, change_buffer) as city, self.assertRaisesRegex(ValueError, "mesh lineage"):
            self.audit(city)

    def test_historical_bulk_subtotal_requires_exact_carried_surfaces_and_bank_labels(self):
        report, planting, bank = ("natural_bulk/"+name+".json" for name in ("report", "planting", "riverfront"))
        doc = read_json(asset_path(self.parent, report))
        retained = sum(n for path in doc["scenes"].values()
                       for name, n in natural.surfaces(read_json(asset_path(self.parent, path))).items()
                       if name in natural.GRASS | natural.street.FLOWERS)
        self.assertGreater(retained, 0)
        total = doc["natural_triangles"]

        def subtotal(row):
            row["natural_triangles"] -= retained

        def old_labels(row):
            for cluster in row["clusters"]:
                cluster["kit_version"] = 5

        with self.changed(report, subtotal) as city, self.changed(planting, subtotal) as changed:
            city["files"][planting] = changed["files"][planting]
            with self.assertRaisesRegex(ValueError, "bulk triangle count"):
                self.audit(city)
            with self.changed(bank, old_labels) as archive:
                city["files"][bank] = archive["files"][bank]
                legacy = self.audit(city)
                measured = next(row for row in legacy["revisions"] if row["revision"] == 5)
                self.assertEqual(measured["reported_triangles"], total-retained)
                self.assertEqual(measured["measured_triangles"], total)
                with self.changed(report, lambda row: row.update(natural_triangles=total-retained-1)) as wrong:
                    city["files"][report] = wrong["files"][report]
                    with self.assertRaisesRegex(ValueError, "bulk triangle count"):
                        self.audit(city)

    def test_anatomy_also_stands_alone_without_a_street_height_pass(self):
        parent = self.case.folder/"revision_11/city.json"
        city = validate(parent)
        prior = natural.inventory(parent, city, read_json(asset_path(parent, city["map"])))
        self.assertEqual(prior["revisions"], self.proof["revisions"][:-1])
        for key in ("trees", "clusters", "bindings", "materials_sha256", "capture_views"):
            self.assertEqual(prior[key], self.proof[key])

    def test_full_reservations_remain_visible_to_later_placement(self):
        protected = city_finish.existing_prop_footprints(self.parent, self.city)
        for row in self.proof["trees"]+self.proof["clusters"]:
            self.assertTrue(protected.covers(Polygon(row["footprint"])), row["identity"])
        for row in self.proof["trees"]:
            self.assertTrue(protected.covers(Polygon(row["ground_footprint"])))
            self.assertTrue(protected.covers(Polygon(row["canopy_footprint"])))
        # Pretend the mapped site no longer contains its approved anchor.
        owners = copy.deepcopy(self.owners)
        site = next(s for s in owners["scenery"]["selections"] if s["role"] == "park")
        site["area"] = dict(type="Polygon", coordinates=[[[0, 0], [0, 1], [1, 1], [0, 0]]])
        with self.assertRaisesRegex(ValueError, "mapped anchor"):
            natural.inventory(self.parent, self.city, self.data, owners)

    def test_roots_bank_triangle_ownership_and_materials_rechecked(self):
        original = natural.EmbeddedGeometry.mesh

        def changed_mesh(scene, i, **options):
            points = original(scene, i, **options)
            name = scene.doc["nodes"][i]["name"]
            if name == target and scene.path.parent.name == folder:
                points[-1, 1] += .02 if name == natural.WOOD else 50
            return points

        for target, folder in ((natural.WOOD, "natural_tree_anatomy"), ("Scenery_leaf0", "natural_crown_resize"),
                               ("Riverfront_earth", "natural_bulk")):
            with self.subTest(mesh=target), patch.object(natural.EmbeddedGeometry, "mesh", changed_mesh), \
                    self.assertRaises(ValueError):
                self.audit()
        with patch.object(natural, "ground_faces", return_value=np.empty((0, 3, 3))), \
                self.assertRaisesRegex(ValueError, "ground"):
            self.audit()
        root = next(r for r in read_json(asset_path(self.parent, self.city["natural_tree_anatomy"]))["objects"]
                    if not r["street"])["roots"][0]
        height = natural.SupportGrid.height

        def lose_contact(grid, x, z):
            return height(grid, x, z)+(.2 if [x, z] == root["end"][::2] else 0.)

        with patch.object(natural.SupportGrid, "height", lose_contact), \
                self.assertRaisesRegex(ValueError, "ground differs"):
            self.audit()
        first = self.proof["trees"][0]
        point = Polygon(first["footprint"]).representative_point()
        x, z = point.coords[0]
        protected = dict(instances=[], finish_contracts={natural.FIELD: self.proof})
        with self.assertRaisesRegex(ValueError, "inherited park tree"):
            reviewed.check_additions(protected, [[[x, 0, z], [x+.01, 0, z], [x, 0, z+.01]]], [], 0)

    def test_budget_and_native_evidence_are_independent_gates(self):
        cfg = read_json(ROOT/"config/map_generator.json")
        for key in ("maximum_trees", "maximum_clusters", "maximum_history_bytes", "maximum_triangles"):
            limits = copy.deepcopy(cfg)
            limits["capabilities"][natural.CAPABILITY][key] = 1
            with self.subTest(budget=key), patch.object(natural, "read_json", side_effect=lambda path:
                    limits if path.name == "map_generator.json" else read_json(path)), self.assertRaisesRegex(
                        ValueError, "budget"):
                self.audit()
        with patch.object(resources, "MAX_RESOURCE_BYTES", 10000000), \
                patch.object(reviewed, "policy", return_value=dict(reviewed.policy(), maximum_vertices=1000)):
            issues = reviewed.budget_blockers(self.parent, self.city)
            self.assertEqual({r["code"] for r in issues}, {"native_resource_budget_exceeded",
                                                           "reviewed_vertex_budget_exceeded"})
            self.assertTrue(all(r["required_action"] for r in issues))
        expansion = {"reviewed_preservation": {"finish_contracts": {natural.FIELD: self.proof}}}
        claims = {r["scene"]: copy.deepcopy(r["native"]) for r in self.proof["bindings"]}
        native.check_detail_layers({natural.FIELD: claims}, expansion)
        claims[self.proof["bindings"][0]["scene"]]["roots"] -= 1
        with self.assertRaisesRegex(ValueError, "bank clusters"):
            native.check_detail_layers({natural.FIELD: claims}, expansion)
        with self.assertRaisesRegex(ValueError, "matched"):
            native.check_matched_views(self.case.folder/"receipt.json", dict(artifacts={}),
                                       self.proof["capture_views"], natural.FIELD+"_", "natural planting")
