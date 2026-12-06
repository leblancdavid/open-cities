# Framework direction: choose a place, build a map

**Goal:** eventually select a location worldwide and build a usable map with
little or no location-specific code. The map can combine licensed source
geometry, inferred procedural templates and reviewed reconstructions. These
three kinds of evidence must remain distinguishable.

This is a direction and engineering contract, **not a claim that worldwide
one-click reconstruction is already implemented**.

The [deterministic unattended-generation plan](AUTOMATED_MAP_GENERATION.md)
defines the target location-to-package workflow, current capability gaps,
AI/evidence boundaries, reproducibility contracts and phased acceptance gates.
The target is a separate offline generator exporting portable data-only map
packages for game import, not a generation workflow inside gameplay.

## Separation of responsibilities

| Layer | Owns | Does not own |
|---|---|---|
| Source adapters | Licensed map/terrain/imagery inputs, stable IDs, provenance | Invented entrances, styles or access claims |
| Feature classification | Evidence-backed archetypes, confidence/review reasons | Photographic reconstruction |
| Template registry | Reusable building families, variants, bounds and capabilities | Real-city IDs or custom scripts |
| Shared prop kits | Reusable geometry/materials and common runtime behavior | Hard-coded placement in one city |
| Placement adapters | Support, envelopes, clearance, context, budgets and anchors | Silent quota filling |
| Build pipeline | Ordered adapters, protected overrides, choice state and reports | Runtime generation or blanket approvals |
| City package | Selections, overrides, generated data, attribution and verification | Executable city-specific gameplay logic |
| Reconstruction review | Evidence, corrections, approved bespoke assets | Silent replacement of reviewed work by templates |

Shared code lives in `tools/` and `game/`; configuration lives in `config/`;
reusable art and its license live in `assets/`. Location-specific source,
selection, camera and override data belongs in ignored city/work directories.

## When expansion reveals something new

1. Identify whether it is a common type or an exceptional landmark.
2. Inspect source evidence and geometry. Separate observed facts from guesses.
3. For a common type, extend the shared template/prop kit and its catalog entry.
   Make regional/style differences parameters or distinct variants.
4. Keep placement rules separate from visual geometry and runtime behavior.
5. Integrate an explicit pipeline adapter, or report the missing adapter/type.
6. Test synthetic instances, awkward geometry, changed ordering and map expansion.
7. Build an isolated candidate; validate source/collision preservation and actual
   rendered visibility. Promote only after review.

A convenience store, pump island, streetlight or apartment template should be
implemented once and instantiated many times. A reconstructed unique landmark
can remain a feature-specific asset, using the same package/override contract.

## Whole-map improvement pattern

The end-to-end goal is **one offline build for the requested area**: acquire
licensed map and elevation inputs, generate the terrain and playable blockout,
run shared templates and scenery passes in dependency order, and verify one
portable candidate. The build should handle every eligible feature and surface
exceptions for review. Unsupported features can remain blockouts or retain
their reviewed assets; whole-map coverage does not imply every detail is known.

Use this pattern for each reusable improvement, from crossings and fixtures to
building templates and terrain treatments:

1. **Prove the rule on a few features.** Record the evidence for eligibility,
   support, placement, and inferred appearance. Use the same recipe on synthetic
   data, including a case it must reject.
2. **Wire it into the generic build.** Register the shared capability and put
   the adapter after its evidence and geometry inputs and before its dependent
   stages. A single build should discover and process all eligible instances
   without a hand-authored list. Selected-map iteration should call the same
   adapter to preview or publish improvements on an existing package.
3. **Account for the entire candidate set.** Use stable feature/anchor IDs,
   retain inherited results, and report what was applied, retained, rejected
   for evidence or support, or deferred by a budget. If a pass is bounded,
   report incomplete coverage and how to continue or review it. Never lower a
   support check just to increase the count.
4. **Verify and publish the batch.** Test multiple eligible features in one run,
   changed input ordering, and preservation on rerun or expansion. Check
   material and spatial coverage and the relevant native Godot integration,
   driving, and matched-camera views before promotion.

The [additive scenery batch](CITY_PIPELINE.md#finish-adapters-and-safety) is the
current example: one run can add crossings, sidewalks, and supported fixtures,
and report why other candidates were deferred. A hand-reviewed crosswalk is
evidence that the adapter works on one case; multiple crossings in one generic
build and a complete review report demonstrate bulk support. Per-feature plans
remain useful for debugging, corrections, and bespoke reconstructions. If an
improvement is only available by one-off plan, document the missing generic
integration rather than counting it as an automated stage.

## Shared props

`config/prop_kits.json` identifies the current owner of each common prop family.
It is documentation/capability metadata, not permission to import arbitrary
Python or execute scripts named by a city.

New placement records should include stable feature/anchor identity, kit/profile
version, evidence basis, support elevation and a conservative envelope. Geometry,
placement policy and animation are distinct responsibilities. Later stages must
reserve existing envelopes rather than approximate a whole batched mesh.

For example, the low-rise convenience-store template publishes an opening
catalog consumed by the **existing** storefront-display kit. It does not carry
a second shop-specific prop generator. New low-rise display placements have
stable opening IDs, inferred-placement labels, support/envelope records and a
kit version.

Legacy kits do not yet all implement stable per-anchor state. The pipeline's
building-choice state must not be advertised as stable rebuilding of every prop.

Shared scenery materials also have an ownership contract:
`config/scenery_materials.json` maps semantic kit roles to shared texture families.
New generators must retain those roles when batching, or explicitly identify a
clean/custom/special-shader exception. The default pipeline publishes a hashed
whole-scene material coverage audit and review records for unknown roles.
Do not substitute unclassified random noise, overwrite authored textures, or
break foliage, optics, emission and signal behavior to raise a coverage number.
See [SURFACE_MATERIALS.md](SURFACE_MATERIALS.md).

## Progressively richer building families

Current registry families include houses, convenience stores, apartments,
condominiums, retail, offices, civic buildings and parking structures.
Working variants have explicit geometry/height limits.

Gas stations need site/store/canopy/pump associations and safe access evidence;
malls need large/complex-shell and entrance-zone support. They are recognized
review items until dedicated templates or reviewed reconstructions exist.
Do not substitute an office box and call these types supported.

Condo ownership is not inferred from apartment appearance. Standalone map nodes
are not automatically joined to the nearest building without an association rule.

## Remaining milestones

* Broader low-rise, roof, complex-footprint and tall-building coverage.
* Automatic, evidence-backed control/entrance/site associations.
* Stable per-anchor state and incremental regeneration for every prop family.
* Region-aware climate, vegetation, architecture and road-convention profiles.
* Extend initial automatic DEM acquisition/at-grade blockouts to reviewed water,
  structures and detailed building/prop support; integrate with future location
  selection (see [TERRAIN_ELEVATION.md](TERRAIN_ELEVATION.md)).
* Streaming, reconstruction quality checks and rights review.
* Source/geometry change detection, reviewed asset migration and bounded rebuilds.
* A user-facing location picker and end-to-end acquisition/reconstruction workflow.

The offline pipeline and capability/review reports are the first integration
step. New scenery work should advance these shared systems, not accumulate
another collection of Reno-only scripts.
