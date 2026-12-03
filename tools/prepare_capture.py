"""Create an editable manifest and blank index masks without modifying photos."""
import argparse
from pathlib import Path

from PIL import Image

from tools.reconstruct import write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--contributor", required=True)
    parser.add_argument("--license", required=True)
    args = parser.parse_args()
    folder = args.folder
    if (folder / "manifest.json").exists():
        raise SystemExit("Manifest exists; refusing to overwrite capture metadata.")
    files = sorted(p for p in folder.iterdir()
                   if p.suffix.lower() in (".jpg", ".jpeg", ".png")
                   and not p.stem.endswith("_mask"))
    if len(files) < 2:
        raise SystemExit("Capture folder needs at least two overlapping images.")
    views = []
    for i, path in enumerate(files):
        with Image.open(path) as image:
            size = image.size
        mask = path.with_name(path.stem + "_mask.png")
        if mask.exists():
            raise SystemExit(f"Mask exists: {mask}; refusing to overwrite.")
        Image.new("L", size, 0).save(mask)
        views.append(dict(id=f"view_{i+1:02}", file=path.name, mask=mask.name,
                          image_size=list(size), contributor=args.contributor,
                          license=args.license, permission_to_process=False))
    write_json(folder / "manifest.json", dict(
        schema_version=1, source_type="local_permission",
        description="Confirm permission_to_process individually before reconstruction.",
        images=views))
    print("Created blank masks and manifest. Paint masks, confirm rights, add measured scale reference.")


if __name__ == "__main__":
    main()
