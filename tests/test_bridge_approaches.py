import copy
import math
import subprocess
import unittest
from unittest.mock import patch

from shapely.geometry import Polygon
from shapely.ops import unary_union

from tests import test_map_constrained_expansion as constrained
from tests.test_map_expansion_acquisition import BBOX
from tests.test_map_landscape_preservation import expand_again
from tools import bridge_approaches as joins, map_generator as generator, map_native_validation as native
from tools.city_package import asset_path, digest, validate
from tools.fetch_osm import normalize
from tools.map_layout import build_layout
from tools.reconstruct import ROOT, read_json, write_json


def fixture(owner, *, limit=25):
    """Opposite exterior corners, with real node membership in the invented source."""
    case = constrained.fixture(owner, double=True, angled_approach=True)
    for row in case.raw["elements"]:
        if row["id"] in (200, 201, 202, 210, 211, 212):
            row["nodes"] = [row["id"], row["id"]+1]
        if row["id"] == 212:
            row["geometry"][-1]["lon"] -= .00005
    # The fixture has already extended the northern road for acquisition.
    # Start its parent at the original endpoints, before that extension.
    parent = copy.deepcopy(case.raw)
    road = next(r for r in parent["elements"] if r["id"] == 103)
    road["geometry"][0]["lon"], road["geometry"][-1]["lon"] = BBOX[0], BBOX[2]
    layout, _ = normalize(parent, BBOX)
    write_json(case.source/"joined.geojson", layout)
    cfg = read_json(ROOT/"config/map.json")
    cfg["river"]["bridge_join_max_turn_deg"] = limit
    write_json(case.folder/"config.json", cfg)
    request = read_json(case.folder/"request.json")
    request.update(config="config.json", input="source/joined.geojson")
    write_json(case.folder/"joined.json", request)
    generator.run(case.folder/"joined.json", case.folder/"joined_job")
    case.parent = generator.export(case.folder/"joined_job", case.folder/"joined")
    return case


def read_map(path):
    return read_json(asset_path(path, validate(path)["map"]))


def footprint(faces):
    return unary_union([Polygon([p[::2] for p in face]) for face in faces])


class BridgeApproachTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = unittest.TestCase()
        cls.addClassCleanup(owner.doCleanups)
        case = fixture(owner)
        cls.source = read_json(case.source/"joined.geojson")
        cls.manifest = read_json(case.source/"manifest.json")
        cls.cfg = read_json(case.folder/"config.json")
        cls.elevation = read_json(case.source/"elevation/elevation.json")
        cls.parent = case.parent

    def test_new_bevels_fill_only_outside_gaps_and_drape_like_road_collision(self):
        legacy = read_json(ROOT/"config/map.json")
        original, old = build_layout(self.source, self.manifest, legacy)
        off = copy.deepcopy(self.cfg)
        off["river"]["bridge_join_max_turn_deg"] = 0
        surfaces, unchanged = build_layout(self.source, self.manifest, off)
        self.assertEqual(original, surfaces)
        self.assertEqual(old, dict(unchanged, config=legacy))
        self.assertIsNone(joins.inventory(old))
        self.assertIsNone(native.bridge_gate(old, None))
        surfaces, data = build_layout(self.source, self.manifest, self.cfg)
        proof = joins.inventory(data)
        self.assertEqual(proof["counts"], dict(applied=2, straight=2, review_required=0, deferred=0))
        self.assertEqual([r["source_node_id"] for r in proof["records"]], [201, 202, 211, 212])
        self.assertEqual(proof, read_json(self.parent.parent/"generator_validation.json")["bridge_approach_joins"])
        for field in ("roads", "water", "bridge_collision_faces", "bridge_rails", "ground_collision_faces",
                      "spawn", "spawn_yaw", "buildings", "traffic_controls"):
            self.assertEqual(data[field], old[field])
        before = old["road_collision_faces"]
        self.assertEqual(data["road_collision_faces"][:-2], before)
        self.assertEqual(surfaces[:-2], original)
        faces = [r["triangle"] for r in proof["records"] if r["status"] == "applied"]
        self.assertEqual(faces, [s[1] for s in surfaces[-2:]])
        self.assertEqual(faces, data["road_collision_faces"][-2:])
        self.assertLess(footprint(faces).intersection(footprint(before)).area, 1e-9)
        self.assertTrue(footprint(old["ground_collision_faces"]).covers(footprint(faces)))
        self.assertAlmostEqual(footprint(faces).area, 3.5**2*math.sin(math.atan(1/3)), places=7)
        terrain, current = build_layout(self.source, self.manifest, self.cfg, self.elevation)
        added = [s[1] for s in terrain if s[0].startswith("road_bridge_join_")]
        self.assertGreater(len(added), 2)
        self.assertEqual(added, current["road_collision_faces"][-len(added):])
        self.assertEqual(current["road_collision_faces"], read_map(self.parent)["road_collision_faces"])
        self.assertLess(footprint(added).symmetric_difference(footprint(faces)).area, 1e-8)
        self.assertTrue(all(abs(p[1]-1.525) < 1e-7 for face in added for p in face))

    def test_source_order_reversed_oneway_and_stable_budget(self):
        shuffled = copy.deepcopy(self.source)
        shuffled["features"].reverse()
        _, original = build_layout(self.source, self.manifest, self.cfg)
        _, data = build_layout(shuffled, self.manifest, self.cfg)
        self.assertEqual(joins.inventory(original), joins.inventory(data))
        self.assertEqual(original["road_collision_faces"], data["road_collision_faces"])
        for feature in shuffled["features"]:
            if feature["id"] in ("osm/way/200", "osm/way/201", "osm/way/212"):
                feature["properties"]["oneway"] = "-1"
        _, reverse = build_layout(shuffled, self.manifest, self.cfg)
        self.assertEqual(joins.inventory(reverse)["counts"]["applied"], 2)
        # The interpolated terminal segment uses the opposite arithmetic order.
        a, b = [footprint(d["road_collision_faces"][-2:]) for d in (original, reverse)]
        self.assertLess(a.hausdorff_distance(b), 1e-12)
        self.assertLess(a.symmetric_difference(b).area, 1e-12)
        cfg = read_json(ROOT/"config/map_generator.json")
        cfg["capabilities"][joins.CAPABILITY]["maximum_bridges"] = 1
        with patch.object(joins, "read_json", return_value=cfg):
            _, capped = build_layout(shuffled, self.manifest, self.cfg)
        proof = joins.inventory(capped)
        self.assertFalse(proof["scan_complete"])
        self.assertEqual(proof["counts"]["applied"], 1)
        self.assertEqual([r["bridge_id"] for r in proof["records"] if r["status"] == "deferred"],
                         ["osm/way/211/line/0"]*2)

    def test_uncertain_ends_remain_unmodified_and_independent_end_still_applies(self):
        for mode in ("missing", "mismatch", "duplicate", "multi", "restricted", "conditional", "width", "near", "sharp",
                     "junction", "footway", "roof", "water", "overlap", "boundary", "rounded_boundary"):
            source = copy.deepcopy(self.source)
            roads = {f["properties"]["osm_id"]: f for f in source["features"]}
            tags = roads[200]["properties"]
            line = roads[200]["geometry"]["coordinates"][0]
            if mode == "missing":
                tags.pop("source_node_ids")
            elif mode == "mismatch":
                tags["source_node_ids"][-1] = 800
            elif mode == "duplicate":
                tags["source_node_ids"][0] = 201
            elif mode == "multi":
                roads[200]["geometry"]["coordinates"].append([[.0004, -.0003], [.0004, -.0004]])
            elif mode == "restricted":
                tags["motor_vehicle"] = "no"
            elif mode == "conditional":
                tags["access:conditional"] = "private @ (Mo-Fr)"
            elif mode == "width":
                tags["width"] = "6"
            elif mode == "near":
                line[-1][0] += 1e-10
            elif mode == "sharp":
                line[0][0] = .00002
            elif mode in ("junction", "footway"):
                source["features"].append(dict(type="Feature", id="branch", properties=dict(
                    highway="service" if mode == "junction" else "footway", source_node_ids=[201, 999]), geometry=dict(
                    type="LineString", coordinates=[line[-1], [-.0003, -.00025]])))
            elif mode in ("roof", "water"):
                tags = dict(building="roof") if mode == "roof" else dict(natural="water")
                ring = [[-.00014, -.00026], [-.00012, -.00026], [-.00012, -.000249],
                        [-.00014, -.000249], [-.00014, -.00026]]
                source["features"].append(dict(type="Feature", id=mode, properties=tags,
                                               geometry=dict(type="Polygon", coordinates=[ring])))
            elif mode == "overlap":
                source["features"].append(dict(type="Feature", id="cross", properties=dict(highway="service"),
                    geometry=dict(type="LineString", coordinates=[[-.00013, -.00032], [-.00013, -.00021]])))
            elif mode == "boundary":
                line[0][1] = BBOX[1]
            elif mode == "rounded_boundary":
                line[0][1] = math.nextafter(BBOX[1], 0.)
            with self.subTest(mode=mode):
                _, data = build_layout(source, self.manifest, self.cfg)
                proof = joins.inventory(data)
                self.assertEqual(proof["records"][0]["status"], "review_required")
                self.assertTrue(proof["records"][0]["reason"])
                self.assertNotIn("triangle", proof["records"][0])
                self.assertEqual(proof["counts"]["applied"], 1)
                self.assertEqual(proof["records"][-1]["status"], "applied")

    def test_outer_edge_must_fit_inside_source_area_even_when_centerline_is_complete(self):
        # The shared node is inside the source area, but the outside corner
        # would land in the inferred ground margin beyond the western edge.
        manifest = dict(self.manifest, bbox=[-.00012, *BBOX[1:]])
        _, data = build_layout(self.source, manifest, self.cfg)
        proof = joins.inventory(data)
        self.assertEqual(proof["counts"], dict(applied=1, straight=2, review_required=1, deferred=0))
        self.assertIn("boundary", proof["records"][0]["reason"])
        self.assertEqual(proof["records"][-1]["status"], "applied")

    def test_invalid_config_and_missing_endpoint_accounting_are_refused(self):
        for value in (True, "25", -1, 30.01, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                joins.turn_limit(dict(bridge_join_max_turn_deg=value))
        for change in ("missing", "reordered", "removed", "counts", "triangle", "profile", "budget", "malformed"):
            data = read_map(self.parent)
            record = data["bridge_assumptions"]["approach_joins"]
            if change == "missing":
                del data["bridge_assumptions"]["approach_joins"]
            elif change == "reordered":
                record["records"].reverse()
            elif change == "removed":
                record["records"].pop()
            elif change == "counts":
                record["counts"]["applied"] = 1
            elif change == "triangle":
                del record["records"][0]["triangle"]
            elif change == "profile":
                data["config"]["river"].pop("bridge_join_max_turn_deg")
            elif change == "budget":
                record["maximum_bridges"] = 1
            elif change == "malformed":
                record["records"][0] = None
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "bridge approach"):
                native.bridge_gate(data, None)

    def test_published_joins_require_original_sources_visible_mesh_and_matching_collision(self):
        from tools.city_elevation import load_scene, embedded_buffers, accessor
        import base64

        for change in ("disabled", "moved", "source", "access", "alignment", "width", "collision", "mesh"):
            path = generator.copy_package(self.parent, self.parent.parent.parent/("altered_"+change))
            city, data = validate(path), read_map(path)
            target, value = city["map"], data
            if change == "disabled":
                del data["bridge_assumptions"]["approach_joins"]
                del data["config"]["river"]["bridge_join_max_turn_deg"]
            elif change == "moved":
                joins.inventory(data)["records"][0]["triangle"][1][0] += 1
                # Change both copies; the terminal edges still have to agree.
                receipt = path.parent/"generator_validation.json"
                report = read_json(receipt)
                report["bridge_approach_joins"] = joins.inventory(data)
                write_json(receipt, report)
                city["files"][receipt.name] = digest(receipt)
            elif change in ("source", "access", "alignment", "width"):
                target = "sources/source_layout.geojson"
                value = read_json(path.parent/target)
                feature = next(f for f in value["features"] if f["id"] == "osm/way/200")
                if change == "source":
                    feature["properties"]["source_node_ids"][-1] = 900
                elif change == "access":
                    feature["properties"]["motor_vehicle"] = "no"
                elif change == "width":
                    feature["properties"]["width"] = "5"
                else:
                    feature["geometry"]["coordinates"][0][0][0] += .00004
            elif change == "collision":
                data["road_collision_faces"].pop()
            else:
                target = city["scene"]
                value, buffers = load_scene(path.parent/target)
                road = next(m for m in value["meshes"] if m["name"] == "mapped_roads")
                slot = road["primitives"][0]["indices"]
                indices = accessor(value, buffers, slot)
                indices[-3:] = indices[:3]
                view = value["bufferViews"][value["accessors"][slot]["bufferView"]]
                start = view["byteOffset"]
                raw = bytearray(buffers[view["buffer"]])
                raw[start:start+view["byteLength"]] = indices.tobytes()
                payload = base64.b64encode(raw).decode("ascii")
                value["buffers"][view["buffer"]]["uri"] = "data:application/octet-stream;base64,"+payload
                self.assertEqual(embedded_buffers(value)[view["buffer"]], raw)
            write_json(path.parent/target, value)
            city["files"][target] = digest(path.parent/target)
            write_json(path, city)
            city = validate(path)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "[Bb]ridge approach"):
                native.candidate_data(path, city)

    def test_verified_initial_import_needs_both_drives_and_each_applied_camera(self):
        from tests.test_map_native_validation import NativeValidationTests

        runner = NativeValidationTests("test_isolation_binding_captures_and_freshness")
        runner.calls, runner.candidate = [], self.parent
        engine, output = self.parent.parent.parent/"mock.exe", self.parent.parent.parent/"native"
        engine.write_bytes(b"mock")
        data = read_map(self.parent)
        ids = [r["id"] for r in data["roads"] if r.get("is_bridge")]

        def run(command, **kwargs):
            if "res://tests/godot_constrained_preservation.gd" not in command:
                return runner.run_engine(command, **kwargs)
            write_json(command[-1], dict(kind="INHERITED_CONSTRAINED_BRIDGE_DRIVE", passed=True, failures=[],
                bridge_count=2, support=[constrained.support_report(i) for i in ids], deferred_bridge_ids=[],
                cases=[dict(bridge_id=i, reverse=reverse, passed=True, driven_m=18, maximum_lateral_error_m=0,
                            airborne_frames=0, off_road_frames=0, contacts=False, resets=0)
                       for i in ids for reverse in (False, True)]))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(native.subprocess, "run", side_effect=run):
            receipt = native.verify(self.parent, engine, output)
        path = output/"verification.json"
        self.assertEqual(native.check(self.parent, engine, path), receipt)
        views = joins.review_views(data)
        self.assertEqual(len(views), 2)
        for field in ("check", "artifact", "drive", "view"):
            changed = copy.deepcopy(receipt)
            if field == "check":
                changed["checks"] = [r for r in changed["checks"] if r["check"] != "bridge_drive"]
            elif field == "artifact":
                del changed["artifacts"]["bridge_drive.json"]
            elif field == "drive":
                changed["bridge_drive"]["cases"].pop()
            else:
                del changed["artifacts"]["candidate/"+views[0]["name"]+".png"]
            write_json(path, changed)
            with self.subTest(field=field), self.assertRaises(ValueError):
                native.check(self.parent, engine, path)


class JoinedExpansionTests(unittest.TestCase):
    def test_repeated_coordinator_growth_keeps_join_collision_sources_and_camera_evidence(self):
        case = fixture(self)
        parent = case.parent
        original = read_map(parent)
        evidence = joins.inventory(original)
        for name in ("first", "repeat"):
            bounds = constrained.BOUNDS if name == "first" else expand_again(case)
            job, target = case.folder/(name+"_job"), case.folder/name
            before = generator.tree_hashes(parent.parent)
            osm, dem = case.providers()
            with osm, dem:
                generator.expand(parent, bounds, job, allow_download=True, preserve_reviewed=True)
            child = generator.export(job, target)
            self.assertEqual(generator.tree_hashes(parent.parent), before)
            self.assertTrue(all(digest(target/k) == v for k, v in before.items() if k != "city.json"))
            city, current = validate(child), read_map(child)
            proof = read_json(target/city["expansion"])["constrained_preservation"]["approach_joins"]
            self.assertEqual(proof["retained"], 2)
            self.assertEqual(proof["evidence_sha256"], generator.signature(evidence))
            self.assertEqual(current["bridge_assumptions"], original["bridge_assumptions"])
            self.assertEqual(joins.review_views(original), joins.review_views(current))
            self.assertEqual(current["road_collision_faces"][:len(original["road_collision_faces"])],
                             original["road_collision_faces"])
            native.preservation(parent, child)
            if name == "repeat":
                joins.inventory(current)["records"][0]["source_node_id"] += 1
                write_json(target/city["map"], current)
                city["files"][city["map"]] = digest(target/city["map"])
                write_json(child, city)
                with self.assertRaisesRegex(ValueError, "water/bridge"):
                    native.preservation(parent, child)
            parent = child
