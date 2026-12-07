"""Place shared benches and bins on qualified mapped-width sidewalk tiles."""
import hashlib
from pathlib import Path
import tempfile

import numpy as np
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from tools.city_coverage import publish
from tools.city_design import footprint, road_faces
from tools.city_finish import (PALETTE, entrance_reservations, existing_prop_footprints, furniture_geometry,
                               prop_footprint, walking_corridors)
from tools.city_lamp_props import sidewalk_faces
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_terrain_sidewalks import support_entries
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import ROOT, export_gltf, read_json, write_json
from tools.scenery_materials import audit


MAX_NEW_FURNITURE = 8
MAX_FURNITURE = 32
FURNITURE_SPACING_M = 3


class FurnitureReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped, deferred):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped
        self.deferred = deferred


def review_views(report):
    added = report["placements"][report.get("retained_furniture", 0):]
    return [dict(row["camera"], name=f"furniture_{index}") for index, row in enumerate(added[:4])]


def placements(tiles, surface, reserved, walking, limit=MAX_NEW_FURNITURE, *, review=None, cumulative=False):
    records = []
    limits = support_policy()
    for tile in sorted(tiles, key=lambda row: row["anchor_id"]):
        a, b, c, d = np.asarray(tile["footprint"][:4])
        width = np.linalg.norm(d-a)
        if width < 3.2:
            if review is not None:
                review["skipped"].append(dict(source_tile_id=tile["anchor_id"], reason="Tile is too narrow for furniture and walking space."))
            continue
        if len(records) >= limit:
            if review is not None:
                reason = ("Cumulative furniture budget reached; review package capacity." if cumulative else
                          "Per-pass furniture budget reached; rerun on this candidate.")
                review["deferred"].append(dict(source_tile_id=tile["anchor_id"], reason=reason))
            continue
        tangent = (b-a)/np.linalg.norm(b-a)
        outward = (d-a)/width
        identity = tile["anchor_id"]+"/furniture"
        kinds = ("bench", "bin")
        kind = kinds[hashlib.sha256(identity.encode()).digest()[0] % len(kinds)]
        for fraction in (.5, .25, .75):
            p = a+(b-a)*fraction+outward*.80
            # Face away from the roadway, towards the kept-clear walking strip.
            base = prop_footprint(kind, p, tangent, -outward)
            envelope = base.union(Point(p+outward*.58).buffer(.27)).convex_hull
            if (not Polygon(tile["footprint"]).covers(envelope.buffer(.08))
                    or envelope.intersects(reserved) or envelope.buffer(.05).intersects(walking)):
                continue
            try:
                support = surface.qualify(base, limits)
            except ValueError:
                continue
            y = support["elevation_m"]
            records.append(dict(anchor_id=identity, kind=kind, position=[float(p[0]), y, float(p[1])],
                tangent=tangent.tolist(), outward=(-outward).tolist(), source_road_id=tile["source_road_id"],
                source_tile_id=tile["anchor_id"], kit="street_furniture", kit_version=3,
                basis="inferred_furniture_on_qualified_mapped_sidewalk",
                footprint=[list(point) for point in envelope.exterior.coords], support=support,
                camera=dict(position=[p[0]+tangent[0]*3+outward[0]*3, y+2.4, p[1]+tangent[1]*3+outward[1]*3],
                            target=[p[0], y+.65, p[1]], fov=60)))
            reserved = reserved.union(envelope.buffer(FURNITURE_SPACING_M))
            break
        else:
            if review is not None:
                review["skipped"].append(dict(source_tile_id=tile["anchor_id"],
                                              reason="No clear furniture envelope with whole-base support."))
    return records


def retained_furniture(city_path, city, tiles, surface):
    prior = city.get("graded_furniture")
    if not prior:
        return []
    report = read_json(asset_path(city_path, prior))
    if report.get("schema_version") != 1 or report.get("kind") != "GRADED_VISUAL_FURNITURE":
        raise ValueError("Existing graded furniture needs a compatible placement report.")
    records = report["placements"]
    if (len(records) > MAX_FURNITURE or len({row["source_tile_id"] for row in records}) != len(records)
            or len({row["scene"] for row in records}) != len(records)):
        raise ValueError("Existing graded furniture has duplicate slots or exceeds the cumulative budget.")
    layers = {layer["scene"]: layer for layer in city.get("visual_layers", [])}
    by_id = {tile["anchor_id"]: tile for tile in tiles}
    limits = support_policy()
    for row in records:
        tile_id = row["source_tile_id"]
        tile = by_id.get(tile_id)
        layer = layers.get(row["scene"])
        envelope = Polygon(row["footprint"])
        if (row["anchor_id"] != tile_id+"/furniture" or row["kit"] != "street_furniture"
                or row["kit_version"] != 3 or row["kind"] not in ("bench", "bin")
                or layer is None or layer.get("translation") != row["position"]
                or tile is None or tile["source_road_id"] != row["source_road_id"]
                or not envelope.is_valid or not Polygon(tile["footprint"]).covers(envelope)):
            raise ValueError("Existing graded furniture no longer matches its kit, layer or sidewalk tile.")
        base = prop_footprint(row["kind"], np.asarray(row["position"][::2]),
                              np.asarray(row["tangent"]), np.asarray(row["outward"]))
        try:
            current = surface.qualify(base, limits)
        except ValueError as error:
            raise ValueError("Existing graded furniture no longer has qualified support.") from error
        if (current["support_sha256"] != row["support"]["support_sha256"]
                or abs(current["elevation_m"]-row["position"][1]) > 1e-8):
            raise ValueError("Existing graded furniture backing support changed.")
    return records


def build(city_path, output):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate graded furniture output.")
    if city.get("furniture_extension") or "finish/report.json" in city["files"]:
        raise ValueError("Legacy furniture needs continuation review.")
    if not support_entries(city_path, city, road_only=True):
        raise ValueError("Graded furniture needs mapped-width sidewalk tiles.")
    data = read_json(asset_path(city_path, city["map"]))
    tiles = [row for row in read_json(asset_path(city_path, city["terrain_sidewalks"]))["placements"]
             if "source_road_id" in row]
    surface = TriangleSurface(sidewalk_faces(city_path, city, road_only=True))
    retained = retained_furniture(city_path, city, tiles, surface)
    retained_ids = {item["source_tile_id"] for item in retained}
    remaining = [tile for tile in tiles if tile["anchor_id"] not in retained_ids]
    counts = dict(candidate_count=len(remaining), retained_furniture=len(retained), added_furniture=0,
                  deferred_count=0)
    if not remaining:
        raise FurnitureReviewRequired("No remaining graded furniture tiles.", counts, [], [])
    cfg = read_json(ROOT / "config/city_finish.json")["furniture"]
    walking = walking_corridors(data, {row["source_road_id"] for row in tiles},
                                width_m=cfg["walking_strip_width_m"], include_graded=True)
    obstacles = [existing_prop_footprints(city_path, city).buffer(.5), entrance_reservations(city_path, city, data)]
    obstacles.extend(Polygon(row["footprint"]).buffer(FURNITURE_SPACING_M) for row in retained)
    obstacles.extend(Polygon([p[::2] for p in f]).buffer(cfg["road_clearance_m"]) for f in road_faces(data))
    obstacles.extend(footprint(b).buffer(cfg["building_clearance_m"]) for b in data["buildings"])
    if city.get("mapped_crossings"):
        crossings = read_json(asset_path(city_path, city["mapped_crossings"]))["placements"]
        obstacles.extend(Polygon(row["footprint"]).buffer(3) for row in crossings)
    obstacles.extend(Point(row["position"][::2]).buffer(3) for row in data.get("traffic_controls", [])
                     if row.get("kind") == "crossing")
    obstacles.extend(Polygon([p[::2] for p in f]).buffer(2) for f in data.get("bridge_collision_faces", []))
    obstacles.extend(Polygon([p[::2] for p in f]).buffer(2) for f in data.get("water", {}).get("triangles", []))
    capacity = MAX_FURNITURE-len(retained)
    review = dict(skipped=[], deferred=[])
    records = placements(remaining, surface, unary_union(obstacles), walking, min(capacity, MAX_NEW_FURNITURE),
                         review=review, cumulative=capacity <= MAX_NEW_FURNITURE)
    counts.update(added_furniture=len(records), deferred_count=len(review["deferred"]))
    if not records:
        raise FurnitureReviewRequired("No safe graded furniture sites with whole-base support and walking clearance.",
                                      counts, **review)
    source_hash = digest(city_path)
    prefix = "graded_furniture/"+source_hash[:16]
    inherited = set(city["files"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".graded-furniture-", dir=output.parent) as directory:
        staged = Path(directory)/"city"
        manifest = copy_package(city_path, staged)
        folder = staged/prefix
        folder.mkdir(parents=True)
        credit = prefix+"/ATTRIBUTION.md"
        (staged/credit).write_text("Original shared bench and bin geometry. Inferred visual placement on qualified "
            "sidewalk support; no new access, collision or interaction.\n", encoding="utf-8")
        for index, item in enumerate(records):
            geometry = furniture_geometry([dict(item, position=[0, 0])], 0)
            scene = f"{prefix}/prop_{index}.gltf"
            export_gltf(geometry, staged/scene, batch_prefixes={role+"_": "Furniture_"+role for role in PALETTE})
            item["scene"] = scene
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=item["position"]))
        summary = dict(schema_version=1, kind="GRADED_VISUAL_FURNITURE", source_city_sha256=source_hash,
                       previous_report=city.get("graded_furniture"), placements=retained+records,
                       collision_changed=False, **counts, **review)
        write_json(folder/"report.json", summary)
        for path in folder.iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(graded_furniture=prefix+"/report.json", redistribution_approved=False)
        write_json(manifest, city)
        finish = prefix+"/scenery_finish.json"
        write_json(staged/finish, audit(manifest, inherited_scenes=inherited, preserve_inherited=True))
        city["files"][finish] = digest(staged/finish)
        city["scenery_finish"] = finish
        write_json(manifest, city)
        publish(manifest, prefix+"/coverage")
        staged.rename(output)
    return summary
