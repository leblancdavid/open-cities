# Open Corners

An original Godot 4 / GDScript driving prototype and **city-building framework**.
Game code and offline generation tools are reusable; generated cities are
separate, locally selected packages, not bundled into the framework.

Fresh checkouts run a small **synthetic CC0 demo**, not a real location.
This workspace also has a private **Reno** city: 50 buildings, 65 road sections,
a verified ~713 m river-crossing loop and an artist-inferred Masonic façade.
It remains selected locally, but is not tracked by Git.

## Framework direction

The goal is a location-independent map/reconstruction framework, with very few
custom modifications when selecting or expanding a place. New common building
types and props belong in shared registries, generators and placement rules,
not city-specific code. See [agent rules](AGENTS.md) and the
[framework architecture and roadmap](docs/FRAMEWORK_ARCHITECTURE.md).

[Deterministic unattended-generation plan](docs/AUTOMATED_MAP_GENERATION.md):
target workflow, current gaps, optional AI assistance and milestones toward
one-job generation and stable map expansion.

**Continuing development?** Start with the
[generator status and continuation guide](docs/GENERATOR_CONTINUATION.md):
completed work, current limits, verification history and the next concrete tasks.

The first [separate generator CLI](docs/MAP_GENERATOR.md) now supports cached
inputs or explicitly authorized bounded OSM/DEM acquisition, resumable blockout
jobs, deterministic exports and package installation without changing the
selected map. [Expansion preflight and source acquisition](docs/MAP_EXPANSION.md)
freeze parent state and capture inherited OSM/DEM sources for review. Limited
at-grade blockout assembly now produces an expanded candidate with preserved
overlap. Resumable `expand` jobs connect capture, cache export and assembly;
finished-map migration and detailed generation remain unsupported.

The [generic offline pipeline](docs/CITY_PIPELINE.md) now classifies buildings,
selects bounded templates, preserves previous feature choices/reviewed overrides,
and runs eligible shared finish stages. It includes simple house/store shells
and residential/commercial/civic styles. Gas stations, malls and other unsupported
cases enter an explicit review queue; worldwide one-click reconstruction is
still a long-term goal, not a current capability.

## Run (PowerShell, from this folder)

Use Python **3.12 x64** and Godot **4.6.3 Standard**. If the Python launcher
selects 3.14, explicitly use `py -3.12`; install 3.12 first if missing.
No activation or PowerShell execution-policy change is required.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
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
Cities with visual replacements also support **F6** original/detailed and
**F7** street inspection. Gameplay never invokes generation, inference or network.

Choose a city without editing game code:

```powershell
# One launch only; ignores any local saved selection:
& $Godot --path . -- --city=res://examples/demo_city/city.json

# Save a local selection (only if this package is installed):
.\.venv\Scripts\python.exe -m tools.city_package select cities\reno\city.json
```

`cities/`, `city.local.json`, legacy `generated/` and cached `maps/` are ignored.
Existing cached assets were untracked **without deleting local copies**.
The demo under `examples/demo_city/` is the intentional synthetic exception.
[City package format, creation and migration](docs/CITY_PACKAGES.md).
[Mapped traffic controls, lane counts and one-way data](docs/TRAFFIC_MAP_DATA.md).

Play starts maximized with overlays and debug route arrows hidden. **H** toggles
the HUD/credits and route guide; **F11** toggles fullscreen. The 3D view expands
to fill the window at any aspect ratio.
[Shared compact-car visual and checks](docs/VEHICLE_VISUALS.md).
[Varied planter vegetation and gentle wind](docs/LIVING_VEGETATION.md).
[Shadow quality and planned graphics settings menu](docs/GRAPHICS_QUALITY.md).
[Shared surface textures, material gallery and reviewed imagery selections](docs/SURFACE_MATERIALS.md).

**Current local art pass:** five more buildings and First Street sidewalks,
curbs, frontage paving and lane/crosswalk markings, now with tuned daylight,
procedural surface materials and a small street-furniture kit. Normal local play
selects `cities/reno_architecture_completion_v2/`, with map-backed intersection markings,
traffic controls, varied planter trees, flowers and gentle foliage wind;
earlier packages remain fallbacks.
Recent passes add contrasting historic retail, a framed office tower and
paired-window apartments, retaining the newer traffic-signal additions.
[Architectural variety and verification](docs/ARCHITECTURE_VARIETY.md).
The building-life layer adds varied window shades, entrance canopies, door
fittings, small signs and low rooftop equipment across nine buildings.
[Building-life details and checks](docs/BUILDING_LIFE.md).
The grounding pass connects three entrances to their streets and adds low grass,
shrubs, stones and ground-cover strips along eligible riverbanks.
[Entrance grounding and riverfront checks](docs/RIVERFRONT_GROUNDING.md).
Sign lettering and on-screen text now use bundled, open-licensed Barlow fonts.
[Typography and verification](docs/TYPOGRAPHY.md).
The scenery pass adds mapped parks/parking, 22 more trees, gently flowing river
shading and an artist-inferred distant ridge backdrop, retaining the typography.
Five parked compact cars occupy suitable striped lots, and 22 park trees now
have varied silhouettes, palettes and less uniform positions.
Selected storefronts have recessed display vignettes; subtle utility covers,
drain grates, repairs and curb-edge dirt add selective street wear.
Three more plain buildings now have banded commercial, sandstone civic and
olive residential identities, with earlier design reports retained unchanged.
**F6** compares all visuals, **F7** toggles driving / building inspection,
**N** advances to the next preset building camera, and **F9** compares
the latest surface/furniture finish with the previous architecture pass.
[Design pass and reusable tools](docs/CITY_DESIGN.md).
[Surface/furniture finish](docs/CITY_FINISH.md).
[Entrance/storefront variety](docs/CITY_FRONTAGE.md).
[Building identity and roof details](docs/CITY_IDENTITY.md).
[Civic and parking-building contrast](docs/CIVIC_PARKING.md).
[Reusable sidewalks and entrance connections](docs/PEDESTRIAN_CONTINUITY.md).
[Shared architectural glazing](docs/ARCHITECTURAL_GLAZING.md).
[Reusable street-name signs and markers](docs/STREET_WAYFINDING.md).
[Mapped parks/parking, aerial-assisted gap review and scenery previews](docs/CITY_SCENERY.md).
[Mapped-space completion, river shading and distant ridges](docs/LANDSCAPE_PRESENTATION.md).
[Parked cars and varied park-tree placement](docs/SCENERY_OCCUPANCY.md).
[Recessed storefront displays and selective street wear](docs/STREET_LIFE.md).
[Three more route-side buildings and preserved design history](docs/ARCHITECTURE_COMPLETION.md).

## Use a real map area

Use **OpenStreetMap vector data**, not Google Maps images/tiles. The optional
Overpass downloader caches a small area's building footprints and road
centerlines with ODbL attribution. All subsequent generation is offline.

See [docs/MAPS.md](docs/MAPS.md) for bbox download commands, source licensing,
supported GeoJSON, inferred heights/road widths, and the Mapillary enrichment
boundary. Generate into `work/`, then package the output into `cities/<id>/`:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input work\my_source\layout.geojson --manifest work\my_source\manifest.json --output work\my_layout
.\.venv\Scripts\python.exe -m tools.city_package build --input work\my_layout --output cities\my_city --id my_city --name "My City"
.\.venv\Scripts\python.exe -m tools.city_package select cities\my_city\city.json
& $Godot --headless --editor --path . --import
& $Godot --path .
```

## Earlier Reno experiments

The following research notes record local milestones. Old `generated/` and
`maps/` paths refer to preserved local caches, not files required by a fresh
checkout. The current Reno package and source snapshots live in `cities/reno/`.
**Authenticated Mapillary metadata discovery succeeded:** 2,000 nearby image
records were returned (the result cap, so coverage is partial). A bounded
local-review downloader is implemented; façade fusion is not.
The active snapshot is `maps/reno_river_route/`; the older
`maps/reno_first_block/` is retained. Mapped river boundaries cut holes in terrain
and collision, with approximate bridge decks, ramps and rails. Only the marked
loop is fully driving-tested; other roads may still be disconnected. Bridge/water
elevations and flat banks are **inferred**, not surveyed.

## Discover Mapillary imagery candidates

```powershell
.\.venv\Scripts\python.exe -m tools.mapillary_discover --plan --output work\mapillary_plan
```

This plans a metadata query near 28 Reno loop buildings, without contacting
Mapillary or changing the game. To make the live query, obtain a client token
from Mapillary's developer dashboard and follow the secure PowerShell prompt
and commands in [docs/MAPILLARY.md](docs/MAPILLARY.md). **Do not paste tokens into
chat or Git.** The adapter uses an environment variable and header authentication.
Candidate review groups are metadata heuristics, not proof of visibility or
permission to process photos. No new dependencies are needed.

The first live shortlist is **Reno Masonic Lodge #13, 40 West 1st Street**:
eight frames reported as perspective from March 2022. Download and visual review
found **strong lens distortion, cropped rooflines and insufficient corner
coverage**; this set is **not approved for reconstruction**. Selected group:
`work/mapillary_reno/first_building_review.md` (and matching JSON).
[Live result](docs/mapillary_live_discovery_result.json).
Local credited contact sheet: `work/mapillary_lodge_review/contact_sheet.jpg`.
The raw images were rejected for direct corner reconstruction.

An offline **three-frame undistortion test** now visibly improves curvature.
A single-curb straightness check improved from 8.96 px to 2.99 px RMS; this is
not full calibration or recovered corner coverage.
[Results and commands](docs/UNDISTORTION.md).
Local comparison: `work/mapillary_lodge_undistort/comparison_sheet.jpg`.

**A real-image DA3 depth trial has now run offline** on two corrected views.
The selected walls are internally consistent, but camera focal estimates differ
24–36% from metadata-derived values; scale/poses are not independently calibrated.
No mesh or playable-map changes were made.
[Results and reproduction](docs/FACADE_DEPTH.md).
Local preview: `work/mapillary_lodge_depth_trial_verified/depth_review.jpg`.

An independent **feature/pose check** found too few matches in that depth pair,
but **90 matches** in a closer pair from the same local images. A tentative
metadata-camera pose explains **20/22 held-out matches**; alternate focal values
also fit, so calibration/scale remain unresolved.
[Geometry checks](docs/FEATURE_POSE.md).
Local preview: `work/mapillary_lodge_pose_adjacent_verified/feature_matches.jpg`.

The subsequent **pose-conditioned comparison** is complete, with an explicit
camera-override control. Most improvement comes from imposing cameras;
conditioning adds no clear benefit. Held-out model-depth reprojection remains
about **10–11 px**, so direct depth-mesh export remains unsuitable.
[Controlled comparison](docs/CONDITIONED_DEPTH.md). The playable map is unchanged.

## Current direction: close-enough, clean architecture

An isolated **OSM-based, photo-guided procedural preview** now prioritizes clean
continuous walls and high-level details over pixel-perfect reconstruction.
It has aligned windows/doors, pilasters, sign bands and a continuous cornice:
**18,278 triangles, one closed shell**, no open edges or loose fragments.
Upper/unseen details are artist-inferred; this is not an AI reconstruction.

Preview: `work/regularized_masonic_preview_final/street.png` and `overview.png`.
[Generation, controls and quality checks](docs/REGULARIZED_BUILDING.md).
**Now integrated into the normal game**, following user review of the private
candidate. Restart the game normally to load the Masonic Building replacement.
Original collision and all other buildings are preserved. The active scene
passed the full ~713 m route test with baseline-matching results.
**F6** compares original/replacement visuals; **F7** opens a street inspection.
[Integration details and comparisons](docs/BUILDING_CANDIDATE.md).
Original blockout fallback: `game/baseline.tscn`.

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
test and a separate two-view **real-image depth feasibility trial**. The game map
still uses OSM and procedural geometry, not those predictions.

```powershell
.\.venv\Scripts\python.exe -m pip install torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install -r requirements-inference.txt
git clone https://github.com/ByteDance-Seed/Depth-Anything-3.git third_party\Depth-Anything-3
git -C third_party\Depth-Anything-3 checkout 3d835ec1a5802d64a8b8b15f817a1ab54809bfe4
.\.venv\Scripts\python.exe -m pip install --no-deps -e third_party\Depth-Anything-3
.\.venv\Scripts\python.exe -m tools.model_smoke --allow-download
.\.venv\Scripts\python.exe -m tools.reconstruct --input data\my_corner --mode da3 --output work\my_corner_export
.\.venv\Scripts\python.exe -m tools.city_package build --input work\my_corner_export --output cities\my_corner --id my_corner --name "My Corner"
.\.venv\Scripts\python.exe -m tools.city_package select cities\my_corner\city.json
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
& $Godot --headless --fixed-fps 60 --path . --script res://tests/godot_map_smoke.gd -- --city=res://examples/demo_city/city.json
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://examples/demo_city/city.json
```

For bounded process-parallel Python regression, focused suite selection and
per-test timing reports, see [docs/TESTING.md](docs/TESTING.md).

Optional **local Reno** regression (not a fresh-checkout prerequisite):

```powershell
& $Godot --headless --fixed-fps 60 --path . --script res://tests/godot_route_smoke.gd -- --city=res://cities/reno/city.json
```

The route check drives the entire loop with actual steering/throttle and tests
water reset/rail impact. New results stay inside the ignored city package's
`verification/`. Optional Reno Python tests explicitly skip when it is absent.
The original photo-geometry fixture can also be packaged:

```powershell
.\.venv\Scripts\python.exe -m tools.make_fixture --output work\fixture
.\.venv\Scripts\python.exe -m tools.reconstruct --input work\fixture --mode fixture --output work\corner_fixture_export
.\.venv\Scripts\python.exe -m tools.city_package build --input work\corner_fixture_export --output cities\corner_fixture --id corner_fixture --name "Synthetic corner"
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_smoke.gd -- --city=res://cities/corner_fixture/city.json
```

Testing another city through `--city` never changes the saved local selection.
See [actual verification results and outstanding checks](docs/VERIFICATION.md).

## Layout and scope

* `tools/`: capture preparation, DA3 adapter, analytic fixture, masked shared-world
  backprojection, measured scaling, RANSAC ground/façade fitting and glTF export.
* `config/corner.json`: editable photo resolution, confidence and plane fitting.
* `config/map.json`: editable footprint height, road width and map extent defaults.
* `config/reno_route.json`: historical example of route anchors and tolerances.
* `examples/demo_city/`: tiny synthetic runtime package, intentionally tracked.
* `cities/<id>/`: ignored user-built map, meshes, provenance and visual overrides.
* `city.local.json`: ignored local city selection; CLI overrides it for one run.
* `work/`: ignored generation intermediates, experiments, screenshots and caches.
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
