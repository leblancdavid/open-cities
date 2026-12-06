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


def placements(tiles, surface, reserved, walking, limit=8):
    records = []
    limits = support_policy()
    for tile in sorted(tiles, key=lambda row: row["anchor_id"]):
        a, b, c, d = np.asarray(tile["footprint"][:4])
        width = np.linalg.norm(d-a)
        if width < 3.2:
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
            reserved = reserved.union(envelope.buffer(3))
            break
        if len(records) >= limit:
            break
    return records


def build(city_path, output):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate graded furniture output.")
    if city.get("graded_furniture") or city.get("furniture_extension") or "finish/report.json" in city["files"]:
        raise ValueError("Existing furniture needs continuation review.")
    if not support_entries(city_path, city):
        raise ValueError("Graded furniture needs mapped-width sidewalk tiles.")
    data = read_json(asset_path(city_path, city["map"]))
    tiles = read_json(asset_path(city_path, city["terrain_sidewalks"]))["placements"]
    cfg = read_json(ROOT / "config/city_finish.json")["furniture"]
    walking = walking_corridors(data, {row["source_road_id"] for row in tiles},
                                width_m=cfg["walking_strip_width_m"], include_graded=True)
    obstacles = [existing_prop_footprints(city_path, city).buffer(.5), entrance_reservations(city_path, city, data)]
    obstacles.extend(Polygon([p[::2] for p in f]).buffer(cfg["road_clearance_m"]) for f in road_faces(data))
    obstacles.extend(footprint(b).buffer(cfg["building_clearance_m"]) for b in data["buildings"])
    if city.get("mapped_crossings"):
        crossings = read_json(asset_path(city_path, city["mapped_crossings"]))["placements"]
        obstacles.extend(Polygon(row["footprint"]).buffer(3) for row in crossings)
    obstacles.extend(Point(row["position"][::2]).buffer(3) for row in data.get("traffic_controls", [])
                     if row.get("kind") == "crossing")
    obstacles.extend(Polygon([p[::2] for p in f]).buffer(2) for f in data.get("bridge_collision_faces", []))
    obstacles.extend(Polygon([p[::2] for p in f]).buffer(2) for f in data.get("water", {}).get("triangles", []))
    records = placements(tiles, TriangleSurface(sidewalk_faces(city_path, city)), unary_union(obstacles), walking)
    if not records:
        raise ValueError("No safe graded furniture sites with whole-base support and walking clearance.")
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
                       placements=records, collision_changed=False)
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
