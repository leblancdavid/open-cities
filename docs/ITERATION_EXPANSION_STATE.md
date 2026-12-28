# Historical iteration metadata through explicit DEM expansion

`iteration_state_expansion_v1` extends the existing offline
`assemble-expansion --preserve-reviewed` path for a **bounded typed input**:
scoped sidewalk publications, passage retrofits with an archived source manifest,
street-height publications with a verifiable anatomy predecessor, scoped bridge
rail finishes, or historical state produced by this adapter. Other build modes
and fixture roots remain unsupported.

The parent must independently pass the generator-owned or source-backed DEM
expansion checks. Inherited water and bridges require the constrained terrain
adapter. Acquisition needs the parent's terrain state. The build writes a
separate candidate.

## What is retained

All inherited package files, iteration reports, sidewalk rows, original producer
bindings, descriptors, material choices, collision and overlapping terrain remain
unchanged. Existing whole-object and cumulative geometry/instance budgets apply.

A new active report is published under the expansion namespace:

* `kind: CITY_ITERATION_STATE`, not a new `CITY_ITERATION_BUILD`;
* the exact previous framework file inventory and its content signature;
* a bounded hashed link to the original iteration report/history;
* the expanded map/support header and explicit added-building/road inventories;
* `enabled: {}`, `verification: pending`, `visual_review: pending`;
* added geography marked **unassessed/review-required**.

Old approvals are historical evidence, not new native, visual, imagery, access
or rights approval. The old report stays archived verbatim. Build/verify/promotion
receipts cannot be reused for the changed package.

`city_iterate plan` can compare the retained framework inventory with current
shared content. `city_iterate verify/promote` rejects historical state as a
fresh iteration candidate; a new explicit build is required.

## Street-height publications

The supported pair is a `tree_anatomy` build followed by a `street_height`
build. Both must preserve the source map and record pending verification and
visual review. The validator checks their framework inventories and the exact
file delta. Each capped tree must have a single active successor and a unique
predecessor scene. The independent planting and vegetation checks still verify
the geometry, height cap, materials, support and wind settings.

The validator reverses only the recorded scene substitutions, report references
and height-only file additions in memory. The resulting anatomy manifest must
reproduce its recorded SHA-256 with the original JSON field order and either LF
or CRLF line endings. The selected-map layer migration check must also pass.
Coverage can change the planting and occupancy report paths and their hashes;
the spatial records and coverage SVG must otherwise match.

The first expansion stores the original build manifest verbatim beside its
iteration state as `source_city.json`. Later expansions reuse that single copy.
Every continuation checks the archived files, descriptors, framework inventory,
parent and expansion namespace, terrain state and added feature IDs. The
validator needs neither the old selected directory nor a rerun of the tree
generators. The recorded retained count covers the capped scenes only.

## Bridge rail publications

A `city_iterate build --bridge-finish` can be the first iteration on a
generator blockout, or follow a verified [street-height publication](#street-height-publications).
The shared [coping checks](MAP_EXPANSION.md#inherited-bridge-rail-coping)
still apply to every bridge. Mixed iterations, partial batches and other
predecessors require review.

The verifier removes only the recorded additions in memory. It checks
the exact manifest used for the material audit and the original selected
manifest, including file order. The old assignments must all survive.
If a street-height publication preceded the rails, its own history must
still reproduce the earlier anatomy manifest and layer substitutions.

The historical framework inventory and the original map must reproduce the
review queue, offline imagery plan, coverage counts and framework changes.
The refreshed coverage JSON and SVG must describe the published layers.
The first expansion archives the bridge build manifest once. Subsequent
expansions check its hash and the original bridge inventory in each
assembly report. The proof is stored under
`reviewed_preservation.finish_contracts.iteration.bridge_finish`.
All expansion receipts still require the separate native bridge support,
material and matched-camera checks.

## Repeated expansion and later publication

For all four supported publication modes, the offline check reads
the published map and each intermediate map from the package. Every
archived road, building, traffic control, skipped record and ground or
road collision face must still appear in the same order at the start of
the active array. Water, bridge geometry, building passages, spawn and
the coordinate frame must stay unchanged.

The check keeps the map hash and array lengths between steps. It derives each
expansion's road, building and collision counts from adjacent maps and
checks the inherited IDs against the actual boundary. Each acquisition's
hashed `parent-preflight.json` independently records its input map,
manifest and file inventory. This catches a rewritten intermediate map
even when both adjacent reports agree on the changed counts and IDs.
Explicit replanning can use a newer framework with the same frozen input.
If the check fails, restore the intact parent or rebuild from the last
verified package and its corresponding acquisition.

The starting map depends on what the publication did:

* A sidewalk publication retains the expanded source map. Its archived
  `source_city.json` must agree with the original sidewalk report, plan
  and iteration record. If the source itself carries historical iteration
  state, the check follows that state under the same depth limit. A second
  publication can change the framework inventory and add tiles without
  resetting the history of roads or collision.
* A building passage retrofit changes the map. The iteration's source hash
  refers to the map **before** the retrofit. The first expansion must instead
  match the completed `building_passages/<revision>/map.json`, including
  the road through the building, the overhead structure and any split wings.
  Both the input and the completed retrofit remain in the package.
* Street-height and bridge rail builds retain the source map. The archived
  build manifest identifies that map and the original layer descriptors.

History is bounded to 32 links, 4,096 framework entries and 16 MiB per report.
Cycles, altered inventory/lineage, stale map/support frames, approval claims and
budget exhaustion block rather than dropping records.

A subsequent scoped new-area sidewalk publisher can consume valid historical
state. The source manifest/history remains immutable; the new iteration build
gets a new bound report and must complete all native and matched-capture checks
again. This does not enable arbitrary old `iteration` or fixture migrations.

The default expansion path without `--preserve-reviewed` still rejects these
parents. Native verification includes the iteration preservation inventory and
freshness fingerprint alongside imported sidewalk support, inherited rendering/
lighting/collision, integration and every planned seam-side drive.

## Isolated synthetic check

```powershell
.\.venv\Scripts\python.exe -m tests.export_iteration_state_fixture `
  --suffix history_review --godot $Godot
```

This builds an invented scoped publication, expands it and retains historical
metadata in a separate project under ignored `work/`. Only that invented
project has a source selection. No real `city.local.json` is created or changed,
and no candidate is automatically reviewed/promoted.

For a pair of synthetic expansions with two capped street trees and an
inherited landscape, use:

```powershell
.\.venv\Scripts\python.exe -m tests.export_natural_expansion_fixture `
  --iterations --suffix height_review --godot $Godot
```

Under `work/natural_expansion_height_review`, verify `first` against `parent`
and `repeat` against `first`. Both require fresh receipts.

For the same history with a bridge over the fixture pond, run:

```powershell
.\.venv\Scripts\python.exe -m tests.export_natural_expansion_fixture `
  --bridge-finish --suffix rail_review --godot $Godot
```

Under `work/natural_expansion_rail_review`, verify both expansions in order.
The receipts should include two bridge drives and 369 support rays each.

The first actual native fixture, `work/iteration_state_fixture_state_v1/`,
passed with a current receipt under `work/native/verification.json`.
It retained 26 sidewalk instances/3,120 vertices, 44 inherited meshes,
two building colliders and lighting. The inspected matched close-up retained
the paving while the road/terrain extends beyond it. Active iteration state
still says `verification: pending`: the external smoke receipt does not turn
historical metadata into a new approved iteration build. Existing terrain
speckling remains a baseline visual warning; no package was promoted.
All five focused state tests passed, covering immutable history/assets,
approval reset, stale-frame/lineage rejection, repeated expansion, another
explicit publication and atomic budget failures
(`iteration_state_focused_v1.log` in the approved local temporary folder).
The complete four-worker Python regression at `9624ab0` ran 761 tests:
734 passed, 27 skipped, and zero failures in 1124.7 s (18m45s). This includes the
five historical-state tests and the existing expansion, sidewalk publication,
selected-map iteration and native-verifier tests.
Evidence: `work/iteration_state_full_release_v1/summary.json`.
The synthetic Godot receipt was also rechecked against this combined tree and
remained current. No real map was selected or promoted.
