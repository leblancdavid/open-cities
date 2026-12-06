"""Place shared static park trees inside mapped woodland on exported ground."""
from pathlib import Path
import tempfile

import numpy as np
from shapely.geometry import Polygon, box, shape
from shapely.ops import transform, unary_union

from tools.city_coverage import publish
from tools.city_occupancy import TREE_FORMS, park_tree_geometry
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import projection
from tools.city_urban_surfaces import ground_faces
from tools.natural_planting import cluster_candidates, planting_area, policy, projected_faces, rng
from tools.placement_surfaces import TriangleSurface, support_policy
from tools.reconstruct import export_gltf, read_json, write_json
from tools.scenery_materials import audit


def place(source_id, area, surface, occupied, cfg, budget):
    """Find bounded, stable per-source placements with an exact trunk-base check."""
    records = []
    limits = support_policy()
    for index in range(min(budget, 6, int(area.area/55))):
        anchor = f"{source_id}/woodland-tree/{index}"
        random = rng(anchor)
        form = int(random.integers(len(TREE_FORMS)))
        scale = float(random.uniform(.95, 1.26))
        radii, _ = TREE_FORMS[form]
        for (x, z), group in cluster_candidates(source_id, anchor, area, cfg):
            dx, dz = radii[0]*scale+.08, radii[2]*scale+.08
            envelope = box(x-dx, z-dz, x+dx, z+dz)
            if not area.covers(envelope) or occupied.intersects(envelope.buffer(cfg["crown_gap_m"])):
                continue
            half = .11*scale
            try:
                support = surface.qualify(box(x-half, z-half, x+half, z+half), limits)
            except ValueError:
                continue
            record = dict(anchor_id=anchor, source_feature_id=source_id, form=form, scale=scale, cluster=group,
                          kit="park_planting", kit_version=4, basis="mapped_woodland_inferred_tree",
                          position=[float(x), support["elevation_m"]-.02, float(z)],
                          footprint=[list(point) for point in envelope.exterior.coords], support=support)
            records.append(record)
            occupied = occupied.union(envelope)
            break
    return records, occupied


def build(city_path, output):
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate woodland output.")
    if any(city.get(key) for key in ("mapped_woodland", "scenery", "occupancy", "natural_planting")):
        raise ValueError("Inherited woodland or reviewed scenery requires continuation review.")
    layout = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    if layout not in city["files"]:
        raise ValueError("Woodland requires a package-pinned source layout.")
    features = read_json(asset_path(city_path, layout))["features"]
    woods = sorted((feature for feature in features if feature["properties"].get("natural") == "wood"),
                   key=lambda f: f["id"])
    if not 1 <= len(woods) <= 64 or len({f["id"] for f in woods}) != len(woods):
        raise ValueError("Choose a map with one to 64 uniquely identified mapped woodlands.")
    data = read_json(asset_path(city_path, city["map"]))
    if not data.get("ground_collision_faces"):
        raise ValueError("Woodland requires explicit exported ground.")
    project = projection(data["georeference"]["origin_lon_lat"])
    ground = TriangleSurface(ground_faces(city_path, city))
    allowed = planting_area(city_path, city, data).intersection(ground.coverage)
    # Keep whole crowns away from paved areas, mapped paths, and all reserved riverbank/road areas.
    from tools.city_lamp_props import sidewalk_faces
    reserved = [projected_faces(sidewalk_faces(city_path, city))]
    for key in ("urban_surfaces", "mapped_paving", "mapped_crossings"):
        if city.get(key):
            rows = read_json(asset_path(city_path, city[key]))["placements"]
            reserved.extend(shape(row["geometry"]) if "geometry" in row else Polygon(row["footprint"]) for row in rows)
    for feature in features:
        if feature["properties"].get("highway") in ("footway", "path", "cycleway", "steps", "pedestrian"):
            reserved.append(transform(project, shape(feature["geometry"])).buffer(1.5))
    allowed = allowed.difference(unary_union(reserved).buffer(.35))
    cfg = policy()
    trees, skipped, occupied = [], [], Polygon()
    for feature in woods:
        identity = feature["id"]
        raw = shape(feature["geometry"])
        if raw.geom_type not in ("Polygon", "MultiPolygon") or not raw.is_valid:
            skipped.append(dict(source_feature_id=identity, reason="Woodland needs a valid area polygon."))
            continue
        area = transform(project, raw).intersection(allowed)
        found, occupied = place(identity, area, ground, occupied, cfg, 18-len(trees))
        if not found:
            skipped.append(dict(source_feature_id=identity, reason="No whole-crown site within support and budgets."))
        trees.extend(found)
    if not trees:
        raise ValueError("No supported woodland trees: "+str(skipped))
    output.parent.mkdir(parents=True, exist_ok=True)
    source_hash = digest(city_path)
    prefix = "mapped_woodland/"+source_hash[:16]
    with tempfile.TemporaryDirectory(prefix=".woodland-", dir=output.parent) as directory:
        staged = Path(directory) / "city"
        manifest = copy_package(city_path, staged)
        folder = staged / prefix
        folder.mkdir(parents=True)
        credit = prefix+"/ATTRIBUTION.md"
        (staged / credit).write_text("Woodland extents © OpenStreetMap contributors, ODbL. "
            "Shared procedural trees with inferred positions and forms; no species, access or collision claim.\n",
            encoding="utf-8")
        inherited = set(city["files"])
        batches = {"bark_": "Scenery_bark", **{f"leaf{i}_": f"Scenery_leaf{i}" for i in range(3)}}
        for index, tree in enumerate(trees):
            scene = f"{prefix}/tree_{index}.gltf"
            geometry = [(name+str(n), (np.asarray(face)*tree["scale"]).tolist(), color, inferred)
                        for n, (name, face, color, inferred) in enumerate(park_tree_geometry((0, 0, 0), tree["form"]))]
            export_gltf(geometry, staged / scene, batch_prefixes=batches)
            tree["scene"] = scene
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit, translation=tree["position"]))
        summary = dict(schema_version=1, kind="MAPPED_WOODLAND_TREES", source_city_sha256=source_hash,
                       source_layout_sha256=city["files"][layout], trees=trees, skipped=skipped,
                       collision_changed=False, access_verified=False)
        write_json(folder / "report.json", summary)
        for path in folder.iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city.update(mapped_woodland=prefix+"/report.json", redistribution_approved=False)
        write_json(manifest, city)
        finish = prefix+"/scenery_finish.json"
        write_json(staged / finish, audit(manifest, inherited_scenes=inherited, preserve_inherited=True))
        city["files"][finish] = digest(staged / finish)
        city["scenery_finish"] = finish
        write_json(manifest, city)
        publish(manifest, prefix+"/coverage")
        staged.rename(output)
    return summary
