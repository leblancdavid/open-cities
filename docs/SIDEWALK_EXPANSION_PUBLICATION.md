# Explicit new-area sidewalk publication

This is a bounded standalone offline publisher, not automatic worldwide
sidewalk reconstruction. It consumes a **fresh review-only plan**, an exact
pre-expansion parent and its preserved expanded package. It builds a new package
without changing selection or any input package.

```powershell
# source = the already assembled preserve-reviewed expansion
.\.venv\Scripts\python.exe -m tools.city_sidewalk_expansion `
  --parent cities\previous\city.json --city cities\expanded\city.json `
  --output work\sidewalk_plan.json

.\.venv\Scripts\python.exe -m tools.city_sidewalk_expansion `
  --parent cities\previous\city.json --city cities\expanded\city.json `
  --plan work\sidewalk_plan.json --build --output cities\sidewalk_candidate

.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --package cities\sidewalk_candidate\city.json --parent cities\previous\city.json `
  --godot $Godot --output work\sidewalk_publication_review
```

Use new output paths. `--parent` remains the **pre-expansion parent**, not the
expanded source or a prior preview. The ordinary planner is still review-only.
Publication adds a separate explicit `--build` contract; a plan alone never
changes gameplay.

## Immutable inheritance and bounded additions

* All source files, existing tiles, descriptors, transforms, material choices,
  collision, elevation and original producer/report pointers remain unchanged.
* The original expanded manifest is archived as data. The new active report
  retains all previous rows as an exact prefix and appends only qualified tiles
  from newly added road records or explicitly mapped sidewalk paths, outside
  the inherited ground envelope. Separate-path tiles do not qualify as
  road-side fixture support.
* The frozen source profile, observed widths/sides/direction, actual exported
  support, whole-object reservations and cumulative tile/triangle budgets still
  apply. Unsupported/blocked tiles remain gaps with review records.
* Initial and additive tiles use one shared paving exporter and material role.
  New scenes are small/localized, visual-only: no collision, lights, navigation,
  crossings, ramps, legal access or redistribution approval is added.
* A fresh material audit preserves inherited assignments; fresh spatial coverage
  inventories the new geometry without labeling it a reconstruction.

## Dedicated preservation proof

The generic expansion descriptor equality remains strict. Only a declared
publication report can invoke the additive checker. It reconstructs the exact
original expanded city view, recomputes qualified proposals and cumulative
budgets, and privately re-exports expected scene bytes. Every new row, descriptor,
scene and permitted manifest field must match; extra assets/layers are rejected.
The ordinary expansion preservation checks then run against that original view.

New tile descriptors bind to the new producer report. Old descriptors keep their
original pointers. A bounded, hash-checked report chain resolves both through
later state-only expansions. No old row or pointer is rewritten to make a new
active report convenient.

Native verification still imports the actual package, checks every tile vertex
against imported ground, and compares inherited render instances, materials,
lighting and building collision. Additive mode requires the exact new instance
count. All planned seam-side drives remain mandatory. Matched captures include
dedicated new-tile cameras; inspect them before visual approval.

## Integration limits

The adapter joins standalone `map_generator verify`/freshness checks and the
existing data-only handoff/install workflow. Visual review and selection remain
separate. The selected-map adapter is now an explicit scoped
[`city_iterate --publish-expansion-sidewalks` mode](SIDEWALK_PUBLICATION_ITERATION.md),
with a fresh plan, exact parent, complete expansion checks and matched
selected-source captures. It is not general iteration-root migration.

One publication is allowed per expansion. Later explicit state-only expansion
can retain its tiles; another fresh plan can then assess the next added region.
Other old iteration modes and fixture root migration, changed recipes, curves, ramps/crossings,
reviewed street replacement and constrained water/bridge terrain remain blocked.
Scoped publication metadata can continue as
[historical expansion state](ITERATION_EXPANSION_STATE.md), without approval transfer.
When no local map is selected, previews remain synthetic and unselected.

## Reproducible synthetic preview

```powershell
.\.venv\Scripts\python.exe -m tests.export_sidewalk_publication_fixture `
  --suffix publication_review
```

This uses mocked providers and invented map inputs. It preserves its pre-expansion
parent, expanded source, plan and additive candidate in ignored local directories.
It does not access imagery, grant rights or change `city.local.json`.

The first local preview, `cities/sidewalk_publication_candidate_publication_v1`,
retains 12 tiles and adds 14. Native evidence under
`work/sidewalk_publication_native_v1/` checked 26 tiles/3,120 vertices,
14 added reviewed instances, 21 inherited meshes, one building collider and
unchanged lighting. Receipt freshness passed. The inspected dedicated close-up
shows full-width paving with conservative endpoint gaps. The new-region baseline
camera sees no map there because the pre-expansion parent has no such terrain.
Existing wide-view ground speckling remains a baseline warning, not resolved by
this slice. No preview was selected or given whole-map visual/rights approval.
The affected-module regression passed 53 tests (52 passed, one platform skip);
six initial publication tests and two additional empty/atomic-failure tests also
passed. A first development run correctly rejected a stale expansion preflight
when shared files changed during fixture setup; subsequent tests used stable
inputs. Full integrated release evidence is recorded separately.
After receipt-check hardening, the populated native run was repeated under
`work/sidewalk_publication_native_release_v2/` and its receipt checked current.
The verifier now also rejects a receipt whose additive count/body differs from
the retained native preservation artifact; a successful check-list entry alone
is not sufficient proof.
The final targeted replay under `work/sidewalk_publication_final_targeted_v3/`
passed 34 tests (33 passed, one platform skip), including nine publication tests.
The empty native receipt under `work/sidewalk_publication_empty_native_release_v2/`
also passed and was checked fresh against the final validator. These smoke gates
do not waive the documented baseline rendering warning or select a package.
The full four-worker release suite at `f21655d` passed 751 tests:
724 passed, 27 optional/private/platform skips in 1182.7 s (19m43s).
Evidence: `work/sidewalk_publication_full_release_v1/summary.json`.
Subsequent release-evidence edits are documentation-only.
