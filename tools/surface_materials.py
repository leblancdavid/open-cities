"""Bake original seamless, packed detail maps. No imagery or runtime generation."""
import argparse
import hashlib
from pathlib import Path
import re

import numpy as np
from PIL import Image

from tools.reconstruct import ROOT, read_json, write_json

CATALOG = ROOT / "config/surface_materials.json"
ASSETS = ROOT / "assets/materials/surfaces"
PATTERNS = {"grain", "aggregate", "brushed", "boards", "mottled", "brick",
            "brick_long", "block", "stone", "woodgrain", "corrugated", "panels", "shingles", "grass",
             "bark", "bark_fissured", "leaf", "weave", "paper", "rubber", "prism", "meadow", "earth"}
STANDARD_TEXTURES = ("vehicle_paint", "glass_clean", "plastic_molded", "rubber_fine",
                     "metal_brushed", "lamp_prismatic")


def catalog():
    data = read_json(CATALOG)
    if data.get("schema_version") != 1 or data.get("revision") != 1:
        raise ValueError("Unsupported surface catalog.")
    for name, spec in data["materials"].items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name) or spec["pattern"] not in PATTERNS:
            raise ValueError("Invalid surface material.")
        for key, lo, hi in (("tile_m", .25, 8), ("grain", 0, 1), ("relief_m", 0, .015),
                            ("roughness", .3, 1), ("chroma", 0, .06)):
            value = spec[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
                raise ValueError("Invalid material parameter: "+key)
        if spec.get("shader", "surface") not in ("surface", "ground"):
            raise ValueError("Unknown shared material shader.")
        if "base_color" in spec and (not isinstance(spec["base_color"], list) or len(spec["base_color"]) != 3
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1
                       for v in spec["base_color"])):
            raise ValueError("Invalid material art-profile color.")
    return data


def validate_selection(value):
    """Small data-only contract shared by offline tool and package validator."""
    ids = catalog()["materials"]
    if not isinstance(value, dict) or not 1 <= len(value) <= 32:
        raise ValueError("Invalid surface material selection.")
    for name, spec in value.items():
        if not isinstance(name, str) or not 1 <= len(name) <= 64:
            raise ValueError("Invalid surface material name.")
        if (not isinstance(spec, dict) or set(spec) != {"material", "strength"} or
                not isinstance(spec["material"], str) or spec["material"] not in ids or
                isinstance(spec["strength"], bool) or not isinstance(spec["strength"], (int, float)) or
                not 0 < spec["strength"] <= 1):
            raise ValueError("Invalid surface material specification.")
    return value


def periodic_noise(rng, size, cells):
    """Periodic smooth value noise; sampling wraps, including interpolation taps."""
    grid = rng.uniform(-1, 1, (cells, cells))
    t = np.arange(size)*cells/size
    i = np.floor(t).astype(int)
    f = t-i
    f = f*f*(3-2*f)
    a = grid[i[:, None], i[None, :]]
    b = grid[i[:, None], (i[None, :]+1) % cells]
    c = grid[(i[:, None]+1) % cells, i[None, :]]
    d = grid[(i[:, None]+1) % cells, (i[None, :]+1) % cells]
    return (a*(1-f)[None, :]+b*f[None, :])*(1-f)[:, None]+(c*(1-f)[None, :]+d*f[None, :])*f[:, None]


def bake(spec, size=512):
    """R luminance, G warm/cool, B height, A roughness; all LINEAR data."""
    rng = np.random.default_rng(spec["seed"])
    y, x = np.mgrid[:size, :size]/size
    broad = periodic_noise(rng, size, 4)
    medium = periodic_noise(rng, size, 32)
    fine = periodic_noise(rng, size, 128)
    height = .5+.18*medium+.12*fine
    tone = .10*broad+.12*fine
    chroma = broad*.45
    pattern = spec["pattern"]
    if pattern == "aggregate":
        # Rounded mineral grains, unlike the fine pores in plaster/asphalt.
        stones = periodic_noise(rng, size, 64)
        height = .5+.30*np.tanh(stones*3)+fine*.07
        tone += .20*stones
        chroma += stones*.3
    elif pattern in {"brick", "brick_long", "block", "stone", "shingles", "panels"}:
        cols, rows = {"brick": (4, 12), "brick_long": (3, 16), "block": (4, 8),
                      "stone": (4, 6), "shingles": (8, 10), "panels": (2, 2)}[pattern]
        row = np.floor(y*rows).astype(int)
        u = x*cols+(row % 2)*(.5 if pattern != "panels" else 0)
        col = np.floor(u).astype(int) % cols
        fx, fy = u % 1, y*rows % 1
        edge = np.minimum(np.minimum(fx, 1-fx)/cols, np.minimum(fy, 1-fy)/rows)
        joint = np.clip((.006-edge)*size/2, 0, 1)
        blocks = rng.uniform(-1, 1, (rows, cols))[row, col]
        height = (.58+.10*medium+.07*fine)*(1-joint)+.10*joint
        tone = (tone+blocks*.18)*(1-joint)-joint*.25
        chroma = (chroma+blocks*.25)*(1-joint)
    elif pattern in {"boards", "woodgrain", "brushed"}:
        streak = np.sin(x*2*np.pi*3+np.sin(y*2*np.pi*32)*.4)
        streak += .4*np.sin(y*2*np.pi*96+x*2*np.pi*2)
        height = .5+streak*.12+fine*.05
        tone += streak*.08
        if pattern == "boards":
            joint = np.clip((.006-np.minimum(y*8 % 1, 1-y*8 % 1)/8)*size/2, 0, 1)
            height -= joint*.35
            tone -= joint*.3
    elif pattern == "corrugated":
        ridge = np.cos(x*2*np.pi*12)
        height = .5+ridge*.4+fine*.02
        tone += ridge*.04
    elif pattern == "mottled":
        tone += broad*.18+medium*.1
        height = .5+medium*.22+fine*.12
    elif pattern == "grass":
        blades = np.sin(y*2*np.pi*100+x*2*np.pi*8)*medium
        tone += broad*.2+blades*.08
        height = .5+blades*.16+fine*.08
    elif pattern == "bark":
        ridge = np.sin(x*2*np.pi*18+np.sin(y*2*np.pi*3)*.7)
        height = .5+ridge*.24+medium*.1
        tone += ridge*.15
    elif pattern == "bark_fissured":
        # Irregular longitudinal plates, branching fissures and fine fractures.
        # Periodic source noise keeps every packed map seamless.
        warped = x+.012*periodic_noise(rng, size, 8)+.005*medium
        grain = np.sin(warped*2*np.pi*23+np.sin(y*2*np.pi*5)*.65)
        fissure = np.maximum(0, .22-np.abs(grain))/.22
        cross_break = np.maximum(0, .13-np.abs(np.sin(y*2*np.pi*17+medium*3)))/.13
        cross_break *= np.clip(medium+.45, 0, 1)
        height = .54+medium*.15+fine*.07-fissure*.27-cross_break*.15
        tone += broad*.08+medium*.10-fissure*.19-cross_break*.10
    elif pattern == "leaf":
        veins = np.cos((x+y)*2*np.pi*16)*np.cos((x-y)*2*np.pi*16)
        height = .5+veins*.12+fine*.06
        tone += broad*.12+veins*.05
    elif pattern == "weave":
        weave = np.sin(x*2*np.pi*100)*np.sin(y*2*np.pi*100)
        height = .5+weave*.22
        tone += weave*.08
    elif pattern == "paper":
        fibers = np.sin(y*2*np.pi*100+x*2*np.pi*3)*medium
        height = .5+fibers*.12+fine*.05
        tone += fibers*.05
    elif pattern == "rubber":
        height = .5+fine*.25+medium*.06
        tone += medium*.03
    elif pattern == "prism":
        ridge = np.cos(x*2*np.pi*24)*np.cos(y*2*np.pi*24)
        height = .5+ridge*.25
        tone += ridge*.04
    elif pattern in ("meadow", "earth"):
        # Small irregular clusters, not repeating sinusoidal rows or large blobs.
        micro = periodic_noise(rng, size, 192)
        tone = broad*.018+medium*.035+fine*.09+micro*.035
        chroma = medium*.15+fine*.12
        height = .5+fine*.14+micro*.10
        if pattern == "meadow":
            blades = np.sin(x*2*np.pi*181+y*2*np.pi*67)*micro
            height += blades*.06
            tone += blades*.015
    grain = spec["grain"]
    channels = [.5+tone*grain, .5+chroma, height,
                np.full_like(x, spec["roughness"])+medium*.06+fine*.025]
    return np.rint(np.clip(np.stack(channels, axis=-1), 0, 1)*255).astype(np.uint8)


def save_texture(path, pixels, normal=False):
    Image.fromarray(pixels).save(path, optimize=True)
    import_path = path.with_suffix(".png.import")
    settings = import_path.read_text(encoding="utf-8") if import_path.exists() else (
        '[remap]\nimporter="texture"\ntype="CompressedTexture2D"\n\n[params]\n')
    for key, value in {"compress/mode": "0", "mipmaps/generate": "true",
                       "compress/normal_map": "1" if normal else "0",
                       "process/fix_alpha_border": "false", "detect_3d/compress_to": "0"}.items():
        line = key+"="+value
        settings = re.sub(r"^"+re.escape(key)+r"=.*$", line, settings, flags=re.M) if re.search(
            r"^"+re.escape(key)+r"=", settings, re.M) else settings+line+"\n"
    import_path.write_text(settings, encoding="utf-8")


def build(output=ASSETS, size=512):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    records = {}
    for name, spec in catalog()["materials"].items():
        path = output / (name+".png")
        pixels = bake(spec, size)
        save_texture(path, pixels)
        records[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        # Controller-owned StandardMaterial3D must remain standard (signals,
        # brake lights, offline car exporter). Bake their maps OFFLINE too.
        if name in STANDARD_TEXTURES:
            data = pixels.astype(float)/255
            luminance = .98+(data[:, :, 0]-.5)*.15
            warm = (data[:, :, 1]-.5)*spec["chroma"]*.25
            color = np.stack([luminance+warm, luminance, luminance-warm], axis=-1)
            height = data[:, :, 2]*spec["relief_m"]
            dx = (np.roll(height, -1, 1)-np.roll(height, 1, 1))*size/(2*spec["tile_m"])
            dy = (np.roll(height, -1, 0)-np.roll(height, 1, 0))*size/(2*spec["tile_m"])
            normal = np.stack([-dx, dy, np.ones_like(dx)], axis=-1)
            normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
            for suffix, array in (("color", color), ("normal", normal*.5+.5)):
                target = output / (name+"_"+suffix+".png")
                save_texture(target, np.rint(np.clip(array, 0, 1)*255).astype(np.uint8), suffix == "normal")
                records[target.name] = hashlib.sha256(target.read_bytes()).hexdigest()
    write_json(output / "manifest.json", dict(schema_version=1, generator_revision=2,
               size=size, channels="R luminance, G chroma, B height, A roughness (linear)",
               files=records))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ASSETS)
    args = parser.parse_args()
    print(f"Baked {len(build(args.output))} shared surface maps.")


if __name__ == "__main__":
    main()
