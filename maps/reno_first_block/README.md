# Reno map input snapshot

Center (latitude, longitude): **39.525849, -119.812979**.

OSM query bounds, west/south/east/north:
`[-119.814729, 39.524499, -119.811229, 39.527199]`.
The query covers approximately 300 x 300 m. Complete buildings at its edge extend
beyond those bounds; the generated ground currently spans approximately 475 m.

* `layout.geojson`: normalized OSM vector data, not traced Google imagery.
* `manifest.json`: retrieval time, query, endpoint, OSM feature IDs, raw-response
  hash and license. The original raw response is cached locally under
  `data/reno_first_block/overpass.json` and is not required for offline generation.
* Current supported output: 42 buildings, 42 road sections, 13 skipped features.
* 14 building heights are inferred from `building:levels`; 28 use the 9 m default.
  No direct `height` tags were available on the exported buildings.
* Wall colors, flat terrain, roof shapes and some road widths are inferred.
* One courtyard building, ten grade-separated/bridge road ways, and two
  restricted-access/area road ways are skipped. See `generated/map.json.skipped`.
* The Truckee River, bridges, terrain slopes and photographic façades are not
  reconstructed. Flat ground covers missing features; do not treat it as a
  surveyed or fully connected driving map.
* No imagery or AI model inference was used for this map.

## Offline regeneration

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input maps\reno_first_block\layout.geojson --manifest maps\reno_first_block\manifest.json
```

## Data license and attribution

**© OpenStreetMap contributors.** Map data is available under the
[Open Data Commons Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
See https://www.openstreetmap.org/copyright.

This folder's map data is **not MIT or CC0**. The repository's MIT license applies
to original code, not this OSM dataset. Retain attribution, license and source
metadata and comply with ODbL when redistributing or adapting the data.
