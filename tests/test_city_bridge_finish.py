import unittest

from shapely.geometry import Polygon

from tools.city_bridge_finish import coping
from tools.placement_surfaces import TriangleSurface


class BridgeFinishTests(unittest.TestCase):
    def test_inset_tracks_exported_grade_and_uses_same_support_after_reordering(self):
        top = [[0, 2, 0], [4, 2.12, 0], [4, 2.12, .3], [0, 2, .3]]
        base = [[x, y-.9, z] for x, y, z in top]
        rail = dict(vertices=base+top)
        faces = [[top[i] for i in (0, 1, 2)], [top[i] for i in (2, 3, 0)]]
        parts, inset, signature = coping(rail, TriangleSurface(faces))
        bounds = Polygon([p[::2] for p in top])
        self.assertTrue(bounds.covers(inset))
        self.assertGreater(inset.distance(bounds.boundary), .03)
        for _, triangle, _, _ in parts:
            for x, y, _ in triangle:
                self.assertAlmostEqual(y, 2+.03*x+.018)
        self.assertEqual(signature, coping(rail, TriangleSurface(faces[::-1]))[2])

    def test_incomplete_or_wrong_height_visual_support_rejects_finish(self):
        top = [[0, 2, 0], [4, 2, 0], [4, 2, .3], [0, 2, .3]]
        base = [[x, y-.9, z] for x, y, z in top]
        rail = dict(vertices=base+top)
        with self.assertRaisesRegex(ValueError, "missing exported support"):
            coping(rail, TriangleSurface([top[:3]]))
        faces = [[base[i] for i in (0, 1, 2)], [base[i] for i in (2, 3, 0)]]
        with self.assertRaisesRegex(ValueError, "does not match"):
            coping(rail, TriangleSurface(faces))
