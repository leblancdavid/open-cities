# Reno river-crossing reference loop

Real OSM data around **39.525849, -119.812979**. The query extends south of the
initial block to include Court Street and connect two river crossings.

* Bounds: `[-119.814729, 39.523199, -119.811229, 39.527199]`
  (west/south/east/north), roughly 300 x 445 m.
* 50 exported buildings, 65 road sections; six bridge-tagged sections at three
  crossings. The verified loop traverses Sierra and Virginia (four sections).
* River boundary: OSM multipolygon **relation 5882288**, clipped to query bounds.
  Island holes are retained. Ground render geometry **and collision** are cut out.
* Six unsupported/restricted roads are skipped. One incomplete building relation
  is omitted with a normalization warning; missing courtyard geometry is not filled.
* Building heights: 14 inferred from levels, 36 from the default.
* No photos, Mapillary requests or AI inference were used.

## Sources and caching

Overpass returned HTTP 502/504 for the expanded query. Two bounded read requests
to the official OSM API succeeded:

* https://api.openstreetmap.org/api/0.6/map?bbox=-119.814729,39.523199,-119.811229,39.527199
* https://api.openstreetmap.org/api/0.6/relation/5882288/full

The second supplies complete river rings, rather than guessing closure from
partial bank lines. `manifest.json` records source URLs, raw hashes and the time
the cached XML was normalized. `network_used: false` refers to that normalization
step, not to the original acquisition. Local raw XML files are under `data/`.
`layout.geojson` and `manifest.json` are sufficient for offline regeneration.

## Play / regenerate offline

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tools.map_layout --input maps\reno_river_route\layout.geojson --manifest maps\reno_river_route\manifest.json --route config\reno_route.json
$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path . --import
& $Godot --path .
```

Amber arrows mark **First → Sierra → Court → Virginia → First**.
The source centerline route respects OSM one-way tags, not lane/turn restrictions.
It is a game reference loop, **not real-world navigation guidance**.

The full-loop physics check:

```powershell
& $Godot --headless --fixed-fps 60 --path . --script res://tests/godot_route_smoke.gd
```

The test uses throttle and bicycle steering throughout the loop, recording
tracking, road support, contact and reset metrics. Later probes deliberately
reposition the car to test river entry and bridge barriers.

## Approximations and limits

* Bridge decks are assigned **1.5 m above the flat map**; water is **-3 m**.
  No surveyed elevations or DEM are available.
* Approaches interpolate over **22 m of connected road distance**.
  Shared OSM endpoints share heights; `layer=1` is not converted into meters.
* Deck thickness 0.5 m, rail width 0.3 m and rail height 0.9 m are inferred.
  A short inferred approach extension may cover bank edges.
* Mitered road strips and junction pads fill joins; this is not curb/sidewalk
  reconstruction. Roads, terrain, banks, water and rail meshes are batched.
* The car has a small lower-collider chamfer to avoid snagging at approach seams.
* Water is a flat colored surface/reset volume, not a fluid simulation.
* Terrain away from bridge approaches is flat. Footpath underpasses, tunnel/stacked
  roads and remaining streets have not been fully verified.

## License

**© OpenStreetMap contributors.** This dataset is licensed under
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), not MIT or CC0.
See https://www.openstreetmap.org/copyright. Keep source/attribution metadata
and comply with ODbL when redistributing data or derived databases.
