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

## Double-width crowns, gentler taper and prominent roots

```powershell
.\.venv\Scripts\python.exe -m tools.natural_tree_scale `
  --city cities\reviewed_leaf_sprays\city.json --output cities\double_crowns
```

For selected-map application, use `tools.city_iterate build --tree-scale` followed
by its verify/review/promote loop; this refreshes spatial coverage and binds native
approval to the current source/candidate/framework signatures. The standalone
command is for isolated fixtures/candidates and does not promote a map.

Revision seven requires known revision-six geometry and keeps every tree anchor,
all non-tree props, inherited material selections, terrain and collision.
Applied crowns must measure **at least 2× width in both horizontal axes**, compared
with the actual source foliage bounds. Individual blade dimensions stay unchanged;
four deterministic spatially keyed blade copies maintain coverage over roughly
four times the crown area. The explicit stage budget is 600,000 natural triangles,
including inherited bank props; earlier stages retain their existing budgets.

The main trunk is lofted from its inherited centreline with a smaller basal flare
and a substantial upper radius (default top/base ratio 0.78). Primary boughs remain
in place while fine leafy branches extend to the broader crown. Short roots gain
bounded spread, thickness and above-ground height while their tips still sample
the inherited surface. Street roots remain within authored planter/well soil.
No new lights, collision, animation or inferred species are added.

### Height-aware planting contract

Ground contact and overhead foliage are separate placement layers. Complete crown
convex hulls, including wind displacement, can overlap **other foliage** in natural
clumps; this does not permit trunk/root overlap or obstruction of walking space.
Static roots retain the existing 0.3 m separation policy and ground exclusions.
Convex whole-crown envelopes avoid reserving empty corners of an axis-aligned box
as though those corners contained a tree.

Mapped parent park/woodland boundaries are recovered by stable source feature ID
when available; an old flat-ground clearance clip is not mistaken for the mapped
boundary. Canopies stay inside supported mapped planting areas, away from
buildings, water and bridge exclusions. Actual graded sidewalk/road geometry and
its height above the inherited support are used for headroom. Configurable minima
are 2.8 m above pedestrian paving and 5.2 m above road surfaces—an inferred visual
safety policy, **not verified legal/engineering clearance or access**. Conservative
support-cell maxima prevent missing a terrain peak under a large crown.

When needed, bounded asymmetric crown offsets (not trunk relocation) and up to
3 m of crown/upper-branch lift allow growth away from edges and above walking
space. New and legacy fixtures keep conservative 3D exclusions. A failed 2× fit
is reported explicitly; there is no quiet partial-width substitution. An inherited
boundary exception may be retained without expanding it when refining only its
trunk/roots.

Current placement reports publish `ground_footprint`, `canopy_footprint`,
`canopy_min_y_m` and per-mesh `geometry_ranges`, because overlapping crowns cannot
be assigned by nearest trunk or disjoint bounding boxes. Existing consumers keep
using conservative full footprints; automatic adaptation of legacy generators
and fresh expansion identity migration remain review-required. The report records
actual measured width factors, crown offsets/lift, trunk ratio and active root
paths. All source files remain archived, and the full scenery audit is rerun.
The explicit `--tree-scale` iteration adapter is supported; automatic default
pipeline migration and fresh source regeneration remain review-required.

## Branch-like roots and continuous upper trunks

For an approved revision-seven double-crown package:

```powershell
.\.venv\Scripts\python.exe -m tools.city_iterate build `
  --output cities\branching_roots --tree-structure
```

Revision eight preserves every leaf vertex, semantic material, tree anchor and
cluster. It reads explicit per-object vertex ranges rather than disjoint bounds,
which are no longer valid ownership tests for overlapping crowns.

Roots become unequal curved, joined-ring forms with progressively finer tips and
optional side forks. Their lengths and thicknesses vary by stable tree/root key.
Whole root geometry must fit the inherited ground reservation and supported soil;
finite shortening attempts are allowed, but no new walking/ground area is claimed.
Tips follow inherited support, with lower surfaces embedded rather than floating.
Reports identify main roots, forks, centerlines and actual root vertex counts.

The original upper trunk cap is removed. A curved tapered leader reuses its exact
14-sided socket ring, continues upward into the existing crown, and adds a small
fork. Existing trunk sides and branches remain. The inherited socket's projected
disk is the only headroom exception: extending within that already occupied
column is allowed, but new outward growth still requires pedestrian/road clearance.
Buildings, water, bridge and fixture exclusions remain in force. The crown is not
lifted, widened or made denser to hide a stump.

Run the normal iteration verify/review/promote loop and review dedicated close-up
captures with frozen clocks. Native root support checks read the latest structure
report, not historical buttress-root paths. New failures retain the prior tree and
produce a review record. The triangle budget remains 600,000 across natural props.
This is an explicit offline adapter, not automatic legacy expansion/regeneration.

## Small leaf sprays on exposed upper branches

For an approved revision-eight structure package, run
`tools.city_iterate build --output cities\tip_foliage --tip-foliage`, then use
the normal verify/review/promote loop. Revision nine adds three small irregular
leaf sprays along each exposed upper leader (default 45 leaves per spray).
Complete inherited blades are copied without changing their size, and every
existing blade, branch and root stays intact. Sprays remain inside the existing
canopy's horizontal wind reservation and exact width/height extrema. No crown
resizing, trunk reshaping, root changes or new collision is involved.

Leaf choices and positions are deterministic by stable tree identity. Insufficient
safe space produces a review record, not a larger canopy or changed headroom.
The 600,000-triangle natural-prop budget still includes inherited low scenery.
Current root paths and ownership ranges remain active for native checks.
This is a small explicit foliage addition, not a reconstruction/species claim or
an automatic default pipeline regeneration rule.
