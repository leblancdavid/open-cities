"""Offline river shoreline lookup and opt-in distant landscape presentation."""
import argparse
import copy
from pathlib import Path
import shutil

import numpy as np
from PIL import Image
from shapely import distance, points
from shapely.geometry import Polygon
from shapely.ops import unary_union

from tools.city_package import asset_path, digest, validate
from tools.reconstruct import read_json, write_json


def shoreline_image(data, size=256):
    """Distance to mapped water boundary, in metres / 12, sampled at texel centres."""
    faces = data.get("water", {}).get("triangles", [])
    if not faces:
        raise ValueError("Atmosphere requires mapped water.")
    water = unary_union([Polygon(np.asarray(face)[:, [0, 2]]) for face in faces])
    x0, z0, x1, z1 = water.bounds
    if not water.is_valid or water.area <= 0 or not 32 <= size <= 1024:
        raise ValueError("Invalid water extent or shoreline texture size.")
    x = x0+(np.arange(size)+.5)*(x1-x0)/size
    z = z0+(np.arange(size)+.5)*(z1-z0)/size
    xx, zz = np.meshgrid(x, z)
    values = distance(points(xx, zz), water.boundary)
    image = Image.fromarray(np.rint(np.clip(values/12, 0, 1)*255).astype("uint8"))
    return image, [x0, z0, x1-x0, z1-z0]


def presentation_report(source_hash, backdrop):
    return dict(kind="INFERRED_LANDSCAPE_PRESENTATION", source_city_sha256=source_hash,
                collision_changed=False, source_map_changed=False, network_used=False,
                shoreline_basis="Distance to existing mapped water boundary, not bathymetry.",
                backdrop=("Artist-inferred Great Basin ridges: higher west, lower east; not surveyed."
                          if backdrop == "basin" else "Existing city sky retained; no regional ridge assumptions."),
                water="Visual-only flow and ripples; no displacement, transparency or screen-space effects.")


def build(city_path, output, backdrop="basin"):
    city_path, output = Path(city_path), Path(output)
    city = validate(city_path)
    if backdrop not in ("none", "basin"):
        raise ValueError("Unsupported backdrop policy.")
    source = city_path.resolve().parent
    if output.exists() or output.resolve().is_relative_to(source) or source.is_relative_to(output.resolve()):
        raise ValueError("Atmosphere output must be new and separate.")
    if not city.get("presentation") and backdrop != "none":
        raise ValueError("Atmosphere requires an existing daytime presentation profile.")
    profile = (read_json(asset_path(city_path, city["presentation"]))
               if city.get("presentation") else dict(schema_version=1))
    if "landscape" in profile:
        raise ValueError("Landscape presentation already applied.")
    image, bounds = shoreline_image(read_json(asset_path(city_path, city["map"])))
    output.mkdir(parents=True)
    for relative in city["files"]:
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset_path(city_path, relative), target)
    folder = output / "atmosphere"
    folder.mkdir()
    image.save(folder / "shoreline.png")
    profile["landscape"] = dict(schema_version=1, shoreline="atmosphere/shoreline.png",
                               water_bounds=bounds, backdrop=backdrop)
    write_json(folder / "presentation.json", profile)
    report = presentation_report(digest(city_path), backdrop)
    write_json(folder / "report.json", report)
    (folder / "ATTRIBUTION.md").write_text(
        "# Landscape presentation\n\nOriginal procedural river shading"+
        (", sky and inferred ridge silhouettes.\n" if backdrop == "basin" else "; no regional backdrop.\n")+
        "Shoreline follows inherited mapped water; inherited OSM attribution still applies.\n"
        "No elevation data, photographs, downloaded art or verified water depths.\n", encoding="utf-8")
    city = copy.deepcopy(city)
    for path in folder.iterdir():
        city["files"]["atmosphere/"+path.name] = digest(path)
    city["presentation"] = "atmosphere/presentation.json"
    city["name"] += " / river & distant ridges" if backdrop == "basin" else " / river surface"
    city["credits"] += ("\nOriginal inferred landscape and river presentation; not surveyed terrain."
                        if backdrop == "basin" else "\nOriginal inferred river shading; existing sky retained.")
    write_json(output / "city.json", city)
    validate(output / "city.json")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--backdrop", choices=["none", "basin"], default="basin")
    args = parser.parse_args()
    build(args.city, args.output, args.backdrop)
    print(f"Landscape preview: {args.output / 'city.json'}; collision unchanged.")


if __name__ == "__main__":
    main()
