# Map-first block generation

**Current workflow:** generate into ignored `work/`, then build/select a city
package under ignored `cities/`. The default framework includes only a synthetic
demo; Reno source data is local at `cities/reno/sources/`. See
[CITY_PACKAGES.md](CITY_PACKAGES.md) for current commands.
The Reno-specific paths/commands below record the earlier map milestone;
regenerating an export no longer implicitly changes the selected game city.

Use **OpenStreetMap**, not Google Maps screenshots or raster map tracing.
The first layer is a geographic blockout: footprints and road centerlines,
with simple extruded buildings. Photos can later refine visible façades without
discarding this top-down layout.

[Mapped traffic controls, one-way streets, lane counts and source coverage](TRAFFIC_MAP_DATA.md)
now survive normalization/building. Missing tags remain unknown; use source
node membership rather than proximity guesses for control-road associations.

## Offline demo

No new dependencies, API tokens or downloads are needed beyond `requirements.txt`.
The active map is the real Reno snapshot at **39.525849, -119.812979**:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input maps\reno_river_route\layout.geojson --manifest maps\reno_river_route\manifest.json --route config\reno_route.json
$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path . --import
& $Godot --path .
```

It contains 50 exported building footprints, 65 road sections, river boundaries
and simple bridge crossings. All building heights are inferred from levels/defaults.
This is a map blockout, not AI/photo reconstruction. Source details and
limitations: [river-loop snapshot](../maps/reno_river_route/README.md).

## River / bridge / reference route

The marked ~713 m loop uses First Street, Sierra Street, Court Street and
Virginia Street. `config/reno_route.json` contains its geographic anchors,
corner smoothing and driving-check tolerances. Generation verifies source graph
connectivity/one-way tags; **only Godot runtime verification checks actual driving**.
The route is not a mission system or real-world navigation product.

* The Truckee River polygon comes from OSM relation 5882288, including island holes.
* Land is polygon-subtracted and constrained-triangulated for both render and
  collision geometry. There is **no ground slab underneath the river**.
* Supported bridge-tagged layer 0/1 roads get connected approach ramps, deck
  surfaces, inferred thickness and solid guardrails. Other stacked/tunnel roads
  remain unsupported. A layer number is never interpreted as a measured height.
* `config/map.json` controls inferred water/deck heights, approach length,
  guardrail dimensions and road sampling. These values are not surveyed.
* Entering unbridged water resets the car; it does not drive on a hidden floor.
* Ground, water, road, bank and rail render surfaces are batched; collider and
  source-feature metadata remain separate from rendering.

Shapely **2.1.2** was installed and checked using its CPython 3.12 Windows wheel
(GEOS **3.13.1**), including constrained triangulation and boolean cutouts.
No C/C++ build tools or additional GIS application are required.

The river snapshot was acquired through two official OSM read-API requests after
Overpass failed. To make a **new** bounded cache (not needed to run the project):

```powershell
.\.venv\Scripts\python.exe -m tools.fetch_osm_xml --bbox -119.814729 39.523199 -119.811229 39.527199 --origin-lon-lat -119.812979 39.525849 --output data\reno_river_refresh --allow-download
```

This fallback performs one bbox read and at most two complete water-relation
reads, with 30 MB response caps; it is not intended for bulk city acquisition.
Offline normalization of the already-downloaded XML:

```powershell
.\.venv\Scripts\python.exe -m tools.fetch_osm_xml --bbox -119.814729 39.523199 -119.811229 39.527199 --origin-lon-lat -119.812979 39.525849 --input data\reno_river_route.osm --relation-input data\reno_truckee_relation.osm --output data\river_normalized_new
```

Omitted multipolygon members cause a warning/skip, not a guessed filled polygon.
The complete river relation is needed because a bbox response alone omits distant
members. The original smaller `maps/reno_first_block/` snapshot is retained for
regression tests; it does not include the current river loop.

For the invented regression fixture instead:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input examples\map_fixture\layout.geojson --manifest examples\map_fixture\manifest.json
$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path . --import
& $Godot --path .
```

This sample is **invented**, uses origin `[0,0]` only for deterministic projection
tests, and is not a representation of that real geographic location. Tab switches
between the chase camera and an orthographic top-down view, with north up.

## Real area: optional bounded Overpass download

Pick one ~100–300 m block with ordinary at-grade roads and simple building
footprints. Get **west, south, east, north** WGS84 coordinates from an OSM viewer
or another appropriately licensed source. No geocoding account or credentials.

Example coordinates below are illustrative, **not downloaded or verified**.
Replace them with the chosen block before fetching:

```powershell
$West, $South, $East, $North = -73.571, 45.502, -73.569, 45.504
.\.venv\Scripts\python.exe -m tools.fetch_osm --bbox $West $South $East $North --output data\first_block --allow-download
.\.venv\Scripts\python.exe -m tools.map_layout --input data\first_block\layout.geojson --manifest data\first_block\manifest.json
& $Godot --headless --editor --path . --import
& $Godot --path .
```

`fetch_osm` defaults to refusing network access unless `--allow-download` is
supplied. It issues one HTTPS request, max 1 km per dimension and 0.5 km² total.
It uses GET by default for this short bounded query; `--http-method POST` is
available if needed. Non-JSON service/proxy responses are rejected before
caching. It does not crawl map tiles or use Google imagery. It refuses a nonempty output
folder rather than overwriting cached input. Public Overpass is a shared service:
respect its limits, do not automate repeated bulk requests, and use extracts or
a dedicated provider for eventual whole-area ingestion.

The cache retains `overpass.json`, normalized `layout.geojson`, query/bbox,
retrieval time, source IDs, source license and raw SHA-256. Incomplete/error
responses are rejected. Road ways are clipped at the requested bbox; building
outlines remain complete. Split outer multipolygon members are joined; duplicate
member buildings are suppressed. Normalization warnings are in the source manifest.
You can also normalize a cached Overpass response without any network:

```powershell
.\.venv\Scripts\python.exe -m tools.fetch_osm --input data\cached_overpass.json --output data\normalized_block
```

Cached normalization without a bbox keeps full road ways. If those extend beyond
the milestone's projection limit, use the already clipped normalized GeoJSON
from the original download or prepare a smaller local dataset.

The earlier small Reno download succeeded using the default Overpass endpoint and GET.
Initial POST attempts returned HTTP 502/non-JSON responses; one GET request also
encountered a transient 502. There is deliberately no automatic retry loop.
Unit tests exercise bounds, clipping and normalization independently of the API.
The current river-loop snapshot can be regenerated entirely offline:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input maps\reno_river_route\layout.geojson --manifest maps\reno_river_route\manifest.json --route config\reno_route.json
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_layout_smoke.gd
& $Godot --headless --fixed-fps 60 --path . --script res://tests/godot_route_smoke.gd
```

To fetch a **fresh** snapshot of this same area into a new cache folder:

```powershell
.\.venv\Scripts\python.exe -m tools.fetch_osm --bbox -119.814729 39.524499 -119.811229 39.527199 --output data\reno_refresh --allow-download
```

## Geometry and input contract

* RFC 7946 **WGS84 GeoJSON FeatureCollection**, coordinates `[longitude, latitude]`.
  Custom/projected CRSs and polar latitudes are rejected.
* Unique stable `feature.id`; OSM adapter emits `osm/way/ID` and `osm/relation/ID`.
* Buildings: `Polygon` or `MultiPolygon`, `properties.building`, closed rings.
  Concave outlines are triangulated; **no convex-hull footprint substitution**.
  Courtyard holes are currently **skipped and reported**, not filled.
* Roads: `LineString` or `MultiLineString`, `properties.highway` in the editable
  drivable-class list. Private/restricted access and tunnel roads are skipped.
  In water-aware scenes, simple `bridge=yes` layer 0/1 crossings are supported;
  other grade-separated roads remain skipped.
* Water: valid `Polygon`/`MultiPolygon`, `natural=water` or `waterway=riverbank`.
  Source holes are retained for islands. Invalid geometry is not silently repaired.
* Source manifest: `source_type: "openstreetmap"`, `license`, `attribution`,
  `license_url`, `source_url`. Optional `origin_lon_lat` fixes the local origin;
  the downloader uses the requested bbox center.
* The synthetic example uses `source_type: "synthetic_map_fixture"` and is always
  labeled synthetic in `map.json` and the game HUD.

Projection is local equirectangular, with +X east, +Y up, -Z north, meters.
It is suitable for one small block, **not survey-grade positioning or a global
city coordinate system**. The editable extent cap is 1,500 m. Large downloads,
world origins and streaming need further design. Authorized live area downloads
now also acquire cached DEM elevation by default. Land-only at-grade imports can
use a smoothed terrain surface; see [TERRAIN_ELEVATION.md](TERRAIN_ELEVATION.md)
for supported cases, expansion settings and review limits.

`height` tags are used where parseable (meters or feet); otherwise
`building:levels * meters_per_level`, then an editable default. The output records
which source supplied each height. Width comes from `width`, `lanes`, or road-class
defaults. Road widths are buffered centerlines, **not surveyed road boundaries**.
Roofs and wall colors are inferred. Without an elevation source, legacy flat-ground
generation is retained and reported as inferred. Water-aware generation cuts the land, adds approach
slopes and shared-node junction paving. There are no reconstructed sidewalks,
traffic lane markings or surveyed slopes. Off-road driving on land is permitted.
Missing/unsupported buildings stay absent; inspect `map.json.skipped` and source
normalization warnings rather than assuming the block is complete.

Roof triangles are also used to create per-triangle collision prisms so concave
building recesses stay open. A road spawn is selected with clearance from
building outlines. Generation fails if no suitable supported road/spawn exists.

## Mapillary supplementation: metadata discovery implemented

The map exporter writes `enrichment_targets.json` with stable building IDs,
centroids and lon/lat bounding boxes. Candidate image lists are intentionally
empty, with a clear **NO_MAPILLARY_IMAGES_REQUESTED_OR_USED** status.
The separate `tools.mapillary_discover` adapter can now plan a bounded query,
fetch metadata with a local token, rank nearby candidates and suggest coherent
sequence subsets for manual review. It writes private caches under `work/`,
not into the active map. See [MAPILLARY.md](MAPILLARY.md) for exact commands,
token setup, fixture verification and limitations.

The authenticated Reno query now returned **2,000 real image metadata records**.
This hit the result cap; no exhaustive inventory is claimed. The first manual
review shortlist is Reno Masonic Lodge #13, with eight 2022 perspective candidates.
The eight selected images were downloaded privately and visually reviewed.
They show overlap on one façade, but substantial lens distortion and cropped
upper extents; two-façade coverage and reconstruction suitability are unconfirmed.
The raw set remains unsuitable for direct corner reconstruction. Three frames
were subsequently undistorted and two corrected views passed an offline real
DA3 depth feasibility trial under a separately authorized private scope.
This is not calibrated reconstruction or approval for map fusion: focal estimates
disagree with metadata by 24–36%, and scale/alignment remain unresolved.
See [FACADE_DEPTH.md](FACADE_DEPTH.md). The fixture remains synthetic and the
active map has no photo-derived replacements.

The subsequent [feature/pose review](FEATURE_POSE.md) found a plausible relative
pose for a closer local image pair, conditional on metadata intrinsics.
Alternate focal values also fit the held-out matches; this does not resolve
camera calibration, scale or geographic alignment and does not modify the map.

The current **close-enough** direction instead builds clean, regularized
architecture on the OSM footprint, using photos for style hints rather than
exact depth. An isolated Masonic Building preview now has one closed shell with
aligned façade details; unseen details are explicitly artist-inferred.
See [REGULARIZED_BUILDING.md](REGULARIZED_BUILDING.md). This is not a direct
depth reconstruction or an active-map replacement.

A [private single-building map candidate](BUILDING_CANDIDATE.md) now demonstrates
that replacement in the actual Reno scene context. It reuses original collision,
preserves other visuals, and passes the full reference-loop tests. The source
map/collision data remain unchanged. Following user review and approval, the
normal entry scene now enables this single visual replacement as well; the
original blockout remains available at `game/baseline.tscn`.

After metadata discovery, the remaining stages are:

1. Visually confirm overlap, both façades and wall visibility in suggested sequences.
2. Review source license/attribution and service terms; metadata alone is not approval.
   The documented API has no per-image license field; it is not invented.
3. Download approved imagery with source/provenance metadata.
4. Rectify panoramas/fisheye inputs, mask occluders and process locally with the photo pipeline. Geographic image
   positions alone do not accurately align façades: estimate/align camera poses
   against the map before applying measured geometry or colors.
5. Attach results to the stable building IDs, keeping inferred and observed
   properties separate. No automatic map/photo fusion is currently claimed.

Map mode and photo mode currently regenerate the active scene **separately**;
running photo reconstruction does not yet enrich the map in place.

## Attribution and redistribution

OSM data is [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
The HUD displays attribution and the license link. The export retains the source
manifest, normalized source GeoJSON, source hashes and derived footprint metadata.
Keep these notices with distributed assets and follow ODbL's requirements for
databases/derived databases and Produced Works. OSM licensing does not automatically
make the original gameplay code ODbL; do not assume it makes every asset MIT either.
Review distribution obligations before publishing a game.

Mapillary imagery has separate licensing/attribution obligations; Mapillary's
ordinary user imagery and special research datasets are not interchangeable.

Sources:
* https://www.openstreetmap.org/copyright
* https://operations.osmfoundation.org/policies/api/
* https://wiki.openstreetmap.org/wiki/Overpass_API
* https://www.mapillary.com/terms
* https://www.mapillary.com/developer/api-documentation
