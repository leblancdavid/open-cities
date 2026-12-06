# Publish expansion sidewalks on the current selection

This is an **explicit scoped mode** of `tools.city_iterate`, not a new default
pipeline stage and not general migration of finished maps.

The current selection must be the otherwise supported preserved expanded
package, with unchanged inherited sidewalk state. Supply its exact pre-expansion
parent and a fresh [new-area plan](SIDEWALK_EXPANSION_PLANNING.md).

```powershell
# Plan for the package CURRENTLY selected by city.local.json.
.\.venv\Scripts\python.exe -m tools.city_sidewalk_expansion `
  --parent cities\previous\city.json --city cities\expanded\city.json `
  --output work\sidewalk_plan.json

.\.venv\Scripts\python.exe -m tools.city_iterate build `
  --publish-expansion-sidewalks --expansion-parent cities\previous\city.json `
  --sidewalk-plan work\sidewalk_plan.json --output cities\iteration_candidate

.\.venv\Scripts\python.exe -m tools.city_iterate verify `
  --city cities\iteration_candidate\city.json --godot $Godot `
  --output work\sidewalk_iteration_review

# Inspect the matched captures before explicitly reviewing/promoting.
.\.venv\Scripts\python.exe -m tools.city_iterate promote `
  --city cities\iteration_candidate\city.json `
  --receipt work\sidewalk_iteration_review\verification.json --reviewed
```

Build reads the current selection, preserves it and never changes it. A stale
plan or different selected source is rejected. The output must be a new package
under `cities/`; parent must remain inside the project. No unrelated pipeline,
surface, fixture or tree finishing runs. These modes cannot be combined.

## Preservation and verification

The shared publisher preserves every source file, row, scene, material choice,
support and descriptor. Its additive proof permits exactly one bound iteration
report in addition to its ordinary assets; unrelated root fields, extra layers
and conflicting enabled modes still fail. This is not a blanket `iteration`
waiver.

Verification reuses the **complete isolated expansion verifier**:

* qualified imported support for every retained/new tile;
* inherited render/material/lighting and building-collision preservation;
* integration, drive and all planned seam-side drive groups;
* exact package/parent/runtime/engine/verifier freshness.

It then imports the **selected expanded source** into that same isolated project
and captures it at the candidate's frozen-clock cameras. Review
`selected_baseline/` against `expansion_native/candidate/`.
`expansion_native/baseline/` instead depicts the older pre-expansion parent and
can show empty space in the added region; it is not the selected-source baseline.

Promotion requires the bound native receipt, unchanged selected-baseline images
and import/capture logs, explicit review, unchanged runtime and the same current
source selection. It rechecks selection immediately before switching. Reload or
restart the game afterward. A successful test or unselected candidate is not
visible in gameplay.

## Scope limits

General old `iteration`/fixture roots, legacy supports, changed recipes, curves,
crossings/ramps and constrained water/bridge terrain still require separate
migration. A bounded [historical-state adapter](ITERATION_EXPANSION_STATE.md)
can now carry this scoped publication report through explicit reviewed DEM
expansion, without transferring approval. Other modes still block.
Automatic publishing remains off.
Rights/imagery approval and whole-map visual approval stay separate.

An invented isolated project can exercise the complete loop without touching
the real selection:

```powershell
.\.venv\Scripts\python.exe -m tests.export_sidewalk_iteration_fixture `
  --suffix iteration_review --godot $Godot
```

The fixture lives under ignored `work/`, selects only its own invented source,
and does not promote anything. With no real `city.local.json`, real-map
application remains blocked rather than choosing an unrelated package.

## Synthetic native evidence

`work/sidewalk_iteration_fixture_iteration_v1/` exercised actual native
verification of 12 retained and 14 added tiles. Its wrapper receipt under
`work/review/verification.json` and retained selected-source artifacts were
checked current. The inspected matched new-region close-up shows the expanded
source road without paving, then the candidate's bounded full-width overlays.
The existing terrain speckling is unchanged and remains an unresolved baseline
visual warning. The invented project remains on its source selection; no native
preview was promoted, and no real local selection was created.
The targeted regression under `work/sidewalk_iteration_regression_v2/` passed
58 tests (57 passed, one platform skip), including five scoped workflow tests.
It exercises explicit review/selection checks, native receipt and capture
tampering, mode conflicts and rejection of altered iteration metadata.
An initial test-harness naming collision shadowed `TestCase.run`; it was fixed
before this successful replay. Full integrated release results are separate.
The complete four-worker suite at `7b57106` subsequently passed 756 tests:
729 passed, 27 optional/private/platform skips in 1581.4 s (26m21s).
Evidence: `work/sidewalk_iteration_full_release_v1/summary.json`.
This includes selected-workflow integration, not the later separate historical
iteration-state expansion slice. Concurrent local testing increased elapsed time;
no speedup is claimed from this release run.
