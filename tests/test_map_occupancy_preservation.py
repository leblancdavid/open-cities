import copy
import json
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import shape

from tests import test_map_expansion_acquisition as source_fixture
from tests.test_map_intersection_preservation import BOUNDS, REPEAT_BOUNDS, capture, fixture, repeat_source
from tools import city_intersections, city_occupancy, city_scenery, map_expansion_build, map_native_validation
from tools import map_occupancy_preservation as occupancy, map_reviewed_preservation
from tools.city_elevation import embedded_buffers
from tools.city_package import asset_path, digest, validate
from tools.map_native_resources import resource_document, restricted
from tools.reconstruct import ROOT, gltf_document, read_json, write_json
from tools.visual_primitives import box_faces


def synthetic_car_export(command, **_kwargs):
    """Use small, independently placed tire boxes in portable Python checks."""
    args = dict(arg[2:].split("=", 1) for arg in command if arg.startswith(("--plan=", "--output=")))
    rows = read_json(Path(args["plan"]))["vehicles"]
    surfaces, roughness = [], {}
    for i, row in enumerate(rows):
        x, _, z = row["position"]
        name = f"paint{i}"
        rgb = [int(row["paint"][j:j+2], 16)/255 for j in (1, 3, 5)]
        surfaces.extend((name+"_surface", face, rgb, True)
                        for face in box_faces([x, .7, z], [1.6, .8, 3.5]))
        roughness[name] = .48
        for dx in (-.75, .75):
            for dz in (-1.1, 1.1):
                surfaces.extend(("tire_surface", face, [.02, .02, .02], True)
                                for face in box_faces([x+dx, .28, z+dz], [.22, .45, .45]))
    roughness["tire"] = .95
    document = gltf_document(surfaces, batch_prefixes={name+"_": name for name in roughness})
    binary, = embedded_buffers(document)
    document["buffers"][0].pop("uri")
    document["asset"]["generator"] = "Godot synthetic parked-car fixture"
    for material in document["materials"]:
        material["pbrMetallicRoughness"]["roughnessFactor"] = roughness[material.pop("name")]
    nodes = document["nodes"]
    for i, node in enumerate(nodes):
        node["name"] = f"ParkedCars_{i:02d}"
        node.pop("extras", None)
    nodes.insert(0, dict(name="ParkedCars", children=list(range(1, len(nodes)+1))))
    document["scenes"] = [{"nodes": [0]}]
    payload = json.dumps(document).encode()
    payload += b" "*(-len(payload) % 4)
    binary += b"\0"*(-len(binary) % 4)
    Path(args["output"]).write_bytes(struct.pack("<III", 0x46546C67, 2, 28+len(payload)+len(binary))+
        struct.pack("<II", len(payload), 0x4E4F534A)+payload+struct.pack("<II", len(binary), 0x004E4942)+binary)
    return SimpleNamespace(returncode=0, stdout="PARKED_CARS_EXPORTED", stderr="")


def occupancy_fixture(owner, godot=None):
    def flat_finish(parent, output):
        plan = parent.parent/"junction_plan.json"
        connected = read_json(parent.parent/"street/design.json")["decorated_road_ids"]
        write_json(plan, dict(schema_version=1, junctions=[dict(road_ids=connected, control="signals", basis="artist_inferred")]))
        junction = output.parent/"junction"
        city_intersections.run(parent, plan, junction)
        source = junction/"city.json"
        review = output.parent/"scenery_review"
        checked = city_scenery.plan(source, review)
        lot, = [row for row in checked["candidates"] if row.get("source_id") == "osm/way/108"]
        approval = review/"approval.json"
        write_json(approval, dict(schema_version=1, plan_sha256=digest(review/"plan.json"),
                                 selections=[dict(kind="parking", id=lot["id"])]))
        scenery = output.parent/"scenery"
        city_scenery.apply(source, review/"plan.json", approval, scenery)
        if godot:
            city_occupancy.build(scenery/"city.json", output, godot, max_cars=3, portable_materials=True)
        else:
            with patch.object(city_occupancy.subprocess, "run", side_effect=synthetic_car_export):
                city_occupancy.build(scenery/"city.json", output, ROOT/"project.godot", max_cars=3)

    raw = copy.deepcopy(source_fixture.RAW)
    raw["elements"].append(dict(type="way", id=108, tags=dict(amenity="parking", parking="surface", area="yes"),
        geometry=[dict(lon=x, lat=z) for x, z in [(.00025, -.00052), (.00051, -.00052),
                                                 (.00051, -.00030), (.00025, -.00030), (.00025, -.00052)]]))
    with patch.object(source_fixture, "RAW", raw):
        return fixture(owner, flat_finish=flat_finish)


class OccupancyPreservationTests(unittest.TestCase):
    def test_only_the_archived_shared_exporter_can_use_its_root_marker(self):
        city = dict(terrain_migration="terrain/report.json", occupancy="occupancy/report.json")
        document = dict(asset=dict(generator="Godot Engine"), extensionsUsed=["GODOT_single_root"],
                        scenes=[dict(nodes=[0])], nodes=[dict(name="ParkedCars", children=[1]),
                                                       dict(name="ParkedCars_00", mesh=0)])
        allowed = resource_document(city, "occupancy/cars.glb", document)
        self.assertFalse(restricted(allowed))
        self.assertTrue(restricted(document))
        self.assertTrue(restricted(resource_document(city, "other.glb", document)))
        altered = dict(document, extensionsUsed=["GODOT_single_root", "KHR_texture_transform"])
        self.assertTrue(restricted(resource_document(city, "occupancy/cars.glb", altered)))

    def test_parked_vehicle_batch_survives_initial_and_reordered_expansion(self):
        case = occupancy_fixture(self)
        city = validate(case.parent)
        proof = occupancy.inventory(case.parent, city, read_json(asset_path(case.parent, city["map"])))
        self.assertEqual(len(proof["vehicles"]), 3)
        self.assertTrue(all(len(car["wheels"]) == 4 for car in proof["vehicles"]))
        first, second = case.folder/"first", case.folder/"second"
        with patch.object(city_occupancy, "build", side_effect=AssertionError("occupancy generation replayed")):
            result = map_expansion_build.build(case.parent, capture(case, case.parent, BOUNDS, "initial"),
                                               first, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["occupancy"], proof)
            map_native_validation.preservation(case.parent, first/"city.json")
            repeat_source(case)
            result = map_expansion_build.build(first/"city.json", capture(case, first/"city.json", REPEAT_BOUNDS, "repeat"),
                                               second, preserve_reviewed=True)
            self.assertEqual(result["reviewed_preservation"]["finish_contracts"]["occupancy"], proof)
            map_native_validation.preservation(first/"city.json", second/"city.json")
        x, z = shape(proof["vehicles"][0]["stall"]).representative_point().coords[0]
        with self.assertRaisesRegex(ValueError, "occupied parking stall"):
            map_reviewed_preservation.check_additions(dict(instances=[], finish_contracts={"occupancy": proof}),
                                                       [[[x, 0, z], [x+.01, 0, z], [x, 0, z+.01]]], [], .01)

    def test_missing_stripe_raised_vehicle_and_rehashed_stall_are_refused(self):
        case = occupancy_fixture(self)
        city = validate(case.parent)
        data = read_json(asset_path(case.parent, city["map"]))
        verify = occupancy.verify_vehicles

        def missing_marking(rows, batches, parking, markings, *rest):
            return verify(rows, batches, parking, markings[:0], *rest)

        with patch.object(occupancy, "verify_vehicles", side_effect=missing_marking):
            with self.assertRaisesRegex(ValueError, "paired stripes"):
                occupancy.inventory(case.parent, city, data)

        def raised_vehicle(rows, batches, *rest):
            raised = [(name, family, color, xyz+[0, .075, 0]) for name, family, color, xyz in batches]
            return verify(rows, raised, *rest)

        with patch.object(occupancy, "verify_vehicles", side_effect=raised_vehicle):
            with self.assertRaisesRegex(ValueError, "wheel lost contact"):
                occupancy.inventory(case.parent, city, data)

        path = asset_path(case.parent, city["occupancy"])
        report = read_json(path)
        report["vehicles"][0]["position"][0] += .1
        write_json(path, report)
        city["files"][city["occupancy"]] = digest(path)
        with self.assertRaisesRegex(ValueError, "lost original baseline assets"):
            occupancy.inventory(case.parent, city, data)
