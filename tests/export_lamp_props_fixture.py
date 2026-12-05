"""Export all six original fixture variants for native visual review."""
import numpy as np

from tools.lamp_props import STREET_VARIANTS, WALL_VARIANTS, fixture_geometry
from tools.reconstruct import ROOT, export_gltf
from tools.visual_primitives import box_faces


def main():
    folder = ROOT / "work/lamp_props_review"
    folder.mkdir(parents=True, exist_ok=True)
    geometry = []
    for i, variant in enumerate(STREET_VARIANTS+WALL_VARIANTS):
        offset = np.array([(i-2.5)*2, 0 if i < 3 else 2.5, 0])
        for role, face, color, inferred in fixture_geometry(variant):
            geometry.append((role+"_"+str(len(geometry)), (np.asarray(face)+offset).tolist(), color, inferred))
        if i >= 3:
            for face in box_faces([offset[0], 1.65, -.13], [1.6, 3.3, .25]):
                geometry.append(("wall_"+str(len(geometry)), face, [.55, .57, .56], True))
    for face in box_faces([0, -.1, 0], [15, .2, 6]):
        geometry.append(("ground_"+str(len(geometry)), face, [.38, .40, .38], True))
    export_gltf(geometry, folder / "gallery.gltf",
                batch_prefixes={r+"_": r for r in ("metal", "lamp", "wall", "ground")})


if __name__ == "__main__":
    main()
