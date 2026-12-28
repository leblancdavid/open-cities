# Incremental selected-map workflow

Use this loop for each framework feature, not a series of city-specific scripts.
Generation and imagery processing stay offline; gameplay only loads data.

## Repeatable commands

```powershell
# Read city.local.json, inventory coverage, fingerprint shared code/config,
# queue unfinished features and prepare a metadata-only street-imagery query.
.\.venv\Scripts\python.exe -m tools.city_iterate plan --output work\iteration_plan.json

# New package from the CURRENT selection, preserving inherited files and choices.
# Urban surfaces and inferred street fixtures are explicit art-direction opt-ins.
.\.venv\Scripts\python.exe -m tools.city_iterate build `
  --output cities\iteration_candidate --urban-surfaces --street-props

# Preservation checks, native import/drive test and identical-camera captures.
.\.venv\Scripts\python.exe -m tools.city_iterate verify `
  --city cities\iteration_candidate\city.json --godot $Godot `
  --output work\iteration_review

# Inspect baseline/ and candidate/ screenshots, material audit and review queue.
# Only then promote. Stale receipts or changed selections block promotion.
.\.venv\Scripts\python.exe -m tools.city_iterate promote `
  --city cities\iteration_candidate\city.json `
  --receipt work\iteration_review\verification.json --reviewed
```

Use new output folders each run. Plan/build never change selection. Verification
logs and screenshots stay in ignored `work/`. Promotion checks candidate, source
and live runtime/material content signatures, records review in the receipt and selects the
candidate. Restart/reload the game afterward. No timer, watcher, imagery request
or unattended selection is installed.

Every build refreshes spatial coverage after geometry/material stages. The
manifest's `detail_coverage` references JSON and an adjacent north-up SVG. The
iteration report records shared file signatures and changed files since the
previous iteration. Changes indicate what to review, **not authorization to
regenerate protected assets**. Existing procedural geometry remains pinned:
a new generator version needs an explicit tested migration adapter, not a blind
rerun. If another task promotes a map, rebuild from that newer selection.
Changes to game scripts, material recipes, textures or project render settings
invalidate the receipt. Most iterations track offline generator changes for
the next build. Bridge finishes also require the verification framework to
match at promotion. Rerun verification after a framework change.

`--street-props` runs the shared lamp adapter only if no inherited fixture report
exists. It does not duplicate fixtures or place props on inferred new aprons.
New street bases use exact whole-base exported-paving qualification, with
explicit limits and local support fingerprints. Verification/promotion requires
the native `fixture_support` gate for packages with fixture reports; it checks
imported bases/paving and unlit visual-only ownership. This does not enable
automatic sidewalks, arbitrary slope placement or migration of reviewed props.

`--extend-street-props` is a separate explicit continuation mode for new
qualified-state reports. It validates/preserves inherited slots, assets,
attachments and supports, then adds safe street slots within cumulative budgets.
It skips the unrelated finish pipeline and cannot be combined with initial
street props, urban surfaces or tree migration. Both `fixture_support` and
native `fixture_preservation` evidence are required before promotion.
The scenery batch also supports street-slot continuation and checks native
preservation before promotion. See [LAMP_PROPS.md](LAMP_PROPS.md#street-slot-continuation)
for limits. Reviewed expansion can retain an initial legacy fixture batch
with verified support; that does not give it continuation state for adding
street slots. General street-replacement migration remains separate.

`--terrain-sidewalks` is another separate scoped mode: mapped sides and mapped
widths on actual exported unconstrained DEM ground, preserving all original
content without running unrelated finishing. It cannot be combined with urban,
fixture or tree modes. Native `terrain_sidewalks` support evidence and
`sidewalk_preservation` are required before promotion. It does not invent
sidewalks, ramps, crossings or access. See [TERRAIN_SIDEWALKS.md](TERRAIN_SIDEWALKS.md).
Other prop families, changed fixture recipes, new source associations and
unsupported terrain adapters remain follow-up work. Not every missing cell can
be automatically filled.

`build --river-finish` is a scoped water-only pass for a package with mapped
water and no existing presentation profile. It refreshes the material audit
and requires a native landscape check
and a matched river view. It adds no geometry and keeps the default lighting and
sky. Packages with existing presentation need separate review.

`--publish-expansion-sidewalks` is a separate scoped mode for a currently selected
preserved expansion. It requires `--expansion-parent` and a fresh `--sidewalk-plan`,
skips unrelated finishing, and reuses complete isolated expansion/native proof.
Promotion additionally requires matched captures of the selected expanded source
and a current bound native receipt. See
[SIDEWALK_PUBLICATION_ITERATION.md](SIDEWALK_PUBLICATION_ITERATION.md).
This permits one bound metadata report, not general iteration/fixture migration.

### Combined scenery batch

`build --scenery-batch` runs the supported additive passes in order: crossings,
regional lane paint when explicitly requested, mapped-width terrain sidewalks,
mapped ground finishes, woodland, commercial frontage, bridge rails and eligible
unlit fixtures, supported benches/bins and street-name posts. All three can use
new sidewalk support in the same batch.
The batch preserves prior placements, reports deferred stages, and produces no candidate if nothing
can be added. Its output uses the same `verify` and reviewed `promote
--keep-selection --godot` workflow below. Missing widths, constrained terrain,
unsupported junctions and storefront décor still need separate review.

Pass `--review-report work/scenery-review.json` to save the batch result even
when no candidate is built. A deferred sidewalk stage lists terrain blockers
separately from mapped road-side tags and separately mapped paths, including
which paths lack width tags. The report is evidence for review, not an approval
or a fixture-support inventory.

### Named in-game inspection views

Use `build --inspection-plan <plan.json>` to append cameras to the selected map
without changing scenery, terrain, or collision. The plan uses `schema_version: 1`,
`source_city_sha256`, and a `views` array with `name`, `position`, `target`, and
`fov` for each view. Positions and targets are in city-local metres. Verify and
promote with `--keep-selection --godot` after reviewing the captures. In game,
**F7** toggles inspection and **N** cycles through the views.

To reuse a framing from visual review rather than transcribe its coordinates,
run `plan --inspection-captures work/review/views.json --inspection-view crossing_00
"Crossing overview" --output work/inspection.json`. Repeat `--inspection-view`
to select more cameras. This drafts a plan pinned to the selected city's
current manifest; it does not approve or publish the views.

### Planned frontage at a stable city path

Use a local, source-pinned [wall plan](CITY_PIPELINE.md#finish-adapters-and-safety).
The build generates the layer, refreshes material and spatial coverage, and
records framework changes. Verification runs native driving checks and captures
the new walls from matching cameras. After reviewing the images, publish the
addition at the existing selected URI:

```powershell
python -m tools.city_iterate build --frontage-plan work\walls.json --output cities\_frontage_review
python -m tools.city_iterate verify --city cities\_frontage_review\city.json --godot $Godot --output work\frontage_review
python -m tools.city_iterate promote --city cities\_frontage_review\city.json --godot $Godot `
  --receipt work\frontage_review\verification.json --reviewed --keep-selection
```

`--keep-selection` imports the added assets before replacing the manifest. The
scratch candidate is disposable once the selected map has been checked.

Use `--auto-frontage` in place of `--frontage-plan work\walls.json` for
automatic discovery of up to four new commercial facades. The selected wall
plan travels with the candidate; existing finished walls are preserved.

For crossings, replace `--frontage-plan work\walls.json` with
`--mapped-crossings`. The package's mapped paths provide the candidates; there
is no manual crossing list. Existing paint stays in place, and the verification
run includes native integration plus matched views of the new paint.

Use `--mapped-paving` for an automatic search of mapped asphalt and concrete
surface parking. It follows the same verify, review and `--keep-selection`
promotion steps, with captures of the newly surfaced lots.

Use `--mapped-grass` for supported mapped grass areas. This uses the same
ground finish, verification and stable-path promotion, with no added props.

Use `--mapped-woodland` for bounded static tree placements in mapped woodland.
The same verification and stable-path promotion apply, with matched views of
the new groves.

Use `--lane-markings us_urban_oneway` for inferred dashed dividers on eligible
mapped one-way streets. Matched road-level views and native checks are required
before stable-path promotion.

Use `--bridge-finish` to add material detail to existing bridge rails. The
candidate captures each eligible bridge, preserves the existing barriers and
uses the same stable-path publishing. A single complete pass on an initial
generator blockout or a supported street-height build can retain its
[publication history](ITERATION_EXPANSION_STATE.md#bridge-rail-publications)
through explicit reviewed expansion.

Both a scoped finish and a scenery batch that adds coping run the
[bridge support and drive check](CONSTRAINED_EXPANSION.md#verification-and-review)
after capturing paired views at a fixed 60 FPS. Inspect `bridge_drive.json`
for missed rays, shape issues and deferred IDs. Failed support leaves the
images available for diagnosis and blocks promotion. Promotion rechecks the
drive records, camera plan, both images for every new rail layer and the
capture and drive scripts. Older receipts need fresh verification.

### Covered-road retrofit

Use `build --passage-plan <plan.json>` to apply a local plan to a new candidate.
The plan has `schema_version: 1`, `source_city_sha256`, and a `passages` object
keyed by covered-road source ID. Each entry has `building_id`, `mode` (`mapped_span`
or `split_blockout`), `clearance_m`, `span_height_m`, and `basis`. A combined
blockout also requires `side_margin_m` on each side of the mapped/inferred
carriageway width. Record the evidence and any inferred dimensions in `basis`.
A DEM-supported split also requires the building's separately owned foundation
mesh from a compatible initial build. Verification replays and replaces only
that mesh; the two wings retain the original floor and collision depth. A
shared or altered foundation mesh blocks the plan.

Verification replays the scoped replacement, compares the inherited files and
layers, drives through the span, checks vehicle clearance across the road and
captures both approaches with fixed animation clocks. Use `promote --reviewed`
after inspecting the matched views. The change needs a new selected package
because it changes the active collision map and base scene.

Older passage packages can recover a missing source manifest if the exact
pre-retrofit package is available:

```powershell
.\.venv\Scripts\python.exe -m tools.city_building_passages `
  --city <current-city.json> --source <original-city.json> --output <new-package>
```

Recovery checks the source hash and replays the archived map, base scene and
passage mesh. The new package adds the source manifest and keeps the original
retrofit report, later layers and collision byte-for-byte. It does not change
local selection or waive expansion limits.

### Explicit double-width tree migration

For a reviewed revision-six leaf-spray package, use:

```powershell
.\.venv\Scripts\python.exe -m tools.city_iterate build `
  --output cities\double_crowns --tree-scale
```

This invokes the registered shared `tools.natural_tree_scale` migration directly,
without rerunning unrelated surface/fixture generation. It retains source files,
root anchors, map/collision and non-tree layers, publishes new ground/overhead
envelopes, refreshes `detail_coverage`, and records framework content signatures.
Its exact old/new tree-scene mapping and unchanged anchor/cluster identities are
checked during verification. This narrow opt-in is not a general permission to
replace inherited visual layers. Combine it with neither `--urban-surfaces` nor
`--street-props`; iterate those separately from the resulting selection.

Verification adds the native `tree_scale` check; promotion requires it in addition
to import, drive and baseline/candidate captures. Inspect the dedicated tree
captures and any blocked-growth records before `--reviewed`. A changed framework,
candidate or source selection still invalidates the receipt.

For the subsequent revision-seven root/leader refinement, use
`build --tree-structure` instead. This separate opt-in preserves foliage exactly
while replacing wedge-like roots and flat trunk caps. Verification checks the
revision-eight layer migration and active native root paths; it must not be
combined with `--tree-scale`, surface additions or fixture additions.

An approved revision-eight structure package can receive small additive upper-tip
leaf sprays with `build --tip-foliage`. It uses the same narrow migration proof,
coverage refresh and native verification gates, preserves wood and old foliage,
and keeps the existing crown bounds. It is mutually exclusive with the other
tree migration modes and unrelated surface/fixture generation.

Use `build --resize-crowns` on an approved revision-nine package to request measured
2× crown width and height on both park and street trees. Verification checks its
revision-ten layer migration and native dimension/root checks. Blocked full-size
growth remains a review record with the original tree retained. The larger stage
has an explicit higher geometry budget; inspect both street and park captures
before promotion. It cannot be combined with another migration or unrelated
surface/fixture additions.

Use `build --street-height` on a reviewed revision-eleven anatomy package to lower
only above-cap street trees. The cap is 67% of the source maximum above local
support anchors; parks and shorter tree scenes remain active unchanged. The
revision-twelve adapter refreshes coverage, proves its narrow tree-layer mapping,
and requires native cap/taper/root checks, drive checks and visual review.
It is mutually exclusive with other migrations and surface/fixture additions.

For revision-ten crown packages with distorted supporting wood, use
`build --tree-anatomy`. This explicit revision-eleven migration rebuilds
monotonically tapering, attached leader/scaffold/twig geometry rather than
stretching the old tubes. It preserves crown dimensions and inherited roots,
refreshes coverage, and uses the same native import/drive/visual/root gates.
Street crown lowering is bounded and must retain full wind-aware pedestrian/road
clearance. This mode is mutually exclusive with other migrations and unrelated
surface/fixture additions.

## Street imagery → polygons → textures → street props

Keep these separate evidence/approval steps per stable source feature:

1. **Load/inventory:** start from the selected package, preserving its origin,
   elevation support and reviewed layers. `plan` queues unfinished buildings and
   includes an offline `imagery_query_plan` where a bounded query is supported.
   `PLANNED_NOT_QUERIED` is not imagery coverage.
2. **Discover metadata:** use `tools.mapillary_discover --map <selected map>
   --targets <matching package targets> --output <new work folder> --plan`,
   cached `--input`, or explicitly authorized `--allow-network`. Pass
   `--building-id` for the iteration plan's feature IDs to narrow discovery.
   Credentials stay outside packages; proximity does not prove facade visibility.
3. **Inspect actual views:** download a bounded selection only with authorization
   through `tools.mapillary_capture`. Review each facade's capture age, roofline,
   occluders, distortion, camera model and license/processing/derivative rights.
   Panoramas require rectification; perspective does not guarantee undistortion.
4. **Prepare reconstruction evidence:** validate calibration/undistortion, masks,
   independent metric scale and alignment to source footprint/elevation.
   See `UNDISTORTION.md`, `FEATURE_POSE.md`, `FACADE_DEPTH.md` and
   `BUILDING_CANDIDATE.md`. Model depth or a template alone is not reconstruction.
   Insufficient evidence leaves the feature review-required.
5. **Generate isolated geometry:** implement reusable types in shared templates;
   use reviewed bespoke data/assets for exceptional landmarks. Preserve source
   envelopes/collision unless explicitly changing them. Check polygon budgets,
   silhouette, openings and actual ground support in native Godot.
6. **Texture separately:** prefer shared semantic materials for inferred surfaces.
   Photo-derived textures need explicit processing/derivative permission, masking
   and attribution. Do not automatically bake cars, trees, people, shadows or an
   occluded facade into textures. Audit all new scenery roles.
7. **Place props separately:** evidence or labeled inference, stable source
   anchors, whole envelopes, actual support and clearance reservations.
   Names/empty space do not establish access, pumps, driveways or site membership.
   Refresh coverage after publishing placements.
8. **Verify/promote:** compare identical cameras with frozen animation clocks;
   run native import/drive/integration tests and retain review-required gaps.
   Candidate approval is not blanket rights for future imagery processing.

This describes supported tools plus remaining review, **not a one-click
photo-to-city pipeline**. The iteration command does not download imagery, run
depth inference or mark buildings visually reviewed. Per-feature survey/texture
approvals and automated reconstruction integration remain future work.

## Urban grass versus mineral surfaces

`config/urban_surfaces.json` is an explicit **urban-context** policy, disabled in
the generic pipeline by default. It adds bounded concrete aprons around large
buildings (default: ≥400 m², ≥8 m tall, up to 8 m outward). This is inferred visual
surfacing, not a mapped walkway, public plaza, driveway, navmesh or access claim.

The adapter clips to actual exported shared bare-ground triangles and retains
their affine height field. Source/approved greenery, riverbank meadow, water,
existing paving, roads/bridge approaches, buildings and recorded planted/prop
envelopes are excluded. Unsupported slopes/custom ground require review. Finite
budgets skip whole features, not half-built geometry. Meshes are localized per
source building. No lights, collision, terrain edits or plants are added/removed.
Mapped parks/gardens remain green even beside a large building.

Inherited apron anchors remain pinned. Changed recipes require explicit review.
This is not cadastral surface classification, driveway generation or complete
land-use reconstruction. Gaps outside supported aprons remain unassessed, not
arbitrary paved lots. Landscaped regions can leave the stage off or use an
explicit narrower profile with the standalone adapter.
