# Preserve sidewalk state during explicit DEM expansion

`terrain_sidewalk_state_expansion_v1` is a bounded extension of the existing
offline `--preserve-reviewed` expansion path. It carries existing generated
sidewalks through otherwise supported generator-owned, at-grade DEM expansion.
It is **not** automatic sidewalk generation for the added region.

## Preserved contract

* All inherited scene/texture/report bytes, descriptors, tile rows, profiles,
  finish choices, origin, source collision and overlapping terrain remain exact.
* Stable tile IDs must still reference inherited road IDs and matching mapped
  side/width evidence. Unknown/moved associations are review-required.
* Whole-object geometry envelopes reserve existing tiles against new roads and
  buildings; no clearance or instance budget is weakened.
* A new active sidewalk report adopts the expanded map/support header. Original
  reports remain archived, including producer/profile bytes and earlier reviews.
* Layer `profile` pointers intentionally remain on their original producer
  report. A bounded, hash-checked lineage resolves those bindings instead of
  rewriting reviewed descriptors just to point at the new active header.
* Every added road gets an **unassessed/review-required** sidewalk record. Active
  continuation says `added_tiles: 0` and does not approve new-area supports,
  widths, access, finish choices, ramps or crossings.

Limits: 128 sidewalk rows, 16 MiB per report and 32 report links. The existing
reviewed-scene, cumulative instance/vertex and package budgets still apply and
can be tighter. Exhaustion blocks instead of dropping old tiles/history.
Cycles, altered rows/profile/finish, stale frames, mismatched backing assets
or descriptor bindings are rejected.

## Integration and limits

The assembler calls `tools/map_sidewalk_preservation.py` through the shared
finish-state contract. Source/cache preflight, pinning, scenery-material
preservation, fresh detail coverage, native imported-sidewalk verification,
inherited-render/lighting preservation and all planned seam-side drive gates
remain required. Native receipt freshness includes the new validator.
Default expansion without explicit preservation still rejects this content.

```powershell
.\.venv\Scripts\python.exe -m tests.export_sidewalk_expansion_fixture `
  --suffix sidewalk_state --pipeline
```

The fixture uses mocked providers and invented inputs, not a real acquisition.
Its source has standalone sidewalk data and optionally generic pipeline choices.
It deliberately does not select a local map.

Unrelated `iteration` and `lamp_props` root contracts remain blocked, as do
reviewed street replacements, controllers, unsupported resources and constrained
water/bridge/ramp terrain. This does not strip those fields or imply general
finished-map migration. The selected-map iteration wrapper and the standalone
generator remain distinct workflows; no available selected map means no real
map application. New-area sidewalk generation/continuation is a separate
adapter, not permission to regenerate old paving.

The follow-up [new-area planner](SIDEWALK_EXPANSION_PLANNING.md) can assess
added road records using shared evidence/support rules and cumulative budgets.
It publishes proposals only; additive geometry/descriptor verification is
unfinished, so no automatic continuation is implied.

## Synthetic verification

`cities/sidewalk_expansion_candidate_sidewalk_state_v1` was built from the
standalone sidewalk fixture with generic pipeline state. Fresh native evidence
is in `work/sidewalk_state_native_v2/`; receipt freshness was checked against
the package, parent, engine and verifier. Imported geometry retained 12 reviewed
sidewalk instances, 21 inherited meshes, one building collider and lighting.
The inspected matched close-up retained the existing paving, while the road and
terrain extend beyond it. No new sidewalk tiles were generated or selected.
The first cold import crashed with Windows exit code `3221225477`; its failed
receipt/log remains under `work/sidewalk_state_native_v1/`. The retry passed
without weakening the gate. The focused sidewalk, expansion-state, finish-state
and native-verifier regression ran 57 tests: 56 passed and one platform skip
(`sidewalk_expansion_regression_v2.log` in the approved local temporary folder).
This does not replace a full integrated-suite run.

The subsequent full integrated run at `d94c9ef` completed 733 tests: 706 passed,
27 optional/private/platform skips
(`sidewalk_expansion_full_release_v1.log` in the approved local temporary folder).
Later changes only document evidence. The zero-tile synthetic package also passed
actual native checks with a current receipt under
`work/sidewalk_state_empty_native_v1/`; empty reports do not waive inherited
render/lighting or seam-drive verification.

The matched wide overview also shows speckled terrain/road rendering in the
inherited area in both baseline and candidate. This existing visual warning is
unresolved; the close-up preservation check and native smoke success are not
whole-map visual approval. Neither synthetic package is promoted.
