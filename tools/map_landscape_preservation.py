"""Preserve the installed river shader and optional sky on unchanged mapped water."""
from pathlib import PurePosixPath
import re

import numpy as np
from PIL import Image

from tools.city_atmosphere import presentation_report, shoreline_image
from tools.city_elevation import accessor, load_scene
from tools.city_package import validate_presentation
from tools.map_generator import signature
from tools.map_rendering_preservation import hashed_asset
from tools.reconstruct import ROOT, read_json
from tools.terrain_conform import CONSTRAINED_CAPABILITY, conform_faces
from tools.terrain_elevation import SupportGrid, load_terrain_state

CAPABILITY = "inherited_landscape_expansion_v1"
PROFILE = "atmosphere/presentation.json"
REPORT = "atmosphere/report.json"
TEXTURE = "atmosphere/shoreline.png"
CREDIT = "atmosphere/ATTRIBUTION.md"


def policy():
    limits = read_json(ROOT/"config/map_generator.json")["capabilities"][CAPABILITY]
    if limits["status"] != "available_with_review_limits" or limits["automatic_selection"] is not False:
        raise ValueError("Inherited landscape requires its review-limited capability.")
    return limits


def rendered_water(parent, city, data, triangles, limits):
    """Terrain migration kept water intact. Direct DEM imports split it on the support grid."""
    if city.get("terrain_migration"):
        return triangles
    _, support = load_terrain_state(parent, city, data)
    field = SupportGrid(support)
    cells = 0
    rendered = []
    for face in triangles:
        # Bound the rectangle scan before invoking the shared clipping code.
        x, z = np.ptp(face[:, ::2], axis=0)
        cells += (int(x/field.spacing)+2)*(int(z/field.spacing)+2)
        if cells > limits["maximum_grid_cells"]:
            raise ValueError("Mapped water exceeds the landscape grid replay budget.")
        rendered.extend(conform_faces([face], field))
        if len(rendered) > limits["maximum_rendered_triangles"]:
            raise ValueError("Mapped water exceeds the landscape render budget.")
    if not rendered or not np.all(np.asarray(rendered)[:, :, 1] == triangles[0, 0, 1]):
        raise ValueError("Constrained terrain changed the mapped water level.")
    return np.asarray(rendered)


def water_surface(path, city, triangles):
    """Match the active indexed surface at the exporter's float32 precision."""
    from tools.map_expansion_build import check_exporter_scene

    if any("mapped_water" in row["original_visual_names"] for row in city["visual_overrides"]):
        raise ValueError("A reviewed override hides the mapped water surface.")
    scene, buffers = load_scene(path)
    check_exporter_scene(scene)
    nodes = [node for node in scene["nodes"] if node["name"] == "mapped_water"]
    if len(nodes) != 1:
        raise ValueError("Landscape needs one active mapped water mesh.")
    mesh = scene["meshes"][nodes[0]["mesh"]]
    if mesh.get("name") != "mapped_water" or len(mesh["primitives"]) != 1:
        raise ValueError("Landscape needs one unambiguous mapped water surface.")
    primitive = mesh["primitives"][0]
    positions = primitive["attributes"]["POSITION"]
    indices = primitive["indices"]
    pos, ids = (scene["accessors"][i] for i in (positions, indices))
    if (primitive.get("mode", 4) != 4 or "targets" in primitive or
            pos["type"] != "VEC3" or pos["componentType"] != 5126 or not 3 <= pos["count"] <= 3*len(triangles) or
            ids["type"] != "SCALAR" or ids["componentType"] not in (5123, 5125) or ids["count"] != 3*len(triangles)):
        raise ValueError("Unsupported or incomplete mapped water geometry.")
    vertices = accessor(scene, buffers, positions)
    order = accessor(scene, buffers, indices).reshape(-1, 3)
    if order.max() >= len(vertices) or not np.array_equal(vertices[order], triangles.astype(np.float32)):
        raise ValueError("The installed water surface differs from the inherited map triangles.")


def capture_views(triangles):
    # A centroid inside a real water face works even for disconnected ponds.
    edges = triangles[:, 1:] - triangles[:, :1]
    areas = np.linalg.norm(np.cross(edges[:, 0], edges[:, 1]), axis=1)
    face = triangles[areas.argmax()]
    x, y, z = face.mean(axis=0).tolist()
    span = max(4., min(40., float(areas.max()**.5)))
    return [dict(name="landscape_shore", position=[x+span*.4, y+span*1.6, z+span*.7],
                 target=[x, y, z], fov=58),
            dict(name="landscape_horizon", position=[x+span*.35, y+span*.65, z+span*.25],
                 target=[x-span, y+span*.12, z-span*.5], fov=68)]


def inventory(parent, city, data, profile):
    """Check archived provenance and reproduce the lookup in memory. Never restyle a map."""
    limits = policy()

    def asset(name, budget="maximum_json_bytes"):
        return hashed_asset(parent, city, name, limits[budget])

    def document(name):
        value = read_json(asset(name))
        if not isinstance(value, dict):
            raise ValueError("Malformed landscape evidence: "+name)
        return value

    spec = validate_presentation(profile)["landscape"]
    original = validate_presentation(document(PROFILE))
    if (set(spec)-{"schema_version", "shoreline", "water_bounds", "backdrop"} or
            spec["shoreline"] != TEXTURE or original.get("landscape") != spec or
            document(city["presentation"]) != profile):
        raise ValueError("Active landscape profile differs from its original shoreline or backdrop.")
    legacy = "backdrop" not in spec
    backdrop = spec.get("backdrop", "basin")  # Existing runtime convention for a proved historical profile only.
    report = document(REPORT)
    source = report.get("source_city_sha256")
    if (not isinstance(source, str) or not re.fullmatch("[0-9a-f]{64}", source) or
            signature(report) != signature(presentation_report(source, backdrop)) or not asset(CREDIT).stat().st_size):
        raise ValueError("Missing or changed inherited landscape recipe and attribution.")

    water = data.get("water")
    if (data.get("terrain", {}).get("capability") != CONSTRAINED_CAPABILITY or not isinstance(water, dict) or
            not water.get("source_feature_ids") or len(set(water["source_feature_ids"])) != len(water["source_feature_ids"]) or
            not 1 <= len(water.get("triangles", [])) <= limits["maximum_triangles"]):
        raise ValueError("Missing constrained mapped water or exceeded landscape triangle budget.")
    files = {key: city["files"][key] for key in (PROFILE, REPORT, TEXTURE, CREDIT)}
    if city.get("terrain_migration"):
        folder = PurePosixPath(city["terrain_migration"]).parent
        archived_path = (folder/"baseline_city.json").as_posix()
        archived = document(archived_path)
        if (document(city["terrain_migration"]).get("source_city_sha256") != city["files"][archived_path] or
                not files.items() <= archived["files"].items() or
                document(archived["presentation"]).get("landscape") != spec or
                document(archived["map"]).get("water") != water):
            raise ValueError("Landscape differs from its pre-migration water, evidence or presentation.")
    elif legacy or city["presentation"] != PROFILE:
        raise ValueError("A legacy or rebased landscape needs its exact pre-migration archive.")
    triangles = np.asarray(water["triangles"], dtype=float)
    if (triangles.shape != (len(triangles), 3, 3) or not np.isfinite(triangles).all() or
            not np.all(triangles[:, :, 1] == water["surface_y"])):
        raise ValueError("Landscape requires finite triangles on the recorded water surface.")
    rendered = rendered_water(parent, city, data, triangles, limits)
    water_surface(asset(city["scene"], "maximum_scene_bytes"), city, rendered)
    expected, bounds = shoreline_image(data)
    with Image.open(asset(TEXTURE, "maximum_texture_bytes"), formats=["PNG"]) as image:
        if (image.mode != "L" or image.size != expected.size or image.info or image.n_frames != 1 or
                image.tobytes() != expected.tobytes() or spec["water_bounds"] != bounds):
            raise ValueError("The original shoreline pixels or world bounds no longer match mapped water.")
    return dict(capability=CAPABILITY, files=files, water_sha256=signature(water),
                source_feature_ids=sorted(water["source_feature_ids"]), legacy_backdrop=legacy,
                native=dict(backdrop=backdrop, shoreline_sha256=files[TEXTURE], triangles=len(rendered),
                            flow_clock_verified=True),
                capture_views=capture_views(triangles), geometry_generated=False, collision_changed=False,
                historical_verification_reused=False, review_required=True)
