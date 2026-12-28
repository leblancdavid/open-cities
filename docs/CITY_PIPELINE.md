# Generic offline city pipeline

The pipeline consumes an **already imported city package**, not a location
picker or unreviewed imagery. It integrates shared generation capabilities and
records unsupported cases; it is not yet worldwide one-click reconstruction.
Read [FRAMEWORK_ARCHITECTURE.md](FRAMEWORK_ARCHITECTURE.md) for the long-term
goal and the rules for adding common templates/props.

For the proposed location-to-package coordinator, deterministic replay and
expansion contracts, and phased automation roadmap, see
[AUTOMATED_MAP_GENERATION.md](AUTOMATED_MAP_GENERATION.md).
That roadmap does not change the current commands or review requirements.

## Plan and build

```powershell
.\.venv\Scripts\python.exe -m tools.city_pipeline plan `
  --city examples\demo_city\city.json --output work\my_city_plan.json

.\.venv\Scripts\python.exe -m tools.city_pipeline build `
  --city examples\demo_city\city.json --output cities\my_automatic_city
```

An optional `--godot <console executable>` enables offline export of shared
parked-car visuals when mapped parking and safe stalls exist. Without it, that
adapter reports the missing requirement. No runtime generation/network is added.
The build never changes `city.local.json`.

For a selected-map plan/build/verify/review/promote loop, see
[MAP_ITERATION.md](MAP_ITERATION.md) and `tools.city_iterate`. It fingerprints
framework changes, refreshes coverage and refuses stale candidate promotion.
Imagery review, reconstruction evidence and texture rights stay separate gates;
no imagery download or photo reconstruction is implied.

Every new pipeline build also publishes `detail_coverage` in its manifest:
a hashed JSON inventory and adjacent `map.svg` with a north-up, 50 m grid.
`detailed` means a recorded visual override or prop exists, **not complete**;
`partial` contains details and remaining building blockouts; `blockout` has
unfinished buildings only; `unassessed` has no supported detail records.
Mapped open roofs are separately recorded as `source_preserved`, never counted
as missing enclosed buildings.
An inherited enclosed roof blockout is explicitly labeled as legacy in coverage.
Reviewed expansion can preserve eligible original enclosures through the
[legacy roof contract](MAP_EXPANSION.md#legacy-enclosed-blockouts).
Unassessed includes acquisition buffers and unmapped space, not approved lots.
Feature IDs, blockout reasons and active report hashes accompany the grid.
Cells use a fixed local origin, so expansion retains identities when the
georeference and cell size remain unchanged. Recompute after changing assets:
this is an inventory, not a manual approval or prop regeneration state.
Legacy prop schemas are only partially inventoried; absence is not proof of
missing geometry, and a protected override is not proof of reconstruction.

To inventory an existing package without regenerating any geometry:

```powershell
.\.venv\Scripts\python.exe -m tools.city_coverage `
  --city cities\current\city.json --output cities\coverage_candidate
```

This creates a new data-only candidate and never changes the local selection.

Configuration:

* `config/city_pipeline.json`: explicit stage switches, seed and geometry budgets.
* `config/building_templates.json`: archetypes, variants, generator capabilities.
* `config/lowrise_profiles.json`: shared low-rise palettes; variants can select
  a palette without editing a city or adding a new generator.
* `config/prop_kits.json`: shared prop owners and placement/runtime contracts.
* `config/urban_surfaces.json`: optional urban-context mineral aprons around
  large buildings, supported on ground triangles with greenery/prop exclusions.
  The `urban_surfaces` stage is disabled by default; opt in explicitly.
* `config/terrain_sidewalks.json`: opt-in mapped-side/mapped-width sidewalk
  overlays on exported at-grade DEM ground. `terrain_sidewalks` defaults to
  false, including in older profiles missing that optional key. This bounded
  adapter is separate from the still-deferred flat-ground `streets` stage;
  gaps, unknown evidence and visual review remain explicit.
  See [TERRAIN_SIDEWALKS.md](TERRAIN_SIDEWALKS.md).
  The standalone [expansion planner](SIDEWALK_EXPANSION_PLANNING.md) assesses
  only new road records and does not publish geometry or enable a pipeline stage.
  Its separate explicit [publication adapter](SIDEWALK_EXPANSION_PUBLICATION.md)
  consumes a fresh plan; native additive preservation and review remain required.
  Scoped publication iteration records can also continue as
  [historical expansion state](ITERATION_EXPANSION_STATE.md), never as approval
  of the added geography.
* `config/surface_material_policy.json`: inferred template finishes; the default
  `surface_materials` stage textures new shared templates only. A profile-local
  `surface_material_policy` object can select a different art direction.
* `config/scenery_materials.json`: required semantic prop/surface recipes. The
  default `scenery_materials` stage finishes known kit surfaces and audits all
  visible material coverage after geometry and glazing stages.
* `--profile`, `--registry`: alternate shared or package-local data profiles.
* `--overrides`: explicit feature reservations or inferred design selections.
* `--state`: previous generated `choices.json`, preserving building choices.

Area acquisition now fetches smoothed DEM support for at-grade maps;
see [TERRAIN_ELEVATION.md](TERRAIN_ELEVATION.md). On those packages this finish
pipeline preserves the grounded source blockouts and defers legacy flat-ground
template/placement adapters with explicit review records. It does not itself
download or infer terrain.
The [bounded constrained expansion adapter](CONSTRAINED_EXPANSION.md) can retain
wholly inherited water/bridge support islands during distant land expansion;
new constraints and boundary-spanning water still require separate review.
Water-aware imports can preserve inherited inferred water/bridge profiles while
conforming surrounding land. Finished-map migration uses `tools.city_elevation`.
Eligible standalone imports can also use the
[source-backed static expansion baseline](SOURCE_BACKED_BASELINES.md) instead
of fabricated coordinator provenance. This does not migrate arbitrary legacy
finish/controller metadata or later source archives.
The separate [traffic archive preservation contract](TRAFFIC_ARCHIVE_PRESERVATION.md)
now retains verified historical mapped facts and associations through expansion,
without merging archive authority or approving control support/behavior.
Reviewed expansion can also preserve bounded analytic glazing using the frozen
report, presentation profile and actual named glTF surfaces. Explicit selectors
outside the historical batch are inventoried separately; excluded and unannotated
facades stay as authored. Native checks confirm shader ownership and inherited
render preservation. Added buildings remain unglazed.

`inherited_landscape_expansion_v1` checks a previously installed river
presentation separately. It requires unchanged constrained water, an original
atmosphere report and profile, and a 256 × 256 grayscale shoreline lookup that
reproduces the mapped boundary and world bounds. An old profile without an
explicit backdrop is accepted only with matching evidence in the pre-migration
archive and the original sky recipe. Water-only profiles retain the existing
sky. The pipeline makes no regional backdrop choice during expansion.
Godot checks the active water and sky materials, reversible controller state
and flow clock. The receipt includes matched shoreline and horizon views.

For expansion, acquire with `--terrain-state <previous city.json>` and continue
with terrain-aware pipeline `--state` choices. Planning rejects missing terrain,
changed references or omitted inherited support instead of flattening the map.

### Covered streets and elevated building connectors

Source import resolves supported `tunnel=building_passage` roads **after** terrain
and ordinary roads are built. The road follows the exported ground, joins
compatible roads at both portals and keeps its source ID and traffic direction.
A unique mapped `building` or `building:part` bridge polygon with explicit metric
`min_height` and `height` supplies the span. An OSM layer number gives relative
ordering only. The importer checks full-width paved support and modeled headroom;
the span has its own overhead collision and an inferred exterior shell.

Missing dimensions, intersecting ground buildings, genuine tunnels, bridge
deck conflicts and ambiguous approaches remain review cases. The finish pipeline
preserves affected blockouts instead of templating across the opening. No
sidewalk alignments, signed clearances, interiors or pedestrian access are
inferred. The dedicated native gate checks overhead collision and drives through
each resolved passage. At-grade DEM expansion can preserve already resolved
mapped spans when the source geometry, support and overhead collision replay
exactly. With `--preserve-reviewed`, the builder can also replay the archived
local dimension plan and retain its original visual layer. For a selected-map
passage iteration with an archived source manifest, expansion retains the old
iteration report as history and requires fresh verification. New passages,
unresolved connectors and regrading of existing passages still require review
or a dedicated adapter. Completed DEM split-blockout retrofits can expand in
reviewed mode when the archived source, original retrofit meshes and the wing
foundations and collision replay exactly. Older split packages without the
archive remain outside this workflow.

The [blocked passage adapter](MAP_EXPANSION.md#inherited-blocked-passages)
can keep an omitted road closed under a single unchanged building, including
an older connector imported as a grounded blockout. It preserves the existing
collision and review record. Opening the road needs a separate review.
On expanded packages, the shared scenery reservations also protect those
corridors and [unmodeled footbridge lines](CONSTRAINED_EXPANSION.md#unmodeled-footbridges).
These exclusions apply to urban surfaces, planting and prop placement even
when an open-roof pass handles its own omitted polygons separately.

For a selected package, `city_iterate build --passage-plan` can supply modeled
dimensions for a mapped span or split a combined, level source blockout into two
wings and an overhead connector. DEM splits require a separately owned foundation
whose mesh replays exactly; the wing skirts and collision retain its support and
the opening stays clear. Shared batched foundations and reviewed buildings/frontages
are outside the retrofit's scope. See
[selected-map iteration](MAP_ITERATION.md#covered-road-retrofit).

Initial DEM builds retain a separate concrete foundation mesh for each
uniquely identified building flagged by mapped passage review. This records
which mesh belongs to that building without changing its support or collision.
The initial build still leaves the opening unbuilt until an explicit plan is applied.

## Classification and templates

Mapped tags are recorded as evidence, separately from inferred template choices.
Building names do not establish use. Condo ownership, fuel pumps, public access,
mall layouts and standalone-node/building associations are not guessed.

| Family | Initial executable coverage |
|---|---|
| Apartments / condos | Existing bounded residential facade styles |
| Office / civic / parking | Existing bounded style-specific shells |
| Retail / convenience stores | Low-rise shop shell or eligible retail facade |
| Houses | Simple rectangular gabled/hipped/flat shells |
| Unknown use | Neutral low-rise or generic mid-rise inference, labeled unknown |
| Gas station / mall / religious | Recognized review items; dedicated template needed |
| Open roofs / carports | New imports omit unsupported geometry with review records; inherited assets remain protected, never newly enclosed |

Regularized shells keep the existing simple-footprint, flat-ground, 8–48 m and
2–16-level limits. Low-rise shells initially require four rectangular flat
corners, 16–650 m², 3–12 m height and 1–3 plausible storeys. Roofs fit inside
the original maximum height. Low-rise windows are opaque facade overlays, not
cut openings or interiors. Unsupported cases retain source blockouts.
Hipped roofs include a pyramid form for square footprints. Low-rise facades
include shallow base courses (split around doors) and roof-edge bands. These are
inferred visual details, with no added collision, interiors or access claims.
Additional `house_gable_framed`, `house_hip_framed` and `compact_shop_framed`
variants use the shared `facade_detail: framed` capability: projecting sills and
lintels, slim corner trim, and divided residential windows. Shop panes remain
clear for the existing display kit. Relief is artist-inferred, projects at most
15 cm and retains the registered `trim` material role. Existing variant recipes
and signatures are unchanged; previous state pins existing choices rather than
automatically retrofitting finished buildings.

Synthetic before/after relief review (no city selection or animated clocks):

```powershell
.\.venv\Scripts\python.exe -m tests.export_facade_relief_fixture
& $Godot --path . --rendering-method gl_compatibility --windowed `
  --resolution 1000x750 --script tests/godot_facade_relief_smoke.gd
```

Images are written to `work/facade_relief_review/`. This fixture checks native
glTF loading and visible relief; it is not an in-city drive/terrain validation.

For an explicit additive retrofit of an existing finished package:

```powershell
.\.venv\Scripts\python.exe -m tools.city_facade_relief `
  --city cities\current\city.json --output cities\relief_candidate `
  --all-eligible-lowrise
```

This standalone adapter verifies shared low-rise triangles, palettes and opening
catalogs before adding separate trim-only layers at each existing rigid support
transform. It preserves all inherited files, map/collision, reviewed overrides,
displays and terrain. Other building families and changed templates are skipped
with reasons; it never converts them to low-rise shells. The finite budget is
20,000 triangles. A fresh whole-scene scenery-material audit retains inherited
assignments and finishes the new `trim` surfaces. This is an explicit offline
adapter, not automatic terrain-wide facade support. Review/import/drive-test the
new candidate before selecting it.

Each candidate is geometry-preflighted. Existing visual overrides, including
reviewed reconstructions, take precedence over inferred generation.

Fresh imports no longer turn mapped `building=roof`, `carport` or `canopy`
polygons into enclosed shells or solid building colliders. Their archived source
geometry remains intact and `source_import_skips` carries an actionable review
record under `mapped_open_structure_geometry_v1`. This is an omission, not
generated roof geometry, approved access or a reconstructed structure. Existing
packages are not rewritten or stripped. Exact omission records can continue
through supported at-grade expansion when their source evidence is unchanged.
New mapped roof polygons can likewise remain reserved omissions; legacy
enclosed blockouts and sources without safe polygon reservations still block.
Their full mapped polygons remain conservative exclusions through the shared
scenery reservation helper, so omission does not create empty lots for planting,
paving, sidewalks or fixtures. Missing reservation evidence requires review.

The opt-in scenery batch can now add [dimensioned flat open-roof visual
shells](OPEN_ROOF_VISUALS.md) through the shared adapter. It requires an explicit
flat shape, rectangular outline, metric `height`/`min_height`, qualified at-grade
DEM support and no reviewed/unknown visual conflicts. Supports, collision and
access remain unverified; unsupported source omissions remain in the review
queue. Bounded explicit reviewed at-grade expansion can retain their exact
reports/assets/source/support through the shared finish-preservation adapter.
The [new-area roof adapter](NEW_AREA_ROOFS.md) also runs inside that expansion:
parents that enabled roof visuals can append eligible shells only on added
ground, with a dedicated replay proof. Blockout-only parents stay omission-only.
Neither path replaces legacy blockouts or transfers structural, collision,
visual or access approval.

## Persistent choices and overrides

The final manifest's `pipeline` field references a report; its `choices` path
references the package-local state file:

```powershell
.\.venv\Scripts\python.exe -m tools.city_pipeline build `
  --city cities\expanded_raw_city\city.json --output cities\expanded_finished_city `
  --state cities\previous_finished_city\pipeline\<run-id>\choices.json
```

Choices use stable feature IDs and a seed, not spawn distance or processing
order. Prior variant choices remain pinned when variants are added. Front edges
are reused for unchanged footprints. Changed classification, removed variants,
incompatible geometry and exhausted budgets are explicit review/defer cases;
previously applied buildings cannot silently be dropped to satisfy a new budget.
Explicit reconstruction reservations and manual archetype choices also persist.
Applied surface-material selections and their definition/texture signatures are
also captured in `choices.json`. Expansions using `--state` retain those choices;
adding policy candidates does not reshuffle existing buildings. Inherited
annotations win. Changed material definitions or unsupported styles generate
review records, not silent replacements. See [SURFACE_MATERIALS.md](SURFACE_MATERIALS.md)
for explicit retrofit planning and state migration.
If a previously reviewed override is missing from a fresh expanded package, the
feature is flagged for reattachment rather than silently replaced by a template.
Omitted source-import geometry and warnings remain visible in the plan.
Resolved template definitions (including palettes/style settings and generator
revision) are fingerprinted. Reusing a variant ID after changing its definition
requires explicit per-feature `variant` approval; older state without these
fingerprints also requires review. Adding unrelated variants does not invalidate
existing choices. Generator behavior changes must increment the revision in
`tools/building_templates.py`.

Example package-local overrides (use IDs from that map's plan):

```json
{
  "schema_version": 1,
  "buildings": {
    "fixture/house": {"archetype": "house", "variant": "house_gable", "note": "Reviewed design choice"},
    "fixture/landmark": {"action": "preserve", "note": "Reserved for reconstruction"}
  }
}
```

Approved reconstruction assets enter through the existing package/visual-override
contract. They are not rebuilt from template state. Source IDs must remain stable
across imports; migrating changed IDs is a separate review operation.
Rebuild an expanded map from its new raw/reviewed source package plus previous
choices. State is not an asset database: reviewed reconstructions still need to
be reattached to that source package. Supplying an already finished package
protects all of its existing overrides rather than retemplating them.

The offline expansion adapter can now carry a bounded pipeline state through
explicit `--preserve-reviewed` expansion of an otherwise eligible DEM package.
It archives the old report/choices, retains old decision rows exactly, rebases
map/support metadata and marks all added features unassessed/review-required.
It does not rerun this finish pipeline or choose new templates/props. Static
opaque presentation/lighting may be retained; other finish/controller contracts
still require review. See [MAP_EXPANSION.md](MAP_EXPANSION.md#pipeline-choices-and-static-finish-continuation).
Mapped parking, grass and plaza finishes can also be retained in reviewed
at-grade expansion. Their original reports, visual layers, and mapped
footprints stay bound to the same source evidence. The expansion itself does
not finish newly mapped ground; a later scenery batch can assess it.
Mapped crossing paint and regional lane dividers can likewise be retained.
Their producer layers stay linked to the original path or road record; a road
extension has its own identity and does not inherit an inferred paint pattern.
Mapped woodland trees retain their original assets, placements, mapped extents,
and verifiable trunk support. Named inspection cameras retain their original
coordinates and are included in matched native captures. Newly mapped woodland
can be assessed in a later scenery pass.
When a subsequent pipeline plan sees a protected asset, its prior inferred
archetype/variant/template provenance and material pins remain distinct from
current mapped observations; retaining that metadata is not regeneration approval.

## Finish adapters and safety

The pipeline can generate flat street paving, furniture/material finish,
vegetation, mapped-only scenery, parked cars, eligible displays/street wear,
glazing on **new** templates and water shading. It preserves already applied
stages rather than doubling them. Optional adapters that cannot satisfy their
contracts produce review records and do not publish partial output.

For an existing selected map, `city_iterate build --scenery-batch` sequences the
supported additive passes and records which stages applied, retained existing
layers, or need review. It does not run the older broad finishing pipeline or
replace reviewed content. See [selected-map iteration](MAP_ITERATION.md).
For a generic package, `tools.city_pipeline build --city <input>/city.json
--output <candidate> --scenery-batch` runs the same additive passes as one stage
before the final material and coverage audits. Set `stages.scenery_batch` in a
profile to keep it enabled for repeat builds. The generic report records the
result of each pass. With the batch enabled, set `"scenery_passes"` in that
profile (1–8, default 1) to run several additive passes inside one build. Each
pass starts from the previous candidate and preserves its additions. The
report records the earlier rounds, final adapter statuses, and whether the
build stopped because no scenery was added or it reached the pass limit.
Street fixtures can continue on later batches when the
[frozen fixture state and exported supports](LAMP_PROPS.md#street-slot-continuation)
still verify. Bulk mode defers the legacy street-replacement and
street-finish stages so they cannot hide or duplicate additive work. The
[offline generator](MAP_GENERATOR.md#request-schema-version-1) can run this
same stage automatically in a `scenery`-quality job after packaging the
blockout. Neither path selects the candidate automatically.

The sidewalk pass can finish separately mapped `highway=footway`,
`footway=sidewalk` paths with an explicit supported `width`. It uses the mapped
alignment for full-width tiles on qualified DEM ground and leaves protected
endpoints, roads, crossings and obstructions clear. Missing widths, curves and
unsupported grade separation go to review. A clipped way with one continuous
line is eligible; disjoint segments require review. These visual paths do not create
road associations or qualify sites for lamps, furniture or signs. On recognized
river-and-bridge terrain, a separate path must stay outside the inherited water,
bank, deck, rail and approach protection areas. The whole tile must also match
exported ground collision. Road-side tiles on that terrain additionally require
an at-grade adjoining road deck and supported ground across the gap to the
tile. Explicit reviewed at-grade expansion can retain finished separate-path
tiles when their mapped alignment and width evidence are unchanged. It keeps
the tiles and their original assets byte-for-byte. The continuation report flags
newly mapped paths for review even when the parent sidewalk pass placed no tiles.
The [expansion sidewalk planner and publisher](SIDEWALK_EXPANSION_PLANNING.md)
can add qualified tiles on those new paths outside all inherited ground.
Expansion of constrained sidewalks still requires a dedicated preservation adapter.

Initial sidewalk builds and scenery batches report budget deferrals separately
from evidence and support rejections. A scan stop identifies the next stable
slot or source and counts the remaining work it skipped. For a different
budget, review a fresh standalone build from the original source with an explicit
sidewalk profile. Batch reruns retain existing sidewalk tiles; they do not
automatically resume a deferred sidewalk scan.

For an explicit blockout finish pass, `tools.city_urban_surfaces --building-id`
can limit inferred mineral paving accents to selected buildings. The separate
`tools.city_blockout_frontage --city ... --plan ... --output ...` adapter accepts
a version-1 plan with `source_city_sha256` and `walls` entries naming a
`building_id`, source footprint `edge` index, mapped `road_id` and shared frontage
`style`. It adds shallow, opaque window and trim panels on unobstructed
road-facing level blockout walls, including elevated walls. Source geometry,
collision and reviewed facades stay in place. The resulting visual layer uses
the scenery-material and spatial-coverage reports. A new source-pinned plan can
set `continue_existing: true` to append untouched walls within the cumulative
triangle budget. Existing wall identities, scene assets and placement records
are retained. `city_iterate build --frontage-plan` runs the same adapter from
the selected package. `--auto-frontage` instead finds up to four new commercial,
office, or retail blockouts facing named roads, preferring nearby unfinished
buildings and rejecting blocked views. It selects shared styles by mapped
building type and stable ID. Native tests and visual review still gate promotion.

`tools.city_mapped_crossings --city ... --plan ... --output ...` can add paint
to explicitly selected mapped `footway=crossing` ways. Its local plan contains
`schema_version: 1`, `source_city_sha256` and `source_feature_ids`. Only
contiguous, fully supported stripes on exported road triangles are published;
bridges, water, ambiguous supports and unsupported alignments remain for review.
The paint layout is inferred. The adapter adds no crossings to the source map,
changes no collision or access, and refreshes scenery and spatial coverage.
The explicit `city_iterate build --mapped-crossings` mode searches the package's
hashed mapped paths automatically, preserves existing paint, and queues
unsupported paths. It skips crossings with explicitly incompatible markings or
restricted access. Review native integration and matched views before promotion.
When an explicitly mapped zebra crossing includes long off-road approaches,
the same pass can isolate one transverse at-grade deck span. This requires a
path or linked node with zebra marking evidence, clear endpoints off the deck,
one road centerline, and support and clearance for every stripe on the span.
Other marking types, split decks and ambiguous alignments still require review.
One automatic run considers up to 2,048 remaining paths and can add up to 48
supported crossings, within the cumulative triangle budget. Reports separate
added, retained, skipped and unscanned work so a budget stop is visible and
continuation can reuse the resulting package. No per-crossing input plan is
needed for the automatic pass.

`city_iterate build --mapped-paving` searches the package's mapped surface
parking polygons for explicit asphalt or concrete. It clips visual overlays to
exported bare-ground triangles and reserves buildings, roads, water, greenery
and existing detailed surfaces. It adds no parking layout, access or collision.
Other materials require review.

`city_iterate build --mapped-grass` uses the same ground overlay adapter for
explicit `landuse=grass` polygons, with the shared grass material. It finishes
supported exposed ground within the mapped boundaries and preserves paths,
existing scenery and collision. Park and woodland tags alone do not qualify.

The scenery batch also finishes eligible concrete pedestrian area polygons.
It clips the concrete to exposed exported ground, preserves existing paving
and covered roads, and sends the result through native and visual review.
The finish conveys neither legal access nor sidewalk support for fixtures.

For parking, grass, and plazas, rerun the same bulk pass to finish additional
mapped areas. Each pass can add six areas within its cumulative 16,000-triangle
budget, retains existing overlays byte-for-byte, and reports evidence and budget
deferrals separately. Already finished source features stay pinned; changed
boundaries or material on an inherited feature require separate review.

`city_iterate build --mapped-woodland` places static trees from the shared
park planting kit only inside mapped `natural=wood` polygons. It qualifies
each trunk base on exported ground, reserves the full crown, and avoids mapped
paths, water, roads and existing scenery. Tree locations, counts and forms are
inferred; the pass adds no species, public access, animation or collision.
Later bulk runs may add trees to other mapped woodland polygons. They preserve
the trees and crowns already placed, and keep the cumulative 18-tree budget.
A woodland that already has trees stays pinned even if its source boundary is
edited. Legacy occupancy or reviewed scenery uses separate review.

`city_iterate build --lane-markings us_urban_oneway` adds illustrative white
dividers only to mapped paved one-way roads with two to four explicit lanes.
The profile is an explicit art-direction choice. The pass avoids junctions,
crosswalks, bridges and incompatible tagged layouts, and uses the exported
road triangles. It does not change traffic behavior or collision.
For the generic bulk build, put `"lane_markings": "us_urban_oneway"` in the
city pipeline profile or the generator's scenery request. The batch paints
lane dividers after crossings so it can preserve their clearance.
Rerun the same profile to continue on eligible roads without paint. The pass
keeps existing meshes and placements, reserves their footprints, and adds up
to eight roads within the cumulative 6,000-triangle limit. A changed profile
or reviewed road replacement needs separate review. Reports distinguish
retained roads, new paint, and remaining roads blocked by support or budget.

`city_iterate build --bridge-finish` fits thin inset metal coping to the
existing exported bridge rail tops. It qualifies the actual rendered support
against each inherited rail record and keeps the original deck, barriers and
collision. Bridges with unsupported rails or reviewed replacements require review.
Rerunning the scenery batch preserves existing coping and can finish up to
eight additional bridges within the cumulative 5,000-triangle budget.
Reports distinguish bridges with missing or unsupported rails from bridges
deferred by a budget; rerun the resulting candidate to continue per-pass work.
Reviewed expansion can keep [one complete coping batch](MAP_EXPANSION.md#inherited-bridge-rail-coping)
when its original rail support and material evidence still match. Deferred
or multi-pass batches and unsupported iteration histories need review.

Non-paving ground finish reports pin the path and hash of the input
material audit. Reviewed expansion replays the policy for eligible
[base ground materials](MAP_EXPANSION.md#inherited-base-ground-materials)
to verify the recorded changes. The new geography gets its own material
audit, with the original assignments retained on inherited meshes.

The final scenery-material stage adds metric-scale material detail to registered
props, ground, foliage, signs, optics and structural surfaces without changing
their geometry or behavior. `city.json` references its hashed `scenery_finish`
coverage report. Unknown roles enter the review queue; lettering, custom
textures and specialized water are explicitly reported exceptions.
Every new kit must preserve/register semantic material roles and pass this audit;
see [the surface development contract](SURFACE_MATERIALS.md#whole-scene-coverage-required-for-new-development).
When new templates are added to a package with existing street-life scenery,
the pipeline can append window vignettes on those newly generated buildings.
Inherited displays and street wear are not regenerated. Additive displays use
stable opening identities, the versioned shared kit and cumulative geometry
budgets; blocked panes are skipped.
The shared scenery batch can also start or continue a display-only pass on
verified low-rise shop templates without a finished street mesh. It compares the
installed shell and opening catalog with the shared template, leaves authored
or separately overlaid façades for review, and records unsupported and
budget-deferred shops. Reruns preserve existing displays and street wear and
can add displays to up to four new shops per pass within 18,000 cumulative
street-life triangles.
An optional `bicycle_racks` stage (disabled in the default profile) extends the
shared furniture kit on supported flat sidewalks. Its envelopes include bicycle
space; authored door approaches, walking strips and inherited props are reserved.
Enable it explicitly for an inferred scenery candidate, not as evidence of a
mapped cycling facility. Custom profiles must include the explicit stage switch.

Unlit street/wall fixtures also have an explicit additive adapter,
`tools.city_lamp_props`, extending the shared furniture/building-life kits.
It uses independent regular streetlight slots, actual graded sidewalk support
and verified low-rise wall/opening catalogs; inherited fixtures remain untouched.
The opt-in scenery batch uses the same adapter; other facade families remain review-required.
See [LAMP_PROPS.md](LAMP_PROPS.md) for variants, clearances, limits and review tests.

The scenery batch can append benches and bins to other qualifying mapped-width
sidewalk tiles. It preserves the existing furniture slots, local support and
spacing. A pass can add eight fixtures within a cumulative 32-fixture budget;
reports track tiles blocked by clearance or support separately from deferred
tiles. Legacy broad furniture finishes still need separate review.

Street-name signs can also continue across passes. The batch retains prior signs
and their local support, then adds signs at other eligible junctions within
the shared eight-sign and 30,000-triangle budgets. Changed labels or junctions
are flagged for review rather than used to place a second sign.

Existing source hashes, overrides and source visual layers are protected.
Legacy attribution-appending adapters are isolated by archiving cumulative
attribution and restoring inherited bytes. Generated intermediate packages are
temporary; only a validated final package is copied to a new destination.

The default backdrop is **none**: generic water shading does not install
Reno/Great Basin ridges. A basin backdrop requires an explicit profile choice.
Future regional profiles must also account for climate and road conventions.
The existing street adapter still uses an illustrative road-marking profile,
not verified country-specific traffic rules.

### Important current limits

* Mapped traffic-control and entrance/site associations still require the
  dedicated review tools. The pipeline reports that missing adapter explicitly.
* Mapped scenery is eligible only through an explicit mapped-only policy;
  image hints/unmapped gaps never become automatically approved lots.
* Persistent state currently stabilizes **building choices**, not all legacy
  prop placement. Exact per-anchor prop reuse across fresh expanded-map builds
  remains a milestone. Existing reviewed layers are protected in-place.
* A completed build can contain review-required/deferred features and stages.
  Inspect `choices.json` and the stage report before selecting it. The report's
  `review_required` flag and `review_queue` consolidate unsupported/deferred
  buildings, adapter failures and removed feature IDs. Source-import warnings
  also flag the source-geometry stage for review.
* No source downloads within this finish pipeline, image reconstruction, access
  validation, navmesh, complete worldwide terrain or location-picker workflow
  is implied. Offline acquisition has initial DEM support with explicit limits.

## Synthetic capability fixture

The tracked `examples/template_city/` input includes houses, a convenience
store, apartments, explicit condominiums and deliberate unsupported fuel/mall/
roof cases, plus mapped park/parking polygons. Its coordinates are invented CC0
test data, not a real location:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout `
  --input examples\template_city\layout.geojson `
  --manifest examples\template_city\source_manifest.json --output work\template_layout
.\.venv\Scripts\python.exe -m tools.city_package build `
  --input work\template_layout --output cities\template_raw --id template_fixture --name "Template fixture"
.\.venv\Scripts\python.exe -m tools.city_pipeline build `
  --city cities\template_raw\city.json --output cities\template_finished --godot $Godot
```

The resulting low-rise store uses the shared storefront-display kit through its
opening catalog. It does not introduce a duplicate prop implementation.
