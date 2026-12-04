# Map-backed traffic data

Use licensed **vector features**, not raster tracing or visual guesses, as the
foundation for intersections. OSM already carries one-way, lane, turn-lane,
speed, signal, stop, yield and crossing tags where contributors have mapped them.
Coverage varies: no tag means **unknown**, not “no control” or a measured lane.
For future larger areas, use a bounded extract or a dedicated provider; do not
crawl public Overpass. An appropriately licensed municipal signal/crossing
inventory could supplement gaps, with its own source IDs and provenance.

## Import/build contract

Both `tools/fetch_osm.py` (Overpass) and `tools/fetch_osm_xml.py` (OSM XML)
now retain control nodes as GeoJSON points. The bounded Overpass request asks
for them explicitly. Node IDs, tags, versions/timestamps and source-way
membership survive normalization; original way node IDs also survive clipping.
Membership is a **source association**, not a claim that clipped coordinates
still match every original vertex index.

`tools/road_metadata.py` is the common facts adapter used by both the flat and
river-aware map builders:

* Direction: explicit yes/no/-1 values, or unknown. Roundabout defaults have a
  separate basis instead of masquerading as explicit source tags.
* `lanes`, `lanes:forward`, `lanes:backward`, `lanes:both_ways`; missing,
  non-integer or contradictory values are not silently “repaired”.
* Turn-lane strings, speed tags (including their original units), conditional
  one-way/lane tags, destinations and access tags are retained.
* Reversing a source `oneway=-1` way into generated forward order swaps
  forward/backward lane and turn-lane keys. Left-to-right turn-lane ordering
  follows the travel direction and is **not mirrored**.
* `map.json.traffic_controls` retains mapped positions, source tags, direction
  tags and explicit source-way membership. Unlinked controls stay unresolved;
  nearest-road guesses must not become mapped facts.

Width is separate from lane facts: a width inferred from road class does not
prove a lane count. A mapped lane count can inform illustrative lane division,
but does not provide surveyed lane boundaries, turn radii or exact signal-pole
mounts. Conditional restrictions and turn-lane tags are retained, **not yet
fully simulated or enforced**.

## Recover facts without regenerating approved geometry

Old normalized caches may have discarded nodes even though their raw XML
contains them. Re-normalize a **new** cache offline, then attach its facts to a
**new** city package:

```powershell
.\\.venv\\Scripts\\python.exe -m tools.fetch_osm_xml `
  --bbox $West $South $East $North --origin-lon-lat $Lon $Lat `
  --input data\\cached_map.osm --relation-input data\\cached_water.osm `
  --output data\\traffic_snapshot_new

.\\.venv\\Scripts\\python.exe -m tools.city_traffic_data `
  --city cities\\approved\\city.json `
  --layout data\\traffic_snapshot_new\\layout.geojson `
  --source-manifest data\\traffic_snapshot_new\\manifest.json `
  --output cities\\traffic_data_new
```

`city_traffic_data` checks existing source IDs **and** road geometry alignment
(15 cm tolerance) before attaching facts. It changes map metadata only, preserves
all existing geometry/collision fields and other asset hashes, retains source
attribution and hashes, and refuses mismatched snapshots or existing outputs.
The source cache, real selections and city packages remain local/ignored.

### Current local recovery

`cities/reno_traffic_data_v1/` preserves the approved wayfinding geometry and
recovers facts from the original cached XML with no new download:

* All **65 exported road sections** match the source linework.
* **48 sections** have lane totals; **33** have known mapped/default direction.
* Inside the requested bbox: **8 signal**, **6 stop** and **44 crossing** nodes.
* All **58 control nodes** link to at least one exported road through source
  node membership.

The raw XML has additional features outside the bbox; those are not counted as
coverage in the bounded package. Normalization time is not collection time:
original element timestamps remain available, and this recovery does not claim
the snapshot reflects today's street controls.

## Intersection candidate

`tools/city_intersections.py` adds shared approach markings and original control
fixtures in a new package:

* `control: "auto", basis: "mapped_nodes"` resolves a signalized junction from a
  signal node shared by its source roads, or stops from source nodes on incoming
  branches. One-way outgoing approaches do not receive an inbound stop.
* Automatic crossings use source nodes on their actual road branches. The
  crossing center is mapped; stripe dimensions and curb-mounted fixture positions
  are explicitly artist-inferred.
* Manual synthetic/inferred plans must explicitly declare that basis. They
  cannot claim source-backed controls by writing “mapped” into a plan.
* Existing asphalt/bridge/collision stays unchanged. Old local markings are
  clipped before new ones are added; flat pavement is unioned rather than
  stacked, with common curb-local UVs. Paving avoids buildings, water,
  driveway aprons and elevated sections.
* Posts clear actual pavement edges, roads, existing props and reserved walking
  strips. Stop signs stay on the near-side right curb. Signal heads mount across
  the intersection, facing the served approach, preferring the driver's right
  curb. They can use the other far-side curb if necessary; unsafe placements are
  reported, never forced or replaced with a near-side head.
* Shared visual signals alternate two axes with amber and all-red clearance.
  These are illustrative timing, not recovered real signal schedules. They do
  not yet control AI traffic or enforce driving rules.

### Four-direction signal fix

Signalized junctions now receive a head on every arm, including outgoing
one-way arms; source road directions are preserved and outgoing-only arms do
not receive stop bars. Opposite heads share a phase: 14 seconds green,
3 seconds yellow, then 2 seconds all-red before the perpendicular pair starts.
Newly loaded heads immediately join the shared clock instead of flashing green.

Existing packages can be completed without overwriting their source:

```powershell
.venv\Scripts\python.exe -m tools.complete_signals --city cities/reno_vegetation_v4/city.json --output cities/reno_signals_v5
```

The local selection now uses `cities/reno_signals_v5/`, adding the two missing
heads (four per signalized junction), retaining vegetation and existing assets.

### Far-side signal placement

New intersection passes place signal heads beyond the junction, facing drivers
waiting at the near-side stop bar. Stop signs, stop bars and crossings retain
their original placement. Curb mounts remain artist-inferred, not surveyed.

To relocate existing heads without regenerating streets or buildings:

```powershell
.venv\Scripts\python.exe -m tools.far_side_signals --city cities/reno_architecture_variety_v4/city.json --output cities/reno_far_side_signals_v5
```

This preserves phase axes and source evidence, checks clear paved locations,
and writes a new package without overwriting the source. The current local
selection is `cities/reno_far_side_signals_v5/`, with eight far-side signal heads.

The current mapped candidate is `cities/reno_intersections_mapped_v3/`: two
source-backed signalized junctions, eight source-backed crossings and a
source-backed minor-road stop. Its **seven fixtures / 3,040 triangles** use the
existing visual-layer path, plus opt-in `signal_axis` metadata.

This validated intersection pass is preserved as a fallback; the selected local
package adds [varied vegetation and gentle wind](LIVING_VEGETATION.md) in
`cities/reno_vegetation_v4/`. Earlier packages remain untouched.
Existing raised curbs are retained: crosswalk stripes alone are not an
accessibility guarantee or a finished curb-ramp pass.

Tests: `tests/test_road_metadata.py`, `tests/test_city_intersections.py`,
and `tests/godot_signal_smoke.gd`.

The 267-test Python suite passes, including 17 new source/traffic/intersection
tests. The imported three-lens/two-axis signal smoke test also passes.
The final candidate's complete loop passes: 705.71 m, 0.863 m maximum lateral
error, four bridge sections and zero airborne/off-road frames or loop
contacts/resets; deliberate river-reset and rail-impact checks pass.

Final-candidate integration preserves all 50 building colliders, 892 unrelated
source render nodes and collision signature
`f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
The freshly baked paving UV report is registered in `rendering_repairs`, so
imported meshes are tested against their own new witnesses, not stale vertices
from the previous tessellation.

Both fixed-resolution moving-camera shadow probes pass: First Street
1,236 observations / 342 shared samples; pedestrian area 907 / 147;
zero errors or camera-dependent samples in both. New fixture bounds and shadow
footprints are excluded from the existing building-only sample comparison,
without weakening tolerances. Evidence: `work/shadow_intersections_first_street_v3/`
and `work/shadow_intersections_pedestrian_v3/`.
Close-up controls: `work/intersection_controls_v3/`.
Final actual-control capture: `work/intersections_driven_v3/`, after 113.57 m,
with no contact/reset or position writes during driving. The pass is uncommitted.
