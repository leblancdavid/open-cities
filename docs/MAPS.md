# Map-first block generation

Use **OpenStreetMap**, not Google Maps screenshots or raster map tracing.
The first layer is a geographic blockout: footprints and road centerlines,
with simple extruded buildings. Photos can later refine visible façades without
discarding this top-down layout.

## Offline demo

No new dependencies, API tokens or downloads are needed beyond `requirements.txt`.
The active map is the real Reno snapshot at **39.525849, -119.812979**:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input maps\reno_first_block\layout.geojson --manifest maps\reno_first_block\manifest.json
$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path . --import
& $Godot --path .
```

It contains 42 exported building footprints, 42 road sections and 13 explicitly
skipped features. All building heights are inferred from levels or defaults.
This is a map blockout, not AI/photo reconstruction. Source details and
limitations: [Reno input snapshot](../maps/reno_first_block/README.md).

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

The real Reno download succeeded using the default Overpass endpoint and GET.
Initial POST attempts returned HTTP 502/non-JSON responses; one GET request also
encountered a transient 502. There is deliberately no automatic retry loop.
Unit tests exercise bounds, clipping and normalization independently of the API.
The current downloaded area can be regenerated entirely offline:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input maps\reno_first_block\layout.geojson --manifest maps\reno_first_block\manifest.json
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_layout_smoke.gd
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
  drivable-class list. Bridge/tunnel/nonzero-layer roads and private/restricted
  access roads are skipped. This flat generator does not model grade separation.
* Source manifest: `source_type: "openstreetmap"`, `license`, `attribution`,
  `license_url`, `source_url`. Optional `origin_lon_lat` fixes the local origin;
  the downloader uses the requested bbox center.
* The synthetic example uses `source_type: "synthetic_map_fixture"` and is always
  labeled synthetic in `map.json` and the game HUD.

Projection is local equirectangular, with +X east, +Y up, -Z north, meters.
It is suitable for one small block, **not survey-grade positioning or a global
city coordinate system**. The editable extent cap is 1,500 m. Large downloads,
terrain, world origins and streaming need a separate future design.

`height` tags are used where parseable (meters or feet); otherwise
`building:levels * meters_per_level`, then an editable default. The output records
which source supplied each height. Width comes from `width`, `lanes`, or road-class
defaults. Road widths are buffered centerlines, **not surveyed road boundaries**.
Roofs, flat terrain and wall colors are inferred. Road strips can overlap at
junctions; there are no sidewalks, lane markings, curb geometry or slopes yet.
Ground collision covers the whole block; off-road driving is not prohibited.
Missing/unsupported buildings stay absent; inspect `map.json.skipped` and source
normalization warnings rather than assuming the block is complete.

Roof triangles are also used to create per-triangle collision prisms so concave
building recesses stay open. A road spawn is selected with clearance from
building outlines. Generation fails if no suitable supported road/spawn exists.

## Mapillary supplementation: prepared boundary, not implemented

The map exporter writes `enrichment_targets.json` with stable building IDs,
centroids and lon/lat bounding boxes. Candidate image lists are intentionally
empty, with a clear **NO_MAPILLARY_IMAGES_REQUESTED_OR_USED** status.

Next enrichment stages should:

1. Query the **official Mapillary API** near the chosen block, using a locally
   configured token; never commit tokens or scrape the site.
2. Select overlapping capture sequences, not unrelated single photos.
3. Retain image IDs, creators, sequence IDs, dates, source links, licenses and
   any attribution requirements. Review service terms and each dataset license.
4. Process approved imagery locally using the photo pipeline. Geographic image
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
