# Open Corners

An original Godot 4 / GDScript driving prototype and offline Python reconstruction
pipeline. **The included map is a synthetic geometry fixture, not an AI
reconstruction of a real location.** No rights-cleared source photos were present.

## Run the playable fixture (PowerShell, from this folder)

Use Python **3.12 x64** and Godot **4.6.3 Standard**. If the Python launcher
selects 3.14, explicitly use `py -3.12`; install 3.12 first if missing.
No activation or PowerShell execution-policy change is required.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tools.make_fixture --output work\fixture
.\.venv\Scripts\python.exe -m tools.reconstruct --input work\fixture --mode fixture
```

Use your installed Godot console executable, or download the local version:

```powershell
New-Item -ItemType Directory -Force .tools | Out-Null
Invoke-WebRequest "https://github.com/godotengine/godot/releases/download/4.6.3-stable/Godot_v4.6.3-stable_win64.exe.zip" -OutFile .tools\godot-4.6.3.zip
Expand-Archive .tools\godot-4.6.3.zip .tools\godot-4.6.3 -Force
$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path . --import
& $Godot --path .
```

**W/S** drive/reverse · **A/D** steer · **R** reset · **Tab** overview.
This is arcade bicycle steering, not a wheel/suspension simulation.
Regenerate `generated/corner.gltf` + `generated/map.json`, reimport, and restart
the scene; no gameplay edits required. The bundled generated fixture runs even
without Python. Gameplay never invokes inference or the network.

## First real image-to-mesh run

Read [capture and mask guidance](docs/INPUT.md) before capturing 6–10 overlapping
photos of one corner, its two façades, ground and roofline. Only use your own
or permission-cleared imagery. No Google Street View. No API credentials needed.

```powershell
.\.venv\Scripts\python.exe -m tools.prepare_capture data\my_corner --contributor "Your name" --license "Your permission/license terms"
```

Paint the generated grayscale masks with exact values **0 exclude / 1 ground /
2 façade A / 3 façade B**. Confirm permission flags in `manifest.json`; add your
measured distance and pixel endpoints using [the example](examples/manifest.json).
Initial inference supports equal-sized, orientation-baked images only.

### Optional DA3 runtime installation

Requires several GB of disk/download space and a compatible NVIDIA GPU/driver.
The tested target machine has an RTX 4070 12 GB. Start with a small batch.
These commands intentionally bypass upstream's full app/3DGS dependency set.
The pretrained model and adapter passed a four-view **synthetic-input** GPU smoke
test; the included game map still comes from analytic geometry, not that model.

```powershell
.\.venv\Scripts\python.exe -m pip install torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install -r requirements-inference.txt
git clone https://github.com/ByteDance-Seed/Depth-Anything-3.git third_party\Depth-Anything-3
git -C third_party\Depth-Anything-3 checkout 3d835ec1a5802d64a8b8b15f817a1ab54809bfe4
.\.venv\Scripts\python.exe -m pip install --no-deps -e third_party\Depth-Anything-3
.\.venv\Scripts\python.exe -m tools.model_smoke --allow-download
.\.venv\Scripts\python.exe -m tools.reconstruct --input data\my_corner --mode da3
& $Godot --headless --editor --path . --import
& $Godot --path .
```

Skip `git clone` if the checkout already exists. The smoke command downloads the
pinned checkpoint and runs it on **synthetic** images to test the runtime, not to
reconstruct a location. Subsequent generation is offline by default.
Alternatively opt into the first download on reconstruction with `--allow-download`.

Chosen checkpoint: **Depth Anything 3 `DA3-SMALL`**, Apache-2.0, relative multi-view
depth and pose estimation. Larger noncommercial checkpoints are not substituted.
See [model/license/Windows evaluation](docs/MODEL.md).

## Verify

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_smoke.gd
```

The Godot smoke check is **fixture-specific**; regenerate the default fixture
before running it after a real capture. It drives the actual car controls around
the corner and into a building using Godot physics.
See [actual verification results and outstanding checks](docs/VERIFICATION.md).

## Layout and scope

* `tools/`: capture preparation, DA3 adapter, analytic fixture, masked shared-world
  backprojection, measured scaling, RANSAC ground/façade fitting and glTF export.
* `config/corner.json`: editable resolution, confidence, fitting and extent knobs.
* `generated/`: self-contained flat-color glTF (12 triangles), map/quality report,
  verbatim source manifest and SHA-256 source hashes.
* `game/`: map-independent car, road/building collision, chase/overview cameras.

Visible wall colors are robust medians across masked views. Unseen back walls,
flat roof, wall gap fill, road extent and solid building volume are **inferred**,
not measured. Weak planes are flagged; invalid geometry fails explicitly.
Without a scale reference the scene's metric scale is explicitly unresolved.
Manual masks are required; automatic segmentation and real-capture accuracy
are not yet validated. No city streaming, traffic, NPCs, interiors or missions.

Original code: MIT. Analytic fixture imagery: CC0-1.0. Input imagery and
third-party model/source retain their own licenses.
