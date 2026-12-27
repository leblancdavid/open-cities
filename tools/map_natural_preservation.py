"""Check the shared natural revision archive and retain its installed static batches."""
from collections import Counter, defaultdict
import math
from pathlib import PurePosixPath
import re

import numpy as np
from shapely.geometry import Point, Polygon, box, shape
from shapely.ops import transform

from tools import map_occupancy_preservation as occupancy, map_riverfront_preservation as river
from tools import map_scenery_preservation as scenery, map_vegetation_preservation as street
from tools.city_elevation import migrated_scene_name
from tools.city_scenery import projection
from tools.city_urban_surfaces import ground_faces
from tools.embedded_geometry import EmbeddedGeometry, MAX_PACKED_BYTES
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.natural_bulk import assign_triangles, BANK_ROLES, BUDGET_ROLES
from tools.natural_props import components, ROLES
from tools.natural_tree_scale import ground_envelope
from tools.placement_surfaces import TriangleSurface
from tools.reconstruct import ROOT, read_json
from tools.scenery_materials import policy as material_policy
from tools.surface_policy import signature as material_signature
from tools.terrain_elevation import SupportGrid, load_terrain_state

CAPABILITY = "inherited_natural_planting_expansion_v1"
FIELD = "natural_planting"
FIELDS = {name for name, _, _ in occupancy.TREE_REVISIONS}
OWNERS = {occupancy.FIELD, scenery.FIELD, river.FIELD, street.FIELD}
WOOD = "Scenery_bark"
PARK = {WOOD, "Scenery_leaf0", "Scenery_leaf1", "Scenery_leaf2"}
GRASS = {"Riverfront_grass", "Riverfront_gold"}
BANK = BANK_ROLES | GRASS
PROFILES = {5: "bulk", 6: "canopy", 7: "tree_scale", 8: "tree_structure", 9: "tip_foliage",
            10: "crown_resize", 11: "tree_anatomy", 12: "street_tree_height"}
LINKS = {5: "bulk_report", 6: "canopy_report", 7: "scale_report", 8: "structure_report",
         9: "tip_foliage_report", 10: "crown_resize_report", 11: "anatomy_report", 12: "street_height_report"}
TOL = street.TOLERANCE


def keyed(rows, key="identity"):
    result = {r[key]: r for r in rows}
    if len(rows) != len(result):
        raise ValueError("Duplicate natural planting identity: "+key)
    return result


def scene_revision(previous, doc, revision, bank):
    changed = PARK
    if bank:
        changed = {2: BANK & ROLES.keys(), 3: {"Riverfront_shrub", "Riverfront_leaf"},
                   4: BANK, 5: BANK_ROLES}[revision]
        if revision == 4:
            # Detailed planting added one material and its stem mesh at the end.
            i = len(previous["nodes"])
            name = "Riverfront_bark"
            material = dict(name=name, pbrMetallicRoughness=dict(
                baseColorFactor=[.24, .19, .13, 1], roughnessFactor=.95, metallicFactor=0))
            previous = dict(previous, nodes=[*previous["nodes"], dict(name=name, mesh=i)],
                            scenes=[dict(nodes=list(range(i+1)))], meshes=[*previous["meshes"], {}],
                            materials=[*previous["materials"], material])
    tinted = {k for k in changed if ROLES.get(k) in ("leaf", "grass")}
    street.check_mesh_revision(previous, doc, revision, changed, tinted)
    for i, node in enumerate(doc["nodes"]):
        role = node["name"]
        if (role not in (river.ROLES if bank else PARK | scenery.GROUND_ROLES) or
                doc["materials"][i]["name"] != role or doc["meshes"][i]["primitives"][0]["material"] != i or
                role.startswith("Scenery_leaf") and doc["materials"][i]["doubleSided"] is not True):
            raise ValueError("Unsupported natural mesh role, material or foliage sidedness.")


def surfaces(doc):
    return {m["name"]: doc["accessors"][m["primitives"][0]["indices"]]["count"]//3 for m in doc["meshes"]}


def original_objects(active, scenes, reports, limits):
    """Read the variation identities from the unedited, terrain-mounted solids."""
    # Bound the weld before expanding indexed triangles into individual solids.
    triangles = sum(n for scene in scenes.values() for role, n in surfaces(scene.doc).items() if role in ROLES)
    if not 0 < triangles <= min(300000, limits["maximum_triangles"]):
        raise ValueError("Original natural solids exceed their triangle budget.")
    expected, leaves = Counter(), Counter()
    for key, scene in scenes.items():
        anchors, parts = [], []
        for i, node in enumerate(scene.doc["nodes"]):
            name = node["name"]
            if name not in ROLES:
                continue
            points = scene.mesh(i).astype(float)
            if ROLES[name] == "leaf":
                leaves[name] += 1
            for group in components(points, np.arange(len(points))):
                lo, hi = points[group].min(axis=0), points[group].max(axis=0)
                if ROLES[name] == "bark":
                    anchors.append(np.array([(lo[0]+hi[0])/2, lo[1], (lo[2]+hi[2])/2]))
                parts.append((name, (lo+hi)/2))
        for name, center in parts:
            role = ROLES[name]
            anchor = center
            if anchors and role in ("bark", "leaf"):
                anchor = min(anchors, key=lambda point: np.linalg.norm((point-center)[::2]))
            identity = active[key]+"/"+repr(np.round(anchor, 4).tolist())
            expected[name, role, identity] += 1
    recorded = Counter((r["mesh"], r["role"], r["identity"]) for r in reports[2]["objects"])
    if recorded != expected or leaves != Counter(r["mesh"] for r in reports[3]["objects"] if r["role"] == "leaf_sizes"):
        raise ValueError("Natural variation lost an original solid, anchor or leaf role.")


def verify_materials(city, pinned, folder, revision, paths, previous, cfg, *, installed):
    """Only variation, new shrub stems and the explicit bark edit change the static recipes."""
    def assignments(document):
        if (document["kind"] != "SCENERY_MATERIAL_COVERAGE" or document["collision_changed"] is not False or
                document["geometry_changed"] is not False):
            raise ValueError("Invalid archived natural material report.")
        items = [item for item in document["assignments"] if item["mesh"] in PARK | river.ROLES]
        rows = keyed(items, "mesh")
        for name, row in rows.items():
            scene = paths["park" if name in PARK else "bank"]
            if ((row["scope"], row["scene"], row["mode"], row["surface"], row["material_name"]) !=
                    ("layer", scene, "detail", 0, name) or row["definition_sha256"] != material_signature(row["selection"])):
                raise ValueError("Changed natural material target or texture: "+name)
        return {name: row["selection"] for name, row in rows.items()}

    inherited = read_json(pinned(folder+"/inherited_finish.json"))
    before = assignments(inherited)
    if inherited.get("scene_paths_rebased") is not True or previous is not None and before != previous:
        raise ValueError("Rebased natural material ownership changed.")
    expected = dict(before)
    if revision == 2:
        bank = [r for r in inherited["assignments"] if r["scene"] == paths["bank"]]
        original = scenery.ground_material_revisions(city, paths["original_bank"], bank, pinned)
        for name, selection in before.items():
            default = dict(material=cfg["roles"][name], strength=cfg["strength"])
            if selection != original.get(name, default):
                raise ValueError("Missing original natural material binding: "+name)
            if name in ROLES:
                recipe = cfg["natural_visual_recipes"].get(ROLES[name], selection["material"])
                expected[name] = dict(material=recipe, strength=.95)
    elif revision == 4:
        expected["Riverfront_bark"] = dict(material=cfg["roles"]["Riverfront_bark"], strength=cfg["strength"])
    elif revision == 6:
        expected[WOOD] = dict(material="bark_fissured_v1", strength=.85)
    if assignments(read_json(pinned(folder+"/coverage.json"))) != expected:
        raise ValueError("Natural material coverage differs from its recorded revision.")
    if installed and assignments(read_json(pinned(city["scenery_finish"], active=True))) != expected:
        raise ValueError("Changed installed natural material ownership.")
    return expected


def scene_history(city, owners, history, pinned, limits):
    """Walk each original scene forward, accounting for carried scenes as well as edits."""
    folder = PurePosixPath(city["terrain_migration"]).parent
    bank = (folder/migrated_scene_name(dict(scene=river.SCENE, translation=[0, 0, 0]))).as_posix()
    park = owners["occupancy"]["scenery_baseline"]
    street_rows = owners["vegetation"]["bindings"]
    active = {"park": park, "bank": bank}
    for row in street_rows:
        prior = dict(row["descriptor"], scene=row["original"])
        active[row["identity"]] = (folder/migrated_scene_name(prior)).as_posix()
    expected = {"park": owners["scenery"]["scene"], "bank": owners["riverfront"]["scene"],
                **{row["identity"]: row["scene"] for row in street_rows}}
    scenes = {k: EmbeddedGeometry(pinned(path, scene=True)) for k, path in active.items()}
    original_objects(active, scenes, history["reports"], limits)
    materials, cfg = None, material_policy()
    evidence, totals, stages, parks = set(active.values()), [], {}, {}
    for name, kind, rev in history["steps"]:
        report = history["reports"][rev]
        changed = set(active) if rev < 6 else set(active)-{"bank"}
        if rev == 12:
            changed = set(report["profile"]["affected_ids"])
            if not changed <= set(active)-{"park", "bank"}:
                raise ValueError("Street height revision claimed a static planting scene.")
        if (set(report["scenes"]) != {active[k] for k in changed} or
                len(set(active.values())) != len(active) or report["schema_version"] != 1 or
                not re.fullmatch("[0-9a-f]{64}", report["source_manifest_sha256"])):
            raise ValueError("Incomplete natural scene revision or source digest: "+name)
        for key in sorted(changed):
            path = river.historical_successor(active[key], name, report, kind, rev)
            scene = EmbeddedGeometry(pinned(path, scene=True))
            if key in ("park", "bank"):
                scene_revision(scenes[key].doc, scene.doc, rev, key == "bank")
            # The planter contract separately verifies the street mesh edits,
            # installed wind owners, soil, anchors and height-cap geometry.
            scenes[key], active[key] = scene, path
            evidence.add(path)
        stages[rev] = active.copy()
        parks[rev] = scenes["park"]
        materials = verify_materials(city, pinned, name, rev,
            dict(park=active["park"], bank=active["bank"], original_bank=bank), materials, cfg,
            installed=rev == history["steps"][-1][2])
        counts = Counter()
        for scene in scenes.values():
            counts.update(surfaces(scene.doc))
        if materials.keys() != counts.keys() & (PARK | river.ROLES):
            raise ValueError("Uncovered static planting surfaces.")
        roles = set(ROLES) if rev < 4 else BUDGET_ROLES | PARK | street.CROWN
        if rev == 4:
            roles -= street.FLOWERS
        measured = sum(counts[k] for k in roles)
        budget = 300000 if rev < 7 else report["profile"]["triangle_budget"]
        # The original bulk pass counted only its edited meshes. Current
        # exports include retained grass and flowers too. Charge the full batch.
        reported = report["natural_triangles"]
        if rev == 5 and reported != measured:
            if (reported != measured-sum(counts[k] for k in GRASS | street.FLOWERS) or
                    any(r["kit_version"] != 5 for r in read_json(pinned(city["riverfront"]))["clusters"])):
                raise ValueError("Unexplained bulk triangle count difference.")
        elif reported != measured:
            raise ValueError("Changed natural triangle count: "+name)
        if not 0 < measured <= min(budget, limits["maximum_triangles"]):
            raise ValueError("Natural geometry exceeds its revision budget; review the complete batch.")
        totals.append(dict(revision=rev, edited=len(changed), retained=len(active)-len(changed),
                           reported_triangles=reported, measured_triangles=measured))
    if (active != expected or
            set(k for k in city["files"] if k.split("/")[0] in FIELDS and k.endswith(".gltf")) !=
            {k for k in evidence if k.split("/")[0] in FIELDS}):
        raise ValueError("Unbound natural scenes or changed installed material ownership.")
    hashes = {city["files"][p] for p in evidence}
    installed = [e["scene"] for e in city["visual_layers"]+city["visual_overrides"] if city["files"][e["scene"]] in hashes]
    if sorted(installed) != sorted(active.values()):
        raise ValueError("Missing, duplicated or superseded natural layer.")
    return stages, parks, scenes["bank"], totals, materials


def verify_aliases(pinned, folder, revision, planting, original, archived, sites):
    """Bind every published reservation to its original mapped occupancy candidate."""
    report_path = folder+("/report.json" if revision == 4 else "/planting.json")
    trees = keyed([r for r in planting["trees"] if r["source_id"]])
    expected = []
    for old in original["trees"]:
        site = sites[old["candidate_id"]]
        key = site["source_id"]+"/anchor/"+repr(old["position"])
        row = trees.pop(key)
        if (site["role"] not in ("park", "woodland") or row["source_id"] != site["source_id"] or
                row["placement_basis"] != "artist_inferred_existing_mapped_planting" or
                not shape(site["area"]).covers(Point(old["position"])) or
                np.linalg.norm(np.subtract(row["old_position"][::2], old["position"])) >= .04):
            raise ValueError("Park tree lacks its approved mapped anchor.")
        owner = dict(old, stable_id=key, envelope=row["bounds"], position=row["position"][::2],
                     support_y_m=row["support_y_m"], footprint=row["footprint"], kit_version=row["kit_version"],
                     placement="artist_inferred_clustered")
        if revision >= 7:
            for field in ("geometry_ranges", "ground_footprint", "canopy_footprint", "canopy_min_y_m"):
                owner[field] = row[field]
        expected.append(owner)
    if (trees or read_json(pinned(folder+"/occupancy.json")) != dict(original, trees=expected) or
            read_json(pinned(folder+"/scenery.json")) != dict(archived, trees=expected, planting_report=report_path)):
        raise ValueError("Natural planting lost its occupancy or scenery reservations: "+folder)


def ranges(rows, scene, palettes):
    """Require an exact, gap-free partition of each installed triangle array."""
    ends = Counter()
    for row in sorted(rows, key=lambda r: r["identity"]):
        own = row["geometry_ranges"]
        leaf = "Scenery_leaf"+str(palettes[row["identity"]])
        if set(own) != {leaf, WOOD}:
            raise ValueError("Tree geometry lost its original park palette or bark role.")
        for role, span in own.items():
            start, count = span["start_vertex"], span["vertex_count"]
            if (type(start) is not int or type(count) is not int or start != ends[role] or count <= 0 or
                    count % (3 if role == WOOD else 6)):
                raise ValueError("Invalid or overlapping park tree vertex range.")
            ends[role] += count
    if ends != {role: 3*n for role, n in surfaces(scene.doc).items() if role in PARK}:
        raise ValueError("Unowned park tree vertices.")


def placement_history(history, stages, parks, sites, pinned):
    reports, cfg = history["reports"], read_json(ROOT/"config/natural_planting.json")
    base = reports[4]
    original = read_json(pinned(occupancy.REPORT))
    archived = read_json(pinned(occupancy.SCENERY_REPORT))
    palettes = {sites[t["candidate_id"]]["source_id"]+"/anchor/"+repr(t["position"]): t["palette"]
                for t in original["trees"]}
    trees, clusters = keyed(base["trees"]), keyed(base["clusters"])
    if (not palettes or not clusters or base["park_placements_changed"] is not True or
            base["profile"] not in (cfg, {k: v for k, v in cfg.items() if k not in PROFILES.values()}) or
            any(reports[i]["inferred_art"] is not True or reports[i]["triangle_budget"] != 300000 for i in (2, 3))):
        raise ValueError("Unsupported inferred natural planting profile or empty placement batch.")
    branch = [r for r in reports[3]["objects"] if r["role"] == "branching_tree"]
    if (len(keyed(branch)) != len(trees) or any(r["role"] != "branching_tree" and
                (r["role"] != "leaf_sizes" or ROLES[r["mesh"]] != "leaf" or r["varied_leaves"] <= 0)
                for r in reports[3]["objects"])):
        raise ValueError("Incomplete original natural variation or branch inventory.")
    roots = keyed([r for r in branch if r["mesh"] == WOOD])
    for key in palettes:
        row = trees[key]
        match, = [r for r in roots.values() if r["root"] == row["old_position"]]
        if (not match["identity"].startswith(stages[2]["park"]+"/") or
                row["source_scene"] != stages[3]["park"] or row["form"] not in {f["id"] for f in cfg["park_forms"]}):
            raise ValueError("Changed park tree branching origin or form.")
        del roots[match["identity"]]
    if roots or set(trees)-palettes.keys() != set(stages[3])-{"bank", "park"}:
        raise ValueError("Unclaimed inherited tree identity.")
    previous, structure = base, {}
    for folder, _, rev in history["steps"][2:]:
        report = reports[rev]
        if rev == 4:
            current = base
        else:
            current = read_json(pinned(folder+"/planting.json"))
            profile = PROFILES[rev]
            expected = cfg[profile]
            if rev == 12:
                expected = dict(expected, **street.height_plan(previous["trees"], expected))
            if (report["profile"] != expected or current != dict(previous, visual_revision=rev,
                    trees=current["trees"], clusters=current["clusters"] if rev == 5 else previous["clusters"],
                    natural_triangles=report["natural_triangles"], scenes=current["scenes"],
                    **{LINKS[rev]: folder+"/report.json"})):
                raise ValueError("Changed natural planting profile, metadata or retained clusters: "+folder)
            details = keyed(report["objects"])
            rows = {**trees, **({k: r for k, r in clusters.items() if r["kind"] != "grass"} if rev == 5 else {})}
            if (details.keys() != rows.keys() or any(r["identity"] not in details or not r["reason"] for r in report["review"])):
                raise ValueError("Incomplete natural revision object or historical review inventory.")
            for identity, detail in details.items():
                is_street = rows[identity]["cluster"] == "street_unchanged"
                if (detail["street"] is not is_street or detail["position"] != rows[identity]["position"] or
                        detail["support_surface"] != ("authored_soil" if is_street else "inherited_ground") or
                        rev >= 9 and detail["roots"] != structure[identity]["roots"]):
                    raise ValueError("Changed natural placement, retained roots or support owner.")
            if rev == 8:
                structure = details
        if current["scenes"] != {path: stages[rev][k] for k, path in stages[3].items()}:
            raise ValueError("Natural planting scene aliases no longer cover every owner.")
        for field, start in (("trees", trees), ("clusters", clusters)):
            updated = keyed(current[field])
            prior = keyed(previous[field])
            if updated.keys() != start.keys():
                raise ValueError("Natural revision changed its original identity inventory.")
            for identity, row in updated.items():
                old = start[identity]
                version = rev
                if field == "clusters":
                    version = 4 if old["kind"] == "grass" else min(5, rev)
                if rev == 12 and field == "trees" and identity not in report["profile"]["affected_ids"]:
                    version = 11
                    if row != prior[identity]:
                        raise ValueError("Street height pass changed an uncapped tree.")
                if (row["kit_version"] != version or any(row[k] != v for k, v in old.items()
                                                         if k not in {"bounds", "kit_version", "footprint"})):
                    raise ValueError("Changed planting identity, support or placement after detailed planting.")
        verify_aliases(pinned, folder, rev, current, original, archived, sites)
        park_rows = [r for r in current["trees"] if r["source_id"]]
        if rev >= 7:
            ranges(park_rows, parks[rev], palettes)
        previous = current


def check_bounds(row, points):
    lo, hi = points.min(axis=0), points.max(axis=0)
    if not np.allclose([row["bounds"]["minimum"], row["bounds"]["maximum"]], [lo, hi], rtol=0, atol=TOL):
        raise ValueError("Natural planting geometry differs from its owned bounds: "+row["identity"])
    return lo, hi


def bank_geometry(rows, scene, pinned, owner):
    original = keyed(read_json(pinned(river.REPORT))["clusters"], "seed")
    planted = keyed(read_json(pinned("natural_planting/riverfront.json"))["clusters"], "stable_id")
    mounts = keyed(owner["bindings"], "seed")
    parts = defaultdict(dict)
    for i, node in enumerate(scene.doc["nodes"]):
        name = node["name"]
        if name not in BANK:
            continue
        points = scene.mesh(i, sequential=True)
        ids = assign_triangles(points, np.arange(len(points)).reshape(-1, 3), rows)
        for index in np.unique(ids):
            parts[index][name] = points.reshape(-1, 3, 3)[ids == index].reshape(-1, 3)
    allowed = {"stones": {"Riverfront_rock", "Riverfront_rock_light"},
               "shrub": {"Riverfront_leaf", "Riverfront_shrub"}, "grass": GRASS}
    records = []
    for i, row in enumerate(rows):
        key, kind, group = row["identity"], row["kind"], parts[i]
        prior = planted.pop(key)
        seed = prior["seed"]
        mount = mounts.pop(seed)
        roles = set(group)-{"Riverfront_earth", "Riverfront_bark"}
        if (not roles or not roles <= allowed[kind] or ("Riverfront_bark" in group) != (kind == "shrub") or
                key != "inherited_bank/"+seed or original[seed]["kind"] != kind or
                row["old_position"][::2] != original[seed]["position"] or row["cluster"] != prior["inferred_cluster"] or
                row["basis"] != "artist_inferred_inherited_reviewed_bank" or
                row["footprint"] != mount["footprint"]["coordinates"][0] or
                not math.isclose(row["support_y_m"], mount["support_y_m"], abs_tol=TOL) or
                type(row["member_count"]) is not int or not 1 <= row["member_count"] <= (9 if kind == "grass" else 3)):
            raise ValueError("Bank cluster geometry has an unsupported kind, owner or source association.")
        points = np.concatenate(list(group.values()))
        lo, hi = check_bounds(row, points)
        earth = group["Riverfront_earth"]
        if (abs(float(earth[:, 1].min())-row["position"][1]) > TOL or
                abs(row["position"][1]+.025-row["support_y_m"]) > TOL or
                not street.hull(earth).covers(Point(row["position"][::2]))):
            raise ValueError("Bank cluster lost its own supported earth mount.")
        street.match_area(row["footprint"], box(*lo[::2], *hi[::2]).buffer(.08))
        records.append(dict(identity=key, kind=kind, position=row["position"], revision=row["kit_version"],
                            triangles=len(points)//3, roles=sorted(group), bounds=row["bounds"],
                            footprint=row["footprint"], support_y_m=row["support_y_m"]))
    if mounts or planted:
        raise ValueError("Unowned bank placements.")
    return sorted(records, key=lambda r: r["identity"])


def check_roots(row, detail, wood, before, surface, grid):
    def ground(x, z):
        y = grid.height(x, z)
        actual = surface.maximum(Point(x, z))
        if actual is None or abs(actual-y) > TOL:
            raise ValueError("Park tree exported ground differs from inherited support.")
        return y

    x, y, z = row["position"]
    count = detail["root_vertex_count"]
    roots = detail["roots"]
    # Capped tubes have 5 rings of 10 sides for a root and 3 of 8 for
    # a fork. Each ring contributes two triangles per side including caps.
    if (not roots or type(count) is not int or count != sum(144 if r["fork"] else 300 for r in roots) or
            not 0 < count < min(len(wood), len(before)) or detail["leader_base"] != row["position"] or
            detail["anatomy_refined"] is not True or detail["roots_preserved"] is not True or
            detail["opaque_crown_solids"] != 0 or detail["canopy_dimensions_preserved"] is not True or
            not np.array_equal(wood[-count:], before[-count:]) or
            np.min(np.linalg.norm(wood[:-count]-row["position"], axis=1)) > TOL or
            abs(ground(x, z)-row["support_y_m"]) > TOL or abs(y+.025-row["support_y_m"]) > TOL):
        raise ValueError("Park tree lost its original root geometry, trunk base or ground support.")
    start = len(wood)-count
    for root in roots:
        line = root["centerline"]
        end = start+(144 if root["fork"] else 300)
        if (root["support"] != "sampled_surface" or len(line) != (3 if root["fork"] else 5) or
                [line[0], line[len(line)//2], line[-1]] != [root["start"], root["joint"], root["end"]] or
                np.min(np.linalg.norm(wood[start:end]-root["end"], axis=1)) > TOL):
            raise ValueError("Changed park root centerline or missing terminal contact.")
        for j, (a, b, c) in enumerate(line):
            dy = b-ground(a, c)
            if not -.01 <= dy <= .25 or j == len(line)-1 and abs(dy+.006) > TOL:
                raise ValueError("Park root lost its sampled support.")
        start = end


def park_geometry(parent, city, data, history, parks, pinned, sites):
    previous = keyed(read_json(pinned("natural_crown_resize/planting.json"))["trees"])
    detail = keyed(history["reports"][11]["objects"])
    original = keyed(history["reports"][4]["trees"])
    mapped, origin = read_json(pinned("scenery/source_layout.geojson")), city["georeference"]["origin_lon_lat"]
    selected = {r["source_id"]: shape(r["area"]) for r in sites.values() if r["role"] in ("park", "woodland")}
    areas = {r["id"]: transform(projection(origin), shape(r["geometry"])) for r in mapped["features"]
             if r["id"] in selected}
    ground = TriangleSurface(ground_faces(parent, city))
    support = ground.coverage.buffer(1e-8)  # Coincident tessellation edges may differ by machine epsilon.
    grid = SupportGrid(load_terrain_state(parent, city, data)[1])
    mesh = {}
    for i, node in enumerate(parks[11].doc["nodes"]):
        role = node["name"]
        if role not in PARK:
            continue
        mesh[role] = parks[11].mesh(i, sequential=True)
        earlier = parks[10].mesh(i, sequential=True)
        if role == WOOD:
            before = earlier
        elif not np.array_equal(mesh[role], earlier):
            raise ValueError("Tree anatomy changed the inherited park leaf sprays.")

    def owned(points, row, role):
        span = row["geometry_ranges"][role]
        start = span["start_vertex"]
        return points[start:start+span["vertex_count"]]

    records, bases = [], []
    for row in sorted(history["live"]["trees"], key=lambda r: r["identity"]):
        source, key = row["source_id"], row["identity"]
        if source is None:
            continue
        leaf, = set(row["geometry_ranges"])-{WOOD}
        wood, crown = (owned(mesh[name], row, name) for name in (WOOD, leaf))
        points = np.vstack((wood, crown))
        check_bounds(row, points)
        check_roots(row, detail[key], wood, owned(before, previous[key], WOOD), ground, grid)
        street.match_area(row["canopy_footprint"], street.hull(crown).buffer(.06))
        street.match_area(row["footprint"], street.hull(points).buffer(.08))
        street.match_area(row["ground_footprint"], ground_envelope(wood, row["position"][1]))
        base = Polygon(row["ground_footprint"])
        if (row["geometry_ranges"][leaf] != previous[key]["geometry_ranges"][leaf] or
                not math.isclose(row["canopy_min_y_m"], float(crown[:, 1].min()), abs_tol=TOL) or
                not selected[source].covers(Polygon(original[key]["footprint"])) or
                not selected[source].buffer(TOL).covers(base) or not support.covers(base) or
                not areas[source].buffer(TOL).covers(Polygon(row["footprint"])) or
                any(base.distance(other) < history["reports"][4]["profile"]["crown_gap_m"] for other in bases)):
            raise ValueError("Park tree exceeds its mapped source, supported root space or crown reservation.")
        bases.append(base)
        records.append(dict(identity=key, kind="tree", source_id=source, position=row["position"],
                            revision=row["kit_version"], triangles=len(points)//3, bounds=row["bounds"],
                            geometry_ranges=row["geometry_ranges"], footprint=row["footprint"],
                            canopy_footprint=row["canopy_footprint"],
                            ground_footprint=row["ground_footprint"], support_y_m=row["support_y_m"],
                            roots=len(detail[key]["roots"]), root_vertices=detail[key]["root_vertex_count"]))
    return records


def views(trees, clusters, budget):
    samples = {}
    for row in trees+clusters:
        samples.setdefault(row.get("source_id", row["kind"]), row)
    result = []
    for row in list(samples.values())[:budget]:
        x, y, z = row["position"]
        lo, hi = np.asarray(row["bounds"]["minimum"]), np.asarray(row["bounds"]["maximum"])
        span = max(2., float(max(hi-lo)))
        center = (lo+hi)*.5
        result.append(dict(name=f"natural_planting_{len(result):02d}", target=center.tolist(),
                           position=[x+span*.95, y+span*.68, z+span*1.18], fov=55))
    return result


def inventory(parent, city, data, owners=None):
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if (limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False or
            not OWNERS <= city.keys() or not FIELDS-{"natural_street_height"} <= city.keys()):
        raise ValueError("Natural planting needs complete park, planter, bank and revision owners through anatomy.")
    if owners is None:
        owners = {occupancy.FIELD: occupancy.inventory(parent, city, data),
                  river.FIELD: river.inventory(parent, city, data), street.FIELD: street.inventory(parent, city, data)}
        owners[scenery.FIELD] = scenery.inventory(parent, city, data, owners[occupancy.FIELD])
    if not all(owners.get(key) for key in OWNERS):
        raise ValueError("Independently verify scenery, occupancy, riverfront and planter ownership before planting.")
    evidence, paths = {}, {}
    total = 0

    def pinned(path, *, scene=False, active=False):
        nonlocal total
        if path not in paths:
            paths[path] = hashed_asset(parent, city, path, MAX_PACKED_BYTES if scene else limits["maximum_json_bytes"])
            total += paths[path].stat().st_size
            if total > limits["maximum_history_bytes"]:
                raise ValueError("Natural archive exceeds its cumulative byte budget; retain all evidence for review.")
        # Coverage is republished on expansion. Compare its actual targets;
        # only the historical revision files have immutable names and hashes.
        if not active:
            evidence[path] = city["files"][path]
        return paths[path]

    history = street.revisions(city, pinned)
    live = history["live"]
    if (not 1 <= len(live["trees"]) <= limits["maximum_trees"] or
            not 1 <= len(live["clusters"]) <= limits["maximum_clusters"] or
            any(len(history["reports"][4][field]) != len(live[field]) for field in ("trees", "clusters"))):
        raise ValueError("Incomplete or over-budget natural batch; review all inherited trees and bank clusters.")
    stages, parks, bank, totals, materials = scene_history(city, owners, history, pinned, limits)
    sites = keyed(owners["scenery"]["selections"], "id")
    placement_history(history, stages, parks, sites, pinned)
    clusters = bank_geometry(live["clusters"], bank, pinned, owners["riverfront"])
    trees = park_geometry(parent, city, data, history, parks, pinned, sites)
    bindings = []
    for key, scene, rows, roles in (("park", parks[11], trees, PARK), ("bank", bank, clusters, BANK)):
        counts = {role: n for role, n in surfaces(scene.doc).items() if role in roles}
        if sum(counts.values()) != sum(r["triangles"] for r in rows):
            raise ValueError("Natural planting did not account for every installed triangle.")
        native = dict(surfaces=counts, anchors=len(rows), roots=sum(r.get("roots", 0) for r in rows))
        bindings.append(dict(scene=stages[11][key], native=native))
    return dict(capability=CAPABILITY, files=evidence, revisions=totals, materials_sha256=signature(materials),
                trees=trees, clusters=clusters, bindings=bindings, street_trees=owners["vegetation"]["retained"],
                triangles=totals[-1]["measured_triangles"], capture_views=views(trees, clusters, limits["capture_budget"]),
                retained=len(trees)+len(clusters), applied=0, unsupported=0, deferred=0,
                placements_changed=False, collision_changed=False, historical_verification_reused=False,
                review_required=True)
