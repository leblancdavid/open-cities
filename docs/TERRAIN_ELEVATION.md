# Location-aware terrain elevation

## Required behavior

When a user selects a location for map generation, the offline acquisition
workflow should also acquire licensed elevation data for that area, including a
buffer for terrain sampling and smoothing. A separate user-supplied elevation
file must not be required for the normal workflow.

The goal is plausible regional relief and road grades, not survey accuracy.
Configurable smoothing and mesh simplification are acceptable, but must preserve
meaningful hills, valleys and overall elevation differences. Do not replace
real relief with arbitrary procedural hills or silently flatten a hilly area.

## Shared pipeline contract

* Acquire and cache elevation alongside map sources, before geometry generation.
  Use provider adapters with explicit coverage, resolution, licensing and
  attribution; no single provider is assumed to cover every location.
* Keep source samples distinct from the smoothed/generated surface. Record
  provider, acquisition bounds, resolution, units, horizontal/vertical reference,
  source hashes, missing-data coverage and processing settings in provenance.
* Transform map features and elevation into the same local coordinate system.
  Store a consistent vertical origin so expansion does not independently
  renormalize neighboring areas.
* Make smoothing deterministic, configurable in meters and aware of missing
  samples. Process buffered data and preserve inherited terrain/settings at
  expansion boundaries; do not smooth each map tile independently.
* Use a shared support-surface contract for terrain, road geometry, building
  foundations, vegetation, props, spawn/reset positions and collision. Rendered
  ground and collision must agree.
* Fit connected road grades without simply projecting bridges or tunnels onto
  bare-earth terrain. Elevation data does not establish bridge clearance, tunnel
  depth, water level, legal access or engineered retaining structures.
* Keep buildings upright with supported bases/foundations. Unsupported slopes
  or foundation cases should remain explicit review items, not floating meshes.
* Preserve reviewed assets and placements. Elevation adoption is a new candidate
  package build, not an automatic deformation of an existing reviewed package.
* Missing coverage, incompatible vertical references and unsupported structures
  must appear in build reports. A flat fallback must be explicitly labeled and
  require review, never reported as successful elevation-aware generation.
* Finish all acquisition and processing offline. Gameplay loads generated data
  only and must not download terrain or run generation.

## Implementation and verification status

**Implemented for at-grade blockouts and constrained inherited-map migration.** Both `tools.fetch_osm` and
`tools.fetch_osm_xml` now acquire elevation by default on authorized live area
downloads. The location-picker UI remains unimplemented; its future backend can
use these acquisition adapters. Cached OSM normalization remains network-free.

The initial provider is the public AWS Terrain Tiles Terrarium dataset
([registry](https://registry.opendata.aws/terrain-tiles/)). No API key is needed.
Raw RGB elevation tiles, hashes, attribution, unsmoothed grid samples and the
smoothed support grid are cached. Provider coverage/data errors fail explicitly;
there is no automatic silent flat fallback or retry loop.

`config/terrain.json` registers the capability, budgets and review limits.
Defaults: zoom 12 (nominal pixel resolution varies with latitude and upstream
data), 12 m source grid, 18 m source Gaussian smoothing sigma, 100 m acquisition
buffer. The protected surface-refinement stage produces a finer 4 m support/
render mesh without claiming higher source accuracy. Source smoothing runs
across a tile mosaic with a full kernel halo, not
independently per tile. Quantization precision is not survey accuracy.

With `--terrain-state`, the elevation adapter also encloses the parent's
recorded acquisition bounds. These can extend beyond the source query and
every mapped feature, particularly after migration from a flat map. The
adapter applies the inherited buffer once, then includes the full previous
sample grid even for older files without geographic bounds. This leaves the
requested map query unchanged. The existing tile and grid budgets apply to
the resulting extent. Missing or changed parent tiles and misaligned or
incomplete arrays stop capture. Raw and filtered samples are copied by
aligned grid index, and the original support is archived for layout replay.

`tools.map_layout` automatically reads the acquisition manifest's `elevation`
path. Ground and road surfaces share piecewise-planar interpolation and triangle
collision. Roads are clipped against terrain triangles, so surfaces and support
agree between grid vertices too. Junction overlaps use the same height function.
Building shells stay upright on a level floor above the highest supporting
terrain, with a terrain-following solid foundation skirt closing the downhill
gap. Foundation collision extends below the lowest support rather than leaving
a drive-under gap. This is an inferred coarse blockout, not engineered grading
or a foundation reconstruction. Relief above the configured foundation limit
fails with a feature ID. Spawn, control-node heights, overview, shadows and
fall-reset thresholds account for elevation, including below-sea-level maps.

### Road bend support

New at-grade blockouts use the `road_join_max_turn_deg` setting in
`config/map.json` (30° by default). When two adjacent strips from the same
mapped centerline turn within the limit, a single bevel triangle fills the
outside gap within the existing half-width. It uses the same asphalt and DEM
drape as the adjoining strips, so render geometry and road collision agree.
Sharp bends are reported for review. The join does not connect separate road
records or fill junctions.

Expansion uses the parent's frozen profile. A legacy profile without this
setting retains its strip-only geometry, and the inherited paving protection
still blocks additions inside the protected source area. The new recipe does
not retrofit existing packages.

The expansion fixture `tests.export_expansion_build_fixture --bend-join --suffix
bevel_review` exercises the bend where the older strip-only geometry failed
Godot's car-envelope support check. Verify the exported candidate against its
matching parent using [the native verifier](MAP_NATIVE_VALIDATION.md).

The `bevel_v1` fixture passed on Godot 4.6.3. The car drove 35.25 m each way
with no airborne or off-road frames, contacts or resets and a peak lateral
error of 8.2 cm. The matched overview shows the extension and the preserved
parent area; the existing terrain speckling remains visible. The current
receipt is under `work/bend_join_native_v1/`; no package was selected.
The focused Python regression ran 56 tests across map layout, terrain
elevation, expansion assembly and scenery materials: 55 passed, one optional
private snapshot was skipped. See `work/bend_join_regression_v1/summary.json`.
The full four-worker regression on `53018d5`, including curved-seam verification,
ran 764 tests in 1130.5 s: 737 passed, 27 skipped, and zero failures. See
`work/bend_join_full_release_v1/summary.json`.

### Usage

Use the existing documented small-area acquisition command with
`--allow-download`; elevation is included without another flag. Then:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout `
  --input work\area_capture\layout.geojson `
  --manifest work\area_capture\manifest.json --output work\area_terrain
.\.venv\Scripts\python.exe -m tools.city_package build `
  --input work\area_terrain --output cities\area_terrain --id area_terrain --name "Area terrain"
```

Choose new capture/layout/package folders. Nothing selects the result or changes
an existing reviewed package. `--skip-elevation` on either downloader explicitly
opts into inferred/flat ground and records a warning. Downloads remain opt-in;
no runtime network or terrain processing is added.

For expansion, reuse `--origin-lon-lat` and `--elevation-origin-m`, and retain
the same terrain profile and source versions. The default vertical offset is
zero (absolute provider elevations), not a fresh per-bbox minimum. Same-origin
grid anchors and buffered smoothing preserve overlapping support from unchanged
source tiles. Migration across provider updates or changes to reviewed terrain
still requires review; this is not automatic reviewed-asset deformation.

### Explicit limits

The [bounded constrained expansion contract](CONSTRAINED_EXPANSION.md) preserves
wholly inherited water/bridge support islands during distant land expansion.
This requires generator-owned water-aware DEM state and explicit reviewed mode;
boundary-spanning constraints and legacy finished-map contracts still block.

* Water-aware imports retain inferred water, bank and supported bridge/approach
  profiles on protected support patches. Surrounding land receives DEM relief;
  water depth and bridge elevations are **not** reconstructed from DEM samples.
  Other unsupported grade-separated roads/tunnels retain explicit skip records.
  Constrained terrain clipping omits only triangles that collapse at exported
  position precision, using the same rule for generated visuals and collision.
  New constrained blockouts share identical position-and-normal pairs within
  each mesh, reducing glTF size while preserving faces and hard edges.
* Road grades above 25% are flagged for engineering review, not silently flattened.
* Legacy building-template and finish/vegetation/prop placement adapters are
  deferred by `tools.city_pipeline` on DEM maps. Grounded source blockouts and
  inherited overrides are preserved, with review records. A successful pipeline
  build is not a claim of elevation-aware detailed prop support.
* Provider vertical references vary with upstream source. Do not mix datasets
  or treat inferred water/structure elevations as compatible without review.
* Existing local-projection, extent and acquisition safety limits remain.
  Streaming, worldwide provider failover and a location-picker UI are not added.

### Verification

`tests/test_terrain_elevation.py` covers decoding, missing samples, smoothing,
coverage/origin validation, terrain/road collision agreement, foundation support,
source packaging, feature reordering, expansion and finish-stage preservation.
`tests/godot_terrain_smoke.gd` takes an explicit synthetic city manifest after
`--`, without changing local selection. It checks batched import, mesh collision,
terrain-relative shadow bounds, grounded uphill/downhill driving over triangle
seams and reset behavior on a below-sea-level fixture.

Initial verification: 404 Python tests passed; Godot 4.6.3 native import and the
terrain driving smoke passed with zero failures. A bounded live AWS tile fetch
also decoded and cached successfully. Frozen flat/sloped fixture captures from
identical cameras were reviewed using `tests/godot_terrain_capture.gd`; roads
follow the surface without visible gaps and buildings remain upright/supported.
Those initial fixture checks did not verify real-city river/bridge driving or
detailed terrain-aware prop placement; inherited-map checks below extend that.

## Applying elevation to an inherited finished map

`tools.city_elevation` builds a **new** city package from a finished package:

```powershell
.\.venv\Scripts\python.exe -m tools.city_elevation `
  --city cities\previous_finished\city.json --output cities\terrain_candidate `
  --allow-download
```

For offline replay use `--elevation <cached elevation.json>` instead of allowing
downloads. Source assets, materials and reports remain byte-identical in the
new package. Active geometry/map files are added under `terrain/`, with new
manifest references. The source package and local selection are not changed.
Only a validated candidate is published; selection is a separate review step.

The reusable `inherited_constrained_dem_v1` capability is registered in
`config/terrain.json`. It uses a shared constrained support grid:

* Building footprints and reviewed visual bounds establish level support patches.
  Connected patches merge deterministically, preserving upright geometry and
  frontages rather than bending reviewed architecture.
* Water, bank and bridge/approach neighborhoods retain the inherited relative
  profiles. Connected building patches can therefore retain the old grade too.
  This deliberately smooths/limits DEM relief in heavily reviewed areas.
* Outside those constraints, smoothed DEM relief drives ground, road collision,
  paving and broad scenery batches. Triangle splitting follows the grid cells
  and diagonals, keeping existing horizontal footprints and interpolated UVs.
* Small standalone props translate rigidly; broad batches drape. This is an
  approximate visual migration, not engineered foundations or verified tire/
  planting support. Existing lights/animation settings are preserved.
* Archived legacy placement reports remain **baseline provenance**, not new
  support surveys. Automatic legacy flat-ground placement stays deferred.
* Embedded-buffer, single-primitive, translation-only scene geometry is supported.
  Unsupported transforms, geometry attributes and resource dependencies fail
  rather than silently discarding reviewed content.

Migration records a compact local vertical reference in `source_elevation.json`;
that reference is persistent, not recomputed for each expansion. Bounds, input
hashes, source tiles, support settings and review limits travel with the package.

## Expansion must inherit terrain state

Pass `--terrain-state <previous city.json>` on either live acquisition adapter.
The Overpass adapter automatically adopts the old horizontal origin; the XML
adapter verifies the explicitly supplied origin. Both reuse the previous vertical
reference, grid spacing and smoothing profile, reject changed overlapping source
tiles, and archive `previous_support.json`. Existing samples/support stay fixed.
The importer automatically consumes this state, including for water-aware maps.
Conflicting new building/water constraints require review instead of moving
existing support.

`load_city_state` resolves both inline and separately archived support.
Referenced elevation/support files must be included in the package hash
inventory; conflicting inline/archived copies, invalid samples and incompatible
source/support coordinate or vertical references fail. The support grid may be
finer than the original acquisition grid. The constrained expansion adapter uses
this same loader and preserves sidecar bytes rather than repacking or adopting
legacy terrain implicitly.
Its [coverage precision proof](TERRAIN_COVERAGE_PRECISION.md) assesses authored
and native Vector3 footprints without increasing the existing area budget or
repairing inherited geometry. Both footprints remain reserved through expansion.

Continue to pass the prior pipeline choices to the finish pipeline with `--state`.
A migrated finished package's `pipeline` report points to
`terrain/expansion_choices.json`; terrain-aware choices record the support hash
and reference. Planning rejects a flat expansion, changed terrain reference or
missing inherited support. New independent locations still acquire their own
terrain; they must not inherit an unrelated city's origin.

Synthetic regression tests in `tests/test_city_elevation.py` cover protected
water/bridge profiles, rigid patches, reordering, immutable expansion, exact
triangle support/UV interpolation, source preservation and flat-regression
rejection. `tests/godot_city_elevation_smoke.gd` verifies graded driving using an
explicit candidate manifest; `tests/godot_city_elevation_capture.gd` accepts a
package-independent camera plan and freezes foliage, signals and water clocks
for matched-camera comparisons. Neither changes selection.

Inherited-map verification (2026-12-04): 82 targeted terrain/map/package/pipeline
tests passed. A native 705.63 m reference loop traversed all four bridge sections
with zero airborne/off-road frames or contacts/resets (0.863 m maximum lateral
error). A separate graded-road test drove 25 m in both directions, following
roughly 1.4–1.5 m of vertical relief. Matched, frozen street/overview captures
retained the reviewed architecture, materials and scenery.

The latest full Python run passed 417 of 418 tests; the remaining failure was an
unrelated material-catalog count assertion (38 entries versus an expected 26).
Native runs also reported missing shared car-detail textures in both the source
and terrain candidate. These baseline material issues were not fixed or hidden
by terrain migration.

## Smoother terrain lighting

New DEM imports and inherited geometry generation use shared
`support_gradient_normals_v1` shading by default (`config/terrain.json`).
Ground normals sample the support field over a 12 m radius, smoothing visible
triangle seams and export/T-junction splits. Water, bank walls, architecture and
paving are excluded. Vertex positions, UVs, material roles, support/expansion
state and collision remain unchanged.

For an existing package:

```powershell
.\.venv\Scripts\python.exe -m tools.terrain_shading `
  --city cities\current\city.json --output cities\smooth_ground
```

The command builds a new package, archives all inherited assets and rebases the
existing scenery-material assignments to the new base scene. It does not
download data, change terrain heights, or select its result.

## Sloped-site foundations

The shared `level_floor_with_terrain_skirt_v1` support capability is registered
in `config/building_templates.json`, implemented in `tools/terrain_foundations.py`
and integrated into DEM source blockouts. A level floor sits 2 cm above maximum
terrain support, retaining the building's original height above that floor.
Skirts follow every support-cell/diagonal crossing around the original footprint
and bury their lower edge 8 cm into terrain. They never enlarge the mapped
footprint or imply entrances, stairs, basements, public access or engineering.
`Foundation_concrete` is registered with the shared material coverage stage.

The building collider extends down through its foundation while preserving the
roof height and concave-footprint triangulation. Excessive relief remains an
actionable feature-specific review failure; do not build arbitrarily tall
foundation walls to conceal unsupported sites. Existing reviewed architecture
continues to use protected level support pads, not automatic foundation/entrance
replacement. `tests/test_terrain_foundations.py` and the foundation-aware native
terrain smoke test cover the shared geometry, support and collision contract.

Source-blockout wall grounding now replaces report footprint vertices instead of
mutating lists shared with the unlifted wall surfaces. This prevents applying
the foundation floor height twice to wall bottoms. New walls meet their skirts
at the recorded floor and retain the full height above it. Synthetic wall
min/max tests and the expanded native fixture cover the fix. Previously generated
assets are not silently rebuilt; reviewed/inherited packages need an explicit
migration if their old visuals exhibit this gap.

## Smoother geometry, not only lighting

`protected_smooth_surface_v1` in `config/terrain.json` now refines the actual
terrain shape as well. The shared implementation is `tools/terrain_surface.py`;
DEM source blockouts and constrained inheritance both consume it by default.
It uses a 4 m aligned support grid, 24 m Gaussian/cubic smoothing and a bounded
maximum 1.5 m height adjustment. These are inferred surface-processing choices,
not extra observed elevation samples.

Buildings, roads, supported bridge/water profiles and inherited scenery are
reserved. Fine cells touching occupied geometry keep the previous surface,
with a 24 m smooth transition to the adjustable open land. This preserves level
building pads and foundations instead of creating gaps. Inherited-map refinement
reserves conservative projections of active visual assets too; broad batches
must not be mistaken for empty ground.

For an already finished map:

```powershell
.\.venv\Scripts\python.exe -m tools.terrain_refine `
  --city cities\current\city.json --output cities\refined_ground
```

This builds a new package without selecting it. The ground render mesh and
ground collision are rebuilt together from identical exported vertices. Material
roles, UVs, land/water cutouts and horizontal footprints are retained; original
assets are archived byte-for-byte. Road collision, buildings, water, bridge
rails, spawn and visual-layer placements are unchanged. Unsupported transforms,
non-DEM ground, hidden reviewed ground overrides or exceeded budgets fail with
review-required errors, not partially conformed geometry.

The new fine support grid and updated terrain-aware expansion choices travel
with the package. Acquisition still caches the original coarser source DEM;
expansion resamples onto the inherited fine-grid alignment and freezes the
overlap before smoothing new areas. Existing maps do not silently receive a
different terrain shape just because the default refinement profile changed.

`tests/test_terrain_surface.py` covers reduced geometric angularity, protected
support, bounds, resolution, geometry/collision rebuilding, archived assets and
coarse-source/fine-support expansion. `tests/godot_terrain_surface_smoke.gd`
checks native collision heights and driving across the refined open terrain.

Surface-refinement verification: all 459 Python tests passed. Native import,
389 terrain collision-height probes, a 25 m open-ground drive and the 705.63 m
river/bridge loop passed. Identical frozen cameras show the smoother shape,
not merely changed lighting. In the local candidate, terrain triangles increased
from 11,289 to 81,791 while occupied support, roads, buildings, water and scenery
placements remained unchanged.
