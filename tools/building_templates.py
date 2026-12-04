"""City-independent classification and bounded template dispatch, never reconstruction."""
import copy
import hashlib
import json
import math

import numpy as np
from shapely.geometry import Polygon

from tools.reconstruct import ROOT, read_json
from tools.regularized_building import build as regularized_build, mesh_quality
from tools.visual_primitives import box_faces


def stable_key(seed, feature_id, purpose):
    return hashlib.sha256(f"{seed}\0{feature_id}\0{purpose}".encode()).hexdigest()


def fingerprint(building):
    relevant = {key: building.get(key) for key in ("footprint", "height_m", "properties")}
    return hashlib.sha256(json.dumps(relevant, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def lowrise_profiles():
    data = read_json(ROOT / "config/lowrise_profiles.json")
    roles = {"wall", "trim", "plinth", "window", "door", "sign", "roof"}
    if data.get("schema_version") != 1 or set(data.get("defaults", {})) != {"residential", "shop", "neutral"}:
        raise ValueError("Unsupported low-rise profile.")
    for palette in data.get("palettes", {}).values():
        if set(palette) != roles or any(np.asarray(c).shape != (3,) or not np.isfinite(c).all() or
                                        np.min(c) < 0 or np.max(c) > 1 for c in palette.values()):
            raise ValueError("Low-rise profiles require seven finite RGB materials.")
    if any(name not in data["palettes"] for name in data["defaults"].values()):
        raise ValueError("Unknown low-rise default palette.")
    return data


def template_signature(variant):
    """Fingerprint resolved design inputs; bump revision when generator behavior changes."""
    recipe = dict(variant=variant, generator_revision=(
        3 if variant.get("facade_detail") else 2) if variant["generator"] == "lowrise" else 1)
    if variant["generator"] == "lowrise":
        profiles = lowrise_profiles()
        name = variant.get("palette", profiles["defaults"][variant["layout"]])
        recipe["palette"] = profiles["palettes"][name]
    elif variant["generator"] == "regularized":
        cfg = read_json(ROOT / "config/regularized_building.json")
        cfg.update(read_json(ROOT / "config/architecture_styles.json")["styles"][variant["style"]])
        recipe["config"] = cfg
    else:
        raise ValueError("Unknown template generator.")
    return hashlib.sha256(json.dumps(recipe, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def registry(path=ROOT / "config/building_templates.json"):
    data = read_json(path)
    if data.get("schema_version") != 1 or not isinstance(data.get("archetypes"), dict):
        raise ValueError("Unsupported building-template registry.")
    styles = read_json(ROOT / "config/architecture_styles.json")["styles"]
    lowrise = lowrise_profiles()
    for name, spec in data["archetypes"].items():
        if spec.get("status") not in ("available", "needs_template", "preserve"):
            raise ValueError("Invalid archetype status: "+name)
        variants = spec.get("variants")
        if not isinstance(variants, list) or len({v["id"] for v in variants}) != len(variants):
            raise ValueError("Archetypes require unique variant IDs.")
        if bool(variants) != (spec["status"] == "available"):
            raise ValueError("Only available archetypes may have executable variants.")
        for variant in variants:
            if variant.get("generator") == "regularized":
                if variant.get("style") not in styles:
                    raise ValueError("Unknown architectural style.")
            elif variant.get("generator") == "lowrise":
                if variant.get("roof") not in ("flat", "gable", "hip") or variant.get("layout") not in ("residential", "shop", "neutral"):
                    raise ValueError("Invalid low-rise template.")
                if variant.get("palette", lowrise["defaults"][variant["layout"]]) not in lowrise["palettes"]:
                    raise ValueError("Unknown low-rise palette.")
                if variant.get("facade_detail") not in (None, "framed"):
                    raise ValueError("Unknown low-rise facade detail.")
            else:
                raise ValueError("Unknown template generator.")
    return data


def classify(properties):
    """Use explicit tags; never infer ownership, fuel sites or malls from names."""
    p = {str(k): str(v).lower() for k, v in properties.items()}
    def match(kind, *keys):
        return kind, {key: properties[key] for key in keys if key in properties}
    if p.get("building") in ("roof", "carport") or p.get("building") == "canopy":
        return match("roof_only", "building")
    if p.get("amenity") == "fuel":
        return match("gas_station", "amenity")
    if p.get("shop") == "mall" or p.get("building") == "mall":
        return match("mall", "shop", "building")
    if p.get("shop") == "convenience":
        return match("convenience_store", "shop")
    if p.get("building") in ("condominium", "condominiums") or p.get("residential") == "condominium":
        return match("condominium", "building", "residential")
    if p.get("building") == "apartments":
        return match("apartments", "building")
    if p.get("building") in ("residential", "dormitory"):
        return match("residential", "building")
    if p.get("building") in ("house", "detached", "semidetached_house", "terrace", "bungalow"):
        return match("house", "building")
    if p.get("building") in ("church", "cathedral", "mosque", "temple", "synagogue"):
        return match("religious", "building")
    if p.get("building") == "parking" or p.get("parking") == "multi-storey":
        return match("parking_structure", "building", "parking")
    if p.get("amenity") in ("courthouse", "townhall", "library", "theatre", "school", "police", "community_centre"):
        return match("civic", "amenity")
    if p.get("shop") not in (None, "", "no") or p.get("building") == "retail":
        return match("retail", "shop", "building")
    if p.get("building") == "office" or p.get("office") not in (None, "", "no"):
        return match("office", "building", "office")
    if p.get("building") == "commercial":
        return match("commercial", "building")
    return "generic", {}


def levels_for(building, lowrise=False):
    value = building.get("properties", {}).get("building:levels")
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value) if value is not None else float(round(float(building["height_m"])/3))
        if not math.isfinite(number) or not number.is_integer():
            raise ValueError
        levels = int(number)
    except (TypeError, ValueError):
        raise ValueError("Unsupported/non-integer source building levels.") from None
    if not (1 <= levels <= 3 if lowrise else 2 <= levels <= 16):
        raise ValueError("Source levels exceed the selected template's limits.")
    return levels


def lowrise_build(building, variant, front):
    """One closed rectangular shell plus explicitly separate opaque facade solids."""
    if variant.get("facade_detail") not in (None, "framed"):
        raise ValueError("Unknown low-rise facade detail.")
    points = np.asarray(building["footprint"], dtype=float)
    height = float(building["height_m"])
    if points.shape != (4, 3) or not np.isfinite(points).all() or not np.allclose(points[:, 1], 0):
        raise ValueError("Low-rise templates currently require four flat footprint corners.")
    ring = points[:, [0, 2]]
    polygon = Polygon(ring)
    edges = np.roll(ring, -1, axis=0)-ring
    lengths = np.linalg.norm(edges, axis=1)
    if (not polygon.is_valid or not polygon.exterior.is_ccw or not 16 <= polygon.area <= 650 or
            min(lengths) < 3 or not 3 <= height <= 12 or
            any(abs(edges[i] @ edges[(i+1) % 4])/(lengths[i]*lengths[(i+1) % 4]) > .015 for i in range(4))):
        raise ValueError("Low-rise template requires a rectangular 16–650 m², 3–12 m envelope.")
    rise = min(height*.20, min(lengths)*.28) if variant["roof"] in ("gable", "hip") else 0
    eaves = height-rise
    levels = (levels_for(building, True) if building.get("properties", {}).get("building:levels")
              else max(1, min(3, round(eaves/3))))
    if not 2.1 <= eaves/levels <= 5:
        raise ValueError("Low-rise source height/levels do not fit a plausible storey envelope.")
    if type(front) is not int or not 0 <= front < 4:
        raise ValueError("Invalid low-rise frontage.")
    center = np.asarray(polygon.centroid.coords[0])
    local = ring-center
    profiles = lowrise_profiles()
    palette_name = variant.get("palette", profiles["defaults"][variant["layout"]])
    palette = profiles["palettes"][palette_name]
    vertices = [[x, 0, z] for x, z in local]+[[x, eaves, z] for x, z in local]
    faces, materials = [], []
    centroid = np.array([0, height*.45, 0])

    def cap(ids, role):
        ids = list(ids)
        v = np.asarray([vertices[i] for i in ids])
        if np.cross(v[1]-v[0], v[2]-v[0]) @ (v.mean(0)-centroid) < 0:
            ids.reverse()
        for index in range(1, len(ids)-1):
            faces.append([ids[0], ids[index], ids[index+1]])
            materials.append(role)

    cap([0, 1, 2, 3], "plinth")
    for side in range(4):
        cap([side, (side+1) % 4, (side+1) % 4+4, side+4], "wall")
    if rise:
        # Ridge follows a long edge; both triangular ends close the same shell.
        start = 0 if lengths[0] >= lengths[1] else 1
        ids = [(start+i) % 4 for i in range(4)]
        a, b, c, d = ids
        if variant["roof"] == "hip" and abs(max(lengths)-min(lengths)) < .02:
            vertices.append([0, height, 0])
            for side in range(4):
                cap([side+4, (side+1) % 4+4, 8], "roof")
        else:
            direction = (local[b]-local[a])/lengths[start]
            inset = min(lengths)/2 if variant["roof"] == "hip" else 0
            for first, second, sign in ((a, d, 1), (b, c, -1)):
                xz = (local[first]+local[second])/2+direction*inset*sign
                vertices.append([xz[0], height, xz[1]])
            cap([a+4, b+4, 9, 8], "roof")
            cap([c+4, d+4, 8, 9], "roof")
            cap([b+4, c+4, 9], "roof" if variant["roof"] == "hip" else "wall")
            cap([d+4, a+4, 8], "roof" if variant["roof"] == "hip" else "wall")
    else:
        cap([4, 5, 6, 7], "roof")
    vertices, faces = np.asarray(vertices), np.asarray(faces)
    quality = mesh_quality(vertices, faces)
    surfaces = [(material+"_"+str(i), vertices[face].tolist(), palette[material], True)
                for i, (face, material) in enumerate(zip(faces, materials))]
    openings, details = [], []
    for side, (a, edge, length) in enumerate(zip(local, edges, lengths)):
        tangent = edge/length
        normal = np.array([tangent[1], -tangent[0]])
        bays = min(4, max(1, int(length/3)))
        for floor in range(levels):
            floor_height = eaves/levels
            for bay in range(bays):
                is_door = side == front and floor == 0 and bay == bays//2
                shopfront = side == front and floor == 0 and variant["layout"] == "shop"
                width = min(1.05 if is_door else 2.6 if shopfront else 1.65,
                            length/bays*(.76 if shopfront and not is_door else .56))
                bottom = .10 if is_door else .35 if shopfront else floor*floor_height+floor_height*.30
                top = min((floor+1)*floor_height-.28, bottom+(2 if is_door else 2.8 if shopfront else floor_height*.45))
                if top-bottom < .45:
                    continue
                u = (bay+.5)*length/bays
                for w, h, depth, role in [(width+.14, top-bottom+.14, .018, "trim"),
                                          (width, top-bottom, .037, "door" if is_door else "window")]:
                    for face in box_faces([u, (bottom+top)/2, depth], [w, h, .018]):
                        transformed = []
                        for x, y, z in face:
                            xz = a+tangent*x+normal*z
                            transformed.append([float(xz[0]), float(y), float(xz[1])])
                        surfaces.append((role+"_"+str(len(surfaces)), list(reversed(transformed)), palette[role], True))
                openings.append(dict(side=side, kind="door" if is_door else "window",
                                      center_u_m=u, bottom=bottom, top=top, width_m=width))
        # Shallow facade-mounted bands; base segments never cross an entrance.
        segments = [(0.06, length-.06)]
        for opening in openings:
            if opening["side"] == side and opening["kind"] == "door":
                left = opening["center_u_m"]-opening["width_m"]/2-.08
                right = opening["center_u_m"]+opening["width_m"]/2+.08
                segments = [(lo, min(hi, left)) for lo, hi in segments if lo < left] + [
                    (max(lo, right), hi) for lo, hi in segments if hi > right]
        bands = [(lo, hi, .02, .26, "plinth") for lo, hi in segments]
        bands.append((.06, length-.06, eaves-.10, eaves, "trim"))
        for lo, hi, bottom, top, role in bands:
            if hi-lo < .08:
                continue
            for face in box_faces([(lo+hi)/2, (bottom+top)/2, .01], [hi-lo, top-bottom, .02]):
                transformed = [[float((a+tangent*x+normal*z)[0]), float(y),
                                float((a+tangent*x+normal*z)[1])] for x, y, z in face]
                surfaces.append((role+"_"+str(len(surfaces)), list(reversed(transformed)), palette[role], True))
            details.append(dict(side=side, role=role, left=lo, right=hi, bottom=bottom, top=top))
        if variant.get("facade_detail") == "framed":
            def relief(kind, lo, hi, bottom, top, depth):
                # All relief is facade-mounted, bounded and purely visual.
                for face in box_faces([(lo+hi)/2, (bottom+top)/2, .05+depth/2],
                                      [hi-lo, top-bottom, depth]):
                    transformed = [[float((a+tangent*x+normal*z)[0]), float(y),
                                    float((a+tangent*x+normal*z)[1])] for x, y, z in face]
                    surfaces.append(("trim_"+str(len(surfaces)), list(reversed(transformed)),
                                     palette["trim"], True))
                details.append(dict(side=side, role="trim", kind=kind, left=lo, right=hi,
                                    bottom=bottom, top=top, projection_m=.05+depth,
                                    basis="artist_inferred"))

            for opening in openings:
                if opening["side"] != side or opening["kind"] != "window":
                    continue
                u, width = opening["center_u_m"], opening["width_m"]
                bottom, top = opening["bottom"], opening["top"]
                relief("sill", u-width/2-.10, u+width/2+.10, bottom-.13, bottom-.04, .10)
                relief("lintel", u-width/2-.09, u+width/2+.09, top+.04, top+.13, .05)
                # Leave the shared display kit's lower shop panes entirely unobstructed.
                if variant["layout"] == "residential":
                    relief("mullion", u-.025, u+.025, bottom, top, .025)
                    middle = (bottom+top)/2
                    relief("transom", u-width/2, u+width/2, middle-.025, middle+.025, .025)
            for lo, hi in ((.06, .23), (length-.23, length-.06)):
                relief("corner_trim", lo, hi, .28, eaves-.14, .035)
    report = dict(generator="lowrise", source_center_xz=center.tolist(), height_m=height,
                  levels=levels, levels_basis="mapped" if building.get("properties", {}).get("building:levels") else "inferred",
                  roof=variant["roof"], roof_basis="artist_inferred", layout=variant["layout"],
                  front_edge=front, palette_name=palette_name, palette=copy.deepcopy(palette),
                  shell_quality=quality,
                  openings=openings, facade_details=details, opaque_facade_overlays=True,
                  triangles=sum(len(face)-2 for _, face, _, _ in surfaces))
    return surfaces, report


def generate(building, variant, front):
    if variant["generator"] == "lowrise":
        return lowrise_build(building, variant, front)
    cfg = read_json(ROOT / "config/regularized_building.json")
    cfg.update(copy.deepcopy(read_json(ROOT / "config/architecture_styles.json")["styles"][variant["style"]]))
    cfg["front_edge"] = front
    b = copy.deepcopy(building)
    b.setdefault("properties", {})["building:levels"] = str(levels_for(b))
    vertices, faces, materials, report = regularized_build(b, cfg)
    report.update(generator="regularized", config=cfg, style=variant["style"])
    # Return the native indexed mesh for the existing exporter.
    return (vertices, faces, materials, cfg), report
