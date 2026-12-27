"""One corner: semantic masked depth -> robust planes -> low-poly glTF.

All model coordinates use OpenCV world-to-camera extrinsics and z-depth.
The export is right-handed, +Y up, meters, with the observed corner at origin.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def matches_written_json(value, expected):
    """Verify the original write_json bytes, including key order and platform line endings."""
    text = json.dumps(value, indent=2, allow_nan=False)+"\n"
    return any(hashlib.sha256(text.replace("\n", ending).encode()).hexdigest() == expected
               for ending in ("\n", "\r\n"))


def local_file(folder, name):
    path = (folder / name).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f"Missing file or path outside capture folder: {name}")
    return path


def load_manifest(folder):
    manifest = read_json(folder / "manifest.json")
    if manifest.get("source_type") not in ("local_permission", "synthetic_fixture"):
        raise ValueError("Use local_permission imagery, not a street imagery API.")
    images = manifest.get("images", [])
    if len(images) < 2 or len({v["id"] for v in images}) != len(images):
        raise ValueError("At least two images with unique IDs are required.")
    for view in images:
        for key in ("id", "file", "contributor", "license", "mask"):
            if not view.get(key):
                raise ValueError(f"Missing {key} in source manifest")
        if view.get("permission_to_process") is not True:
            raise ValueError(f"Permission not confirmed: {view['id']}")
        for key in ("file", "mask"):
            local_file(folder, view[key])
        with Image.open(local_file(folder, view["file"])) as image:
            size = image.size
            if image.getexif().get(274, 1) != 1:
                raise ValueError("Bake EXIF orientation into pixels before reconstruction/masking.")
            if view.get("image_size", list(size)) != list(size):
                raise ValueError("image_size must match original pixels.")
        with Image.open(local_file(folder, view["mask"])) as mask:
            if mask.mode != "L" or mask.size != size:
                raise ValueError("Mask must be original-size single-channel 8-bit PNG (mode L).")
            if not np.isin(np.asarray(mask), [0, 1, 2, 3]).all():
                raise ValueError("Mask has invalid labels; use exact values 0,1,2,3.")
        if "intrinsics" in view:
            k = np.asarray(view["intrinsics"])
            if k.shape != (3, 3) or not np.isfinite(k).all() or abs(np.linalg.det(k)) < 1e-8:
                raise ValueError("intrinsics must be a finite invertible 3x3 matrix.")
        if "extrinsics" in view:
            e = np.asarray(view["extrinsics"])
            if e.shape != (4, 4) or not np.isfinite(e).all() or not np.allclose(e[3], [0, 0, 0, 1]):
                raise ValueError("extrinsics must be a finite OpenCV 4x4 world-to-camera matrix.")
            if not np.allclose(e[:3, :3] @ e[:3, :3].T, np.eye(3), atol=1e-3):
                raise ValueError("extrinsics rotation must be orthonormal.")
    return manifest


def infer(folder, manifest, cfg, output, allow_download=False):
    # Imports are lazy so fixture reconstruction never requires torch or network.
    import torch
    from huggingface_hub import snapshot_download
    from depth_anything_3.api import DepthAnything3

    if cfg["device"] == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested, but torch.cuda.is_available() is false.")
    views = manifest["images"]
    if len(views) > cfg["max_views"]:
        raise ValueError("Too many views; select a small overlapping corner sequence.")
    checkpoint = snapshot_download(
        cfg["model"], revision=cfg["model_revision"],
        local_files_only=not allow_download,
        allow_patterns=["config.json", "model.safetensors"],
    )
    model = DepthAnything3.from_pretrained(checkpoint).to(cfg["device"]).eval()
    kwargs = {}
    for key in ("intrinsics", "extrinsics"):
        supplied = [key in v for v in views]
        if any(supplied) and not all(supplied):
            raise ValueError(f"Provide {key} for every view, or omit it for every view.")
        if all(supplied):
            kwargs[key] = np.asarray([v[key] for v in views], dtype=np.float32)
    if "extrinsics" in kwargs and "intrinsics" not in kwargs:
        raise ValueError("DA3 pose conditioning requires intrinsics as well.")
    prediction = model.inference(
        [str(local_file(folder, v["file"])) for v in views],
        process_res=cfg["process_res"], process_res_method="upper_bound_resize",
        use_ray_pose=True, **kwargs,
    )
    # Masks use precisely the same resize-then-center-crop as DA3. This first
    # adapter requires equal-sized inputs, upper_bound_resize (no aspect crop).
    masks = []
    h, w = prediction.depth.shape[1:]
    sizes = [Image.open(local_file(folder, v["file"])).size for v in views]
    if len(set(sizes)) != 1:
        raise ValueError("First adapter requires equal image dimensions/aspect ratios.")
    for view, size in zip(views, sizes):
        with Image.open(local_file(folder, view["mask"])) as mask:
            if mask.size != size:
                raise ValueError("Masks must have the original image dimensions.")
            # Upstream rounds each resized dimension to nearest multiple of 14,
            # then center crops to common size. Equal originals have no crop.
            masks.append(np.asarray(mask.resize((w, h), Image.Resampling.NEAREST)))
    arrays = dict(depth=prediction.depth, confidence=prediction.conf,
                  extrinsics=prediction.extrinsics, intrinsics=prediction.intrinsics,
                  rgb=prediction.processed_images, labels=np.stack(masks))
    np.savez_compressed(output / "prediction.npz", **arrays)
    return arrays, {
        "kind": ("ai_reconstruction" if manifest["source_type"] == "local_permission"
                 else "MODEL_INFERENCE_ON_SYNTHETIC_IMAGES_NOT_REAL_RECONSTRUCTION"),
        "model_ran": True, "model": cfg["model"],
        "revision": cfg["model_revision"], "device": cfg["device"],
        "torch": torch.__version__, "cuda": torch.version.cuda,
        "gpu": torch.cuda.get_device_name() if cfg["device"] == "cuda" else None,
        "process_res": cfg["process_res"], "use_ray_pose": True,
    }


def unproject(arrays, cfg):
    depth = arrays["depth"]
    n, h, w = depth.shape
    if arrays["rgb"].shape != (n, h, w, 3) or arrays["labels"].shape != depth.shape:
        raise ValueError("Prediction RGB, masks and depth must be pixel-aligned.")
    yy, xx = np.mgrid[0:h:cfg["sample_stride"], 0:w:cfg["sample_stride"]]
    points, colors, labels, view_ids = [], [], [], []
    camera_up = []
    for i in range(n):
        k = arrays["intrinsics"][i]
        ext = arrays["extrinsics"][i]
        rot, trans = ext[:3, :3], ext[:3, 3]
        d = depth[i, yy, xx]
        conf = arrays["confidence"][i, yy, xx]
        lab = arrays["labels"][i, yy, xx]
        finite_conf = conf[np.isfinite(conf)]
        if not len(finite_conf):
            continue
        valid = (np.isfinite(d) & (d > 0) & np.isfinite(conf)
                 & (conf >= np.percentile(finite_conf, cfg["confidence_percentile"]))
                 & np.isin(lab, [1, 2, 3]))
        pixels = np.stack([xx, yy, np.ones_like(xx)], axis=-1)
        camera = (pixels @ np.linalg.inv(k).T) * d[..., None]
        world = (camera - trans) @ rot
        points.append(world[valid])
        colors.append(arrays["rgb"][i, yy, xx][valid] / 255.0)
        labels.append(lab[valid])
        view_ids.append(np.full(valid.sum(), i))
        camera_up.append(rot.T @ [0, -1, 0])
    if not points:
        raise ValueError("No valid depth observations")
    return (np.concatenate(points), np.concatenate(colors), np.concatenate(labels),
            np.concatenate(view_ids), np.mean(camera_up, axis=0))


def fit_plane(points, cfg, rng):
    if len(points) < cfg["min_plane_points"]:
        raise ValueError("Insufficient masked observations for a plane.")
    best = np.zeros(len(points), dtype=bool)
    for _ in range(cfg["ransac_iterations"]):
        a, b, c = points[rng.choice(len(points), 3, replace=False)]
        normal = np.cross(b - a, c - a)
        length = np.linalg.norm(normal)
        if length < 1e-8:
            continue
        normal /= length
        inside = np.abs((points - a) @ normal) < cfg["plane_tolerance"]
        if inside.sum() > best.sum():
            best = inside
    if best.sum() < cfg["min_plane_points"]:
        raise ValueError("RANSAC failed: check masks, scale or plane_tolerance.")
    centroid = points[best].mean(axis=0)
    normal = np.linalg.svd(points[best] - centroid, full_matrices=False)[2][-1]
    inliers = np.abs((points - centroid) @ normal) < cfg["plane_tolerance"]
    return normal, -float(normal @ centroid), inliers


def resolve_scale(arrays, manifest, cfg):
    ref = manifest.get("scale_reference")
    if not ref:
        return cfg["default_units_to_meters"], "UNRESOLVED: arbitrary model units treated as meters"
    if "model_distance" in ref:
        if manifest["source_type"] != "synthetic_fixture":
            raise ValueError("model_distance scale reference is fixture-only; use pixel endpoints.")
        distance = ref["model_distance"]
    else:
        # Two measured endpoints, [image_id, original_u, original_v].
        endpoints = []
        for image_id, u, v in ref["endpoints"]:
            i = [s["id"] for s in manifest["images"]].index(image_id)
            original = manifest["images"][i]["image_size"]
            h, w = arrays["depth"].shape[1:]
            # Match upstream InputProcessor._resize_ixt: scale K's first
            # two rows directly, without an extra half-pixel translation.
            u = u * w / original[0]
            v = v * h / original[1]
            x, y = int(round(u)), int(round(v))
            if not (0 <= x < w and 0 <= y < h):
                raise ValueError("Scale endpoint outside image")
            d = arrays["depth"][i, y, x]
            if not np.isfinite(d) or d <= 0:
                raise ValueError("Invalid depth at scale reference")
            camera = np.linalg.inv(arrays["intrinsics"][i]) @ [u, v, 1] * d
            e = arrays["extrinsics"][i]
            endpoints.append((camera - e[:3, 3]) @ e[:3, :3])
        distance = np.linalg.norm(endpoints[1] - endpoints[0])
    if distance <= 1e-6 or ref["meters"] <= 0:
        raise ValueError("Scale reference must have positive distance.")
    return float(ref["meters"] / distance), "measured reference"


def make_geometry(arrays, manifest, cfg):
    points, colors, labels, views, up = unproject(arrays, cfg)
    scale, scale_status = resolve_scale(arrays, manifest, cfg)
    points *= scale
    rng = np.random.default_rng(cfg["seed"])
    planes = {}
    quality = {}
    for label, name in [(1, "ground"), (2, "facade_a"), (3, "facade_b")]:
        select = labels == label
        normal, d, inside = fit_plane(points[select], cfg, rng)
        observed_views = np.unique(views[select][inside]).tolist()
        ratio = float(inside.mean())
        quality[name] = {
            "inlier_points": int(inside.sum()), "inlier_ratio": ratio,
            "observed_views": observed_views,
            "observed_image_ids": [manifest["images"][v]["id"] for v in observed_views],
            "weak": len(observed_views) < 2 or ratio < cfg["min_inlier_ratio"],
            "residual_rms_m": float(np.sqrt(np.mean((points[select][inside] @ normal + d) ** 2))),
        }
        # Per-view wall medians, then median across views avoids density bias.
        view_colors = [np.median(colors[select][inside][views[select][inside] == v], axis=0)
                       for v in observed_views]
        planes[label] = (normal, d, points[select][inside], np.median(view_colors, axis=0))
    ground = planes[1][0]
    if ground @ up < 0:
        ground = -ground
    if abs(planes[2][0] @ ground) > 0.25 or abs(planes[3][0] @ ground) > 0.25:
        raise ValueError("Facade masks must describe approximately vertical walls.")
    # Three observed planes define the origin; singular/parallel faces fail loudly.
    matrix = np.stack([planes[i][0] for i in (1, 2, 3)])
    if abs(np.linalg.det(matrix)) < 0.2:
        raise ValueError("Corner not observable: planes nearly parallel.")
    origin = np.linalg.solve(matrix, -np.array([planes[i][1] for i in (1, 2, 3)]))
    x_axis = np.cross(ground, planes[2][0])
    x_axis /= np.linalg.norm(x_axis)
    if (planes[2][2].mean(axis=0) - origin) @ x_axis < 0:
        x_axis *= -1
    basis = np.stack([x_axis, ground, np.cross(x_axis, ground)], axis=1)
    transformed = {}
    ends = []
    heights = []
    for label in (2, 3):
        p = (planes[label][2] - origin) @ basis
        transformed[label] = p
        tangent = np.cross(ground, planes[label][0])
        tangent /= np.linalg.norm(tangent)
        if (planes[label][2].mean(axis=0) - origin) @ tangent < 0:
            tangent *= -1
        extent = np.percentile((planes[label][2] - origin) @ tangent, cfg["extent_percentile"])
        if extent < 2:
            raise ValueError("Facade extent below 2 m; inspect scale/masks.")
        ends.append(tangent @ basis * extent)
        heights.append(np.percentile(p[:, 1], cfg["extent_percentile"]))
    height = float(np.median(heights))
    if not 2 < height < 80:
        raise ValueError("Building height outside milestone range (2..80 m).")
    a, b = ends
    a[1] = b[1] = 0
    o = np.zeros(3)
    top = np.array([0, height, 0])
    surfaces = [
        ("facade_a", [o, a, a + top, top], planes[2][3], False),
        ("facade_b", [b, o, top, b + top], planes[3][3], False),
        ("inferred_back_a", [a, a+b, a+b+top, a+top], planes[2][3] * .8, True),
        ("inferred_back_b", [a+b, b, b+top, a+b+top], planes[3][3] * .8, True),
        ("inferred_roof", [top, a+top, a+b+top, b+top], np.array([.27, .29, .31]), True),
    ]
    size = cfg["road_size_m"] / 2
    surfaces.append(("inferred_road", [[-size, 0, -size], [-size, 0, size],
                                      [size, 0, size], [size, 0, -size]],
                     planes[1][3], True))
    center = (a+b)/2
    exterior = -center / np.linalg.norm(center)
    spawn = (exterior * 12 + np.array([0, .8, 0])).tolist()
    # The whole parallelogram solid is conservative inferred collision.
    report = {
        "units": "meters", "up": "+Y", "forward": "-Z",
        "scale": scale, "scale_status": scale_status,
        "source_origin": origin.tolist(), "source_to_export_basis": basis.tolist(),
        "quality": quality, "height_m": height,
        "footprint": [o.tolist(), a.tolist(), (a+b).tolist(), b.tolist()],
        "inferred": ["road extent", "flat shared roof height", "wall extents beyond visible samples",
                     "back walls", "solid building collision", "wall fill between observed samples"],
        "spawn": spawn,
        "spawn_yaw": float(np.arctan2(exterior[0], exterior[2])),
    }
    return surfaces, report


def export_gltf(surfaces, destination, batch_prefixes=None, material_roles=None, *,
                deduplicate_vertices=False):
    write_json(destination, gltf_document(surfaces, batch_prefixes, material_roles,
                                          deduplicate_vertices=deduplicate_vertices))


def gltf_document(surfaces, batch_prefixes=None, material_roles=None, *, deduplicate_vertices=False):
    """Embedded glTF 2.0. No implicit unit conversion or texture dependencies."""
    binary = bytearray()
    buffer_views, accessors, meshes, materials, nodes = [], [], [], [], []

    def accessor(array, kind, component, target):
        array = np.ascontiguousarray(array)
        while len(binary) % 4:
            binary.append(0)
        offset = len(binary)
        binary.extend(array.tobytes())
        buffer_views.append(dict(buffer=0, byteOffset=offset, byteLength=array.nbytes, target=target))
        entry = dict(bufferView=len(buffer_views)-1, componentType=component,
                     count=len(array), type=kind)
        if kind == "VEC3":
            entry.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
        accessors.append(entry)
        return len(accessors)-1

    groups = {}
    for name, vertices, color, inferred in surfaces:
        group = next((batch for prefix, batch in (batch_prefixes or {}).items()
                      if name.startswith(prefix)), name)
        groups.setdefault(group, []).append((vertices, color, inferred))
    for name, faces in groups.items():
        positions, normals, order = [], [], []
        color = faces[0][1]
        inferred = any(f[2] for f in faces)
        for vertices, face_color, _ in faces:
            vertices = np.asarray(vertices, dtype="<f4")
            if len(vertices) not in (3, 4):
                raise ValueError("Export surfaces must be triangles or planar quads.")
            if not np.allclose(color, face_color):
                raise ValueError("Batched surfaces must use the same material color")
            normal = np.cross(vertices[1]-vertices[0], vertices[2]-vertices[0])
            length = np.linalg.norm(normal)
            if length < 1e-9:
                raise ValueError(f"Degenerate export surface: {name}")
            normal /= length
            offset = len(positions)
            positions.extend(vertices)
            normals.extend(np.tile(normal, (len(vertices), 1)))
            order.extend(offset+i for i in ([0, 1, 2] if len(vertices) == 3 else [0, 1, 2, 0, 2, 3]))
        vertices = np.asarray(positions, dtype="<f4")
        normals = np.asarray(normals, dtype="<f4")
        if deduplicate_vertices:
            # Include the normal in the key so coincident hard edges stay hard.
            unique, inverse = np.unique(np.column_stack((vertices, normals)), axis=0,
                                        return_inverse=True)
            vertices, normals = unique[:, :3], unique[:, 3:]
            order = inverse[order]
        pos = accessor(vertices, "VEC3", 5126, 34962)
        norm = accessor(normals, "VEC3", 5126, 34962)
        wide = len(vertices) > 65535
        indices = accessor(np.array(order, dtype="<u4" if wide else "<u2"),
                           "SCALAR", 5125 if wide else 5123, 34963)
        # Convert sampled sRGB colors to linear glTF base color factors.
        color = np.asarray(color)
        linear = np.where(color <= .04045, color / 12.92, ((color + .055) / 1.055) ** 2.4)
        materials.append(dict(name=name, doubleSided=True,
                              pbrMetallicRoughness=dict(baseColorFactor=[*linear.tolist(), 1],
                                                        metallicFactor=0, roughnessFactor=1)))
        if material_roles and name in material_roles:
            materials[-1]["extras"] = dict(surface_roles=sorted(material_roles[name]))
        meshes.append(dict(name=name, primitives=[dict(attributes=dict(POSITION=pos, NORMAL=norm),
                                                       indices=indices, material=len(materials)-1)]))
        nodes.append(dict(name=name, mesh=len(meshes)-1, extras=dict(inferred=inferred)))
    return dict(asset=dict(version="2.0", generator="Open Corners offline pipeline"),
                scene=0, scenes=[dict(nodes=list(range(len(nodes))))], nodes=nodes,
                meshes=meshes, materials=materials, accessors=accessors, bufferViews=buffer_views,
                buffers=[dict(byteLength=len(binary),
                              uri="data:application/octet-stream;base64," +
                              base64.b64encode(binary).decode("ascii"))])


def run(folder, output, cfg, mode="fixture", allow_download=False):
    folder, output = Path(folder), Path(output)
    manifest = load_manifest(folder)
    output.mkdir(parents=True, exist_ok=True)
    if mode == "fixture":
        if manifest["source_type"] != "synthetic_fixture":
            raise ValueError("Fixture mode only accepts an explicitly synthetic manifest.")
        with np.load(folder / "geometry_fixture.npz", allow_pickle=False) as data:
            arrays = dict(data)
        provenance = {"kind": "SYNTHETIC_GEOMETRY_FIXTURE", "model_ran": False}
    else:
        if manifest["source_type"] != "local_permission":
            raise ValueError("AI demonstration requires permission-cleared real images.")
        arrays, provenance = infer(folder, manifest, cfg, output, allow_download)
    surfaces, report = make_geometry(arrays, manifest, cfg)
    export_gltf(surfaces, output / "corner.gltf")
    report.update(provenance=provenance, config=cfg)
    write_json(output / "map.json", report)
    # Preserve manifest verbatim in addition to a separate content hash ledger.
    (output / "source_manifest.json").write_bytes((folder / "manifest.json").read_bytes())
    hashes = {}
    if mode == "fixture":
        hashes["geometry_fixture.npz"] = hashlib.sha256(
            (folder / "geometry_fixture.npz").read_bytes()).hexdigest()
    for view in manifest["images"]:
        for key in ("file", "mask"):
            path = local_file(folder, view[key])
            hashes[view[key]] = hashlib.sha256(path.read_bytes()).hexdigest()
    write_json(output / "source_hashes.json", hashes)
    print(f"{provenance['kind']}: {output / 'corner.gltf'}; height={report['height_m']:.2f} m")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "work/reconstruction")
    parser.add_argument("--config", type=Path, default=ROOT / "config/corner.json")
    parser.add_argument("--mode", choices=["fixture", "da3"], default="fixture")
    parser.add_argument("--allow-download", action="store_true", help="Opt in to checkpoint download")
    args = parser.parse_args()
    run(args.input, args.output, read_json(args.config), args.mode, args.allow_download)


if __name__ == "__main__":
    main()
