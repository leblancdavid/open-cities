# Inherited water and bridge islands during land expansion

`inherited_constrained_expansion_v1` is a bounded preservation capability in
the generic offline expansion assembler and resumable coordinator. It is not a
water/bridge reconstruction or a legacy finished-map migration.

Use the existing expansion build with explicit `--preserve-reviewed`. A parent
must have generator ownership or a [verified static baseline](SOURCE_BACKED_BASELINES.md),
water-aware geometry and DEM conformance with the shared
`protected_support_patches_v1` contract. Every water/bridge support envelope,
including conservative approach margins, must lie wholly inside the inherited
ground envelope. New water, bridges, tunnels, altered constrained sources or
constraints reaching the expansion boundary still block the build.

The terrain-state loader accepts inline `support_grid` or a hashed package
`support` sidecar. Archived support is resolved read-only and bound into the
preservation inventory by path, file hash and resolved-state hash. The source
elevation must also be hashed. Conflicting dual representations, invalid samples,
or changed horizontal/vertical references are rejected. A finer support grid
than the acquisition grid is legitimate; samples are never resampled merely
to change storage form. Inline parents retain the existing inventory format.
This is storage compatibility, not legacy ownership/finish adoption.

## What is retained

The adapter discovers all inherited water sources, bridge roads and roads
touching their support envelopes, including elevated approaches. It pins their
archived source evidence and requires exact replay of their existing profiles.
The resulting package keeps:

* original water triangles, level, reset threshold and source IDs;
* bridge collision faces, rails, assumptions and approach-road records;
* reference-route metadata, when present;
* all inherited scene arrays, materials, assets and collision prefixes;
* overlapping support samples, geographic frame, spawn and choices.

No old asset is replaced or deformed. Only new distant land, supported at-grade
road continuations and otherwise eligible features use the normal additive
pipeline. New paving is excluded from the old source-query area; new ground,
paving, road-tail envelopes and buildings must avoid the full constrained
support region. No new connection or legal access is inferred.

### Unmodeled footbridges

Some source archives include pedestrian bridges that were never modeled
as roads. The adapter inventories up to 64 inherited `highway=footway`,
`bridge=yes` sources separately as `unmodeled_footbridges`. Each needs a
simple line or multiline wholly inside the protected ground with a 0.25 m
margin, layer zero or one, and no conflicting building, area, tunnel or water
tags. The inherited road policy must exclude footways. Each source keeps
its geometry and non-metadata tags, including through reordered expansion.

The line and a 0.25 m margin are reserved against new work. Expansion and
native verification both check the exclusions and reject new or changed
bridge evidence or conversion to a modeled road or building. The original
omissions stay marked for geometry, clearance and access review. They
contribute no vehicles, decks, inferred widths or bridge-drive credit.

### Refined approach profiles

Refining the support grid can change the final floating-point subtraction
at an at-grade point on an approach road. For a verified refinement with
the original grid, a differing sample must reproduce both calculations
exactly at the same horizontal position and 0.025 m road offset. The
two lifts may differ by at most one representable step at the vertical
origin. Both grids must share the same origin. Elevated samples, bridge
decks, other road fields, rail and collision geometry still require exact
replay. The candidate keeps every original road point verbatim.

### Terrain coverage

Constrained terrain has real water holes. Parent land plus water must cover the
declared rectangle without overlap. Boolean face inventories use a 1e-8 m
precision grid to prevent machine-epsilon shared-edge errors from producing
spurious whole-cell holes. This affects only Boolean assessment, not exported
positions, collision arrays, support samples or clearance requirements.
The [native storage precision assessment](TERRAIN_COVERAGE_PRECISION.md) can
also distinguish bounded Vector3 conversion differences from real coverage
failures, using the unchanged area budget and conservative dual-footprint
reservation. It never fills or rewrites inherited geometry.

The hashed expansion report records `constrained_preservation`, with source
evidence, retained road IDs, exact field/profile hashes and protected-area
identity. Native preservation independently checks this inventory, the
candidate's source evidence, unchanged water/bridge data, support overlap and
all appended footprints. A coherently rehashed changed map still fails.

## Verification and review

Native verification compares actual inherited base render instances even when
the parent has no separate visual layers. Bridge-bearing candidates also run
`godot_constrained_preservation.gd`: every bridge in the bounded batch must
have a whole-car road-support envelope and drive both ways over the deck and
three metres of each approach. The current native gate supports 1–16 straight
bridges, 5–80 m long and at least 4 m wide. Other shapes/sizes require review,
not a passing or omitted bridge gate. Ordinary drives, expansion seam drives,
frozen matched captures and fresh receipts remain required.

For a synthetic two-water/two-bridge fixture:

```powershell
.\.venv\Scripts\python.exe -m tests.export_constrained_expansion_fixture --suffix NEW_SUFFIX
# Same synthetic geometry, with archived rather than inline parent support:
.\.venv\Scripts\python.exe -m tests.export_constrained_expansion_fixture --archived-support --suffix OTHER_SUFFIX
```

No network, paid inference, map selection or approval is performed.

## Explicit remaining limits

This does not migrate legacy ownership, unrelated finish/controller reports,
enclosed roof blockouts or roofs/props onto constrained terrain. It does not
extend rivers or bridge decks across the old boundary, update water profiles,
survey bridge clearance or establish structural approval.

The currently selected local map may still be ineligible for several of these
independent reasons. Never strip metadata, invent generator ownership or
flatten the map to bypass them.
