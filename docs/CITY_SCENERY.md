# Scenery and vacant-space review

`tools.city_scenery` adds an offline, review-first scenery workflow. Gameplay
does not download imagery or run classification. Gaps are **not** legal parcels,
verified vacant lots or evidence of public access.

## Sources and limitations

OSM ingestion now retains surface parking, park/garden, grass/meadow,
woodland/scrub and pedestrian-plaza polygons. Holes are preserved; incomplete
relations are skipped with warnings. Garages, roof/underground parking and
ordinary pedestrian line features are not surface scenery.

`tools.fetch_aerial` optionally caches one bounded **USGS/USDA NAIP** natural-color
aerial export. NAIP is public-domain aerial photography, not Google imagery.
No credentials or new dependencies are needed.
[Service](https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPImagery/ImageServer)
· [Source/rights](https://www.usgs.gov/centers/eros/science/usgs-eros-archive-aerial-photography-national-agriculture-imagery-program-naip).

The cache records the actual returned WGS84 extent, image dimensions/hash,
attribution, retrieval timestamp, export response and candidate acquisition
dates. Catalog dates are not guaranteed per-pixel mosaic dates; requested output
resolution is not necessarily native source resolution. Network is opt-in:
one block, 1 km per side / 0.5 km², 2048 pixels per side, capped responses,
no retries or tile crawling.

Image analysis is a simple **RGB heuristic**, not a trained semantic model:
vegetation, neutral/potential paving, bare-ground and unknown hints. It cannot
distinguish lawn from tree canopy or roof from pavement. Shadows, seasonal
vegetation and old imagery are limitations. It never automatically creates parks
or parking from image hints.

## Generate a review

Use a city's own source GeoJSON by default:

```powershell
.\.venv\Scripts\python.exe -m tools.city_scenery plan `
  --city cities\my_city\city.json --output work\my_scenery_review
```

Older caches discarded scenery during normalization. Re-normalize original OSM
XML/Overpass JSON into a **new** folder; do not replace playable city assets.
The XML downloader completes water relations only; incomplete other relations
need a complete extract or bounded Overpass query, rather than guessed geometry.

Local Reno reproduction (all output folders must be new):

```powershell
.\.venv\Scripts\python.exe -m tools.fetch_osm_xml `
  --bbox -119.814729 39.523199 -119.811229 39.527199 `
  --origin-lon-lat -119.812979 39.525849 `
  --input data\reno_river_route.osm --relation-input data\reno_truckee_relation.osm `
  --output work\reno_scenery_source_v1

.\.venv\Scripts\python.exe -m tools.fetch_aerial `
  --bbox -119.814729 39.523199 -119.811229 39.527199 `
  --output work\reno_scenery_aerial_v1 --allow-download

.\.venv\Scripts\python.exe -m tools.city_scenery plan `
  --city cities\reno_signals_v5\city.json `
  --layout work\reno_scenery_source_v1\layout.geojson `
  --source-manifest work\reno_scenery_source_v1\manifest.json `
  --aerial work\reno_scenery_aerial_v1\manifest.json `
  --output work\reno_scenery_review_v1
```

Omit `--aerial` for entirely offline mapped-only review. `--bbox` optionally
narrows the region. City and source origins must match.

Outputs: `review.png` (north up), `review.md`, `plan.json`, source snapshots.
`M...` labels are mapped areas; `G...` labels are remaining at-most-24 m grid
patches, **not detected property lots**. Buildings, buffered roads/bridges,
existing sidewalks, water and reported furniture/tree footprints are excluded;
only flat existing land is used. All proposals require explicit selection.

## Build a separate preview

Create an approval file bound to the exact `plan.json` SHA256 (lowercase):

```json
{
  "schema_version": 1,
  "plan_sha256": "<SHA256 of plan.json>",
  "selections": [
    {"id": "M001", "kind": "parking"},
    {"id": "G012", "kind": "grass"}
  ]
}
```

Allowed kinds: `parking`, `park`, `grass`, `woodland`, `plaza`. Mapped kinds cannot
be silently relabeled. Gap selections need visual interpretation, not just a
color hint. Unselected candidates generate nothing.

```powershell
.\.venv\Scripts\python.exe -m tools.city_scenery apply `
  --city cities\my_city\city.json --plan work\my_scenery_review\plan.json `
  --approval work\my_scenery_review\approval.json --output cities\my_scenery_preview
```

The tool copies inherited hashed assets unchanged and adds a visual layer:
surfaces, modest invented parking stripes and bounded procedural trees in selected
parks/woodland. Full crowns fit inside selected footprints. It rechecks clearances
and rejects stale city/plan/source hashes. No collision, architecture, source map,
road or saved-city selection changes. Driveway access is **not verified**;
no paths, driveways or parked vehicles are invented. Budgets: 80,000 triangles,
64 trees. Photo pixels are not used as game textures or copied into city packages.

Preview without changing the saved selection:

```powershell
& $Godot --path . -- --city=res://cities/my_scenery_preview/city.json
```

Select with `tools.city_package select` only after review.

## First local result

* Review: `work/reno_scenery_review_v1/review.png`.
* 27 mapped areas: 8 parking, 4 park, 11 grass, 2 woodland, 2 plaza.
* 162 additional image-assisted gap patches, not automatically approved.
* NAIP catalog candidates: June 14, 2022, native resolution listed as 0.6 m.
* Mapped-only candidate: `cities/reno_scenery_preview_v2/city.json`.
  Its agent-reviewed selection explicitly records that this is an isolated
  preview, not user approval or a saved-city selection change.
  It is based on the `reno_signals_v5` snapshot, not subsequent architecture
  packages created concurrently; plan again against the latest city before
  replacing its saved selection.
* Rendered captures: `work/reno_scenery_capture_v2/parking.png` and `park.png`.
  The v2 surface offset avoids ground depth-fighting observed in the initial
  diagnostic preview; the review camera also uses an appropriate near plane.

Verification: all 295 Python tests passed; the mapped-only candidate also passed
Godot import, layout/collision checks and the full steering/throttle river loop
(705.71 m driven, 0 airborne/offroad frames, all four bridge sections).

Tests: `.\.venv\Scripts\python.exe -m unittest tests.test_city_scenery`.
`tests/godot_scenery_smoke.gd -- --city=<preview manifest>` checks runtime scenery
meshes and absence of added collision. With a rendered display, append
`--capture-output=res://work/scenery_capture` for parking/park captures.
