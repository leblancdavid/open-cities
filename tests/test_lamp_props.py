import copy
from pathlib import Path
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, Polygon

from tools.city_lamp_props import Paving, policy, street_placements, variant_for, wall_placements, world_geometry
from tools.lamp_props import STREET_VARIANTS, WALL_VARIANTS, fixture_geometry
from tools.reconstruct import write_json


def street_fixture(length=120, z=0, identity="fixture/road"):
    data = dict(roads=[dict(id=identity, width_m=6, centerline=[[0, .025, z], [length, .025, z]])],
                buildings=[])
    faces = []
    for low, high in ((z+3, z+7.5), (z-7.5, z-3)):
        # Deliberately graded real paving, different from source centerline height.
        faces += [[[0, .2, low], [length, .8, low], [length, .8, high]],
                  [[0, .2, low], [length, .8, high], [0, .2, high]]]
    return data, Paving(faces)


class LampPropsTests(unittest.TestCase):
    def test_policy_rejects_unsafe_and_unknown_configuration(self):
        for key, value in (("spacing_m", 0), ("maximum_wall_instances", 2.5),
                           ("street_variants", ["unknown"]), ("triangle_budget", True)):
            cfg = policy()
            cfg[key] = value
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "profile.json"
                write_json(path, cfg)
                with self.assertRaises(ValueError):
                    policy(path)

    def test_variants_bounded_and_distinct(self):
        shapes = []
        for v in STREET_VARIANTS+WALL_VARIANTS:
            g = fixture_geometry(v)
            points = np.array([p for _, f, _, _ in g for p in f])
            self.assertTrue(np.isfinite(points).all())
            self.assertLess(sum(len(f)-2 for _, f, _, _ in g), 200)
            self.assertTrue(all(n.split("_")[0] in ("metal", "lamp") for n, _, _, _ in g))
            shapes.append(str(g))
        self.assertEqual(len(set(shapes)), 6)
        with self.assertRaises(ValueError):
            fixture_geometry("unknown")

    def test_regular_spacing_and_graded_support(self):
        data, paving = street_fixture()
        placed, skipped = street_placements(data, paving, Polygon(), [], policy())
        self.assertFalse(skipped)
        self.assertEqual(len(placed), 9)
        for side in (-1, 1):
            distances = [i["source_distance_m"] for i in placed if i["source_side"] == side]
            np.testing.assert_allclose(np.diff(distances), 24)
        for item in placed:
            self.assertGreater(item["position"][1], .2)
            self.assertLess(item["position"][1], .8)
            self.assertEqual(item["support"]["method"], "whole_base_clipped_exported_triangles")
            self.assertIn("support_sha256", item["support"])
            points = np.array([p for _, f, _, _ in world_geometry(item) for p in f])
            envelope = Polygon(item["footprint"])
            self.assertTrue(all(envelope.buffer(1e-8).covers(Point(p)) for p in points[:, [0, 2]]))

    def test_obstacles_existing_lamps_and_expansion_keep_anchors(self):
        data, paving = street_fixture()
        cfg = policy()
        before, _ = street_placements(data, paving, Polygon(), [], cfg)
        extended, paving2 = street_fixture(180)
        after, _ = street_placements(extended, paving2, Polygon(), [], cfg)
        by_id = {p["anchor_id"]: p for p in after}
        for p in before:
            self.assertEqual(p["variant"], by_id[p["anchor_id"]]["variant"])
            np.testing.assert_allclose(p["position"][::2], by_id[p["anchor_id"]]["position"][::2], atol=1e-9)
        existing = [before[0]["position"][::2]]
        blocked, skipped = street_placements(data, paving, Polygon(before[2]["footprint"]).buffer(.2), existing, cfg)
        self.assertLess(len(blocked), len(before))
        self.assertTrue(skipped)
        ids = {p["anchor_id"] for p in blocked}
        self.assertNotIn(before[0]["anchor_id"], ids)
        self.assertNotIn(before[2]["anchor_id"], ids)

    def test_reordering_other_map_shape_bridge_and_budget(self):
        data, paving = street_fixture()
        other, _ = street_fixture(z=40, identity="fixture/other")
        data["roads"] += other["roads"]
        a, _ = street_placements(data, paving, Polygon(), [], policy())
        data["roads"].reverse()
        b, _ = street_placements(data, paving, Polygon(), [], policy())
        self.assertEqual(a, b)
        data["roads"] = [dict(data["roads"][1], is_bridge=True)]
        self.assertEqual(street_placements(data, paving, Polygon(), [], policy())[0], [])
        data, paving = street_fixture()
        cfg = policy()
        cfg["maximum_street_instances"] = 2
        placed, skipped = street_placements(data, paving, Polygon(), [], cfg)
        self.assertEqual(len(placed), 2)
        self.assertTrue(any("budget" in s["reason"] for s in skipped))

    def test_unsupported_and_ambiguous_support(self):
        paving = Paving([[[0, 0, 0], [10, 0, 0], [0, 0, 10]],
                         [[0, 1, 0], [10, 1, 0], [0, 1, 10]]])
        with self.assertRaises(ValueError):
            paving.height([1, 1])
        with self.assertRaises(ValueError):
            paving.height([100, 100])

    def test_tunnels_nonzero_layers_and_duplicate_source_ids_are_not_placed(self):
        for tags in (dict(tunnel="yes"), dict(bridge="yes"), dict(layer="1")):
            data, paving = street_fixture()
            data["roads"][0]["properties"] = tags
            self.assertEqual(street_placements(data, paving, Polygon(), [], policy())[0], [])
        data, paving = street_fixture()
        data["roads"].append(copy.deepcopy(data["roads"][0]))
        with self.assertRaisesRegex(ValueError, "unique stable"):
            street_placements(data, paving, Polygon(), [], policy())

    def test_interior_base_overlap_blocks_only_affected_slot_without_moving_other_anchors(self):
        from tests.test_placement_surfaces import rectangle
        data, paving = street_fixture()
        before, _ = street_placements(data, paving, Polygon(), [], policy())
        target = before[0]
        x, y, z = target["position"]
        faces = paving.faces.tolist()+rectangle(x+.05, z+.05, x+.09, z+.09, sx=0, sz=0, y=y+.15)
        after, skipped = street_placements(data, Paving(faces), Polygon(), [], policy())
        self.assertNotIn(target["anchor_id"], {item["anchor_id"] for item in after})
        self.assertTrue(any(s["anchor_id"] == target["anchor_id"] and "Ambiguous" in s["reason"] for s in skipped))
        retained = {item["anchor_id"]: item for item in after}
        for item in before[1:]:
            self.assertEqual(item, retained[item["anchor_id"]])

    def test_wall_openings_not_invented(self):
        b = dict(id="fixture/building", footprint=[[0, 0, 0], [12, 0, 0], [12, 0, 8], [0, 0, 8]])
        report = dict(height_m=4, openings=[dict(side=0, kind="door", center_u_m=6, width_m=1.2, bottom=.1, top=2.1)])
        fixtures = wall_placements(b, report, policy())
        self.assertEqual(len(fixtures), 2)
        blocked = copy.deepcopy(report)
        blocked["openings"].append(dict(side=0, kind="window", center_u_m=6, width_m=6, bottom=1, top=3))
        self.assertEqual(wall_placements(b, blocked, policy()), [])
        self.assertEqual(wall_placements(b, dict(height_m=4, openings=[]), policy()), [])
        self.assertEqual(variant_for("stable", WALL_VARIANTS), variant_for("stable", WALL_VARIANTS))


if __name__ == "__main__":
    unittest.main()
