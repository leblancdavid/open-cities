# Preservation-safe map expansion

`tools.map_generator plan-expansion` establishes a parent-package contract
before acquiring or rebuilding a larger area. It is **preflight only**, not an
expanded-map builder. It never downloads, merges geometry, changes packages or
selects a map.

The capability `parent_preservation_preflight_v1` is registered in
`config/map_generator.json` with automatic expansion/selection disabled.
The separate `parent_aware_acquisition_v1` capability captures inherited sources
for review. `additive_at_grade_blockout_v1` can now assemble a **limited,
generator-owned DEM blockout** into a larger candidate. An explicit
`--preserve-reviewed` extension now preserves bounded static building overrides
and scenery layers on an otherwise supported blockout. General finished-map
migration (broader presentation/placement contracts, dynamic controllers and other
terrain/resource types) remains unsupported.

The same explicit preservation mode now also accepts a bounded generic-pipeline
choice-state and static opaque-material/lighting presentation contract. This is
state continuation, not automatic detailing of the added area; see below.

The [inherited constrained-support adapter](CONSTRAINED_EXPANSION.md) can also
retain wholly inherited water/bridge islands while adding distant land in
explicit reviewed mode. It requires exact evidence/profile/collision/support
preservation and complete native bridge driving; it does not extend waterways
or bridges across the old boundary or migrate legacy finished-map contracts.
If the parent includes [inferred bridge approach joins](CONSTRAINED_EXPANSION.md#angled-bridge-approaches-on-new-imports),
the same mode checks the existing road mesh and collision against the frozen
endpoint evidence. Expansion keeps the original join policy and geometry.

An explicit [source-backed static baseline](SOURCE_BACKED_BASELINES.md) can
preserve eligible standalone DEM imports without fabricating coordinator
ownership. It uses complete source/geometry bindings and native inherited
render proof; unknown finish/controller metadata and multi-archive ownership
remain separate blockers.

The [historical traffic archive adapter](TRAFFIC_ARCHIVE_PRESERVATION.md)
preserves eligible `traffic_data` state independently of base-geometry sources.
Only exact archived controls can carry over into a new base capture. Changed
evidence, conflicting road facts and unknown inherited-area additions still
require review; no general finish/controller allowlist is enabled.

### Historical building design and review cameras

Explicit `--preserve-reviewed` can carry forward building-only `design_passes`
and offline `design_views`. Each pass must retain its hashed plan, report,
attribution and original input map and scene. The archived selection, front
edge and per-building design record must agree with the inherited override
binding. Street-replacement plans and contracts that changed collision still
require separate review. Expansion does not replay an archived design plan or
generate designs for new buildings.

Offline cameras retain their original positions, labels and order, including
duplicate labels. They do not become in-game inspection views. Native
verification captures the first two with identical framing on both packages
and requires those images in the receipt; the preservation inventory accounts
for the remaining uncaptured views separately.

```powershell
.\.venv\Scripts\python.exe -m tests.export_reviewed_expansion_fixture --design-archive --suffix YOUR_NEW_SUFFIX
```

### Previously approved building replacements

`approved_building_override_expansion_v1` handles privately packaged,
terrain-migrated `buildings/<index>/building.gltf` replacements. Each active
replacement must have exactly one archived approval and preview. The validator
checks the original map and base scene, review restrictions, attribution,
building identity, original wall and roof names, footprint, collision, front
edge, transform and inspection camera. It measures the installed shell's
topology, bounds, base and decorative envelope. The shared terrain migration
must explain the active heights of the shell, front edge and camera.

An approval can predate traffic enrichment. In that case the traffic archive
must account for every original road. Removing only the recorded traffic
fields in memory must reproduce the approved map hash. The enriched map and
all original files stay intact. Missing approvals, ambiguous bindings and
unexplained map edits stop the batch. The limits are 32 replacements, 50,000
triangles per shell and 16 MiB per evidence file.

Each approved building gets a matched inspection view and native visibility
and collision checks. The existing approval covers only that inherited
replacement. Expansion grants no permission to reconstruct new buildings,
use imagery, distribute the package or select the candidate.

### Historical terrain migration

An eligible `--preserve-reviewed` parent can carry its flat-to-DEM migration
archive: the original city manifest and assets, migrated map and scene,
migration report, source DEM and historical support grid. The archive is
checked against the active map's unchanged inherited building and road rows,
original DEM samples, and water and bridge profiles. Archived support must
account for the historical building and road heights. Later ground
refinements can use different active support; the existing constrained
expansion checks still govern that support and current collision.

Expansion does not replay the old migration or reuse its verification. Native
verification must pass for the current parent and candidate.

```powershell
.\.venv\Scripts\python.exe -m tests.export_constrained_expansion_fixture --migration-archive --suffix YOUR_NEW_SUFFIX
```

### Inherited water presentation

`inherited_landscape_expansion_v1` preserves the active water shader on
unchanged constrained water. It checks the original atmosphere report,
profile and credits and reproduces the 256 × 256 shoreline pixels and
world bounds from mapped water. The visible `mapped_water` surface must
match the original migrated triangles or the shared DEM tessellation
at float32 precision. Replay is bounded to 4,096 input triangles, 32,768
grid cells and 32,768 rendered triangles.

An explicit `backdrop: "none"` retains the existing sky. An older profile
without a backdrop selector requires the identical pre-migration landscape
and water records and the original basin recipe. Expansion never chooses a
regional sky or extends mapped water. The constrained terrain and bridge
checks still apply. Native checks cover both controllers and the matched
shore and horizon views.

### Legacy terrain rendering repairs

Reviewed expansion can retain a legacy active ground-normal repair, or a
later surface refinement with its archived normal-pass input. The refinement
requires the hashed original and refined maps, scenes and support evidence.
The active scene must retain the refined ground and its materials. The refined
mesh triangles must match ground collision, and the refined support samples
must survive expansion exactly. For inherited bridges, the archived grid
controls collision tessellation during replay; elevations still come from the
active support and the inherited bridge collision must replay exactly.

Earlier normal repairs are retained as history when refinement supersedes
them. No repair is rerun, and checks and captures apply only to the new
candidate. Refinements without their archived normal input still require
separate review.

The bounded `SURFACE_PRESERVING_JUNCTION_PAVING_UVS_V2` ground finish can
retain one untranslated `mapped_roads` replacement. Its asphalt has to match
the hidden base road mesh and original collision, while its sidewalk mesh
must stay on the archived piecewise surface and use the original road-local
UVs. A pinned input or a traceable terrain migration supplies the source
street and charts. Expansion reserves the actual street and roadside
footprints. Added road blockouts may meet inherited asphalt but cannot cover
it or impinge on the curb and sidewalk clearance. The added road mesh shares
the active inherited asphalt shader and its pinned material assignment. Only
the asphalt presentation continues: other paving producers, broad ground
finish, and new sidewalks still require separate review.

### Historical no-op ground finish

An `INFERRED_GROUND_FINISH_V1` pass with no paving and zero material changes
can be carried as history. Its archived output coverage must agree with the
pinned input audit, or with a unique matching content-addressed standalone
audit for older passes, apart from the producer's bookkeeping fields. Any
later active coverage still follows the usual inherited-material checks.
Expansion does not rerun ground finish or use its report as approval.

### Inherited base ground materials

`--preserve-reviewed` also accepts an `INFERRED_GROUND_FINISH_V1` pass
that changed only the original visible `inferred_land`, `inferred_banks`
and `mapped_roads` batches. The pass must cover every such batch present
in the original scene. New non-paving reports pin the input coverage path
and hash. For older reports, exactly one content-addressed audit must
reproduce the result within the 64-report search limit.

The verifier replays the shared material policy on a copy of that audit
and compares the entire output and list of changes. It checks the original
scene against the beginning of the combined scene, compares land and road
faces with collision at float32 precision and checks the active material
assignments. The limit is 500,000 faces per target. Added batches receive
the usual `scenery_materials` classification. The historical pass makes
no changes to them. Replacements, changed layer materials, partial records
and other ground profiles need review. Paving has its own contract above.

### Inherited bridge rail coping

`--preserve-reviewed` can keep one complete `bridge_finish` batch on
inherited road bridges. Each bridge needs a unique mapped way, both rail
strips and a visible exported rail mesh. The verifier derives the rail
outlines from the mapped road, fits the shared inset to the actual mesh
and compares each local glTF, layer translation, support record and metal
assignment with the original. The batch may contain up to eight bridges,
512 rail segments per bridge and 5,000 coping triangles in total.

Skipped, deferred or multi-pass batches need review. Restore missing
reports from the original package before retrying. These checks retain
existing details; they do not add rails, alter collision or authorize
new bridge construction. A separate `city_iterate` publication must also
pass the [bridge publication history checks](ITERATION_EXPANSION_STATE.md#bridge-rail-publications).

The expansion report records both inventories in
`reviewed_preservation.finish_contracts`. Each expansion needs fresh
[native evidence](MAP_NATIVE_VALIDATION.md), including matched views of
each retained coping layer and each changed base surface. The
[offline fixture](CONSTRAINED_EXPANSION.md#angled-bridge-approaches-on-new-imports)
exercises both contracts through a second expansion with reordered inputs.

### Inherited façade relief

Reviewed expansion can retain static shared low-rise trim. The archived
placement report, installed shell and trim mesh, source footprint, rigid
transform, and active trim material must agree. The original layer and
collision are preserved, with no trim applied to added buildings. Native
verification checks all retained trim and captures up to four matched façade
close-ups. Authored shell replacements require their own contracts.

### Inherited window shades

Reviewed expansion preserves existing static window panels and rails on
verified regularized shells. It checks the full producer report chain,
including older batches, against the installed scenes, rigid support, source
designs, and archived and active material coverage. Existing geometry and
collision are carried forward; new buildings receive no shades. Native
verification checks every retained panel and rail material surface and
captures up to four matched façade close-ups. The separate `building_details`
batch, including entrances and roof equipment, can continue under the
lettering contract below when its full lineage is available.

### Inherited urban aprons

Reviewed expansion can retain one complete `urban_surfaces` producer batch.
Each mesh must agree with the reported footprint, host building and apron
envelope, and follow the inherited exported ground at the original offset.
The archived and active concrete material assignments are checked separately.
Native verification checks every retained apron and captures up to four
matched views. No new aprons are placed during expansion. Packages with
multiple apron producer batches still require a lineage adapter.

### Inherited lettering, wayfinding and building details

Reviewed expansion verifies a complete lettering-only producer batch against
the original reports, source glTFs and bundled font. That comparison checks
both the letters and unchanged boards, panels, entrances and roof details.
An active terrain-era copy must be byte-identical and match the archived
migration descriptor. The path preserves the associated static `wayfinding`
and `building_details` reports when the whole batches and their source
associations can be verified. Intersection lettering is also checked here;
the intersection contract below binds its placement and the signal controllers.
No letters or signs are generated in added geography. Native
verification checks each visible clean lettering mesh and requires matched
close-ups.

### Inherited designed frontages

Reviewed expansion can retain the static designed-shell `frontage` batch.
The adapter verifies the original hosts, street-facing openings, complete
overlay and pinned material assignments. It uses the inherited source map
for the same obstacle and street checks on repeat expansion. If terrain
migration renamed the overlay, its descriptor and bytes must still match
the original. Native verification checks all retained material surfaces and
captures up to four matched façade views. Blockout frontage and deformed
frontage require separate review. Added buildings receive no frontage from
this preservation pass.

### Inherited unlit fixtures

Reviewed expansion retains one complete initial `lamp_props` batch. Street
fixtures must still match the recorded road slots and sit on the whole
exported sidewalk base. Wall fixtures must still match the shared low-rise
door and wall geometry. The adapter verifies both material surfaces, the
original mesh and transform, and the original bounds. Native verification
checks the inherited material surfaces, street-base support and absence of
fixture lights or collision. Legacy rows are checked without rewriting the
report or granting new placement rights; appended fixture batches currently
require a separate lineage adapter.

### Inherited bicycle racks

Reviewed expansion retains one complete `furniture_extension` bicycle-rack
batch. Each rack must match its original curb slot, shared metal geometry,
and material assignment. Terrain-era copies must be byte-identical to the
original. The adapter checks the four physical feet against the imported
sidewalk plane and separately reserves the larger bicycle envelope against
new geometry. The envelope must remain covered by exported paving. These
checks add no racks, bicycles, collision or access claims. The native
receipt includes matched close-ups and verifies every foot on the imported
sidewalk.

### Inherited intersections

Reviewed expansion retains a bounded historical junction batch on
independently verified paving. It checks source approaches and mapped
evidence where present, the original archived crossing markings and current
paved landings, fixture mounts and materials, and the exact inherited
visual signal axes. New geometry must avoid the retained crossing
footprints. Native verification checks that the imported controller still
drives its original lenses through both phases and that frozen-clock views
match. This preserves the existing visual controls and collision without
adding traffic rules, interpreting new junctions or claiming accessibility.

### Inherited pedestrian approaches

Reviewed expansion can keep a bounded pedestrian batch whose original
producer files survive in the terrain archive. It binds each route to its
archived entrance, selected flat road section and actual street export.
The walking surface must still cover the whole route at the original
paving height. Visual driveway ramps must retain their indexed geometry,
and new roads and buildings must avoid the retained approaches.

The original planter export remains in the archive. An installed planter
layer also needs its preserved transform and paved mounts; a layer already
absent at terrain migration stays archived. Native verification compares
the inherited street meshes, materials and collision and requires matched
approach views. The adapter creates no paths, traffic access or collision.

### Inherited riverfront landscaping

Reviewed expansion can retain a bounded riverfront batch with its original
approach paving and meadow. It checks the original archived scene or the
documented natural-props, branching, planting and bulk revisions. The
installed clusters must retain their historical identities, fit the reported
bank envelopes, and still have their original flat support. New roads and
buildings must avoid the approaches and landscaping. Native verification
compares inherited meshes, materials and collision and captures matched
bank views. Seating and other scene revisions require separate review.

### Inherited street-life displays and treatments

Reviewed expansion retains archived opaque storefront displays and their
bounded extension batches, plus visual road wear, covers and grates.
Displays stay bound to the verified window pane and original host
transform. Street treatments must retain the recorded footprints, mesh
roles and flat asphalt support. The original material assignments and
terrain-conformed copies carry forward. Verification checks imported
styled meshes and matched storefront and street views. Expansion adds
no displays, utilities, interiors or collision.

### Inherited parked vehicles

Reviewed expansion can retain the archived occupancy car batch. It binds
the active static `ParkedCars` hierarchy to its historical GLB and terrain
support, verifies the original mapped lot and both installed stall stripes,
and checks each car's paint, full footprint and four tire-contact witnesses.
Stalls reserve space individually; a single vehicle batch can span several
lots. Native verification checks the imported styled surfaces and matched
parking views. The historical exporter log and embedded GLB stay packaged
as inactive evidence. Cars remain visual-only.

New occupancy previews can use the offline exporter's
`--portable-materials` option to retain the shared car shape and palette
and apply the approved detail materials through scenery coverage.
The option leaves existing reviewed assets untouched.

The original occupancy-owned scenery export can accompany a supported
package. Revised occupancy reports must still agree with their installed
scenery owner and tree records.

### Inherited reviewed scenery ground

Reviewed expansion retains mapped parking, park, grass, woodland, and
plaza selections tied to their original review and source snapshot. It
preserves the terrain-migrated ground triangles, installed stripes and
registered material choices, and checks their terrain support. Archived
terrain tessellation gaps are recorded rather than filled. The original
area reservations carry forward, while native verification checks styled
ground meshes and matched views. Park-tree geometry and large native
resources remain separate contracts.

### Inherited planter vegetation

`--preserve-reviewed` can retain a complete batch of planter replacements
and inferred street wells with a terrain migration archive and verified
paving.
`inherited_planter_vegetation_expansion_v1` checks each original source
slot, placement frame, terrain copy, installed transform and material role.
The remaining furniture stays installed once. The full stone base must
match the exported sidewalk triangles, and the trunk must meet its soil.
The expansion report reserves the original footprint and installed crown,
including maximum wind displacement. Later prop placement reads these
reservations. Assembly and native verification both check new roads and
buildings against them.

Each tree has one foliage controller. Native verification checks
the active shaders, textures, amplitudes, phases, bending parameters and
clock updates. It compares imported triangle counts for every role and
requires up to five matched, frozen-time views, sampling each source group
first. The batch limit is 32 trees. The package and cumulative reviewed
geometry limits below still apply. A missing owner, failed support check
or exceeded budget blocks the batch for review.
Expansion adds no planting and grants no new review or access approval.

For later leaf sprays, preflight can also trace street-tree revisions
through the anatomy and optional height-cap passes. It checks the installed
vertex ranges, measured envelopes and unchanged mounts. Capped trees must
retain the previous root vertices and horizontal leaf positions.

### Inherited natural planting

`inherited_natural_planting_expansion_v1` covers the shared `natural_*`
reports in `--preserve-reviewed` mode. It requires the full sequence from
variation (revision 2) through anatomy (11), optionally followed by street
height adjustment (12). The scenery, occupancy, riverfront and planter
checks must all pass. A partial archive or missing owner blocks the batch.
The original mapped areas and reviewed bank are source evidence. Individual
tree locations, silhouettes and bank arrangements remain inferred artwork.

* The verifier follows each original layer through its archived scene
  changes. It checks original solid identities, appended buffers, retained
  surfaces, material recipes, triangle totals and placement records. One
  historical bulk report format counted only edited triangles and labelled
  every bank cluster revision 5. The difference must equal the retained
  grass and flower triangles. The full measured batch counts against limits.
* Each mapped tree must own a disjoint range of bark and leaf vertices.
  The ranges must cover the complete batch. Anatomy must retain the earlier
  foliage and root vertices. Root samples must agree with both terrain
  support and exported ground. Each bank triangle must belong to one
  cluster with the original seed, kind and supported earth mount.
* Expansion retains the installed assets, canopy and root reservations,
  bank footprints and street wind controllers. It adds no planting or
  collision. It records `reviewed_preservation.finish_contracts.natural_planting`
  and repeats these checks on the candidate. Historical approval never
  carries over. [Native checks](MAP_NATIVE_VALIDATION.md) cover the
  imported surfaces, ground contact and matched views.

Offline inspection allows up to 128 trees, 96 bank clusters, two million
natural triangles per revision and 2 GiB of evidence. Other owners can
have stricter limits. The [large scene profile](MAP_NATIVE_VALIDATION.md#large-embedded-scenes)
can admit eligible visual histories up to 384 MiB each. The plan reports
resource, position and triangle budget failures independently. Preserve
the complete archive and resolve those limits before attempting assembly.

To reproduce a network-free expansion with a park, woodland, riverbank,
wind-controlled planter and two parked cars, use a fresh suffix. The
fixture runs the real revision producers once to create its parent. The
second expansion reverses the synthetic source order and adds a building.
Add `--iterations` to publish the last two revisions through an isolated
selected-map workflow. This also exercises the [street-height history
checks](ITERATION_EXPANSION_STATE.md#street-height-publications) and the
historical water and sky profile.

```powershell
.\.venv\Scripts\python.exe -m tests.export_natural_expansion_fixture --godot $Godot --suffix sample
$Map = "work\natural_expansion_sample"
.\.venv\Scripts\python.exe -m tools.map_generator verify --godot $Godot `
  --parent "$Map\parent\city.json" --package "$Map\first\city.json" --output "$Map\check_first"
.\.venv\Scripts\python.exe -m tools.map_generator verify --godot $Godot `
  --parent "$Map\first\city.json" --package "$Map\repeat\city.json" --output "$Map\check_repeat"
```

## Plan against a parent

Use the actual parent revision and a strictly larger WGS84 selection:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator plan-expansion `
  --parent cities\my_map\city.json --bbox $West $South $East $North `
  --output work\expansion_plan.json
```

The output must be new and outside the immutable parent package. Planning:

* Validates the parent's hashed files, active geographic frame and source archive.
* Rejects shrinking/equal bounds and records current small-area provider limits.
* Pins the parent manifest, active map/collision, complete asset inventory,
  spawn, generation settings and any recorded building/material choice state.
* Pins the DEM provider, horizontal/vertical origins, source/support grid identity,
  acquisition processing settings and source tile hashes.
* Reserves inherited overrides, additive layers, controller ownership,
  placements and attribution; reviewed content is never retemplated by this tool.
* Reports flat parents as explicit terrain-migration cases, not flat fallbacks.

`status: planned` means the checked preconditions passed, **not approval to
rebuild**. `status: blocked` includes actionable reasons, such as missing state,
reviewed-layer migration or source changes. `review_required` remains true and
`automatic_expansion_build` remains false in both cases.

With reviewed content, the preflight still records a reviewed-layer migration
blocker. This is not blanket assembly permission: the narrow adapter can accept
that **one** blocker only after checking its complete static preservation
contract with explicit `--preserve-reviewed`. Every other source/support blocker
still stops assembly. Choice state alone is not an asset database.

The plan's separate `assembly_preflight` inventories parent-contract blockers
for explicit reviewed assembly using the assembler's own gates. It reports
unsupported manifest contracts, generator ownership, constrained terrain and
each unsupported road or open-roof feature, with required actions. It also
checks the historical iteration, presentation fields and override descriptor
keys independently, so a failed budget check cannot hide those issues. Safe
source capture for review remains subject to the main preflight's blockers.
`requires_further_validation` is not assembly approval: reviewed
asset/state inventories, expanded-source compatibility, geometry, native gates
and matched visual review still have to pass. No geometry or selection changes.

### Inherited blocked passages

With `--preserve-reviewed`, `inherited_blocked_passages_v1` can keep a
mapped `tunnel=building_passage` road closed through repeated expansion.
It discovers omissions from the archived source, excluding already resolved
passages. The batch limit is 32. Each road needs a single simple at-grade
line 3–70 m long, a supported highway class and a width of 2.5–18 m. Its
centerline must lie within one inherited building, allowing 25 mm at the
mapped boundary. Each building can own only one blocked road.

The original polygon, full footprint collision, building record and source
tags must still match. An ordinary building can retain an existing reviewed
shell. A legacy connector grounded by an older importer must have its own
complete, unclaimed base walls and roof, `bridge=yes`, layer one and no
raised clearance. Coverage flags it as `legacy_grounded_connector`. A
connector without a qualified blocked road still needs review.

The importer must skip each road again. A modern omission must match the
original reason and affected building. A historical grade-separation skip
can remain when replay produces the expected building-passage diagnostic
and separately skips any old grounded connector. The candidate keeps the
original omission and collision. New land, paving, road widths and buildings
must avoid the corridor and building footprint, each with a 0.25 m margin.
The shared placement checks on expanded maps rebuild these exclusions
from the map and active sources. They verify the original omissions,
source evidence and building record hashes without loading the combined
scene. Assembly and native verification separately check base meshes,
including unique ownership after source IDs are normalized to mesh names.

`blocked_passage_preservation` records source and building bindings,
omissions, grounded connectors and the outstanding opening review.
The verifier repeats the inventory and clearance checks and requires
[matched cameras and native collision comparison](MAP_NATIVE_VALIDATION.md).
No road, headroom, access or reconstruction approval is generated. Review
new or changed sources and any proposed opening separately.

To exercise both types of omission together, use a fresh suffix:

```powershell
.\.venv\Scripts\python.exe -m tests.export_preservation_fixture structures --suffix sample
$Map = "work\structures_expansion_sample"
.\.venv\Scripts\python.exe -m tools.map_generator verify --godot $Godot `
  --parent "$Map\parent\city.json" --package "$Map\first\city.json" --output "$Map\check_first"
.\.venv\Scripts\python.exe -m tools.map_generator verify --godot $Godot `
  --parent "$Map\first\city.json" --package "$Map\repeat\city.json" --output "$Map\check_repeat"
```

This synthetic parent includes two blocked roads, one grounded connector,
two [unmodeled footbridges](CONSTRAINED_EXPANSION.md#unmodeled-footbridges)
and two modeled road bridges. The second expansion reverses source order.

### Inherited open-structure omissions

Fresh source import reports mapped roof/carport/canopy polygons instead of
enclosing them. Supported at-grade expansion can retain those exact omission
records and unchanged archived source evidence. The expansion report's
`open_structure_preservation` lists retained source IDs and explicitly states
that it generated no roof geometry and still requires review. Native preservation
checks bind the inventory, source evidence and retained review rows. Repeated
expansion carries the same omissions forward; source feature ordering does not
change them.
The shared scenery reservations retain their complete mapped polygons even
though no roof meshes or building colliders were generated.

This omission contract does not support roof reconstruction or migration of legacy enclosed roof
blockouts, unreservable new structures, missing review records, changed inherited source geometry
or dimensions, constrained terrain, columns or access. Those remain blockers.
No geometry or collision is removed from the parent.

### Legacy enclosed blockouts

In `--preserve-reviewed` mode, an existing enclosure for a mapped roof,
carport or canopy can be retained as a historical blockout. The adapter
requires unchanged archived tags and a unique simple polygon, exact ownership
of named base wall/roof meshes, a collider matching the inherited footprint,
and containment inside the old ground. It assesses up to 64 inherited
blockouts per map; ambiguous or overridden assets require review.

The current importer still omits these sources during replay. Expansion keeps
the original building rows, collider and scene assets, records
`legacy_roof_preservation`, and neither publishes a duplicate nor labels the
inherited building as an omission. Native verification checks the archived
bindings, render/collision preservation and absence of overlapping new paving.
Coverage identifies the retained enclosure as a legacy blockout needing review,
not a reconstructed roof. New roofs use the existing omission/visual adapters.

```powershell
.\.venv\Scripts\python.exe -m tests.export_reviewed_expansion_fixture --legacy-roofs --suffix YOUR_NEW_SUFFIX
```

### Omission fixture

Synthetic omission source/expansion fixture (new output suffix required):

```powershell
.\.venv\Scripts\python.exe -m tests.export_open_structure_fixture --suffix YOUR_NEW_SUFFIX
```

### Dimensioned open-roof visual preservation

Explicit `--preserve-reviewed` can also retain the bounded
[`mapped_open_roofs`](OPEN_ROOF_VISUALS.md) visual contract on otherwise supported
generator-owned at-grade DEM maps. The same roof replay used by continuation
validates original omission/source bindings, explicit dimensions, recipe
signatures, whole-footprint exported support, exact scene hashes, descriptors
and cumulative triangles. Reports and assets stay byte-for-byte unchanged,
and the new finish-contract inventory records retained roof IDs separately
from the original omission-only inventory.

The native gate requires the original report reference and the complete bound
finish inventory, rechecks source/support on the expanded package and tests
actual inherited rendering. Existing pipeline choices and named cameras can
continue alongside the roofs. Repeated expansion preserves the same producer
bindings without resetting budgets or generating roof geometry.

Changed inherited dimensions/geometry/support, recipe or mesh changes, missing
records, unsupported legacy blockouts, constrained terrain, controllers and
unsupported old iteration records still block. `--replan` never waives these
limits. Floating visual shells remain floating and structurally unverified:
preservation is not reconstruction, access permission or transferred approval.

The [new-area roof adapter](NEW_AREA_ROOFS.md) now handles added mapped polygons
inside the same offline build. A parent with enabled roof visuals may append
qualified new-ground shells through a dedicated expected-byte additive proof;
blockout-only parents remain omission-only. Unsupported polygons stay unbuilt
and reserved, with deferred/unscanned work reported separately.

Synthetic combined pipeline/roof expansion fixture (new output suffix required):

```powershell
.\.venv\Scripts\python.exe -m tests.export_roof_preservation_fixture --suffix YOUR_NEW_SUFFIX --pipeline
```

## Check a cached larger-area acquisition

If a matching expanded cache already exists:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator plan-expansion `
  --parent cities\my_map\city.json --bbox $West $South $East $North `
  --input work\expanded_capture\layout.geojson `
  --manifest work\expanded_capture\manifest.json `
  --output work\cached_expansion_plan.json
```

Supply both source paths or neither. Cached-source comparison uses stable feature
IDs and distinguishes:

* Unchanged features and metadata-only changes to OSM versions/timestamps or
  clipping notes.
* Added features, including additions intersecting the inherited source area.
* Changed or removed inherited features, which require review rather than
  deletion or replacement.
* Road extensions whose clipped geometry still equals the previous centerline
  and whose evidence tags agree. These still need seam, junction and collision
  validation; recognition is not permission to merge them.

Geometry comparison is conservative. Ring/coordinate representation changes can
require review even when a human would consider a footprint equivalent. Feature
enumeration order does not change classifications; source byte hashes still pin
the particular cache used to produce a plan.

The cached manifest must use the **parent origin**, declare the exact enlarged
bbox and reference both elevation and `terrain_state`/previous support. The
preflight checks:

* The previous support field and the existing adapter's inheritance hash match.
* Source grid alignment and coverage retain every inherited source sample
  exactly; recorded raw samples must also remain unchanged.
* Provider, vertical reference metadata, smoothing, resolution and buffer settings
  remain compatible.
* All inherited provider tiles remain present and unchanged, and cached tile
  bytes match their declared hashes.

Missing/changed evidence blocks rather than being repaired or guessed.

The existing acquisition adapter can prepare such a cache with explicit network
authorization and `--terrain-state <parent city.json>`; see
[TERRAIN_ELEVATION.md](TERRAIN_ELEVATION.md#expansion-must-inherit-terrain-state).
The separate generator's current **independent `acquire` command is not an
expansion command**: do not use its new bbox-centered origin for this workflow.
Use the parent-aware command below to connect that terrain-state contract to the
generator without invoking the independent new-location workflow.

## Acquire with a frozen parent

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator acquire-expansion `
  --parent cities\my_map\city.json --bbox $West $South $East $North `
  --job work\expansion_capture_job --output work\expansion_capture `
  --allow-download
```

This is **source capture only**, not an expanded-map build. It:

1. Runs the parent preflight. All initial blockers except reviewed-layer migration
   stop capture before network access. Layer migration blocks assembly, but does
   not prevent safely collecting evidence for review.
2. Copies the exact parent manifest and every manifest-listed asset into a
   private, immutable job snapshot. It does not copy arbitrary neighboring files.
   Choice state, collision, reviewed visuals, materials, controller ownership and
   attribution remain available even if the original package later disappears.
3. Freezes the bbox, original horizontal origin, parent identity and inherited
   generation settings. It calls the shared terrain acquisition adapter with the
   frozen `previous_city` (`--terrain-state` equivalent), retaining its vertical
   origin, processing policy, source overlap and previous support field.
4. Runs checkpointed OSM/DEM acquisition, assembles a source cache, then compares
   it against the frozen parent. Source changes remain review records; no geometry
   is merged, no choice is rerolled and no inherited feature is removed.
5. Exports the cache and comparison reports to a new destination, without
   selecting or installing anything in the game.

Network access still requires `--allow-download`. Without it, initialization
freezes the parent and pauses at `awaiting_download`, making no provider request.
Resume explicitly:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator resume `
  --job work\expansion_capture_job --output work\expansion_capture `
  --allow-download
```

Completed network stages replay offline without that flag, including after the
original parent is moved/deleted. Raw OSM is reused after a DEM failure. Interrupted
review handoffs resume without repeating downloads. An incomplete parent-mode job
cannot fall through to ordinary new-location generation.

This initial implementation captures the **whole enlarged bbox**, with existing
small-area/provider limits; delta-only downloads are future work. OSM source
manifests and the registered AWS Terrarium terrain provider are required;
explicit synthetic source manifests and unsupported parent providers are refused
before requests. Tests use mocked provider responses and private synthetic terrain.

Parent snapshots are bounded to 8,192 files and 2 GiB; exported cache content,
including reports, is bounded to 128 MiB (`config/map_generator.json`). Snapshots
currently duplicate assets rather than hard-linking mutable originals. This can
be expensive for finished maps; a verified immutable asset store is future work.
Failed initialization remains available for inspection and may require a new job.

### Cache handoff and integrity

The output contains:

* `layout.geojson`, `manifest.json`, `overpass.json`.
* `elevation/elevation.json`, provider tiles, attribution and
  `elevation/previous_support.json`.
* `parent-preflight.json` and `preflight.json`, preserving the parent contract and
  cached-source comparison, including blockers.
* `expansion_cache.json`: hashes, lineage, request bounds/origin and explicit
  capture-only/review-required flags.

There is no `city.json`, generated model or independent generation request in the
export. Private job paths and the snapshot's asset files are not copied into the
public cache. The frozen parent stays in the generator job for supported assembly.
Output must be new and separate from both that job and the original parent.

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator validate-expansion-cache `
  --cache work\expansion_capture\expansion_cache.json
```

Validation checks hashes, closed file inventory, source/dependency layout and
agreement between lineage/review records. It rejects playable-package resources
and changed approval flags. These are unsigned integrity checks, **not native,
geographic or rights approval**.

A cache may be valid while `preflight_status` is `blocked`: for example, a mapped
building changed or the parent has reviewed layers requiring migration. The
evidence is retained for review, not applied. Ordinary `run` continues to reject
terrain-inheritance inputs instead of accidentally rebuilding them as a new map.

## Detect stale plans

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator check-expansion `
  --parent cities\my_map\city.json --plan work\expansion_plan.json
```

For a cached-source plan, repeat the matching `--input` and `--manifest`.
Checking recomputes the contract and rejects changed parent files/manifests,
source/cache bytes, requested inputs or framework fingerprints. A matching
blocked plan is still blocked; a successful check does not grant build or
selection approval.

Plans contain no machine-specific paths or operational timestamps. They pin
content identities and require callers to supply the parent/cache locations.
They are integrity/planning records, not signed attestations.

Keep standalone source caches under ignored `work/` or outside the Godot project.
Editor-generated import sidecars are not source evidence and will fail a closed
cache inventory check. When extracting a cache from an installed package, copy
only its cache-manifest-listed files, not engine sidecars.

## One resumable expansion job

For an eligible generator-owned DEM blockout, `expand` coordinates parent
snapshot/acquisition, source-cache export and additive assembly:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator expand `
  --parent cities\my_area\city.json --bbox WEST SOUTH EAST NORTH `
  --job work\my_expansion_job --output cities\my_area_expanded --allow-download

# Resume with download permission only if acquisition still needs it:
.\.venv\Scripts\python.exe -m tools.map_generator resume `
  --job work\my_expansion_job --output cities\my_area_expanded --allow-download
```

The first command without `--allow-download` freezes inputs and pauses before
network access. Unsupported finished parents are rejected before copying or
downloading. Failed initialization needs a fresh job path; a valid initialized
job can resume after provider errors, interruption or assembly failure.

`expansion-job.json` checkpoints cache export and assembly independently. Each
attempt writes to a fresh private folder. Interrupted geometry restarts as a
whole; completed stages are hash-checked and reused. Unrecorded/partial attempts
remain for diagnosis and are never adopted as completed output. The capture
subjob retains its own OSM/DEM checkpoints. Mutated outputs, changed frozen
parents and changed framework fingerprints block resume/export.

`status --job ...` checks the journal; `export --job ... --output ...` copies
the completed candidate to a fresh destination without acquisition or rebuilding.
No automatic `--replan` is used by this job; framework changes require a new job
revision. The lower-level cache assembler still offers explicit replanning.

Native verification is available through the explicit
[`verify --job` gate](MAP_NATIVE_VALIDATION.md), not a mandatory generation stage.
Expansion verification now requires a separate bounded road-join/terrain-seam
drive in both directions in addition to the ordinary road smoke. A candidate
with no safe eligible straight seam route remains review-required, even if its
inherited roads drive successfully; one passing seam is not whole-map coverage.
Fixed-camera review and selection remain separate. `candidate_ready` is not
visual approval, reconstruction completeness or permission to replace the
selected map. Nothing runs inside gameplay.

For a mocked-provider end-to-end fixture (fresh output suffix required):

```powershell
.\.venv\Scripts\python.exe -m tests.export_expansion_job_fixture --suffix my_check
```

This creates `work/generator_expansion_job_my_check` and separate parent/expanded
preview packages under `cities/generator_job_*_my_check`. It never selects them.
The existing native expansion smoke script accepts this parent/expanded pair.

For a negative terrain-expansion fixture with no new road continuation:

```powershell
.\.venv\Scripts\python.exe -m tests.export_expansion_build_fixture `
  --suffix no_road_seam --no-road-continuation
```

For a supported parent with static reviewed content, add `--preserve-reviewed`
to the initial `expand` command. The boolean is pinned in the job journal and
reused by `resume`; it is not inferred from a building name or supplied anew on
each stage. Unsupported reviewed parents still stop before downloads.

It should load and pass ordinary inherited-road driving, but explicit expansion
verification must return review-required rather than claiming seam coverage.

## Assemble an expanded blockout candidate

For a generator-owned at-grade DEM blockout, use the frozen parent and a validated
cache from that exact revision:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator assemble-expansion `
  --parent work\expansion_capture_job\parent\city.json `
  --cache work\expansion_capture\expansion_cache.json `
  --output cities\my_area_expanded
```

The lower-level command also accepts `--preserve-reviewed` explicitly. Default
assembly continues to reject reviewed overrides/layers rather than silently
opting into migration.

Assembly is offline. It publishes a new, ordinary data-only city package, never
an in-place edit. Interrupted/failed attempts leave no partially published city;
rerunning against the same inputs produces byte-identical output on the same
toolchain. This initial assembly stage restarts as a whole, rather than resuming
individual geometry substeps.

### Supported scope and preservation

* The parent must be a generator-owned DEM blockout, with no custom presentation
  or unsupported runtime/finish contracts. Authored overrides/layers require the
  explicit narrow adapter below. Verified prior expansions are supported.
* No water, bridges, tunnels, open roofs/carports, constrained inherited terrain, excessive road
  grades or unsupported new building footprints are automatically assembled.
* Parent hashed assets remain byte-identical in the new package. A combined
  embedded glTF appends new geometry while retaining every old node, mesh,
  material, accessor and buffer entry/index as an unchanged prefix.
* Parent building/control/road records and ground/road collision triangles remain
  exact prefixes. New mapped road continuations have separate stable IDs; old
  centerlines are not resampled or replaced.
* New terrain triangles are clipped outside the inherited ground rectangle.
  Additional mapped paving excludes all inherited paving and cannot change it
  within the old source-selection area. A continuation can pave the acquisition
  buffer beyond that source edge while preserving the underlying old ground.
* New buildings must clear the old ground envelope by 3 m. Unsupported or
  conflicting mapped geometry requires review; it is not moved or invented.
* The horizontal/vertical frame, complete overlapping support field, spawn and
  prior material selections remain fixed. Global terrain bounds/overview and
  the downward fall-reset threshold may grow with the new area.
* The default scenery-material coverage audit runs with inherited targets
  protected. Known new roles receive shared finishes; unknown roles block
  publication. Detail coverage is refreshed. No blanket texture retrofit occurs.

Expansion geometry is part of the **base scene**, not a decorative layer: F6/F9
must not hide new terrain while leaving collision active. `generation_sources`
points to the new hashed source archive; older archives remain intact. This
lets another capture/assembly continue from the larger revision without reading
the original smaller bbox as if it were current.

Limits are registered in `config/map_generator.json`: 64 new buildings, 200,000
new triangles, 500,000 cumulative ground/road collision faces, 25% maximum road
grade and a 2 GiB candidate budget. Exceeding a budget never drops inherited
features. The 10 µm clipping tolerance handles numerical boundary slivers, not
placement/clearance relaxation.

### Package capacity and combined scenes

New map, additions, combined scene, assembly report, final material audit
and coverage JSON use compact serialization without rounding. Canonical
signatures, source cache files, historical assets and earlier reports keep
their existing encodings. Assembly counts the entire staged directory,
including the new manifest, source cache, continuation records, materials
and coverage. If it exceeds the limit, the error reports the inherited and
new byte counts and the excess. Choose a smaller area or review the storage
format before retrying. Never remove evidence to fit the budget.

For combined scenes over 16 MiB, the [indexed base check](MAP_NATIVE_VALIDATION.md#combined-expansion-bases)
replays the exact merge, including every buffer fingerprint. It also checks
the archived combined scenes on later expansions. No other asset gains a
higher mesh limit.

To exercise dense bases, approved buildings or explicit water-only profiles
with synthetic data, use a fresh suffix. Each command creates a parent and
two expansions under `work/<profile>_expansion_sample`. Verify the first
against `parent` and the repeat against `first` as in the planting example.

```powershell
.\.venv\Scripts\python.exe -m tests.export_preservation_fixture dense --suffix sample
.\.venv\Scripts\python.exe -m tests.export_preservation_fixture approved --suffix sample
.\.venv\Scripts\python.exe -m tests.export_preservation_fixture water --suffix sample
```

### Stale plans and quality boundaries

By default, stale generator/source/parent plans block assembly. After a generator
update, `--replan` explicitly recomputes the preflight against the **same frozen
source bytes and parent revision**, without downloads. It records that decision
and does not waive changed sources, terrain, asset hashes or other blockers.

Native validation and visual review remain pending in the package's expansion
report until separately checked. Assembly is not automatic selection or proof
that a whole area has been reconstructed.

Preserving a clean/untextured parent while finishing new surfaces can leave a
visible material boundary. This first path prioritizes preservation; a consistent
whole-map finish needs an explicit reviewed retrofit, not a silent material
change. New geometry remains a procedural geographic blockout.

### Narrow static reviewed preservation

`static_reviewed_blockout_expansion_v1` in `config/map_generator.json` is owned by
`tools/map_reviewed_preservation.py`. It is not a general finished-map adapter.
Its first supported scope is:

* Otherwise eligible generator-owned at-grade DEM packages, including repeated
  expansions. Existing base geometry/collision/support stay unchanged.
* Fully embedded `.gltf` visual-only assets with one flat, static, translation-only
  scene. GLB migration, animation/skins, collision/navigation import hints and
  unknown descriptor/controller fields require a dedicated adapter. Signal
  and foliage controllers require their respective intersection and
  [planter vegetation](#inherited-planter-vegetation) checks.
  External texture/buffer dependencies also require review here: the native
  snapshot profile is broader than the strict portable export/install profile,
  and passing its inspection alone must not imply handoff support.
  Eligibility reuses `tools.map_generator.transfer_profile` for the complete
  manifest inventory, including archived assets. The assembler repeats the
  portable check on the complete reviewed candidate before publishing it.
* Building overrides explicitly associated by inherited `building_id`, selecting
  only existing exporter-owned meshes of that building. Street/ground overrides
  and guessed nearest-building associations remain unsupported.
* Whole-object 3D bounds and conservative 2D envelopes **inside inherited ground**,
  with a 0.25 m footprint margin. New paving/buildings must also clear those
  envelopes by the existing 3 m clearance, including inside acquisition buffers.
  Out-of-support assets and conflicts block, not move, shrink or drop content.
* At most 256 instances, 6,000,000 position vertices and 2,400,000 triangles
  across the full reviewed inventory. A repeated placement counts again,
  even when it shares a scene. Ordinary scenes are limited to 500,000
  positions each. Only the [large embedded scene profile](MAP_NATIVE_VALIDATION.md#large-embedded-scenes)
  can admit a larger individual batch. The reader decodes one bounded
  buffer at a time and translates the extrema to compute instance bounds.
  The 16 MiB limit applies to metadata for indexed exporter scenes and to
  the whole file for other reviewed glTF layouts. Archived copies count
  toward resource and package limits even when they have no active instances.

The expansion report's `reviewed_preservation` subrecord identifies this explicit
extension to the default blockout capability. It freezes descriptor/material
signatures, asset hashes, stable instance IDs, whole-object bounds and placement/
collision ownership. For larger inventories it also records `triangles` and
`large_scenes`, including each large file's hash, size, decoded bytes, active
placement count and imported triangle count by mesh. Asset bytes, associations,
transforms, material selections and prior source collision are retained.
The whole-scene material audit preserves
old assignments and audits new geometry; detail coverage is refreshed. Previous
redistribution approval cannot approve newly added geography, so the new
candidate's package-wide approval is false; inherited evidence/assets remain intact.

Native verification additionally requires `inherited_visuals`: actual imported
parent/candidate vertex arrays, transforms, visibility, materials/textures and
building colliders are compared. Standard frozen cameras are supplemented by up
to four stable close-up cameras from recorded reviewed bounds, identical between
parent/candidate. Ordinary integration, seam driving and human visual review
remain separate gates. No gameplay generation or automatic selection is added.

Synthetic fixture using the shared source-building and street-furniture kit:

```powershell
.\.venv\Scripts\python.exe -m tests.export_reviewed_expansion_fixture --suffix my_review
.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --package cities\reviewed_expansion_candidate_my_review\city.json `
  --parent cities\reviewed_expansion_parent_my_review\city.json `
  --godot $Godot --output work\reviewed_expansion_check_my_review

# Durable resumable expansion-job fixture, for verified export/handoff checks:
.\.venv\Scripts\python.exe -m tests.export_expansion_job_fixture `
  --suffix reviewed_job --reviewed
```

These fixtures use synthetic provider inputs. They demonstrate the offline
expansion adapter independently of any local selection. `tools.city_iterate`
remains the selected-map finish workflow.

### Pipeline choices and static finish continuation

`static_finish_state_expansion_v1` is owned by `tools/map_finish_preservation.py`
and joins the same explicit `--preserve-reviewed` loop. It accepts:

* Hashed `CITY_PIPELINE_BUILD` reports and `CITY_PIPELINE_PLAN` choices covering
  exactly the inherited building IDs, with the current map/geographic/DEM support
  frame and a matching frozen profile/choice seed.
* Existing applied/protected choices backed by retained building assets. Decisions
  are not substitutes for missing geometry. Explicit material selections and
  definition/texture signatures must agree with the inherited asset.
* Static presentation lighting and world-coordinate opaque material selectors on
  existing replacement meshes. [Water and sky](#inherited-water-presentation),
  architectural glazing and road UVs require their own preservation checks.
  New controllers and unknown runtime fields remain blocked.
  Furniture profile data can be retained as metadata; placement is never rerun.
* At most 4,096 choice rows and 16 MiB per state/report/profile JSON. Budget
  exhaustion blocks the operation rather than dropping old decisions.

All old files stay byte-identical. A new package-local active pipeline report and
choices file retain each inherited row verbatim, including variants, template
fingerprints, reservations, front edges and material selections. Frozen profile,
registry and prop-kit catalog snapshots remain unchanged. Metadata is rebased to
the expanded map/support frame so a subsequent pipeline plan or repeated
expansion can continue safely; the old files remain archived as provenance.

Every added building receives an **unassessed, review-required row**, no selected
variant and `applied: false`. Previous stages are scoped to inherited geography,
not reported as newly applied; baseline reviews remain, and a new-area review is
added. This does not run templates, propagate per-anchor state for every prop
family, or finish the new region. The assembler's separately audited inferred
source-surface microfinish remains distinct from pipeline choices.

The inherited presentation reference/bytes stay fixed. Native preservation
compares effective materials and sun/ambient settings as well as geometry.
Fitted shadow coverage may grow for the larger map but cannot shrink.

```powershell
# Actual generic-pipeline state plus static material/lighting fixture:
.\.venv\Scripts\python.exe -m tests.export_reviewed_expansion_fixture `
  --suffix finish_state --finished

# Equivalent durable expansion job, usable with verified handoff:
.\.venv\Scripts\python.exe -m tests.export_expansion_job_fixture `
  --suffix finish_state_job --finished
```

Default expansion still rejects these finish contracts without the explicit
preservation flag. General finished-map, street-replacement, dynamic-controller,
GLB and external-resource migration remain separate work.

### Native fixture

```powershell
.\.venv\Scripts\python.exe -m tests.export_expansion_build_fixture --suffix grounded
& $Godot --headless --editor --path . --import --quit
& $Godot --headless --fixed-fps 60 --path . `
  --script res://tests/godot_expansion_build_smoke.gd -- `
  res://cities/generator_assembly_parent_preview_grounded/city.json `
  res://cities/generator_assembly_expanded_preview_grounded/city.json `
  res://work/generator_assembly_grounded_native_receipt.json

# One-launch preview; does not change local selection:
& $Godot --path . -- --city=res://cities/generator_assembly_expanded_preview_grounded/city.json
```

Use fresh fixture suffixes/output paths. This invented, mocked-provider fixture
checks inherited imported meshes, collision/record prefixes, spawn, F6 behavior
and actual steering/throttle travel through a road continuation/terrain seam.
It is not verification of live geographic source coverage.

## Selected-map application and next work

Run the preflight against the **currently selected package**, not an older
candidate. The assembler must retain the current selection when that parent has
reviewed content it cannot safely migrate. The selected-map iteration loop is
still the appropriate place for supported additive finish work; this separate
source-expansion adapter does not replace it or blindly retemplate finished maps.

Next work:

1. Broaden assembly beyond the supported at-grade blockout path. Finished layers
   need tested migration and complete feature/anchor state, not replacement.
2. Improve immutable asset storage, source-delta acquisition and bounded
   invalidation beyond the initial resumable expansion coordinator.
3. Add generic native integration/drive gates and identical frozen-camera review
   before any promotion. Recheck local selection immediately before switching.

Assembly reuses shared source-blockout/foundation generators and semantic
material policies. It introduces no bespoke prop family or location-specific
generation rule.

## Initial verification (2026-12-04)

* Full Python suite: 568 tests passed. The 42 targeted expansion/generator/
  acquisition tests also passed in a clean-checkout simulation without unrelated
  working-tree changes, covering source
  ordering, another expansion shape, metadata-only updates, clipped road
  extensions, changed/removed features, raw/processed DEM overlap, datum/tile/
  support changes, stale plans and protected-parent output paths.
* Preflight against the selected local finished package reserved 691 hashed
  files, 37 visual overrides and 139 additive layers. It correctly reported
  reviewed-layer migration as blocked; no expanded package was built or selected.
* Native Godot import/integration and the unchanged 705.63 m driving loop passed,
  with zero airborne/off-road frames or loop contacts/resets. Repeated frozen
  overview/two-street captures had identical pixels on the same renderer.
* Baseline data still has one incomplete-multipolygon normalization warning and
  six skipped features with restricted/area-road or unsupported grade-separated
  road reasons. This work does not fix or conceal them.

Local reports, logs and captures remain under `work/generator_expansion_*` and
`work/generator_selected_expansion_*`; native checks do not approve expansion.

### Parent-aware acquisition verification

* Full Python suite: 583 tests passed. The latest 58 focused tests also passed
  in a clean-checkout simulation, including frozen-parent survival after the
  original is deleted, inherited origin/support, provider refusal, interrupted
  capture/review, source-order/area-shape changes, budgets, cache integrity and
  rejection of accidental independent-map resume.
* Provider responses were mocked, including a real terrain-adapter HTTP-fixture
  test. No live provider requests were made for this follow-up.
* The selected local finished package's 691 hashed files (about 1,005.55 MiB)
  were frozen byte-for-byte, then capture paused at the explicit permission gate.
  No map geometry, materials, collision, reviewed layer or selection changed.
* Native import/integration and the unchanged 705.63 m route passed; repeated
  frozen overview/street captures were pixel-identical on this machine.
  The existing source warning/skipped-feature baseline remains unresolved.

These earlier checks establish source-capture behavior, not native validation of
an expanded package or redistribution clearance.

### At-grade assembly verification

* The full Python suite passed 600 tests after the grounding fix; 95 focused
  tests also passed in a clean-checkout simulation. The latest 25 assembly/
  terrain tests additionally cover explicit rejection of mapped open roofs.
* Successive expansions, feature-order changes, concave building footprints,
  immutable source assets/record prefixes, pinned finishes, stale plans, budgets
  and unknown-material/source-conflict failures are tested.
* The final mocked-provider native fixture added one building, two continuation
  road records and 3,727 triangles. Godot retained all nine inherited imported
  meshes and collision/data prefixes, loaded new building collision, confirmed
  wall/foundation grounding and full height, and kept geography visible under F6.
* Actual steering/throttle driving crossed the inherited road and terrain
  boundaries over 37.07 m with zero airborne frames, contacts or resets.
* Fixed-camera before/after views were inspected. New wall bottoms meet their
  foundation skirts; the legacy clean-parent/new-finish boundary remains an
  explicit quality limitation, not an implicit retrofit.
* The currently selected finished map was checked and refused by the strict
  assembler because reviewed overrides require migration. Its native integration
  and unchanged 705.63 m loop passed; selection was retained. Existing source
  warnings/skips remain unresolved.

The shared wall-grounding correction applies to new generation, not automatic
replacement of inherited models. No live provider queries, AI jobs or automatic
selection occurred. Logs, receipts and captures remain under
`work/generator_assembly_*`; fixture candidates are unselected.

The resumable coordinator adds synthetic tests for authorization/pause/resume,
cache-export failure, interrupted assembly, pinned completed checkpoints,
mutated caches/candidates, framework invalidation, finished-parent rejection and
CLI handoff. Its mocked native preview passed the same 37.07 m seam drive,
mesh/collision preservation, grounding and integration checks. Captures retain
the known clean-parent/new-finish boundary. It does not add native automation or
broaden the assembler's geometry support.

The latest isolated checkout passed 104 focused tests plus real CLI
status/resume/export checks. The mutable-workspace run encountered intentional
toolchain invalidation while unrelated vegetation files changed; it is not a
clean full-suite verification of this coordinator.
