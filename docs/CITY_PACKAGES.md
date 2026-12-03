# Separate city content from the framework

**Latest local design:** `cities/reno_finish_v2/` is now selected, adding a
[material/lighting/furniture finish](CITY_FINISH.md) to the earlier five-façade/
First Street pass. Earlier packages remain intact. See [CITY_DESIGN.md](CITY_DESIGN.md)
for the architecture tool, local plan and F8 inspection cycling.

## What changed

The default game now loads a **city package**, not Reno-specific filenames.

```text
game/                         reusable gameplay + package/override loader
tools/                        offline import, generation and packaging
config/                       generation profiles and example recipes
examples/demo_city/           small synthetic CC0 package, intentionally tracked
cities/                       ignored user content
  reno/
    city.json                 portable manifest
    map.json                  base collision, spawn, roads and geographic frame
    corner.gltf               base visuals
    buildings/0/              approved visual asset, provenance and attribution
    sources/                  geographic source snapshots, licenses and recipes
    verification/             local test records
    ATTRIBUTION.md            combined credits and rights limitations
city.local.json               ignored local selection
```

The game never runs Python, generation, inference or downloads. A new city does
not require a new game subclass. Visual overrides are manifest entries; they
hide exactly named original meshes, apply a translation in the map's coordinate
frame, and leave original map collision unchanged. F6 compares all replacements;
F7 uses the first supplied street inspection camera. The baseline scene loads
the selected city's original visuals without overrides.

### Local Reno migration

`cities/reno/` preserves **byte-identical** base map, city glTF and approved
building glTF. Source snapshots, attribution, historical approval gates and
previous checks were copied too. The later local integration approval remains
separate from earlier preview restrictions. No distribution rights were granted.

`city.local.json` still selects Reno in this workspace, so normal play is
unchanged. On a fresh checkout, the absent local selection selects the synthetic
demo instead. A missing/invalid **explicitly selected** city produces an error,
not a silent fallback to an unrelated city.

Old `generated/` and `maps/` contents remain on disk as ignored compatibility
caches. Previously tracked files there were removed from the Git **index only**;
there was no local asset deletion. This does not erase previous Git history.
Historical nonpixel verification reports in `docs/` remain records of their
original milestones, not assertions that current framework files match old hashes.

## Build your own city

Python 3.12, dependencies in `requirements.txt`; Godot 4.6.3.
Use permitted geographic input (e.g. OSM with its attribution), not Google
Maps/Street View screenshots. Input manifest format: [MAPS.md](MAPS.md).

```powershell
# Offline layout export; never replaces the selected city:
.\.venv\Scripts\python.exe -m tools.map_layout `
  --input work\my_source\layout.geojson `
  --manifest work\my_source\manifest.json `
  --output work\my_layout

# Assemble a self-contained package; refuses nonempty destinations:
.\.venv\Scripts\python.exe -m tools.city_package build `
  --input work\my_layout --output cities\my_city --id my_city --name "My City"

.\.venv\Scripts\python.exe -m tools.city_package validate cities\my_city\city.json
.\.venv\Scripts\python.exe -m tools.city_package select cities\my_city\city.json

$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path . --import
& $Godot --path .
```

The packaging tool does not fetch anything. For route generation, add `--route`
with your city's own route recipe to `tools.map_layout`. Generators now default
to ignored `work/layout` and `work/reconstruction`, not the active game files.
Mapillary/regularized-preview CLI defaults read the locally selected package;
explicit `--map`/`--targets` options remain available.

To reproduce Reno's base layout locally, its sources and route recipe are in
`cities/reno/sources/reno_river_route/` and
`cities/reno/sources/reno_route.json`. Generate/package into a **new** directory
to preserve the approved city and building override.

Switch temporarily without editing or saving anything:

```powershell
& $Godot --path . -- --city=res://examples/demo_city/city.json
& $Godot --path . -- --city=res://cities/my_city/city.json
```

Selection priority: command-line `--city` > `city.local.json` > synthetic demo.
Stop/restart the scene after changing selection/assets; there is no hot reload UI.
To share a city, copy its directory into the recipient's `cities/`, import in
Godot, then select it. Confirm all source licenses/permissions separately.
Do **not** put `.gdignore` in `cities/`: Godot must import the assets even though
Git ignores them.

## Version 1 package contract

Manifest is UTF-8 JSON. Editor schema: [city.schema.json](../schemas/city.schema.json).
The Python/runtime validators also check files and hashes. Required:

* `schema_version: 1`, stable `id`, display `name`.
* `units: "meters"`, `up: "+Y"`, `forward: "-Z"`.
* `map`, `scene`, `attribution`: paths **relative to the manifest**.
* `files`: relative path → SHA-256 of every runtime asset and credits file.
* `visual_overrides`: array, empty for simple map packages.

Example shape:

```json
{
  "schema_version": 1,
  "id": "my_city",
  "name": "My City",
  "units": "meters",
  "up": "+Y",
  "forward": "-Z",
  "map": "map.json",
  "scene": "corner.gltf",
  "attribution": "ATTRIBUTION.md",
  "files": {
    "map.json": "<sha256>",
    "corner.gltf": "<sha256>",
    "ATTRIBUTION.md": "<sha256>"
  },
  "visual_overrides": []
}
```

The `map.json` uses the existing generator contract (spawn, geometry/collision,
source IDs, provenance, georeference and inference labels). Package builders
preserve it verbatim. Original OSM geometry, inferred geometry and synthetic
fixtures keep their separate labels; packaging is **not** reconstruction.

Optional `georeference`, `provenance`, `credits`, `redistribution_approved` and
per-building approval/source records describe origin/rights; none is an automatic
license grant. The packager combines source attribution with building credits.

Each optional visual override supplies `scene`, `attribution`,
`original_visual_names` (unique exact names), and a finite XYZ `translation`.
Optional `inspection_camera` supplies XYZ `position`, `target`, and `fov`.
No scale/rotation conversion is implicit. No extra collision is allowed.
The `build --override path/to/integration.json` adapter accepts the existing
approved building-preview integration format, checks its map/asset hashes and
copies its provenance. Arbitrary package authors can supply equivalent manifest
entries, then validate/import/test them. An unapproved preview is not promoted.

Assets must be package-local; traversal, absolute paths, unhashed dependencies
and hash mismatches fail validation. The current **builder** requires embedded
glTF buffers/images (the generators' output). A hand-authored package can use
external glTF files if all relative dependencies are included and hashed.
Imported scenes must be glTF/GLB, not executable city-specific scene scripts.
This is validation of **trusted author-produced content**, not a sandbox for
malicious resource files. Runtime packages currently live inside `res://`;
external folders, export/PCK packaging, city browsers and streaming are future
work. Exporters will need to explicitly include dynamically selected assets/JSON.

## Verification and Git policy

Local: **158 Python tests passed**. The isolated framework checkout (without
`cities/`, `maps/`, `generated/` or local selection) also passes its Python suite,
with optional Reno integration tests explicitly skipped. In that isolated
checkout, Godot imports the demo, passes original mapped intersection/concavity/
collision driving tests and the package integration smoke.

Reno: the package integration retains the original static/water collision
signature, **1,049 unchanged non-target visuals**, **12** overridden nodes and
the same **18,278-triangle** building. Full loop: **705.71 m** driven,
**0.863 m** maximum tracking error, no loop contacts/resets or airborne/off-road
frames. Rendered driving/inspection captures after **35.03 m** also pass.
New results stay in `cities/reno/verification/`; screenshots stay under `work/`.

Source Git tracks framework, tools, profiles, schemas/docs and small synthetic
fixtures. It ignores user city data, generation caches and local selection.
`.gitattributes` preserves the demo package's exact bytes across Windows/Linux
checkouts so Git line-ending conversion cannot invalidate its asset hashes.
If a city is eventually published, distribute it separately (or maintain a
dedicated content repository) under its own applicable licenses. Adding ignore
rules neither revokes historic access nor removes already-pushed data.

`tools/building_candidate.py` and `tools/candidate_world.gd` retain the earlier
isolated project-copy experiment for compatibility/testing; the current game
does **not** depend on them. Use `tools.city_package` for new city packages.
