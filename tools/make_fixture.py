"""Analytic ray-cast depth and RGB, NOT AI and NOT a real location."""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image

from tools.reconstruct import write_json


def make_fixture(output, width=14.0, color=(183, 113, 78)):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(17)
    w, h = 320, 240
    k = np.array([[245., 0, w/2], [0, 245., h/2], [0, 0, 1]])
    positions = [[-12, 3, -16], [-8, 3, -19], [-17, 3, -9], [-19, 3, -4]]
    target = np.array([3, 4, 3])
    depths, rgbs, labels, exts = [], [], [], []
    views = []
    yy, xx = np.mgrid[:h, :w]
    rays_camera = np.stack([xx, yy, np.ones_like(xx)], -1) @ np.linalg.inv(k).T
    for i, position in enumerate(positions):
        camera = np.array(position, dtype=float)
        forward = target - camera
        forward /= np.linalg.norm(forward)
        right = np.cross(forward, [0, 1, 0])
        right /= np.linalg.norm(right)
        down = np.cross(forward, right)
        rot = np.stack([right, down, forward])
        ext = np.column_stack([rot, -rot @ camera])
        rays = rays_camera @ rot
        depth = np.full((h, w), np.inf)
        lab = np.zeros((h, w), dtype=np.uint8)
        rgb = np.full((h, w, 3), [151, 181, 197], dtype=np.uint8)
        # Ground y=0, front z=0, left x=0. All observations share one world.
        for axis, label, wall_color in [(1, 1, [66, 72, 78]), (2, 2, color), (0, 3, [203, 174, 121])]:
            with np.errstate(divide="ignore", invalid="ignore"):
                t = -camera[axis] / rays[..., axis]
            p = camera + rays * t[..., None]
            if label == 1:
                valid = (np.abs(p[..., 0]) < 40) & (np.abs(p[..., 2]) < 40)
            elif label == 2:
                valid = (p[..., 0] >= 0) & (p[..., 0] <= width) & (p[..., 1] >= 0) & (p[..., 1] <= 9)
            else:
                valid = (p[..., 2] >= 0) & (p[..., 2] <= 12) & (p[..., 1] >= 0) & (p[..., 1] <= 9)
            valid &= (t > 0) & (t < depth)
            depth[valid] = t[valid]
            lab[valid] = label
            rgb[valid] = wall_color
        # Fake dark windows: masks explicitly exclude these from wall color.
        world = camera + rays * np.where(np.isfinite(depth), depth, 0)[..., None]
        windows = ((lab >= 2) & (world[..., 1] > 3) & (world[..., 1] < 5)
                   & ((world[..., 0] + world[..., 2]) % 4 < 1.3))
        rgb[windows] = [35, 51, 62]
        lab[windows] = 0
        noisy = np.where(np.isfinite(depth), depth + rng.normal(0, .015, depth.shape), 0)
        depths.append(noisy.astype(np.float32))
        rgbs.append(rgb)
        labels.append(lab)
        exts.append(ext)
        Image.fromarray(rgb).save(output / f"fixture_{i}.png")
        Image.fromarray(lab).save(output / f"mask_{i}.png")
        views.append(dict(id=f"fixture_{i}", file=f"fixture_{i}.png", mask=f"mask_{i}.png",
                          image_size=[w, h], contributor="Open Corners analytic fixture generator",
                          license="CC0-1.0", permission_to_process=True))
    np.savez_compressed(output / "geometry_fixture.npz", depth=np.stack(depths),
                        confidence=np.ones((len(views), h, w), np.float32),
                        rgb=np.stack(rgbs), labels=np.stack(labels),
                        extrinsics=np.stack(exts), intrinsics=np.tile(k, (len(views), 1, 1)))
    write_json(output / "manifest.json", dict(
        schema_version=1, source_type="synthetic_fixture",
        description="Analytic geometry fixture. Not AI reconstruction or a real place.",
        scale_reference=dict(model_distance=width, meters=width), images=views))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("work/fixture"))
    parser.add_argument("--width", type=float, default=14)
    args = parser.parse_args()
    make_fixture(args.output, args.width)
