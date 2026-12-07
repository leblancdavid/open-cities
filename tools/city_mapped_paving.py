"""Finish mapped surface parking, grass or pedestrian plazas on exported bare ground."""
from math import atan, degrees
from pathlib import Path
import tempfile

import numpy as np
from shapely.geometry import Polygon, mapping, shape
from shapely.ops import transform, unary_union

from tools.city_coverage import publish
from tools.city_design import STREET_PALETTE, supported_surface_faces
from tools.city_package import asset_path, digest, validate
from tools.city_pipeline import copy_package
from tools.city_scenery import COLORS, projection
from tools.city_urban_surfaces import CONCRETE_COLOR, ground_faces, reservations
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import export_gltf, read_json, write_json
from tools.scenery_data import scenery_kind
from tools.scenery_materials import audit


GROUND_COLORS = dict(grass=(.23, .36, .20), sidewalk=CONCRETE_COLOR,
                     asphalt=[int(COLORS["parking"][i:i+2], 16)/255 for i in (1, 3, 5)])
MAX_NEW_AREAS = 6
MAX_TRIANGLES = 16000
MAX_CANDIDATES = 2048
GROUND_FINISHES = {
    "parking": ("mapped_paving", "mapped-paving", "mapped_surface_parking_and_material",
                "MAPPED_SURFACE_PAVING", "Parking area and material tags"),
    "grass": ("mapped_grass", "mapped-grass", "mapped_grass_landcover", "MAPPED_GRASS_COVER", "Grass boundaries"),
    "plaza": ("mapped_plaza", "mapped-plaza", "mapped_pedestrian_area_and_material",
              "MAPPED_PLAZA_PAVING", "Pedestrian area and material tags"),
}


class GroundReviewRequired(ValueError):
    def __init__(self, reason, counts, skipped):
        super().__init__(reason)
        self.counts = counts
        self.skipped = skipped


def review_views(report, name, data):
    roof = max((max(p[1] for p in b["footprint"])+b["height_m"] for b in data["buildings"]),
               default=data["spawn"][1])
    views = []
    added = report["placements"][report.get("retained_areas", 0):]
    for index, row in enumerate(added[:MAX_NEW_AREAS]):
        low, high = row["bounds_min"], row["bounds_max"]
        target = [(a+b)/2 for a, b in zip(low, high)]
        distance = max(15, (high[0]-low[0])*.6, (high[2]-low[2])*.6)
        height = max(distance*1.6, roof-target[1]+12)
        views.append(dict(name=f"{name}_{index:02}", target=target,
                          position=[target[0]+height*.05, target[1]+height, target[2]+height*.12],
                          fov=2*degrees(atan(distance/height))))
    return views


def material(tags):
    if (scenery_kind(tags) == "parking" and tags.get("parking") == "surface"
            and tags.get("covered") in (None, "no")):
        return {"asphalt": ("asphalt", "Scenery_parking"), "concrete": ("sidewalk", "Urban_concrete")}.get(
            tags.get("surface"))
    return None


def concrete_plaza(tags):
    return (tags.get("highway") == "pedestrian" and tags.get("area") == "yes"
            and tags.get("surface") == "concrete" and tags.get("access") not in ("no", "private")
            and all(tags.get(key) in (None, "no") for key in ("bridge", "tunnel", "covered"))
            and str(tags.get("layer", "0")) == "0")


def ground_candidate(cover, tags):
    if cover == "plaza":
        return concrete_plaza(tags)
    if scenery_kind(tags) != cover:
        return False
    return cover != "grass" or (tags.get("landuse") == "grass" and tags.get("surface") in (None, "grass")
                               and tags.get("natural") not in ("wood", "water", "wetland", "scrub")
                               and tags.get("leisure") is None)


def supported_lot(area, surface, reserved, role, color, *, offset_m=.018):
    available = area.difference(reserved)
    if available.area < 20:
        raise ValueError("No clear part of the mapped area is large enough.")
    faces = supported_surface_faces(surface, available, offset_m, role, STREET_PALETTE[role] if color is None else color)
    if not faces:
        raise ValueError("Insufficient shallow exported bare-ground support.")
    vertices = np.asarray([face for _, face, _, _ in faces])
    origin = vertices.min(axis=(0, 1))
    packed = (vertices-origin).astype(np.float32)
    normals = np.cross(packed[:, 1]-packed[:, 0], packed[:, 2]-packed[:, 0])
    renderable = np.linalg.norm(normals, axis=1) >= 1e-9
    # Boolean clipping can leave hairline scraps that collapse at glTF precision.
    # Allow only negligible loss and audit coverage on the faces actually emitted.
    polygons = [Polygon([point[::2] for point in face]) for face in vertices]
    if sum(p.area for p, keep in zip(polygons, renderable) if not keep) > .005:
        raise ValueError("Ground triangles lose too much area at export precision.")
    faces = [face for face, keep in zip(faces, renderable) if keep]
    polygons = [p for p, keep in zip(polygons, renderable) if keep]
    covered = unary_union(polygons)
    if covered.area < max(20, available.area*.75):
        raise ValueError("Insufficient shallow exported bare-ground support.")
    if sum(p.area for p in polygons)-covered.area > .005:
        raise ValueError("Ambiguous overlapping bare-ground support.")
    return faces, covered, origin


def build(city_path, output, *, cover="parking"):
    if cover not in GROUND_FINISHES:
        raise ValueError("Unsupported mapped ground cover.")
    grass = cover == "grass"
    plaza = cover == "plaza"
    field, suffix, basis, kind, source_credit = GROUND_FINISHES[cover]
    city_path, output = (Path(p).resolve() for p in (city_path, output))
    city = validate(city_path)
    if output.exists() or output.is_relative_to(city_path.parent) or city_path.parent.is_relative_to(output):
        raise ValueError("Choose a new separate mapped ground output.")
    prior = city.get(field)
    retained = []
    used = 0
    if prior:
        report = read_json(asset_path(city_path, prior))
        if report.get("schema_version") != 1 or report.get("kind") != kind:
            raise ValueError("Existing mapped ground finish needs a compatible placement report.")
        retained = report["placements"]
        layers = {layer["scene"] for layer in city.get("visual_layers", [])}
        if (len({row["source_feature_id"] for row in retained}) != len(retained)
                or any(row.get("scene") not in layers or type(row.get("triangles")) is not int
                       or row["triangles"] <= 0 for row in retained)):
            raise ValueError("Existing mapped ground finish does not match inherited layers.")
        used = sum(row["triangles"] for row in retained)
        if used > MAX_TRIANGLES:
            raise ValueError("Existing mapped ground finish exceeds the cumulative triangle budget.")
    layout = city.get("generation_sources", {}).get("layout", "sources/source_layout.geojson")
    if layout not in city["files"]:
        raise ValueError("Mapped ground finish requires a package-pinned source layout.")
    features = read_json(asset_path(city_path, layout))["features"]
    lots = sorted((f for f in features if ground_candidate(cover, f.get("properties", {}))), key=lambda f: f["id"])
    if len({f["id"] for f in lots}) != len(lots):
        raise ValueError("Mapped ground finish needs uniquely identified areas.")
    retained_ids = {row["source_feature_id"] for row in retained}
    lots = [feature for feature in lots if feature["id"] not in retained_ids]
    counts = dict(candidate_count=len(lots), retained_areas=len(retained), added_areas=0,
                  unscanned_count=max(0, len(lots)-MAX_CANDIDATES))
    if not lots:
        raise GroundReviewRequired("No remaining mapped ground areas.", counts, [])
    data = read_json(asset_path(city_path, city["map"]))
    project = projection(data["georeference"]["origin_lon_lat"])
    faces = ground_faces(city_path, city)
    normals = np.cross(faces[:, 1]-faces[:, 0], faces[:, 2]-faces[:, 0])
    surface = TriangleSurface(faces[np.linalg.norm(normals[:, [0, 2]], axis=1) <= .20*np.abs(normals[:, 1])])
    reserved = reservations(city_path, city, data, finishing_greenery_ids={f["id"] for f in lots} if grass else ())
    reserved = reserved.union(unary_union([Polygon(row["footprint"]).buffer(.1)
                                          for row in data.get("building_passages", [])]))
    if grass:
        paths = [transform(project, shape(f["geometry"])).buffer(.6) for f in features
                 if f.get("properties", {}).get("highway") in ("footway", "path", "pedestrian", "cycleway", "steps")]
        reserved = reserved.union(unary_union(paths))
    for key in ("urban_surfaces", "mapped_crossings"):
        if city.get(key):
            rows = read_json(asset_path(city_path, city[key]))["placements"]
            reserved = reserved.union(unary_union([shape(row["geometry"]) if "geometry" in row
                                                   else Polygon(row["footprint"]) for row in rows]).buffer(.1))
    records, geometry, skipped = [], [], []
    for feature in lots[:MAX_CANDIDATES]:
        identity, tags = feature["id"], feature["properties"]
        area = shape(feature["geometry"])
        roles = (("grass", "Scenery_grass") if grass else ("sidewalk", "Urban_concrete") if plaza else material(tags))
        if not roles or area.geom_type not in ("Polygon", "MultiPolygon") or not area.is_valid:
            skipped.append(dict(source_feature_id=identity, reason="Missing eligible ground polygon or material."))
            continue
        if len(records) >= MAX_NEW_AREAS or used >= MAX_TRIANGLES:
            skipped.append(dict(source_feature_id=identity, reason="Ground finish addition or triangle budget reached."))
            continue
        area = transform(project, area)
        role, batch = roles
        color = GROUND_COLORS[role]
        try:
            # Give broad plaza surfaces more depth separation in tall-city overview cameras.
            parts, covered, origin = supported_lot(area, surface, reserved, role, color,
                                                   offset_m=.025 if plaza else .018)
        except ValueError as error:
            skipped.append(dict(source_feature_id=identity, reason=str(error)))
            continue
        if used+len(parts) > MAX_TRIANGLES:
            skipped.append(dict(source_feature_id=identity, reason="Cumulative ground finish triangle budget reached."))
            continue
        points = np.asarray([p for _, face, _, _ in parts for p in face])
        records.append(dict(source_feature_id=identity,
                            anchor_id=f"{identity}/{suffix}/v1", basis=basis,
                            material="grass" if grass else tags["surface"],
                            bounds_min=points.min(axis=0).tolist(), bounds_max=points.max(axis=0).tolist(),
                            geometry=mapping(covered), area_m2=covered.area, triangles=len(parts)))
        geometry.append((parts, role, batch, origin))
        reserved = reserved.union(covered.buffer(.1))
        used += len(parts)
    if not records:
        raise GroundReviewRequired("No supported mapped ground areas.", counts, skipped)
    output.parent.mkdir(parents=True, exist_ok=True)
    source_hash = digest(city_path)
    prefix = field+"/"+source_hash[:16]
    with tempfile.TemporaryDirectory(prefix=".mapped-paving-", dir=output.parent) as directory:
        staged = Path(directory) / "city"
        manifest = copy_package(city_path, staged)
        folder = staged / prefix
        folder.mkdir(parents=True)
        credit = prefix+"/ATTRIBUTION.md"
        (staged / credit).write_text(source_credit+" © OpenStreetMap contributors, ODbL. "
            "Original visual surfacing on inherited ground; no new props, access or collision.\n", encoding="utf-8")
        inherited = set(city["files"])
        for index, (record, (parts, role, batch, origin)) in enumerate(zip(records, geometry)):
            scene = f"{prefix}/lot_{index}.gltf"
            local = [(name, (np.asarray(face)-origin).tolist(), color, inferred)
                     for name, face, color, inferred in parts]
            export_gltf(local, staged / scene, batch_prefixes={role+"_": batch})
            record["scene"] = scene
            city.setdefault("visual_layers", []).append(dict(scene=scene, attribution=credit,
                                                            translation=origin.tolist()))
        counts["added_areas"] = len(records)
        summary = dict(schema_version=1, kind=kind,
                       source_city_sha256=source_hash,
                       source_layout_sha256=city["files"][layout], placements=retained+records, skipped=skipped,
                       previous_report=prior, triangles=used, collision_changed=False, access_verified=False,
                       **counts)
        write_json(folder / "report.json", summary)
        for path in folder.iterdir():
            city["files"][path.relative_to(staged).as_posix()] = digest(path)
        city[field] = prefix+"/report.json"
        city["redistribution_approved"] = False
        write_json(manifest, city)
        finish = prefix+"/scenery_finish.json"
        write_json(staged / finish, audit(manifest, inherited_scenes=inherited, preserve_inherited=True))
        city["files"][finish] = digest(staged / finish)
        city["scenery_finish"] = finish
        write_json(manifest, city)
        publish(manifest, prefix+"/coverage")
        staged.rename(output)
    return summary
