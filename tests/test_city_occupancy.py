from pathlib import Path
import shutil
import struct
import json
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Polygon, box, mapping

from tools.city_occupancy import PAINTS, build, canonicalize_glb, parking_slots, varied_trees
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.city_package import digest, validate
from tools.city_scenery import KINDS, constraints, scenery_geometry


def item(kind="parking", area=None):
    return dict(id="fixture", kind=kind, geometry=mapping(area if area is not None else box(0, 0, 50, 50)))


class OccupancyTests(unittest.TestCase):
    def test_glb_canonicalization_preserves_referenced_data_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.glb"
            document = dict(asset=dict(version="2.0"), bufferViews=[
                dict(buffer=0, byteOffset=0, byteLength=3), dict(buffer=0, byteOffset=4, byteLength=2)])
            payload = json.dumps(document).encode()
            payload += b" "*(-len(payload) % 4)
            raw = bytes([12, 34, 56, 201, 78, 90, 202, 203])
            path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28+len(payload)+len(raw))+
                             struct.pack("<II", len(payload), 0x4E4F534A)+payload+
                             struct.pack("<II", len(raw), 0x004E4942)+raw)
            canonicalize_glb(path)
            self.assertEqual(path.read_bytes()[-8:], bytes([12, 34, 56, 0, 78, 90, 0, 0]))
            sha = digest(path)
            canonicalize_glb(path)
            self.assertEqual(digest(path), sha)

    def test_parked_cars_fit_striped_stalls_and_keep_aisles_clear(self):
        area = box(0, 0, 50, 50).difference(box(15, 15, 25, 25))
        items = [item(area=area)]
        cars = parking_slots(items, area)
        self.assertGreater(len(cars), 1)
        self.assertLessEqual(len(cars), 4)
        for car in cars:
            footprint = Polygon(car["footprint"])
            from shapely.geometry import shape
            stall = shape(car["stall"])
            self.assertTrue(area.buffer(-1).covers(stall))
            self.assertTrue(stall.covers(footprint))
            self.assertIn(car["paint"], PAINTS)
            self.assertIn(car["yaw_deg"], (0, 180))
            x, _, z = car["position"]
            # Actual shared compact visual's conservative full envelope.
            self.assertTrue(footprint.covers(box(x-.95*car["scale"], z-1.7*car["scale"],
                                                x+.95*car["scale"], z+1.7*car["scale"])))
        for i, car in enumerate(cars):
            for other in cars[i+1:]:
                self.assertFalse(Polygon(car["footprint"]).intersects(Polygon(other["footprint"])))
        self.assertEqual(cars, parking_slots(items, area))

    def test_no_cars_on_other_scenery_or_narrow_areas(self):
        for kind in ("park", "plaza", "woodland", "grass"):
            self.assertEqual(parking_slots([item(kind)], box(0, 0, 50, 50)), [])
        for area in (box(0, 0, 3, 50), box(0, 0, 50, 5)):
            self.assertEqual(parking_slots([item(area=area)], area), [])
        self.assertEqual(parking_slots([item()], box(100, 100, 101, 101)), [])

    def test_budget_and_multiple_lots(self):
        items = [item(area=box(i*60, 0, i*60+50, 50)) for i in range(10)]
        cars = parking_slots(items, box(0, 0, 650, 50), 7)
        self.assertEqual(len(cars), 7)
        for budget in (0, 33, True, float("nan")):
            with self.assertRaises(ValueError):
                parking_slots(items, box(0, 0, 650, 50), budget)

    def test_existing_clearances_are_not_relaxed(self):
        items = [item()]
        allowed = box(0, 0, 50, 50).difference(box(0, 0, 25, 50))
        for car in parking_slots(items, allowed):
            self.assertTrue(allowed.covers(Polygon(car["footprint"])))

    def test_varied_trees_are_deterministic_bounded_and_not_on_grid(self):
        area = box(0, 0, 50, 50).difference(box(20, 20, 30, 30))
        items = [item("park", area)]
        _, previous = scenery_geometry(items)
        surfaces, trees = varied_trees(items, previous, area)
        self.assertGreater(len(trees), 3)
        self.assertEqual({t["silhouette"] for t in trees}, {"round", "columnar", "layered"})
        self.assertEqual((surfaces, trees), varied_trees(items, previous, area))
        self.assertTrue(any(t["position"] != p["position"] for t, p in zip(trees, previous)))
        for tree in trees:
            self.assertTrue(area.covers(Polygon(tree["footprint"])))
        for _, points, _, _ in surfaces:
            self.assertTrue(np.isfinite(points).all())
            normal = np.cross(np.asarray(points)[1]-points[0], np.asarray(points)[2]-points[0])
            self.assertGreater(np.linalg.norm(normal), 1e-8)
            for x, _, z in points:
                from shapely.geometry import Point
                self.assertTrue(area.covers(Point(x, z)))

    def test_tree_invalid_semantics_and_no_safe_space(self):
        trees = [dict(candidate_id="fixture", position=[10, 10])]
        with self.assertRaises(ValueError):
            varied_trees([item()], trees, box(0, 0, 50, 50))
        self.assertEqual(varied_trees([item("park")], trees, box(0, 0, 1, 1)), ([], []))

    def test_output_and_source_guards_before_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            source = ROOT / "examples/demo_city/city.json"
            output = Path(temp) / "result"
            with self.assertRaisesRegex(ValueError, "reviewed-scenery"):
                build(source, output, Path(temp) / "missing.exe")
            self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, "new and separate"):
                build(source, source.parent / "nested", Path(temp) / "missing.exe")

    def test_package_preserves_assets_replaces_layer_and_reserves_new_props(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source"
            source.mkdir()
            city = validate(ROOT / "examples/demo_city/city.json")
            for relative in city["files"]:
                dest = source / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / "examples/demo_city" / relative, dest)
            data = read_json(source / city["map"])
            allowed = constraints(source / "city.json", city, data)["allowed"]
            items = [item(area=allowed)]
            surfaces, trees = scenery_geometry(items)
            folder = source / "scenery"
            folder.mkdir()
            export_gltf(surfaces, folder / "scenery.gltf", batch_prefixes={
                role+"_": "Scenery_"+role for role in (*KINDS, "marking", "bark", "leaf")})
            write_json(folder / "report.json", dict(selections=items, trees=trees, triangles=0))
            (folder / "ATTRIBUTION.md").write_text("Synthetic fixture.\n", encoding="utf-8")
            for path in folder.iterdir():
                city["files"]["scenery/"+path.name] = digest(path)
            city["scenery"] = "scenery/report.json"
            city["visual_layers"] = [dict(scene="scenery/scenery.gltf", attribution="scenery/ATTRIBUTION.md")]
            write_json(source / "city.json", city)

            def fake_export(command, **kwargs):
                # Packaging test uses a valid empty GLB; native tests exercise the real car exporter.
                path = Path(next(arg.removeprefix("--output=") for arg in command if arg.startswith("--output=")))
                payload = b'{"asset":{"version":"2.0"}}'
                payload += b" "*(-len(payload) % 4)
                path.write_bytes(struct.pack("<III", 0x46546C67, 2, 20+len(payload))+
                                 struct.pack("<II", len(payload), 0x4E4F534A)+payload)
                return SimpleNamespace(returncode=0, stdout="PARKED_CARS_EXPORTED", stderr="")

            output = Path(temp) / "output"
            executable = Path(temp) / "godot.exe"
            executable.touch()
            with patch("tools.city_occupancy.subprocess.run", side_effect=fake_export):
                report = build(source / "city.json", output, executable)
            result = validate(output / "city.json")
            self.assertTrue(report["vehicles"])
            for relative, sha in city["files"].items():
                self.assertEqual(digest(output / relative), sha)
            self.assertEqual(city["files"], validate(source / "city.json")["files"])
            active = [e["scene"] for e in result["visual_layers"]]
            self.assertNotIn("scenery/scenery.gltf", active)
            self.assertIn("occupancy/scenery.gltf", active)
            self.assertIn("occupancy/cars.glb", active)
            self.assertEqual(result["visual_overrides"], city["visual_overrides"])
            from tools.city_finish import existing_prop_footprints
            occupied = existing_prop_footprints(output / "city.json", result)
            for vehicle in report["vehicles"]:
                self.assertTrue(occupied.covers(Polygon(vehicle["footprint"])))
            with self.assertRaisesRegex(ValueError, "unoccupied"):
                build(output / "city.json", Path(temp) / "repeat", executable)


if __name__ == "__main__":
    unittest.main()
