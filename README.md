# Open Corners

An original Godot 4 / GDScript driving prototype with map-first block generation
and a separate offline photo reconstruction pipeline. **The included map is now
a real OpenStreetMap blockout of Reno, centered on 39.525849, -119.812979**:
50 buildings, 65 road sections and a **~713 m verified river-crossing loop**.
It is not an AI/photo reconstruction.
Heights, roof shapes, terrain and colors are approximate/inferred.
No Mapillary imagery has been fetched.

## Run the Reno map (PowerShell, from this folder)

Use Python **3.12 x64** and Godot **4.6.3 Standard**. If the Python launcher
selects 3.14, explicitly use `py -3.12`; install 3.12 first if missing.
No activation or PowerShell execution-policy change is required.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tools.map_layout --input maps\reno_river_route\layout.geojson --manifest maps\reno_river_route\manifest.json --route config\reno_route.json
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

**W/S** drive/reverse · **A/D** steer · **R** reset · **Tab** top-down map.
This is arcade bicycle steering, not a wheel/suspension simulation.
Follow the **amber arrows**: First → Sierra bridge → Court → Virginia bridge →
First. Bridge rails block the car; falling into the river resets it.
Regenerate `generated/corner.gltf` + `generated/map.json`, reimport, and restart
the scene; no gameplay edits required. The bundled generated scene runs even
without Python. Gameplay never invokes inference or the network.

## Use a real map area

Use **OpenStreetMap vector data**, not Google Maps images/tiles. The optional
Overpass downloader caches a small area's building footprints and road
centerlines with ODbL attribution. All subsequent generation is offline.

See [docs/MAPS.md](docs/MAPS.md) for bbox download commands, source licensing,
supported GeoJSON, inferred heights/road widths, and the Mapillary enrichment
boundary. The generator exports stable building IDs, geographic bounds and empty
imagery-candidate lists in `generated/enrichment_targets.json`. **Mapillary
discovery, download, license approval and façade fusion are not implemented yet.**
The active snapshot is `maps/reno_river_route/`; the older
`maps/reno_first_block/` is retained. Mapped river boundaries cut holes in terrain
and collision, with approximate bridge decks, ramps and rails. Only the marked
loop is fully driving-tested; other roads may still be disconnected. Bridge/water
elevations and flat banks are **inferred**, not surveyed.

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
test; the game map uses OSM and procedural geometry, not that model.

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
& $Godot --headless --path . --script res://tests/godot_layout_smoke.gd
& $Godot --headless --fixed-fps 60 --path . --script res://tests/godot_route_smoke.gd
```

The route check drives the entire marked loop with actual steering/throttle
(no position writes during the loop), then tests water reset and rail impact.
Measured results and asset hashes: `docs/route_smoke_result.json`.
The synthetic map fixture remains available for intersection/concavity checks:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input examples\map_fixture\layout.geojson --manifest examples\map_fixture\manifest.json
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_map_smoke.gd
```

The original photo-geometry fixture also remains available:

```powershell
.\.venv\Scripts\python.exe -m tools.make_fixture --output work\fixture
.\.venv\Scripts\python.exe -m tools.reconstruct --input work\fixture --mode fixture
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_smoke.gd
```

Rerun the first regeneration command with `maps\reno_river_route` and `--route`
to restore the active Reno scene.
See [actual verification results and outstanding checks](docs/VERIFICATION.md).

## Layout and scope

* `tools/`: capture preparation, DA3 adapter, analytic fixture, masked shared-world
  backprojection, measured scaling, RANSAC ground/façade fitting and glTF export.
* `config/corner.json`: editable photo resolution, confidence and plane fitting.
* `config/map.json`: editable footprint height, road width and map extent defaults.
* `config/reno_route.json`: loop anchors, smoothing and verification tolerances.
* `maps/reno_river_route/`: current river/bridge OSM input snapshot (ODbL-1.0).
* `maps/reno_first_block/`: real OSM input snapshot and license (ODbL-1.0).
* `generated/`: flat-color glTF, map/quality report, verbatim source manifest,
  source hashes; map mode also retains the source layout and enrichment targets.
* `game/`: map-independent car, road/building collision, chase/overview cameras.

Visible wall colors are robust medians across masked views. Unseen back walls,
flat roof, wall gap fill, road extent and solid building volume are **inferred**,
not measured. Weak planes are flagged; invalid geometry fails explicitly.
Without a scale reference the scene's metric scale is explicitly unresolved.
Manual masks are required; automatic segmentation and real-capture accuracy
are not yet validated. No city streaming, traffic, NPCs, interiors or missions.

Original code: MIT. Synthetic map and photo fixtures: CC0-1.0.
OSM data: ODbL-1.0 with attribution. Input imagery and third-party model/source
retain their own licenses; the source-code license does not override data licenses.
