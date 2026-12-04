# Natural props: visual variation and branching

`tools.natural_props` is an explicit offline visual retrofit of the existing
street-tree, park-planting and riverbank kits. It does not add a placement system,
infer species, or imply photographic reconstruction.

```powershell
.\.venv\Scripts\python.exe -m tools.natural_props `
  --city cities\selected\city.json --output cities\natural_candidate
```

Known semantic meshes receive coherent irregular profiles, independent bounded
proportions, softer foliage normals, folded leaf sprays, faceted stone shapes
and quieter greens. Added leaves use opaque geometry, not alpha textures.
Trunks and crowns share a height choice. Natural textures are explicitly replayed
at 0.95 strength. Original `foliage_dense_v1` and `stone_natural_v1` packed maps
add closer leaf detail and irregular stone grain without concrete aggregate.
They are baked by the shared surface-material tool and covered by the existing
original-art attribution in `assets/materials/surfaces/`. Other material
assignments remain pinned. The pass has a 300,000 natural-triangle budget.

Every inherited file remains byte-identical. Changed visual layers get new scene
paths and a rebased, freshly audited scenery coverage report. Terrain, map data,
collision, planters, soil, ground beds, placements and wind parameters remain
unchanged. Profiles shrink within original object bounds, not into walking space.
This intentionally cannot produce trees larger than existing reserved envelopes.

Legacy solid/trunk anchors and inherited scene identity are recorded and remain
independent of vertex/feature ordering. Migration between fresh regenerated
legacy scenes is **not** automatic source-feature state. Authored UVs, third-party
assets and unknown mesh formats require review; automatic pipeline application
remains review-required to protect inherited reviewed visuals.

Validate and render the candidate with fixed cameras and frozen animation clocks
before local selection. Existing baseline coverage reviews remain unresolved.

## Branching upgrade

```powershell
.\.venv\Scripts\python.exe -m tools.natural_props `
  --city cities\reviewed_natural\city.json --output cities\branch_candidate --branching
```

This explicit revision-three upgrade requires the revision-two natural-prop
report and only edits its currently active known-kit scenes. It archives all
source bytes, including the first-pass meshes/reports, rather than repeating
the first-pass deformation or duplicating leaf sprays.

Box trunks become gently bent, tapered round trunks with independently varied
thickness (52–96% of the previous half-width). Each tree receives 3–7 asymmetric
limbs, with different attachment heights, reach, thickness and a lateral twig.
Branches join the trunk/parent limb and remain inside the inherited whole-tree
envelope. Base support remains fixed; no collision or wind is added to bark.
Existing folded leaves vary down to 42% in horizontal size and 60% vertically.
Crown cores, rocks, grass, beds, planters and all pinned finishes remain intact.

Per-tree identities, dimensions, limb endpoints and inherited envelopes are
recorded in `natural_branching/report.json`. The original legacy-identity limits
still apply; this is not automatic source-feature migration or a species model.
The same 300,000 natural-triangle budget and required coverage audit apply.
Reapplication is refused, and automatic pipeline use remains review-required.

## Detailed crowns and natural spacing

```powershell
.\.venv\Scripts\python.exe -m tools.natural_planting `
  --city cities\reviewed_branching\city.json --output cities\natural_planting
```

Revision four extends the same park-planting, street-vegetation and bank kits.
`config/natural_planting.json` defines bounded art forms (young, compact, broad,
tall and mature) rather than claiming observed age/species. Park trees have
roughly 0.55–1.95× independent proportions, subject to full-envelope fit checks.
Street anchors stay fixed and variation remains inside inherited tree bounds.
Multi-lobed crown masses, smaller leaf clusters and secondary branchlets replace
the single globe silhouettes without changing semantic materials or wind owners.

Only already inferred trees in mapped, approved park/woodland selections move.
The finite source-ID-keyed sampler mixes loose clusters with isolated trees and
clearings. Graded paving, authored approaches, crossings, junctions, roads,
buildings, water, bridge/ramp geometry, cars, existing fixtures and bank beds are
reserved. Actual collision-ground projections and inherited DEM support are
used; unsupported relief or exhausted candidates block publication rather than
weakening clearances. No empty lot becomes a new planting area.

Existing bank groups get independent member sizes/counts, reduced earth pads,
and clustered/isolated spacing inside the **same connected** reviewed bank mask.
Shrubs have leafy lobes and textured woody stems (`Riverfront_bark`, registered
to the existing bark recipe); stones retain faceted material detail, and grass groups
have varying density. Park-tree and bank-group counts are retained; inferred
members inside bank groups may be reduced. No new collision, terrain or access
is added. Every inherited file is archived byte-identically.

`natural_planting/report.json` records stable identities, artist-inferred basis,
forms, positions, support, footprints and whole-object bounds. Current occupancy,
scenery and riverfront reports publish the new envelopes for later stages.
Textures remain pinned and a fresh whole-scene coverage audit is mandatory.
The shared sampler can validate pinned prior choices on synthetic expansions;
automatic migration from fresh legacy city regeneration remains review-required,
as does automatic pipeline application. The adapter requires a reviewed
revision-three package and refuses reapplication.

## Stockier trees, fuller low props and roots

```powershell
.\.venv\Scripts\python.exe -m tools.natural_bulk `
  --city cities\reviewed_planting\city.json --output cities\stocky_roots
```

Revision five consumes the **currently selected revision-four package**, not an
older source that would discard its reviewed distribution. All anchors, member
counts, clustering, height variation, materials and animation owners remain
fixed. Independent per-object bulk choices live in `config/natural_planting.json`.

Trees gain broader crowns, including a bounded width/height correction for
needle-like silhouettes. Trunks and limbs inflate around each authored tube's
own axis, so branches do not detach from their attachment centres. The basal
flare is capped relative to crown width, avoiding an oversized cylinder on a
small tree. Short tapered buttress roots reuse the static bark material. Their
paths sample inherited ground support; street roots stay in the authored soil
polygon at the planter/well's actual soil height, not the terrain below it.
Roots embed shallowly in support and add no collision or wind.

Bushes and rocks get independent horizontal bulk and additional vertical volume;
shrub stems thicken too. Earth pads and grass retain their geometry. Whole-object
envelopes are republished in current occupancy, scenery, riverfront and planting
reports. Growth is stepped down at fixed anchors when safety reservations would
be exceeded; fully unsupported changes retain the old visual with a review
record. Existing clearances are never reduced and clusters are never reshuffled.

`natural_bulk/report.json` records requested/applied bulk, collar radii, root
paths and constraints. All inherited files are retained byte-identically and
scenery materials are rebased and audited again. The adapter supports the known
capped-tube topology only, refuses repeated application and remains an explicit
offline capability—not automatic pipeline or fresh legacy expansion support.

## Leaf-spray crowns and natural bark

```powershell
.\.venv\Scripts\python.exe -m tools.natural_canopy `
  --city cities\reviewed_roots\city.json --output cities\leaf_spray_candidate
```

Revision six is tree-only. Opaque ellipsoid crown solids are replaced by layered,
irregular sprays of individually folded leaf blades. Leaf angles vary so trees
remain leafy from ground level, with branch glimpses and broken outlines rather
than a few large green blobs. Crowns request a further 15–32% width increase,
limited by whole-object reservations, and use a lower, broader vertical profile.
Per-tree blade and spray budgets live in the existing natural-planting profile.

Body tubes are resampled into smoother, gently curved, slightly irregular rings.
All root vertices and root paths remain unchanged. The explicit tree-bark finish
migrates to original `bark_fissured_v1`: irregular longitudinal plates and small
cross-fractures, not photographic reconstruction. The baked packed map and its
hash are covered by the existing surface-library attribution.

Wind-bearing spray layers explicitly opt into `leaf_sprays: true`. This renders
the new leaf blades double-sided while retaining the existing wind function,
amplitude, phase, clocks and texture ownership. Legacy solid foliage and flowers
keep their previous culling behavior. The offline and native package validators
reject malformed flags. Static leaves retain their authored double-sided glTF
contract through the existing surface-material renderer.

Current planting/occupancy/scenery envelopes are updated, without moving anchors
or reshuffling clusters. Rocks, shrubs, grass, beds, planters, terrain, collision,
buildings and other reviewed layers remain unchanged. All source files are
archived byte-identically. Canopy bounds replay uses a documented 10-micrometre
float32 import tolerance, not reduced placement clearances. The 300,000-triangle
budget includes inherited bank props, and all materials are audited again.
Automatic pipeline use and fresh legacy identity migration remain review-required.
