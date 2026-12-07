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

MAX_TREES = 18
MAX_WOODLANDS = 64


class WoodlandReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped


def review_views(report):
    groups = {}
    for tree in report["trees"][report.get("retained_trees", 0):]:
        groups.setdefault(tree["source_feature_id"], []).append(tree["position"])
    views = []
    for index, positions in enumerate(groups.values()):
        low, high = [tuple(op(axis) for axis in zip(*positions)) for op in (min, max)]
        x, y, z = [(a+b)/2 for a, b in zip(low, high)]
        span = max(9, high[0]-low[0], high[2]-low[2])
        views.append(dict(name=f"woodland_{index:02}", target=[x, y+2, z],
                          position=[x+span*.7, y+span*.65+5, z-span*.55], fov=62))
    return views


def tree_envelope(x, z, form, scale):
    radii, _ = TREE_FORMS[form]
    dx, dz = radii[0]*scale+.08, radii[2]*scale+.08
    return box(x-dx, z-dz, x+dx, z+dz)


def tree_base(x, z, scale):
    half = .11*scale
    return box(x-half, z-half, x+half, z+half)


def place(source_id, area, surface, occupied, cfg, budget):
    """Find bounded, stable per-source placements with an exact trunk-base check."""
    records = []
    limits = support_policy()
    for index in range(min(budget, 6, int(area.area/55))):
        anchor = f"{source_id}/woodland-tree/{index}"
        random = rng(anchor)
        form = int(random.integers(len(TREE_FORMS)))
        scale = float(random.uniform(.95, 1.26))
        for (x, z), group in cluster_candidates(source_id, anchor, area, cfg):
            envelope = tree_envelope(x, z, form, scale)
            if not area.covers(envelope) or occupied.intersects(envelope.buffer(cfg["crown_gap_m"])):
                continue
            try:
                support = surface.qualify(tree_base(x, z, scale), limits)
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
    if any(city.get(key) for key in ("scenery", "occupancy", "natural_planting")):
        raise ValueError("Inherited woodland or reviewed scenery requires continuation review.")
    prior = city.get("mapped_woodland")
    retained = []
    if prior:
        report = read_json(asset_path(city_path, prior))
        if report.get("schema_version") != 1 or report.get("kind") != "MAPPED_WOODLAND_TREES":
            raise ValueError("Inherited woodland needs a compatible tree placement report.")
        retained = report["trees"]
        layers = {layer["scene"] for layer in city.get("visual_layers", [])}
        if (len(retained) > MAX_TREES or len({tree["anchor_id"] for tree in retained}) != len(retained)
                or any(tree.get("scene") not in layers or tree.get("kit") != "park_planting"
                       or tree.get("kit_version") != 4 for tree in retained)):
            raise ValueError("Inherited woodland placements do not match the shared kit, layer inventory or budget.")
    occupied = unary_union([Polygon(tree["footprint"]) for tree in retained])
    retained_sources = {tree["source_feature_id"] for tree in retained}
    layout = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    if layout not in city["files"]:
        raise ValueError("Woodland requires a package-pinned source layout.")
    features = read_json(asset_path(city_path, layout))["features"]
    woods = sorted((feature for feature in features if feature["properties"].get("natural") == "wood"),
                   key=lambda f: f["id"])
    if len({f["id"] for f in woods}) != len(woods):
        raise ValueError("Woodland requires uniquely identified mapped woodland polygons.")
    woods = [feature for feature in woods if feature["id"] not in retained_sources]
    counts = dict(candidate_count=len(woods), retained_woodlands=len(retained_sources), retained_trees=len(retained),
                  added_trees=0, unscanned_count=max(0, len(woods)-MAX_WOODLANDS))
    if not woods:
        raise WoodlandReviewRequired("No remaining mapped woodland areas.", counts, [])
    data = read_json(asset_path(city_path, city["map"]))
    if not data.get("ground_collision_faces"):
        raise ValueError("Woodland requires explicit exported ground.")
    project = projection(data["georeference"]["origin_lon_lat"])
    ground = TriangleSurface(ground_faces(city_path, city))
    allowed = planting_area(city_path, city, data).intersection(ground.coverage)
    # Keep whole crowns away from paved areas, mapped paths, and all reserved riverbank/road areas.
    from tools.city_lamp_props import sidewalk_faces
    reserved = [projected_faces(sidewalk_faces(city_path, city))]
    for key in ("urban_surfaces", "mapped_paving", "mapped_grass", "mapped_plaza", "mapped_crossings"):
        if city.get(key):
            rows = read_json(asset_path(city_path, city[key]))["placements"]
            reserved.extend(shape(row["geometry"]) if "geometry" in row else Polygon(row["footprint"]) for row in rows)
    for feature in features:
        if feature["properties"].get("highway") in ("footway", "path", "cycleway", "steps", "pedestrian"):
            reserved.append(transform(project, shape(feature["geometry"])).buffer(1.5))
    allowed = allowed.difference(unary_union(reserved).buffer(.35))
    cfg = policy()
    trees, skipped = [], []
    for feature in woods[:MAX_WOODLANDS]:
        identity = feature["id"]
        budget = MAX_TREES-len(retained)-len(trees)
        if not budget:
            skipped.append(dict(source_feature_id=identity, reason="Cumulative woodland tree budget reached."))
            continue
        raw = shape(feature["geometry"])
        if raw.geom_type not in ("Polygon", "MultiPolygon") or not raw.is_valid:
            skipped.append(dict(source_feature_id=identity, reason="Woodland needs a valid area polygon."))
            continue
        area = transform(project, raw).intersection(allowed)
        found, occupied = place(identity, area, ground, occupied, cfg, budget)
        if not found:
            skipped.append(dict(source_feature_id=identity, reason="No whole-crown site within support and budgets."))
        trees.extend(found)
    if not trees:
        raise WoodlandReviewRequired("No supported woodland trees.", counts, skipped)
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
        counts["added_trees"] = len(trees)
        summary = dict(schema_version=1, kind="MAPPED_WOODLAND_TREES", source_city_sha256=source_hash,
                       source_layout_sha256=city["files"][layout], trees=retained+trees, skipped=skipped,
                       previous_report=prior, collision_changed=False, access_verified=False, **counts)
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
