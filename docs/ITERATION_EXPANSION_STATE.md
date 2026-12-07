# Historical iteration metadata through explicit DEM expansion

`iteration_state_expansion_v1` extends the existing offline
`assemble-expansion --preserve-reviewed` path for a **bounded typed input**:
scoped sidewalk-publication iteration records, mapped-span retrofit iteration
records with their exact archived source manifest, or historical state produced
by this adapter. General old iteration modes and fixture roots remain unsupported.

The parent must otherwise satisfy the existing generator-owned, unconstrained,
at-grade DEM expansion contract. Acquisition still needs its inherited terrain
state. No selected package is regenerated or edited in place.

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

## Repeated expansion and later publication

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
and no candidate is automatically reviewed/promoted. The absent real selection
still blocks real-map application.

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
