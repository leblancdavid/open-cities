# Map generator: status and continuation guide

Updated **2026-12-27**, with repeated expansion checks for sidewalk publications
and building passage retrofits.
This guide tracks the current offline generator, verification results and
remaining work toward worldwide reconstruction.

## Sidewalk and passage history (after `e5994da`)

`--preserve-reviewed` now checks the [archived map at every step](ITERATION_EXPANSION_STATE.md#repeated-expansion-and-later-publication)
for all four supported publication modes. A sidewalk publication keeps the
map it was built on. A passage retrofit creates a new map, so the next
expansion must inherit the completed retrofit. Publishing sidewalks again
keeps the earlier history within the same 32-link limit.

**Regression cases.** In seven synthetic expansions, moving a new road
into both inherited inventories and reducing the addition count used to
pass offline preflight. All seven now fail both offline and with the
immediate parent present. The unchanged packages replayed byte for byte.
Another 231 checks rejected edits to maps, collision, counts, publication
records and acquisition history. Twenty earlier street-height and bridge
packages still passed. Rechecking the fourth bridge expansion in Godot
reproduced its 16 images, 738 successful support rays and four bridge drives.

**Godot 4.6.3.** The first sidewalk expansion and both expansions of
each passage type passed 47 checks in total, including eight drives
through mapped spans or split buildings, ten ordinary drives and 14
drives across terrain boundaries. The two short sidewalk extensions
still require review. The west road stopped 7.87 m before the old edge,
and the east road extended only 3.26 m beyond it. The drive needs 8 m
beyond the edge. Verified installation refused both packages. Separate
captures allowed comparison even for those cases. All 92 images taken
at identical camera positions matched the earlier builds.

**Publishing more tiles.** A wider test used a previous framework's
26-tile sidewalk publication and reversed the order of the synthetic
source data. Both new road records had safe placements. The second
publication added ten tiles, skipped four conflicts and deferred none.
It passed 13 checks, including drives in both directions across the east
and west edges. The next expansion retained all 36 tiles and their three
original producer reports. Godot checked 4,320 vertices. Only the west
edge had a qualifying drive on this step. Both verified exports
used one native run. All 153 files matched on replay and installation.
The test terrain still shows speckling and the clearance gaps remain.

Expanding the installed package again extended the support grid from
151 × 151 to 151 × 241 samples. This fifth history link added two
buildings and two road continuations. It retained all 36 tiles, and
the five shared cameras matched the previous candidate. Godot hit the
same intermittent import failure described below. A fresh import passed
all ten checks, including both drive directions on both edges. Replay
and verified installation reproduced all 178 files.

An isolated copy rejected 60 promotion attempts with missing review,
stale selection, historical approval or changed evidence. It accepted
the reviewed sidewalk publication. The following expansion still required
its own verification and visual review.

**Python and CLI.** All 256 tests in 27 affected Python modules passed
without skips in 949.9 seconds. The full suite was not run.
A clean Git checkout passed 23 focused tests and read all 22 original
and rebuilt sidewalk and passage histories. The CLI rejected stale plans
and receipts for both passage types and the wider sidewalk example.
Explicit replanning from the frozen caches passed 27 native checks and
reproduced all 40 images. Evidence: `work/state_boundaries_20261227/`.

**Selected map.** `cities/reno_street_height_v3/city.json` remains
selected. The initial Godot import exited with `0xC0000005`. A fresh
isolated import passed all ten standard checks with the same executable,
runtime and package. Both ordinary drives, all four camera images and
all 765 installed files matched. The separate bridge check reproduced
the two inherited support failures described in the [bridge findings](#bridge-rail-publications-after-aa25320).
The other four bridges passed eight drives. The rail preview remains unselected.

Offline replay using the archived source layout and elevation tile retained
all 36,292 support samples and reproduced the constrained road and water
records. Four passage openings and six pedestrian bridges still need review.
None of the 1,057 expansion caches inspected matched the selected parent or
requested bounds. The coordinator froze all 765 files and stopped at
`awaiting_download` with zero acquisition or assembly attempts. Expanded
source acquisition still needs authorization. The current-area estimate
leaves 9,937,286 bytes under 2 GiB before adding expanded sources, terrain
and geometry. The expanded package size remains unknown. See
`work/rail_history_20261227_state_v1/` for the local checks.

## Checking archived maps (after `62c4d59`)

A synthetic edit moved a newly added road into both inherited ID lists
and reduced the reported addition count. Native comparison with the
immediate parent caught the edit, but the standalone history check
accepted it. For street-height and bridge rail publications, the offline
check now uses the [archived maps](ITERATION_EXPANSION_STATE.md#repeated-expansion-and-later-publication)
to determine the boundary between old and new features at each step.
It checks ground and road collision counts and shares the native
verifier's ordered comparison of inherited records.

The acquisition recorded the parent map hash before assembly. Checking
that record also catches an edit that moved a road from the first
expansion to the second by rewriting the intermediate map and both
sets of reports. This requires no new package files or geometry changes.
The checks establish internal consistency. They do not authenticate
unsigned packages.

**History checks.** Fifteen existing synthetic packages passed, including
street-height trees, a bridge over a pond and two bridges with angled
approaches. The validator rejected 83 changes to active records, 81
changes across earlier and current reports, and 44 malformed or altered
map comparisons. The cases included moving roads and buildings between
expansions, changing collision vertices and replacing the counts object
with a scalar. Parent preflight flags a failed history for review.

The two-bridge publication and two coordinator expansions passed Godot
4.6.3 verification. Their 44 fixed-camera images and drive reports
matched the previous version. Replaying each frozen cache reproduced
the entire corresponding package. Both verified exports of the second
expansion used one native attempt.

**Across framework versions.** The third two-bridge expansion and the
second pond expansion used frozen acquisitions from the previous version.
Both rejected stale plans and receipts. With explicit replanning, the
geometry, overlapping elevation and support, coverage, bridge drives
and all 68 images matched. The 89 and 219 files matched after verified
installation.

The coordinator then expanded the two-bridge map a fourth time, with
the synthetic inputs in reverse order. It extended the elevation grid
east and west and added two buildings, two road continuations and
12,820 triangles. All four acquisitions still agreed with their
respective parent maps. The package kept one original build manifest.
All 110 files matched on replay and verified installation. The 738
support rays, four bridge drives, four seam drives and two ordinary
drives passed. The seven shared cameras reproduced the third expansion's
images exactly. Bridge drive distances differed by less than 0.02 mm.

All 243 tests in 26 affected Python modules passed without skips. The
full suite was not run. Promotion and verified installation rejected 42
changes to native evidence. Six earlier verification receipts also
failed the freshness check. See `work/rail_history_20261227_v3/`.

A clean checkout with Git's LF line endings passed 49 of those tests
and reproduced all six synthetic and both local history checks. The
line endings changed the framework and verifier hashes. The CLI refused
the previous plan and receipt, then rebuilt the fourth expansion with
`--replan`. Fresh native verification passed all ten checks and reproduced
all 16 images. The verified installation matched all 110 package files.

**Selected map.** `cities/reno_street_height_v3/city.json` remains
selected. A cold Godot import exited with Windows access violation
`0xC0000005`. A fresh isolated run with the same executable, package
and 157 runtime files passed all ten standard checks. Both ordinary
drives and the four fixed-camera images matched the prior run. Verified
installation preserved all 765 files.

The archived source replay matched 242 features, 36,292 support samples,
65 roads, 572 bridge collision faces and 173 water triangles. None of
the 801 expansion caches inspected matched the selected parent or
requested bounds. The coordinator froze all 765 files and paused at
`awaiting_download` before acquisition or assembly. The current-area
estimate leaves 9,937,286 bytes under 2 GiB before new geometry, terrain,
source files and report growth. Expanded-area capacity remains unproven.

The isolated rail preview retained the 176 reviewed instances, 50
building colliders and lighting. All 22 fixed-rate images matched the
previous run. The source and preview both missed one support ray on
each of the same two bridges. The other four bridges passed eight drives.
Promotion refused both the old receipt and the failed run. No collision
or selection changed. The [support findings and baseline warnings](#bridge-rail-publications-after-aa25320)
still apply.

## Bridge rail publications (after `aa25320`)

`--preserve-reviewed` now understands a scoped `city_iterate build --bridge-finish`
on an initial generator blockout or a supported street-height publication.
It rechecks the original selected manifest, input to the material audit,
historical plan and refreshed coverage. The first expansion archives the
original publication once. Further expansions recheck each assembly's
inherited map prefix, terrain state and added IDs. New geography remains
unassessed. See [publication history](ITERATION_EXPANSION_STATE.md#bridge-rail-publications)
for the supported predecessors and synthetic fixtures.

**Verification.** Both a scoped rail finish and a scenery batch that adds
coping must pass the [native bridge test](CONSTRAINED_EXPANSION.md#verification-and-review).
The iteration workflow captures both sides first so failures leave a
complete set of images for diagnosis. Promotion rechecks the support
report, both drive directions, framework, scripts, camera plan and paired
PNGs. Standalone generator verification also checks coping on legacy
bridges without approach joins. Rerun verification for old receipts.

**Two-bridge fixture.** The scoped build and the scenery batch produced
identical drive reports and six identical PNGs. Only the rail finish
applied in the batch. Fourteen other stages reported missing candidates,
support, regional settings or separate review. The batch still requires
review for historical expansion. The scoped publication passed promotion
at the original path in an isolated test project. Expanding from that
path reproduced the first candidate byte for byte.

Both coordinator expansions reproduced every file on frozen-cache replay.
They added 7,331 and 3,614 triangles, keeping 226 coping triangles and
two angled joins. Godot 4.6.3 passed all 738 rays, four bridge drives
and two ordinary drives on each of the three packages. Each expansion
also passed four seam drives. The 25, 47 and 68 files matched after
verified installation. Two verified exports of the second expansion
used one native attempt.

The five and seven cameras shared with the preceding package reproduced
identical PNGs. Within each expansion less than 0.08% of pixels changed
in each join or coping close-up. The overview shows a boundary between
the original plain land and the textured additions. The two-bridge
fixture still has one building for review. Evidence is under
`work/rail_history_20261227_v1/`.

A third expansion test rejected a synthetic building on a slope inside
the archived support grid. The original 68 files stayed intact. A wider
fixture extended the DEM and placed its new building beyond that grid.
The coordinator added 8,715 triangles, including two road continuations,
and retained one exact original publication. All 89 files matched on
replay and verified installation. All 738 support rays, four bridge
drives, four seam drives and two ordinary drives passed.
The seven shared cameras reproduced the prior candidate images exactly.
Reverse drive distances differed from the original by less than 0.3 mm.
Changing processor affinity also produced submillimetre variation on
the same package. Two reruns of each of the last two packages with the
original affinity reproduced their respective drive reports exactly.

**Legacy bridge.** A second fixture adds a bridge over a pond after the
tree anatomy and street-height passes. The 176-file parent had no opt-in
approach joins. Coping alone triggered the bridge test. The parent passed
all 369 support rays, two bridge drives and two ordinary drives.
Two expansions added a building and a road continuation each, with 6,266
and 2,738 new triangles. Both kept the six existing visual layers, two
capped tree scenes, original terrain samples and bridge collision. The
material audits and updated spatial coverage passed. Each expansion
passed 369 support rays, two bridge drives, two ordinary drives and two
seam drives. Verified installation matched all 198 and 219 files.

Each expansion had 26 matched camera pairs. On the first, the bridge,
shoreline, street trees and parking lot overview matched the baseline
exactly. The two close-ups of parked cars changed by about 0.06% of
pixels. On the second, all 25 shared cameras reproduced the previous
candidate exactly. Within that expansion 21 pairs were identical. The
bridge close-up changed only at the distant map edge.

**Evidence checks.** Promotion and verified installation rejected 103
changes to receipts, support and drive reports, scripts, cameras, images
and check results. Three generator receipts from the previous verifier
also failed. Rehashing 25 edits to historical reports or the archived
publication failed the history check. These checks detect stale or
inconsistent records. The receipts are unsigned.

All 243 tests in the 26 affected Python modules passed with no skips.
The full suite was not run for this change. A clean checkout of the
staged code with no local selection validated all seven synthetic
histories and both local packages. Line-ending conversion changed the framework
and verifier fingerprints, so a different checkout needs fresh receipts.

**Selected map.** `cities/reno_street_height_v3/city.json` remains selected.
The standard ten native checks passed, including two ordinary drives.
The four fixed-camera PNGs and the drive report matched the preceding
run. Verified installation retained all 765 files. The iteration plan
found 116 changed framework files and five buildings for review.

The selected map and `cities/_rail_finish_review_20261227_v1/city.json`
both passed the parent contract checks for `--preserve-reviewed`.
General expansion still blocks on the reviewed layers. The preview
retains six street-height scene bindings beneath six coping layers.
Rebuilding from an isolated copy of the selection changed only the
iteration report and its manifest hash. All 576 coping triangles, the
material audit, refreshed coverage, map and collision remained identical.
The preview retained all 176 reviewed instances and added six. Only
`bridge_finish` and `iteration` differed in the preservation contracts.

The isolated rebuild preserved 1,581 inherited meshes and the lighting.
All eleven fixed-camera pairs matched the previous fixed-rate captures.
The new bridge check failed on the same two approaches in the selection
and the preview. Four other bridges passed eight drives. Both the old
receipt and the new failed receipt were refused at promotion. The rail
preview remains unselected. Gameplay is unchanged. No reload is needed.

An independent footprint test compared 2,214 probe positions with all
14,776 mapped road collision triangles. The two failing rays fall about
3.5 cm and 1.2 cm outside the nearest triangle in horizontal projection.
Both misses persist at source precision and after float32 conversion.
See `work/rail_history_20261227_v1/road_footprint.json` and
`exact_support_gaps.json`. Keep the 369-ray requirement. Repair needs
complete source evidence for both approaches and explicit approval to
change inherited collision. The rail finish changes no collision.

**Acquisition and capacity.** Offline source replay matched 242 archived
features and 36,292 terrain support samples. All 65 roads, 572 bridge
collision faces and 173 water triangles passed the constrained replay.
None of the 665 expansion caches inspected matched either parent or the
requested bounds. The coordinator froze all 765 selected files and
stopped at `awaiting_download`, with zero acquisition or assembly attempts.
No expanded local candidate was built. Source acquisition requires
authorization, and the bridge support issues still need review.

The current-area estimates leave 9,937,286 bytes for
the selection and 4,174,744 bytes for the preview under the 2 GiB limit.
These exclude new geometry, expanded terrain, raw source data, cache
files, attribution and report growth. See
`work/height_capacity_20261227_bridge_history_v1/cost.json` and
`work/height_capacity_20261227_bridge_history_preview_v1/cost.json`.
Only the completed staged package can establish that the new area fits.
The six historical road omissions, incomplete multipolygon, roughly
0.48 m² gap in the park surface and one tree crown restriction remain.

## Bridge rail coping and base materials (after `bca2543`)

The `scenery` fixture from the previous milestone now expands twice with
`--preserve-reviewed`. [Bridge rail coping](MAP_EXPANSION.md#inherited-bridge-rail-coping)
must match the original mapped bridge, both rail strips, visible support,
local mesh, layer and brushed metal selection. The [ground material check](MAP_EXPANSION.md#inherited-base-ground-materials)
replays the shared policy against the original audit and verifies the
active land, bank and road batches. New non-paving passes pin their input
audit. Older ones need a unique matching audit. Existing no-op and paving
reports still follow their own rules.

**Repeated expansion.** The standalone exporter and coordinator agreed
on the two finish inventories, added geometry, collision and overlapping
terrain. Both builds retained 226 coping triangles, three changed base
surfaces and two angled joins. The first added 7,331 triangles, the second
3,614. Frozen-cache replay reproduced each package byte for byte. Both
verified exports of the repeat build used one native attempt. The original
unpinned scenery package also expanded twice. Its old verification receipt
was rejected. Fresh verification reproduced all 44 images and the same
drive reports as the pinned builds.

Godot 4.6.3 passed 738 support rays, four bridge drives and two ordinary
drives on each package. Both expansions passed four seam drives apiece,
covering east and west in both directions. The fixture has no north or
south route.
All 32, 55 and 78 files matched after verified installation. Each expansion
recorded the active textures and shader strengths, the 110 and 116 coping
triangles, and 11 pairs of frozen images. The five cameras shared with
the first baseline and ten shared with the repeat baseline produced
identical PNGs. Within each expansion fewer than 0.3% of pixels changed
in any of the five finish close-ups. The overview shows a visible boundary:
added land uses `soil_dry` while inherited land keeps `soil_ground_v2`.
New roads use `asphalt_fine`. The historical pass does not restyle the
new area. See `work/rails_20261227_v1/{first,repeat}_review/`.

The fixture retains a grounded building for review. Its pipeline deferred
legacy street and scenery work, terrain and foundation review and automatic
entrance associations. Bicycle racks and urban surfaces were disabled.
Building surface detail and glazing were inapplicable. All three scenery
material audits passed.

**Limits and regression.** All 390 tests in 43 affected modules passed
without skips. Test IDs matched discovery. Verified installation rejected
74 altered receipts across the two expansions. Eleven additional edits
to the ground pass or its rehashed coverage also failed verification.

In a second coordinate frame, a tight eight-bridge fixture failed the
constrained terrain check where protected support crossed the map edge.
On a wider fixture with a separate northern road, eight rotated bridges
passed preflight, including two with reversed one-way travel. Reversing
the rail and road record order retained the same inventory. Godot passed
2,952 support rays and 16 bridge drives. A ninth bridge was deferred.
Rerunning the kit retained eight and added the ninth. Both the partial
and multi-pass inventories still require review for expansion.

**Selected map.** `cities/reno_street_height_v3/city.json` has a historical
no-op ground report, a separate earlier paving pass and no rail coping.
The ten standard Godot checks passed, including two ordinary drives.
All 765 files matched after isolated installation. The four standard views
and 21 supplemental views matched their references. The separate bridge
test reproduced the same two unsupported positions in 2,214 rays. Native
readback retained 1,581 meshes, 176 reviewed instances, 50 building
colliders and lighting. The iteration plan found 115 framework changes
and five buildings for review. Reviewed preflight found no parent contract
blockers. General expansion remains blocked by the reviewed assets.

Offline replay matched 242 archived features and all 36,292 overlapping
support samples. None of 612 local expansion caches matched the selected
parent or requested bounds. The estimated 9,937,286 bytes remaining
under the 2 GiB package limit exclude added geometry and source growth.
See `work/height_capacity_20261227_rails_v1/cost.json` and
`work/height_source_probe_20261227_rails_v1/report.json`. The six road
omissions, incomplete multipolygon, 0.48 m² park gap and one crown
restriction remain.

**Local preview.** A separate `city_iterate build --bridge-finish` created
`cities/_rail_finish_review_20261227_v1/city.json` from that exact selection.
Six bridge layers add 576 triangles. The original 1,010 assignments remain
intact, and the refreshed material and spatial reports cover all six new
layers. All inherited files, map, base scene, overrides and presentation
remain unchanged. The scoped bridge iteration originally blocked expansion.
The [publication adapter](ITERATION_EXPANSION_STATE.md#bridge-rail-publications)
now preserves the preceding street-height publication. The preview
remains unselected. The expansion coordinator froze all 765 original files
and stopped before acquisition. No expanded local package was built.

## Angled bridge approaches (after `6d9661d`)

Two road strips can meet at the correct center point and still leave the
outside of a bend unsupported. New water-aware imports can opt into
[inferred bridge approach joins](CONSTRAINED_EXPANSION.md#angled-bridge-approaches-on-new-imports).
The generator uses the actual terminal edges for the road surface and
collision. It records both source ways, including their node sequences,
geometry and access tags. Unset or zero `river.bridge_join_max_turn_deg`
keeps the original recipe. Reviewed expansion verifies and retains any
existing joins. It cannot change a previously reviewed collision mesh.

**Regression.** All 280 tests across 27 affected modules passed without
skips and matched discovery. Rebuilding from frozen acquisition caches
reproduced both coordinator packages byte for byte. Two verified exports
of the repeat build used one native attempt. Its eight PNGs matched the
standalone captures.

**Native results.** At a 12° limit, both 18.43° approaches on a synthetic
map missed two support rays each. Verified installation refused the map.
At 25°, two outside bevels added 16 terrain-subdivided road faces. The
other two ends were straight. Matched close-ups show the gaps closing at
opposite corners. All 4,658 original road faces matched the base road
mesh at float32 precision through two expansions.

Godot 4.6.3 passed 738 support rays, four bridge drives and two ordinary
drives on each of the initial, expanded and reordered repeat packages.
Both expansions also passed four seam drives. The three packages installed
byte for byte (17, 36 and 56 files). Spawn and both close-ups matched each
subsequent baseline exactly. Within each expansion, less than 0.04% of
pixels changed in either close-up. See `work/approaches_20261227_v2/`,
especially `before/review/`, `first_review/` and `repeat_review/`.

In a second coordinate frame, 16 rotated bridges produced 32 joins,
5,904 successful support rays and 32 drives. Reversing source order kept
the same evidence. A seventeenth bridge deferred both ends and blocked
verified installation. The verifier also rejected 35 altered receipts
across the three smaller packages.

A mixed fixture also retained two blocked passages, a grounded connector
and two unmodeled footbridges. Both expansions reserved the same 891.49 m²,
passed ten native checks and kept the two joins. Five cameras matched the
next baseline. A legacy expansion kept its gap and failed verified install.
A straight-only opt-in import passed all 738 rays and four drives without
adding faces. Both compatibility tests needed a fresh Godot import after
the editor exited during font import on Windows.

**Scenery baseline.** A separate `scenery` import passed the material audit
and native checks with two rail coping layers and textured road joins.
It retained one grounded building for review. Bicycle racks and urban
surfaces were disabled. The pipeline report lists the remaining deferred
terrain and finish work. At this revision `bridge_finish` and three ground
material changes blocked expansion. See `scenery/limits.json` under the
same evidence folder. The newer rail and ground checks cover both cases.

**Selected map.** `cities/reno_street_height_v3/city.json` remains selected.
Its active source lacks node IDs for all 65 modeled roads. A read-only
test at the maximum 30° limit sent all 12 bridge ends to review. Separate
traffic and scenery archives each identify one eligible joint. The other
failing approach reaches the query boundary, with nine coordinates for
eleven source node IDs. Neither archive owns the base geometry. Keep the
archives separate and obtain complete source evidence and explicit
collision approval before a migration. See `source_comparison/comparison.json`.

The ten standard native checks passed, including two drives. All four
standard views, 17 supplemental views and four close-ups of the two gaps
matched their frozen references. The separate bridge check reproduced
the two misses in 2,214 rays. Native readback was unchanged. All 765
files matched after verified installation in isolation.
The iteration plan recorded 113 framework changes and five buildings for
review. The reviewed parent passed the contract preflight. General
expansion remains blocked by the reviewed assets.

Offline replay covered 242 archived features and all 36,292 existing
support samples. No local cache matched the requested area or the selected
parent. The estimated 9,937,286 bytes remaining under the 2 GiB limit still
exclude new geography and source growth. See
`work/height_capacity_20261227_approaches_v2/cost.json`. No expanded
package was built or selected. The six road omissions, incomplete
multipolygon, 0.48 m² park gap and one crown restriction remain.

## Scenery and collision after expansion (after `b72880a`)

Later scenery passes recheck the evidence for [blocked building passages](MAP_EXPANSION.md#inherited-blocked-passages)
and [unmodeled footbridges](CONSTRAINED_EXPANSION.md#unmodeled-footbridges)
on expanded packages. Both exclusions survive a separate open-roof pass.
The native verifier checks collider ownership, enabled shapes and counts.
It looks along the mapped road toward a blocked passage and lists any
overhead-only or uncaptured views for review.

**Tests.** All 245 tests across 25 affected modules passed without skips.
The test IDs matched discovery. The 48 passage, bridge and native verifier
tests passed again in the shared checkout.
The mixed fixture retained two blocked passages, one grounded connector,
two pedestrian bridge lines and two modeled road bridges. Initial and
reordered repeat expansion reserved the same 891.49 m². The standalone
exporter and resumable coordinator agreed on additional geometry, collision
and both preservation inventories. Godot 4.6.3 passed ten checks per build,
including two ordinary drives, four seam drives and four bridge drives.
Each receipt covered 32 artifacts. All 36 then 56 files installed byte for
byte. Five cameras shared by the first result and repeat baseline produced
identical PNGs. A separate fixture drove both previously opened passages
and retained the split buildings' wing collision. See
`work/height_structuresv1_{first,repeat}_20261227_v1*` and
`work/structures_final_20261227/work/resolved_v1/`.

Rebuilding from the same frozen caches reproduced every file in both
standalone packages. Fresh mock captures changed retrieval times and the
derived archive paths, with identical added geometry and terrain samples.
The repeat coordinator job exported the same 56 files twice with one
native verification attempt. Its 12 frozen PNGs matched the previous
verification. See `work/structures_20261227_v1/frozen_replay/` and
`work/str_handoff_20261227_v1/check/handoff.json`.

A five-passage fixture kept all five exclusions across both builds. Of the
four cameras, one needed the opposite approach and another could only show
the roof. The report listed that overhead view and the fifth, uncaptured
road separately. The repeat build passed nine native checks with seven
building colliders. See `work/structures_20261227_v1/budget_v1/`.

**Failure cases.** An angled approach missed two support rays. The other
bridge passed both drives, and verified installation refused the failed
batch. Raising a synthetic route by 1.2 m while keeping its original
collision produced 369 height failures. The unaffected bridge still passed
both drives. A 17-bridge test recorded the first 16 assessments and the
deferred ID. Native comparison rejected missing collision even when both
snapshots lacked the same shapes. Verified installation rejected 30
altered receipts across the two mixed builds.

**Selected map.** `cities/reno_street_height_v3/city.json` remains selected.
The standard ten checks passed; all 765 installed files matched. The four
standard and 17 supplemental frozen images were byte-identical to the
reference captures. The four passage views showed the original walls at
street level. Readback matched 176 reviewed instances, 1,581 meshes and
50 building colliders. Replaying 242 archived features kept all 36,292
overlapping support samples and produced 8,740.93 m² of combined passage
and footbridge exclusions. See
`work/height_source_probe_20261227_structures_shared_v1/report.json` and
`work/structures_20261227_v1/`.

The selected iteration plan recorded 112 framework changes and five
buildings needing review. The expansion plan is current. Parent assembly
has no outstanding contract blockers under `--preserve-reviewed`; general
preflight still flags the reviewed layers. No matching expanded source
cache was available. Acquisition, assembly and promotion were skipped.
The original six skipped roads, incomplete multipolygon, approximately
0.48 m² of uncovered park surface and one crown restriction remain.
No gameplay files changed and no reload is needed.

Carrying the existing area adds an estimated 33,419,038 bytes to the
2,104,127,324-byte parent. That leaves **9,937,286 bytes** under the 2 GiB
limit for new geography, expanded support, raw map and elevation sources,
cache files, attribution and report growth. Only the final staged package
can establish that the larger area fits. See
`work/height_capacity_20261227_structures_v1/cost.json`.

The separate [bridge diagnostic](CONSTRAINED_EXPANSION.md#verification-and-review)
tested all six bridges. Four passed both drives. Two of 2,214 rays missed
road support, one on each remaining bridge: station 4 hit ground at 0 m,
and station 38 hit nothing. The expected height was 1.525 m in both cases.
See `work/structures_20261227_v1/bridges.json`. Review both joints before
expansion; any change to inherited collision requires separate approval.

## Blocked building passages (after `e2e6e6a`)

Explicit [reviewed expansion](MAP_EXPANSION.md#inherited-blocked-passages)
can retain an omitted road beneath an unchanged building. It checks the
source line, original omission, footprint and collision. An older connector
imported at ground level also needs a complete set of unclaimed base walls
and roof meshes. The corridor and footprint remain reserved; opening a road
requires separate access, clearance and collision review.

**Regression.** All 1,019 tests in 133 modules passed after one module
rerun. The initial run hit a Windows file lock while cleaning up the test
runner's timeout log. All three `tests.test_run_tests` cases passed in
isolation. The combined IDs matched discovery with zero skips and the same
framework, verifier, runtime, tests and selected manifest. See
`work/large_regression_20261227_passage_v1/verified_after_retry.json`.

The `b72880a` coordinator froze all 765 selected files and paused at
`awaiting_download` before any source, cache or assembly attempt. The
subsequent framework change invalidated that job as expected. Start a
fresh revision if acquisition is authorized. The older job remains under
`work/passage_selected_job_20261227_v1/`.

**Synthetic expansion.** The coordinator kept three blocked roads, two
grounded connectors and four colliders through initial and reordered repeat
growth. Godot 4.6.3 passed nine checks per build, including two road drives
and four seam drives. Each receipt covered 28 artifacts. All 36 then 56
files installed byte for byte. Each build had five matched camera pairs;
all four views shared by the first result and repeat baseline reproduced
identical PNGs. Verified installation rejected ten altered or stale receipts.
See `work/height_passage_{first,repeat}_20261227_v1*` and
`work/height_negative_passage_20261227_v1/`.

**Selected map.** `cities/reno_street_height_v3/city.json` remains selected.
Replaying its archived sources kept all four passages closed, one grounded
connector, nine legacy roof enclosures, six unmodeled footbridges and the
original six skipped-road records. There were no extra road tails. The four
passages and buildings reserve 8,603.57 m². The current-area estimate adds
33,419,060 bytes to the 2,104,127,324-byte parent. The remaining **9,937,264
bytes** must cover the enlarged source and elevation cache, added geometry,
attribution and reporting changes. Only a complete staged package can prove
it fits. See `work/height_source_probe_20261227_passage_v1/` and
`work/height_capacity_20261227_passage_v1/cost.json`.

The standard native check passed all ten gates and the installed copy
matched all 765 files. Four standard and 17 supplemental frozen views were
byte-identical. The inherited readback matched 176 reviewed instances, 1,581
meshes and 50 building colliders. A roof obscured one passage overview.
Separate close views from both ends of all four lines showed the retained
walls. See `work/large_selected_20261227_passage_v1/`,
`work/height_extra_selected_20261227_passage_v1/` and
`work/passage_alt_selected_20261227_v1/views.jpg`.

**Expansion blockers.** The separate bridge check reproduced two support
failures. Each affected deck meets an equal-width approach at a shared
endpoint with two incident roads. Turns of 10.30° and 3.61° leave wedges
between their collision triangles. In native precision the outside edges of
the tested car envelope lack support for 16.35 cm and 5.68 cm respectively.
The missed samples lie 3.52 cm and 1.21 cm from support. The gaps are also
present at authored precision. See `work/passage_bridge_review_20261227_v1.json`.
Keep the whole-car gate. Any repair to inherited collision needs independent
review. No matching enlarged acquisition is cached. No expansion was promoted
and the selected map needs no reload.

## Terrain and constrained sources (after `3c3937e`)

The [terrain adapter](TERRAIN_ELEVATION.md) retains the prior acquisition
extent, tiles, raw and filtered samples, and archived support during
asymmetric growth. The [constrained adapter](CONSTRAINED_EXPANSION.md)
reserves unchanged, unmodeled footbridge lines for review. It also checks
both historic and refined at-grade interpolation when a subtraction at the
vertical origin differs by one floating-point step.

**Tests.** 175 tests in 17 affected modules passed without skips. A two-step
coordinator exercise used synthetic OSM and Terrarium inputs, enlarged the
grid from 16,891 to 19,720 and then 22,330 support samples and kept the
outermost rows intact. It reused both completed stages on resume, with one
attempt per stage. A second pair retained two unmodeled footbridges alongside
two modeled bridges. Godot 4.6.3 passed ten checks per expansion, with two
road, four seam and four bridge drives each. All 36 then 56 files installed
byte for byte. The two matched views per build showed the added land and road
extensions. See `work/constraints_batch_20261227_v1/` and
`work/height_footbridge_{first,repeat}_20261227_v1*`.

**Selected input.** Offline replay of 242 archived features and one cached
tile recovered all 36,292 overlapping support samples, 65 roads, 572 bridge
collision faces and 173 water triangles. All 17 protected road profiles
passed and six pedestrian bridges remained unmodeled. The 61 at-grade
differences on 15 roads were at most 2.28 × 10⁻¹³ m. The two affected
protected approaches reproduced both calculations exactly. The native
check of the selected package passed, the four standard frozen views matched,
and the installed files and receipts were rechecked against the shared code.
See `work/height_source_probe_20261227_v5/` and `work/constraints_selected_20261227_v1/`.

This replay used only the existing source area. The passage checks above
cover the four skipped building passages and one grounded connector found
at this stage. The selected map and its collision are unchanged.

## Reviewed publications and package capacity (after `1692c35`)

Explicit `--preserve-reviewed` expansion now checks three more kinds of
inherited evidence. The [street-height history](ITERATION_EXPANSION_STATE.md#street-height-publications)
must reproduce the anatomy manifest and the complete layer migration. The
first expansion archives the original manifest bytes; later expansions
check the intervening assemblies. The [water presentation](MAP_EXPANSION.md#inherited-water-presentation)
must reproduce the shoreline and rendered triangles. The [building
approval](MAP_EXPANSION.md#previously-approved-building-replacements) must
match the installed shell, original map, camera, terrain and collision.
Earlier review decisions never authorize a new candidate.

**Verification.** All 1,009 Python tests in 131 modules passed with zero
skips. The test IDs matched discovery and the framework, verifier, runtime,
tests and selected package stayed unchanged. See
`work/large_regression_20261227_height_v3/verified.json`.

All four synthetic parents went through initial and reordered repeat
expansion. The table shows Godot 4.6.3 checks per expansion, then the
first and repeat results. Each verified install matched every file.

| Parent | Checks | Inherited meshes | Installed files | Camera pairs |
| --- | ---: | ---: | ---: | ---: |
| Dense combined scene | 9 | 717 / 726 | 43 / 63 | 4 / 4 |
| Water with the original sky | 10 | 12 / 14 | 40 / 60 | 4 / 4 |
| Two approved buildings | 8 | 29 / 37 | 61 / 81 | 7 / 7 |
| Capped trees and landscape | 8 | 53 / 61 | 191 / 212 | 25 / 25 |

The 36 cameras shared by a first result and the next baseline reproduced
the same PNGs. Matched views showed new ground, road extensions and distant
horizon changes. On the second tree expansion 22 of 25 images were identical.
Both directions passed on every selected drive, including both modeled
bridges on each water expansion. Neither dense build nor the first building
or tree build had an eligible north route. The repeat building and tree
builds lacked south and west routes. Installation rejected 24 stale or
altered receipts. Local results and comparison sheets are under
`work/height_{dense,water,approved,natural}_{first,repeat}_20261227_v3*`.

**Capacity.** Compact serialization preserves every coordinate and canonical
signature. [Combined bases](MAP_NATIVE_VALIDATION.md#combined-expansion-bases)
over 16 MiB need the exact archived merge. Both dense test scenes crossed
that threshold (17,480,184 and 18,356,775 bytes). With 16 bounded text
archives in the synthetic parent and mocked providers, the coordinator
exported a 79-file package of exactly 2,147,483,648 bytes. Adding one
byte stopped publication and export. Both trials retained the checked
source cache and parent. See `work/height_exact_20261227_v3/`.

The selected package uses 2,104,127,324 bytes. The current-area estimate
adds 33,414,681 bytes, including the original manifest archive, inline and
archived support, material reports, coverage and preservation evidence.
This leaves **9,941,643 bytes** for all remaining costs, including the
expanded source cache, elevation, new geometry and reporting changes.
Manifest growth is estimated. Only the complete staged package can
establish whether the larger area fits. See `work/height_capacity_20261227_v3/cost.json`.

**Selected map.** `cities/reno_street_height_v3/city.json` remains selected
and needs no reload. The parent inventory passed for 176 reviewed instances
including six capped street trees. It reproduced the 749-asset anatomy
predecessor, the pre-traffic building approval map and the original shoreline.
Godot 4.6.3 passed the ten standard checks, and the verified installation
matched all 765 files. All four standard and 13 supplemental frozen views
matched the previous isolated import byte for byte. The native readback
confirmed 173 water triangles, the historical sky, reversible water bindings
and flow clock, and 18,278 replacement triangles, 12 hidden original meshes
and five retained collision shapes. See `work/large_selected_20261227_height_v3/`
and `work/height_extra_selected_20261227_v3/`.

The offline plan has no parent assembly blockers. The broader preflight
still requires explicit reviewed preservation. The coordinator froze all
765 files and paused at `awaiting_download` before making any requests.
No matching expanded acquisition was cached. The terrain and passage
checks above cover the pedestrian bridge omissions, four skipped building
passages, one grounded connector and the discrepancy in approach
interpolation found during this replay.

The separate **expansion** bridge test found a pre-existing support gap at
each of two approaches. Four bridges passed both directions. On each remaining
bridge one of 369 test rays missed the deck. One struck ground 1.525 m below
the roadway and the other missed all collision. The misses also reproduce
against the projected road collision triangles. Those two bridges remain
blocked for expansion verification. Keep the whole-car support check and
review any junction repair separately. The six skipped roads, incomplete
multipolygon, approximately 0.48 m² park gap and one crown restriction remain.

## Large reviewed scenes (after `b50a07f`)

The [large embedded scene profile](MAP_NATIVE_VALIDATION.md#large-embedded-scenes)
now covers generated visual batches up to 384 MiB. It checks the complete
array history, including superseded buffers. Native verification imports
one new large file per editor process and requires Godot readback of every
named mesh in each snapshot. [Reviewed expansion](MAP_EXPANSION.md) charges
each active placement separately and checks the portable profile again
after assembly. Ordinary files retain the 128 MiB limit and ordinary
reviewed scenes retain the 500,000-position limit.

**Regression.** All 996 Python tests across 127 modules passed with zero
skips. The test IDs matched discovery exactly, and the framework, verifier,
runtime, tests and selected parent were unchanged throughout the run.
`check-verification` passed on the selected package, both installed
expansions and the coordinator's installed export. The local summary is
`work/large_summary_20261227_final.json`.

**Synthetic expansion.** The [fixture](MAP_NATIVE_VALIDATION.md#large-embedded-scenes)
uses a 165,185,931-byte street-furniture scene in two locations, a
144,539,809-byte inactive revision and a building override. Initial and
reordered repeat builds preserved all 25 and 45 inherited assets, 14,641
and 22,801 overlapping terrain samples, the collision prefixes and the same
1,105,942 reviewed positions and 368,650 triangles. Each added one building
blockout and two road records. Both material audits passed. Regenerated
coverage agrees with each published report, with one unfinished building
then two. A separate build produced identical additions and preservation
records. Local evidence: `work/large_audit_v3_20261227_v3.json`.

Godot 4.6.3 passed 14 checks and 34 artifact checks per expansion, including
independent imports of both large files in both snapshots. The inherited
visual checks matched three instances, 19 then 28 meshes and one then two
building colliders. Both directions passed on a 25 m road drive and 35 m
drives across the east and west seams. The north side had no eligible
route. The two verified installs matched all 46 and 66 files respectively.
See `work/large_{first,repeat}_20261227_v3/verification.json`.

The five frozen camera pairs per expansion show the new terrain and road
tails. All four views shared by the first result and next baseline matched
byte for byte. With normal shadows, the largest mean change inside the
projected benches and building was 0.034 levels per pixel on a 0–255 scale
(largest RGB channel difference). Shadow depth was fitted to 24, 29 and
34 m as the map grew. In a separate diagnostic with shadows disabled,
all 1,028,710 sampled interior pixels matched in each expansion. Differences
remained at 546 boundary pixels of the first building view. This diagnostic
did not change the normal verification cameras or lighting.

The coordinator paused before acquisition, resumed with synthetic providers
and reused its completed cache and assembly. The verified export reproduced
the first build's ten captures, drives and preservation checks. A second
export reused the one native attempt. Both exports and the verified install
matched byte for byte. See `work/large_job_20261227_v3/summary.json`.

Verified installation rejected 20 altered or stale expansion receipts and
four for the selected package. These included omitted archives, incorrect
hashes or mesh counts, reordered or failed imports, missing logs or images,
retargeted cameras and changed instance counts. Separately, setting the
package limit one byte below each completed expansion stopped publication
in both cases. The source and cache hashes stayed unchanged.

**Selected package.** The 764 assets in `cities/reno_street_height_v3/city.json`
include three eligible large files: two archives and one active scene.
They contain 602,732,232 decoded bytes and 2,516,948 imported triangles.
The active scene contributes 1,084,082 triangles. The full 176-instance
reviewed inventory has 5,744,644 positions and 2,226,354 triangles. All
translated bounds with the 0.25 m margin fit inside the inherited ground.
The material audit retained 1,010 assignments. Recomputing coverage on
the selected parent reproduces every cell and feature ID. Current rules
also cite the frontage report and identify nine inherited enclosed roof
blockouts in the review text. The original report remains unchanged.

Godot 4.6.3 passed all ten checks on a cold copy of the selected package.
The bootstrap imported 479 glTF files. Three subsequent editor processes
each imported one more file. Godot confirmed all 30 named meshes across
those files. Peak process commit during the largest import was 4,375,089,152
bytes (4.07 GiB) on Windows, with one CPU core assigned to the verifier.
Integration, fixture support and both 25 m drives passed. Receipt-required
installation reproduced all 765 files, including the manifest, in an
isolated directory. The installed copy passed the same 17 artifact checks.
See `work/large_selected_20261227_v3/verification.json`.

The first isolated captures exposed a difference in the imported surface
textures. The snapshot now carries all 57 authored `.png.import` files.
Each resulting `.ctex` matches the corresponding local import byte for
byte. Earlier receipts predate the runtime and verifier changes and must
be replaced before verified handoff.

**Local cache comparison.** The local project still loads 177 active
glTF imports produced by Godot 4.5. Rendering both projects with 4.6.3
and frozen clocks left differences in all nine views: 843,306 pixels
in total, down from 21,860,664 before the texture fix. The native
preservation report matched the previous 1,581 meshes, 50 building
colliders and 176 reviewed instances. All three legacy lamp bases passed.

Across 1,761 surfaces, 1,367 full-detail array signatures matched directly.
For the other 394 surfaces, the 2,259,185 triangles matched exactly after
accounting for vertex and face order. This comparison retained winding,
multiplicity, positions, normals, tangents and UVs. All mesh bounds matched.
Godot's automatic level-of-detail data differed on 406 surfaces.
See `work/large_import_faces_20261227_v3/result.json` and
`work/large_compare_selected_20261227_v3/residuals.json`.

Fresh imports in separate projects reproduced both results. With 4.6.3
rendering the same nine cameras, a 4.5.1 import of the active scenes
matched all nine local PNGs byte for byte. A fresh 4.6.3 import at the
original package paths matched all nine isolated PNGs byte for byte.
Each also reproduced its corresponding mesh readback for all 177 scenes.
Keep the local cache intact and use the same importer for both sides of
future comparisons. See `work/large_engine_pair_20261227_v3/results.json`.

**Application at this revision.** `city_iterate plan` and `check-expansion` confirmed the
selected parent and framework. The reviewed job stopped at the
historical iteration check before source capture. No network request,
candidate or selection change occurred. `cities/reno_street_height_v3/city.json`
remains selected; no game reload is needed. The six skipped roads,
incomplete multipolygon, 0.48 m² park gap and one constrained tree crown
remain. See `work/large_plan_20261227_v3.json` and
`work/large_selected_attempt_20261227_v3.json`.

**Earlier diagnostics.** The assembly preflight reported the three
[historical compatibility issues](#historical-compatibility-issues)
individually. For the street-height build, an offline diagnostic reproduced
the predecessor manifest hash from the selected package alone. Six scene
references reverse through the height report. Reinstating the anatomy
report paths, preceding coverage and iteration references and original
Windows JSON formatting leaves 749 predecessor assets and 15 additions.
The result passed `city_iterate.reviewed_tree_layer_migration`. See
`work/large_iteration_history_20261227_v3.json`. The street-height
adapter described above now checks this lineage through repeated expansions.

**Earlier capacity estimate.** The selected parent uses 2,104,127,324 bytes including its
manifest. Its remaining allowance is 43,356,324 bytes. An in-memory estimate
for the current area alone is 51,694,880 bytes with indented JSON. This
includes the current map, base scene, available preservation records,
coverage JSON/SVG, profile, choices, pipeline and two material reports at
their current sizes. It exceeds the allowance by 8,338,556 bytes before
new geography, the acquisition cache, remaining evidence or manifest growth.
Compact JSON reduced this partial estimate to 31,262,798 bytes, leaving
12,093,526 bytes. It does not establish that a complete candidate fits.
The current base has 1,061 nodes and 3,196 accessors, beyond the ordinary
indexed format's 128 nodes and 2,048 accessors. See
`work/large_capacity_detail_20261227_v3.json` for the original measurements.

## Inherited natural planting (after `a9ba4e0`)

The [shared natural planting adapter](MAP_EXPANSION.md#inherited-natural-planting)
checks the revision archive through anatomy and optional street height
adjustment. It combines independent evidence from the scenery, parked
vehicle, planter and riverfront checks. It retains inferred placements
within the original mapped park or woodland and the reviewed bank. New
roads and buildings must clear their reservations. The checks preserve
the original revision files without rerunning the planting passes.
Four root outlines in the selected map extend fractionally past the
separately rounded whole-tree outlines. Later placement and expansion
now reserve a convex outline around all three recorded rings: the tree,
its canopy and its roots. All 22 trees and 64 bank clusters fit their
reservations. Their installed geometry and positions are unchanged.

The [embedded geometry reader](MAP_NATIVE_VALIDATION.md#large-embedded-scenes)
indexes the exporter's large glTF histories. This permits inspection of
appended meshes with up to 16 MiB of metadata and individually bounded
buffers. The native importer and installer still receive the original
files. A successful offline inspection alone cannot authorize import.
In a separate Windows Python process, holding all 12 large scene indexes
and reading their 110 meshes one at a time raised peak private commit by
about 77 MiB over the initial process. Peak working set reached 418 MiB
including mapped pages. This measures the reader only; full validation,
assembly and Godot import need separate memory measurements.

**Regression.** All 987 discovered Python tests across 126 modules passed
with zero skips. The 12 final batches used the same framework fingerprint,
and their test IDs matched discovery exactly. Earlier runs that overlapped
source edits are excluded. The local summary is
`work/natural_summary_20261227_final.json`.

**Synthetic expansion.** The initial build and a second expansion with
reversed source order kept identical planting records for a park tree,
a woodland tree, 12 roots, six bank clusters and one street tree. Each
retained 92 planting evidence files, 123,108 natural triangles and 469,489
reviewed position vertices across all six visual instances. The standalone
[fixture export](MAP_EXPANSION.md#inherited-natural-planting) reproduced
both planting inventories and identical `additions.gltf` bytes. New capture
timestamps changed the source cache hashes, expansion paths and resulting
mesh name prefixes. Each build added one building blockout and one road
record, retained every parent asset hash and kept the terrain overlap
and collision prefixes. Refreshed coverage shows one unfinished building,
then two. Both material audits passed.

Godot 4.6.3 passed isolated import, integration, inherited mesh, collision
and planting checks, 25 m road drives and 35 m east-boundary drives in
both directions. Each verification process used one CPU core following
intermittent Windows import crashes. There was no eligible drive across
the initial north boundary or the repeat's south and west boundaries.
Review covered 21 frozen camera pairs per expansion. In the five planting
close-ups, the initial differences were confined to distant terrain and
road surfaces. No pixels changed within the projected triangles of the
sampled trees, grass, shrub or stones. All five repeat close-ups matched
across the entire frame. The 20 cameras shared between the first result
and the next baseline also matched exactly.

Both receipt-required installs preserved every byte (165 and 185 assets,
plus their manifests). Rechecking the two installed packages against
their exact parents validated all 57 artifacts in each receipt:
`work/natural_preservation_{first,repeat}_native_20261227_v2/verification.json`.
Installation rejected both superseded receipts, a missing image, a
retargeted camera, a missing root contact and changed bank material counts.

**Selected map.** `cities/reno_street_height_v3/city.json` remains
selected. No reload is needed.

The map has 22 trees across two mapped park sources, 145 park roots,
64 bank clusters (25 stone, 22 shrub and 17 grass) and 19 wind-controlled
street trees. The shared history includes 297 pinned
files and 1,525,046 installed natural triangles. Revision 5 reported
203,212 triangles. The measured 209,188 include 5,976 retained grass and
flower triangles. The current budget counts all of them. Earlier clearance
and support limits remain recorded, including one tree whose requested
crown size crossed a mapped boundary.

On the existing local imports, Godot matched 1,581 inherited meshes,
50 building colliders, 176 reviewed instances and 59 wind-controlled
surfaces. Both static planting batches passed all anchor and root-tip
contact checks. Integration and both directions of the 25 m road drive
passed. After one timeout during concurrent work, a separate rerun
reproduced the native measurements and all five frozen views exactly.
The material audit retained 1,010 assignments with no outstanding material
review. These checks cover only the selected parent. No expanded Reno
candidate was built or selected. Six historical road skips, one incomplete
multipolygon and approximately 0.48 m² of uncovered park tessellation remain.

### Historical compatibility issues

The original plan (`work/selected_natural_plan_20261227_v3.json`)
recognized all 11 `natural_*` fields and stopped at the former file and
vertex limits. The following three issues were subsequently addressed
by the reviewed publication adapters above:

* `map_iteration_preservation` originally rejected the historical street-height
  build. Its source hash matches the height report and its map hash
  still matches the active map. Retain the framework inventory and
  require fresh review of any expansion.
* `map_finish_preservation` originally rejected the `landscape` profile. The
  archived and active water footprints both reproduce the exact 256 × 256
  shoreline image and bounds. Preserve the water shader, animation clock
  and historical backdrop setting locally. This profile predates the
  explicit `backdrop` field.
* One building override has `front_edge_world` and `collision_policy`
  fields outside the original reviewed descriptor allowlist. Its original approval
  refers to a map from before traffic enrichment. In a diagnostic copy
  of the archived flat map, omitting only `traffic_controls` and the
  65 roads' `traffic` fields reproduced that hash using the original
  Windows JSON formatting. The installed replacement scene and preview
  hashes also match the approval. Preserve the enriched roads and verify
  the historical collision, camera and terrain bindings independently.

## Inherited planter vegetation (after `4db5e19`)

Reviewed expansion can preserve an archived batch of replacement planters
and street wells. The [vegetation adapter](MAP_EXPANSION.md#inherited-planter-vegetation)
checks original placements, terrain copies, exported sidewalk and soil
support, material assignments and the installed wind controllers. Later
placements reserve the full moving canopy. Native verification rechecks
new paving and buildings against all inherited reservations, including
when an edited candidate still has the original collision prefix.

The focused Python regression passed 226 tests across 27 modules with
no skips. Tests include a missing paving triangle under one base,
duplicate visual owners, exceeded budgets and altered revision evidence.
The initial and reordered synthetic expansions each retained two planter
trees, three street wells and one bench. The five trees have 3,772
triangles and 19 wind-driven surfaces. Both builds preserved all parent
asset hashes and the road and ground collision prefixes. The material
coverage stage found no roles needing review. New buildings remain
blockouts.

Godot 4.6.3 passed isolated import, integration, inherited visual and
collision checks, ordinary driving and 35 m east-boundary drives in both
directions. Each native run used one CPU core because of previous
intermittent Windows import crashes. The initial north boundary and the
repeat's south and west boundaries had no eligible seam route.
Both sets of 13 matched views were reviewed.
The five tree close-ups per expansion showed unchanged trees, bases and
paving. Differences were confined to the distant horizon in three initial
and two repeat close-ups. Both receipts passed freshness checks
(`work/vegetation_preservation_native_20261227_v2/verification.json` and
`work/vegetation_preservation_repeat_native_20261227_v2/verification.json`).
Receipt-required installs into an isolated folder preserved every file
in both packages. Installation rejected a missing camera, a rehashed
camera change and a rehashed wind record that assigned motion to bark.

The selected Reno package has 16 street wells, two former pedestrian
planters and one city-finish planter. The audit traced 13 revision-11
trees and six revision-12 height caps through 258 evidence files. The
height caps kept the root vertices and horizontal leaf positions. The
installed batch has 381,200 triangles, including the permanent bases.
Loading the selected map twice in Godot confirmed 19 controllers, 59
wind-driven surfaces and unchanged collision. Five frozen views repeated
exactly. Integration and both 25 m road drives passed on the existing
imports. These are checks of the selected parent only.

The checked offline plan (`work/selected_vegetation_plan_20261227_v2.json`)
cleared `vegetation` in the reviewed assembly preflight. At that point,
11 unsupported contracts still blocked Reno expansion. No candidate was
built or selected. The six skipped roads, incomplete multipolygon warning
and roughly 0.48 m² gap in the archived park surface remain unresolved.

## Inherited reviewed scenery slice (after `7060c13`)

Reviewed expansion retains the mapped selections approved in the original
scenery review, using its exact plan and source snapshot. It verifies the
rendered ground roles, registered finishes, and their current terrain
support. Later occupancy-owned scenery revisions must still match the
archived indexed ground geometry. The approved areas remain reserved, and
the report records any inherited uncovered area from terrain tessellation.
Native verification compares the styled ground meshes and requires matched
views. This preserves the installed ground without regenerating it or
granting fresh approval. Revised trees and their controllers remain separate.

The Reno inventory verified 25 mapped selections and 4,956 installed
ground and stripe triangles. About 0.48 m² of a selected park area was
already uncovered by the archived terrain tessellation; the installed
mesh is identical there, and the reviewed reservation remains intact.
The checked offline preflight (`work/selected_scenery_plan_20261215_v1.json`)
cleared `scenery`, leaving 12 unsupported contracts. No Reno expansion
was built or selected.

The focused regression passed 46 tests with no skips. The synthetic
batch carries approved parking, grass and woodland through initial and
reordered expansion while leaving an unapproved mapped area alone.
Tests reject a changed archived selection, raised ground support and
added geometry over a retained parcel.

Both native builds retained the three selected areas and their 46 ground
and stripe triangles through import, integration, collision checks, driving,
and east-seam drives in both directions. Other expanded sides had no
eligible mapped seam route. The retained ground matched in all frozen
views; initial differences were in the distant background, and the repeat
pairs were pixel-identical. Both receipts passed freshness checks
(`work/scenery_preservation_native_20261215_v1/verification.json` and
`work/scenery_preservation_repeat_native_20261215_v1/verification.json`).

## Inherited occupancy slice (after `3fd6680`)

Reviewed expansion retains visual-only parked cars in their mapped,
approved parking lots. The contract verifies the shared static car
hierarchy against its archived export and terrain migration, both emitted
stripes per stall, complete vehicle envelopes and four contact witnesses
per car. It retains the registered materials and reserves the individual
stalls. Native verification checks the visible material surfaces, absence
of vehicle collision, and matched parking views.

Occupancy tree records are tied to their current scenery owner and its
recorded revisions. The original occupancy-owned scenery batch is only
accepted when its terrain export still matches. Later scenery has a
separate preservation contract; large native resources remain a separate
limit. The current Reno parent has three archived assets above the native
individual file cap, including a 389 MB installed scenery glTF. These need
tested resource support before a complete native Reno expansion is possible.

The focused regression passed 68 tests, including initial and reordered
expansion, rejection of missing stripes and lost tire contact, and rejection
of unrelated resources that try to use the parked-car root marker. The
synthetic native package uses three cars from the shared Godot exporter.

Both native builds retained those three cars (5,814 triangles) through
import, integration, styled vehicle and collision checks, driving, and
east-seam drives in both directions. The other expanded sides had no
eligible mapped seam route. The frozen parking views matched at the
vehicles and stripes. Initial image differences were in the distant
background; the repeat pairs were pixel-identical. Both receipts passed
freshness checks (`work/occupancy_preservation_native_20261215_v3/verification.json`
and `work/occupancy_preservation_repeat_native_20261215_v3/verification.json`).

Reno's checked offline preflight (`work/selected_occupancy_plan_20261215_v2.json`)
cleared `occupancy`, leaving 13 unsupported contracts. It verified five
parked vehicles, 20 tire-contact witnesses and 9,796 installed vehicle
triangles, and matched 22 tree records to the scenery owner. No Reno
expansion was built or selected.

The scenery follow-up audit matched all six non-tree mesh roles
(parking, stripes, park, grass, woodland and plaza) byte-for-byte at the
indexed-position level across the terrain-migrated and installed scenes.
The 25 reviewed selections all retain mapped source IDs. The next contract
can verify those selections and their rendered ground treatments without
assuming the changed tree meshes are also unchanged.

## Inherited street-life slice (after `048f2c2`)

Reviewed expansion retains the original street-life pass and bounded
display extensions. It checks each display against its archived host and
the shared window-pane recipe, and checks every wear triangle against its
reported footprint, mesh role, and the active flat asphalt below it.
The terrain archive binds the static display aliases and any archived
conformance applied to street-wear meshes. Protected road placements
remain reserved. Godot checks visible hosts and styled imported triangles
and captures matching storefront and road views. The expansion creates
no storefronts, street treatments, interiors, utilities or collision.

The focused regression passed 41 tests with no skips. It includes an
original storefront pass and an appended display batch through initial
and reordered expansion, plus rejection of changed panes, moved hosts,
raised asphalt and new geometry over inherited street treatments.

The synthetic fixture carries eight displays on two hosts and 23 street
treatments, totaling 4,278 triangles. The initial native run passed
import, integration, collision, driving, and east-seam driving in both
directions. Its matched views retained both storefronts and the street
cover; the verifier rejected missing styled mesh evidence.

The reordered build passed the same Godot gates. It matched the
storefront and street-cover views; two pairs were pixel-identical and
the other differed only along a narrow strip. Both receipts passed
freshness checks (`work/street_life_preservation_native_20261215_v1/verification.json`
and `work/street_life_preservation_repeat_native_20261215_v2/verification.json`).
Only the east boundary had an eligible mapped seam route in either build.

The checked Reno preflight (`work/selected_street_life_plan_20261215_v1.json`)
cleared `street_life`, leaving 14 unsupported contracts. It verified 25
displays, 68 street treatments, and 8,224 triangles across 36 active
layers. No Reno expansion was built or selected.

The next occupancy audit found five unchanged vehicle records. The
historical car layer is an archived GLB; the active layer is its terrain
export, with one `ParkedCars` root, 16 mesh children, and no animation.
The generic preservation scanner currently requires flat nodes, so this
hierarchy needs explicitly bounded support. It is distinct from the former
occupancy scenery layer, whose active geometry now belongs to a later
tree-anatomy revision. The parked cars still need a dedicated model,
stall, support, and native visibility check before occupancy can clear.

## Inherited riverfront slice (after `39e26b2`)

The reviewed expansion path retains archived riverfront approaches,
meadow geometry and landscaping. It bounds the original and revised
scene lineage, checks every cluster seed and the installed triangles
against the recorded envelopes, and checks the earth mounts against
the active exported terrain. The recorded planting and meadow envelopes
and approach paving remain reserved. Native verification compares
inherited render and collision state and requires matched bank views.
Seating and unidentified revisions remain review-required.

Reno's checked offline preflight (`work/selected_riverfront_plan_20261215_v2.json`)
cleared `riverfront`, leaving 15
unsupported contracts. It verified three paved approaches and 64
clusters across 66,026 installed landscaping triangles. No Reno
expansion was built or selected.

The synthetic batch retained six clusters (1,288 triangles) and one
paved approach through initial and reordered expansion. Tests reject
changed scene lineage, displaced or unsupported mounts, and added
geometry over the retained bank footprints. The native receipt checker
rejects missing matched bank captures.

Both builds passed Godot import, integration, inherited mesh and collision
checks, driving and east-seam drives in both directions. The other expanded
sides had no eligible mapped drive route. The three frozen-clock views
match at the retained bank; on the initial run differences are confined
to the distant background, and the repeat pairs are pixel-identical.
Both native receipts passed freshness checks
(`work/riverfront_preservation_native_20261215_v2/verification.json` and
`work/riverfront_preservation_repeat_native_20261215_v2/verification.json`).

The next street-life audit found 25 displays on seven buildings and 68
street treatments (dirt, drains, covers and patches). All 36 installed
street-life layers use their canonical terrain aliases. Sixteen displays
have the original recessed-pane records; nine carry the later fixed-anchor
and support records. Both display/window bindings and the street treatments'
active support and materials still need independent checks.

## Inherited pedestrian slice (after `a3e9c99`)

The reviewed expansion path binds the original pedestrian plan to archived
building entrances, flat road sections and exported paving. It checks full
flat sidewalk coverage and exact visual driveway triangles, reserves the
route footprints, and retains the original disposition of the planter batch.
Native verification compares the inherited scene and collision and captures
both packages from the same approach cameras. Expansion adds no approach,
planter, collision or access claim.

The synthetic batch contains a sidewalk approach and a driveway on
opposite sides of the street. Both survive initial and reordered expansion.
Tests reject moved hosts, missing sidewalk support, altered ramp heights,
rehash-only report edits, reinstated planters and overlap by new geometry.
The native receipt checker rejects missing approach captures.

Both builds passed Godot import, integration, inherited mesh and
collision checks, driving, and east-seam drives in both directions.
The other expanded sides had no eligible mapped drive route. All four
matched, frozen-clock approach pairs were reviewed and are pixel-identical.
Both native receipts passed freshness checks
(`work/pedestrian_preservation_native_20261215_v3/verification.json` and
`work/pedestrian_preservation_repeat_native_20261215_v3/verification.json`).

Reno's checked offline preflight (`work/selected_pedestrian_plan_20261215_v3.json`)
cleared `pedestrian`, leaving 16
unsupported contracts. It retained one walkway and one visual-only
driveway, with the original planters archived. No Reno candidate was built
or selected. For the next slice, the original, natural planting and natural
bulk versions of the riverfront report each describe 64 clusters. The
archived landscape was revised through natural props, branching, planting
and bulk. The active planting report points directly to the bulk output,
while the bulk report still names its intermediate planting input. Verify
that lineage alongside the independently retained street paving. All 64
cluster seeds still match the original report, their stable IDs match the
planting records, and their reported footprints fit the bank and meadow
masks. The installed envelopes and support still need to be checked.

## Inherited intersections slice (after `8ead8c2`)

Reviewed expansion retains the bounded historical intersection batch.
It checks the original plan, recorded road approaches and control-node
associations, archived markings, current paved landings and fixture mounts,
and active materials. The shared reviewed inventory permits only the
signal-axis fields proved by the batch and protects the existing crossing
footprints from added geometry. Godot compares inherited meshes and
collision, checks actual lens emission through both signal phases, and
captures the before/after views at the same frozen time. Existing traffic
facts keep their separate source archive; added junctions receive no
controls or new traffic rules.

The synthetic fixture retains four crossings and four signals on both axes
through an initial expansion and a reordered repeat. Both builds add a
building and extend a mapped road. Regressions reject changed road evidence,
missing markings, raised mounts, altered axes and new geometry over a
crossing. Native verification rejects changed phase evidence and missing
matched-camera artifacts.

Godot passed import, integration, inherited visuals and collision, driving
and east-seam driving in both directions for both builds. The other expanded
sides had no eligible mapped seam route. The fixed-clock junction matched
in both close-up pairs; the initial pair differs in the distant background,
and the repeat pair is pixel-identical. Both receipts passed freshness checks
(`work/intersection_preservation_native_20261215_v6/verification.json`
and `work/intersection_preservation_repeat_native_20261215_v7/verification.json`).

Reno's checked offline preflight (`work/selected_intersections_plan_20261215_v2.json`)
cleared `intersections`, leaving 17 unsupported contracts. The audit verified
three junction treatments, eight crossings, eight signals, one stop sign
and 4,708 fixture triangles. No Reno expansion was built. The existing
selection needs no reload. The remaining pedestrian and riverfront reports
both feed inherited street paving; the riverfront report also owns active
landscaping that was revised by later tree work. The pre-terrain manifest
already uses the riverfront street export and no longer instances the
historical pedestrian planter scene. A pedestrian adapter must verify that
handoff and preserve the inactive planter evidence without reinstalling it.
The walking connection is fully covered by the active sidewalk, and the
driveway mesh retains identical indexed positions across the pedestrian,
riverfront and active street exports. The driveway remains visual-only.
Riverfront landscaping needs its own later-revision check: the current
report changes the cluster list, and the active scene is not a byte alias
of the terrain migration export.

## Inherited bicycle racks slice (after `8c8eef4`)

The reviewed expansion adapter retains the original `furniture_extension`
batch. It verifies each recorded road slot, shared kit mesh, applied metal
material, and static terrain alias. It checks the four mounting feet for
contact with the active flat pavement, separately from full pavement
coverage and reservation of the bicycle envelope. The broader envelope
remains protected even where the metal rack itself has no mesh. Native
verification checks the imported feet and materials and requires matched
close-ups. No new racks, bicycles, collision or access claims are added.

The synthetic batch retained seven racks, 840 triangles and 28 mounting feet
through initial and reordered repeat expansion. Godot passed import,
integration, inherited collision, sidewalk support, driving and applicable
seam checks. Four matched close-up pairs were reviewed for each run. Receipts
missing a close-up, rack mesh or foot count were refused. Both native
receipts are current (`work/rack_preservation_native_20261215_v1/verification.json`
and `work/rack_preservation_repeat_native_20261215_v1/verification.json`).
`cities/rack_preservation_preview_20261215_v1` is installed and unselected.
The focused regression passed 98 tests with zero skips, and another 24
producer, paving, terrain and fixture tests passed.

The offline Reno preflight (`work/selected_bicycle_racks_plan_20261215_v1.json`)
cleared `furniture_extension`. Both racks (240 triangles) have supported
mounting feet and covered bicycle envelopes. Eighteen contracts still block
expansion. No Reno expansion was built; the same map remains selected and
needs no reload.

The intersection audit found three historical junction treatments, eight
crossings, eight signals and one stop sign. The eight signal scenes have
byte-identical active terrain copies. The broader intersection contract
still needs to bind the signal controllers, crossing evidence and inherited
paving revisions.

## Inherited unlit fixtures slice (after `23a82d0`)

Reviewed expansion retains an initial `lamp_props` batch by verifying street
slots on whole exported sidewalk bases and detached wall fixtures against
the installed low-rise shell and opening catalog. The kit mesh, material
assignments, transforms and envelopes are retained. Legacy support is
checked against the active pavement without rewriting the report or granting
continuation state. Native verification checks the actual imported material
surfaces and street-base support and confirms no lights or collision are
added. Appended fixture batches remain a separate lineage contract.

The synthetic fixture carried nine lamps (624 triangles), including seven
legacy street bases and two wall mounts, through initial and reordered repeat
expansion. Import, integration, sidewalk support, inherited collision,
driving and applicable seam checks passed. Both close-up sets and supplemental
whole-street-lamp captures were reviewed. Receipts missing a close-up, a
material surface, or legacy street-base evidence were rejected.
`work/lamp_preservation_native_20261215_v1/verification.json` and
`work/lamp_preservation_repeat_native_20261215_v1/verification.json` passed
freshness checks. `cities/lamp_preservation_preview_20261215_v1` was installed
and remains unselected.

The focused regression passed 96 tests with zero skips across the main run
and sidewalk rerun. The sidewalk regression now checks the dedicated lamp
blocker for a malformed report. Another 49 distinct producer, support,
rendering and iteration tests passed.

Reno's offline preflight (`work/selected_lamp_preservation_plan_20261215_v1.json`)
cleared `lamp_props` after checking three street lamps, four wall lamps
and 564 triangles. Nineteen blockers remain. No Reno expansion was built,
and the current selection needs no reload. The next bounded candidate is
`furniture_extension`: both archived rack meshes have byte-identical active
terrain copies at their original transforms. One full historical footprint
fits within the generic paving-support check; the other crosses 133 triangles
and exceeds that check's budget. A rack adapter needs to distinguish the
physical feet from the reserved bicycle envelope and verify both roles.

## Inherited designed frontage slice (after `ffe0f4b`)

Reviewed expansion retains the complete designed-shell frontage overlay and
its host shells. The adapter checks the original map, street-facing openings,
obstacle checks, baked mesh and applied material assignments. The overlay is
verified in memory against the shared producer; the assets and collision
are carried forward. Repeat expansion uses the same inherited source frame.
Terrain-era copies need a matching archived descriptor and identical bytes.
Blockout frontage and terrain-deformed frontage remain separate contracts.
The shared static terrain alias check is also used by lettering.

The synthetic fixture retained two storefronts and 3,024 overlay triangles
through initial and reordered repeat expansion. Godot verified all eight
material surfaces and passed import, inherited collision, integration, route,
bridge and applicable seam drives. Both frozen-clock close-up pairs were
reviewed for each run. Receipts missing a close-up or a material surface
were refused. `work/frontage_native_20261215_v1/verification.json` and
`work/frontage_repeat_native_20261215_v1/verification.json` passed freshness
checks. `cities/frontage_preview_20261215_v1` is installed and unselected.
The focused regression passed 90 tests with zero skips, and another 66
distinct producer, pipeline, design and template tests passed.

Reno's offline preflight (`work/selected_frontage_plan_20261215_v1.json`)
verified five host shells, the 15,444-triangle overlay and 14 active
material assignments, clearing `frontage` and leaving 20 blockers. A moved
terrain-layer descriptor and a mismatched alias digest were both refused in
read-only checks. No Reno expansion was built; the existing selection needs
no reload.

The remaining `lamp_props` report has seven active unlit fixtures: three
street lamps on exported sidewalk support and four wall fixtures on verified
low-rise shells. Those are distinct support checks for a follow-up adapter.

## Inherited lettering slice (after `c87c8a1`)

Reviewed expansion preserves a complete lettering-only pass and its associated
static wayfinding and building-detail batches. The producer computes reference
edits in memory from the original reports, meshes, host data, and bundled
font. Both the lettering and the rest of each glTF must match the archived
output. Terrain-era aliases are accepted only when the migration archive
proves their descriptor and they are byte-identical to the typography output.
The active clean material coverage is preserved, with no collision or
new-area lettering changes. The separate intersection contract stays
blocked even when its stop lettering passes this audit.

The synthetic fixture retained two lettering meshes (2,188 triangles), an
entrance kit and a wall marker through initial and reordered repeat expansion.
Godot passed import, integration, inherited collision, driving, bridge and
applicable seam checks. Both matched close-up sets were reviewed; removing a
close-up or a native lettering entry invalidated the receipt. The two current
receipts are `work/typography_native_20261215_v1/verification.json` and
`work/typography_repeat_native_20261215_v1/verification.json`. The verified
`cities/typography_preview_20261215_v1` package remains unselected.
The focused regression passed 82 tests with zero skips, and 36 additional
wayfinding, intersection, building-detail, design and rendering tests passed.

The offline Reno preflight (`work/selected_typography_plan_20261215_v1.json`)
verified six active lettering assets (19,212 lettering triangles) and
cleared `typography`, `wayfinding`, and `building_details`, leaving 21
finish/controller blockers. No Reno expansion was built. The selected
`cities/reno_street_height_v3/city.json` remains unchanged and needs no reload.

The next bounded static batch is `frontage`: Reno still has a byte-identical
active terrain copy of the original batch (five host buildings, 15,444
triangles). The five hosts retain their original shell paths and translations.

## Inherited urban aprons slice (after `d661078`)

The reviewed expansion path retains one complete `urban_surfaces` batch.
It verifies the active concrete mesh and material, source building, reported
footprint and placement on the inherited ground. A clipped triangle-plane
comparison checks the original surface offset across interior ground seams.
The original report, geometry, material coverage and collision are retained;
no aprons are placed in added geography. Multiple producer batches remain a
review item.

The synthetic batch carried two aprons (652 triangles) through initial and
reordered repeat expansion. The unsupported and added buildings received no
aprons. Godot verified the retained aprons, three and then four building
colliders, and passed import, integration, ordinary driving, bridge and seam
checks. Both matched frozen-clock close-up sets were reviewed. Receipts
missing a close-up or an apron entry were refused. Both native receipts
passed freshness checks (`work/urban_aprons_native_20261215_v1/verification.json`
and `work/urban_aprons_repeat_native_20261215_v1/verification.json`);
`cities/urban_aprons_preview_20261215_v1` was installed and stays unselected.
The focused regression passed 77 tests with zero skips. Another 33 distinct
support, rendering and detail tests passed.

The checked, offline Reno preflight
(`work/selected_urban_aprons_plan_20261215_v1.json`) cleared `urban_surfaces`
after verifying 35 active aprons and 24,107 triangles. There are 24 remaining
finish/controller blockers. No Reno expansion was built; the selection is
still `cities/reno_street_height_v3/city.json`, with no reload needed.

The older `building_details` batch remains blocked. Its original scene is
archived; the lettering pass replaced it and the active terrain-era copy
matches the lettering output byte-for-byte on the selected map. The five
other lettering outputs also have one byte-identical active copy each, and
all six lettering surfaces are intentionally clean in active coverage.
A follow-up adapter needs to prove that lineage as well as distinguish the
lettering changes from the protected panels, entrances and roof details.

## Inherited window shades slice (after `be24429`)

Reviewed expansion retains static window panels and rails on their verified
regularized host shells. It checks each archived batch against its source
design, rigid support, layer descriptor, installed mesh and original material
coverage, then checks the current material coverage independently. Native
verification checks every retained shade material surface and up to four
matched close-ups. No shades are added in new geography, and previous reports
carry no visual approval into an expansion. The broader `building_details`
batch remains a separate unsupported contract.

The synthetic fixture carried two producer batches (672 triangles across two
buildings) through initial and reordered repeat expansion. An unsupported
civic shell remained unshaded, as did the new building. Godot verified 33
and then 41 inherited meshes, three and then four building colliders, and
the native panel and rail material surfaces. Import, integration, driving,
bridge and applicable seam checks passed. Both frozen-clock close-up pairs
were reviewed for each run. Receipts missing a close-up or the rail evidence
were refused; both original receipts are current:
`work/window_shades_native_20261215_v1/verification.json` and
`work/window_shades_repeat_native_20261215_v1/verification.json`.
The receipt-checked `cities/window_shades_preview_20261215_v1` is unselected.

The focused regression passed **100 tests, zero skipped**
(`work/window_shades_preservation_tests_20261215_v1/summary.json`), including
missing history, a shifted layer and rehashed mesh or material evidence.
Another 39 building, design and passage tests passed.

The selected-map audit (`work/selected_window_shades_audit_20261215_v1.json`)
verified 19 active layers totaling 3,624 triangles. The checked offline
preflight (`work/selected_window_shades_plan_20261215_v1.json`) cleared
`window_shades`, leaving 25 finish/controller blockers. No Reno expansion
candidate was built; `cities/reno_street_height_v3/city.json` remains
selected and no reload is needed.

## Inherited façade relief slice (after `6e79bc1`)

Reviewed expansion now retains static shared low-rise trim when the original
report accounts for the whole batch. It binds each sill, lintel and trim
layer to its current source building, shell, rigid transform and material
assignment. The shared recipe computes reference geometry in memory for
comparison; inherited trim is copied unchanged, and no new buildings receive
trim. The historical material coverage is retained and the active assignment
is checked independently. Native verification checks the installed trim
triangle counts and requires matched close-ups of the bounded camera set.
Window shades are a separate producer and remain outside this contract.

The constrained synthetic fixture carried two 1,584-triangle trim layers
through initial and reordered repeat expansion, with no trim on the added
building. Godot matched both close-up pairs and verified the active trim,
44 and then 52 inherited meshes, and three and then four building colliders.
Import, integration, ordinary driving, both bridges and the east/west seam
drives passed. Both receipts are current:
`work/facade_relief_native_20261215_v2/verification.json` and
`work/facade_relief_repeat_native_20261215_v2/verification.json`. Receipts
missing a close-up or one building's trim evidence were refused.
`cities/facade_relief_preview_20261215_v2` passed receipt-checked installation
and remains unselected.

The focused regression passed **81 tests, zero skipped**
(`work/facade_relief_preservation_tests_20261215_v2/summary.json`), including
rehashed or incomplete trim evidence and a moved transform. Another 55
template, layout and design tests passed without skips.

The selected-map audit (`work/selected_facade_relief_audit_20261215_v2.json`)
verified both active trim layers, 840 triangles each. The network-free
preflight (`work/selected_facade_relief_plan_20261215_v2.json`) cleared
`facade_relief`; 26 finish/controller blockers remain. No Reno candidate was
built. `cities/reno_street_height_v3/city.json` remains selected; no reload
is needed.

## Historical no-op ground finish slice (after `167f92c`)

Reviewed expansion retains a ground-finish archive with zero surface changes
and no paving pass. The archived input and output material coverage must
match apart from the producer's source-manifest digest, rebase marker, and
recomputed counts. New no-op reports pin the input coverage hash. A legacy
report must have a unique matching content-addressed standalone coverage
audit; it does not reconstruct the unavailable source manifest. The active
coverage continues independently, so later material choices still win.
Passes that changed materials or lack the comparison evidence remain
blocked. The separately verified V2 paving producer still owns its report.

The synthetic archive and a distinct later asphalt material survived initial
and reordered repeat expansion. Both passed Godot import, inherited rendering,
collision and integration checks, ordinary driving, both bridges, east/west
seam drives, and matched frozen-clock captures. Fresh receipts are in
`work/noop_ground_finish_native_20261215_v2/verification.json` and
`work/noop_ground_finish_repeat_native_20261215_v2/verification.json`.
The receipt-checked `cities/noop_ground_finish_preview_20261215_v2` remains
unselected. Synthetic rehashed evidence was refused; a real producer run
that changed three materials was also refused. A separate synthetic build
retained both the no-op archive and active paving continuation. A rehashed
candidate changing the later material and a receipt omitting the inherited
render check were refused. The focused regression passed **96 tests, zero
skipped** (`work/noop_ground_finish_tests_20261215_v2/summary.json`).

Reno's checked read-only plan
(`work/selected_noop_ground_finish_plan_20261215_v2.json`) clears
`ground_finish`, leaving 27 unrelated finish/controller blockers. The archive
audit (`work/selected_noop_ground_finish_audit_20261215_v2.json`) matched
1,010 material assignments and 1,122 coverage rows across 177 archived
scenes. Current material coverage remains `natural_street_height/coverage.json`.
No Reno candidate was built; `cities/reno_street_height_v3/city.json` remains
selected and needs no reload.

## Legacy paving UV slice (after `be7d755`)

Reviewed expansion now retains a bounded V2 surface-preserving ground-finish
repair. One untranslated replacement must own `mapped_roads`; its asphalt
must match the hidden base mesh and original road collider. The checker
validates the original piecewise sidewalk surface, road charts, chart region
UVs and active concrete `road_uv` selector. New finishes pin their input
files directly. For the legacy migration format, the hashed terrain baseline
and relocation rule recover the original street without rerunning any repair.

New road blockout can join inherited asphalt using the existing road geometry.
The preservation gate reserves the actual asphalt and roadside footprints
instead of rejecting every road that passes through their bounding rectangle.
It still rejects coverage overlap or loss of clearance to inherited roadside
geometry. The added road mesh uses the same world-coordinate asphalt shader
and pinned material selection, avoiding the color break observed when the
extension used the default road material. This does not extend sidewalks or
reapply general ground finish or landscape presentation.

The two-chart synthetic batch and the reordered repeat passed Godot import,
integration, ordinary driving, both inherited bridges in both directions,
and both directions on the east and west seams. Native checks matched all
eight UV witnesses and confirmed one active sidewalk shader plus the shared
asphalt shader on the added road mesh. They retained 14 then 16 inherited
meshes, the building collider, and the inherited ground and road collision
faces. The frozen-clock close-up showed no gap or color break at the reviewed
asphalt join; an earlier blockout road-edge irregularity elsewhere was
unchanged. Both receipts are current:
`work/paving_preservation_native_20261215_v2/verification.json` and
`work/paving_preservation_repeat_native_20261215_v2/verification.json`.
A rehashed receipt lacking matched-asphalt evidence and a rehashed candidate
with a different continuation material were refused.
`cities/paving_preservation_preview_20261215_v2` passed receipt-required
installation and remains unselected.

The focused regression passed **106 tests, zero skipped**
(`work/paving_preservation_tests_20261215_v2/summary.json`). Another 36 layout,
river-layout and terrain-shading tests passed. The tracked demo passed native
integration, and a combined synthetic build preserved all three legacy
rendering repairs in the same package.

Reno's audit (`work/selected_paving_preservation_audit_20261215_v3.json`)
matched 13 road-chart owners and the active replacement, including the
53,796 sidewalk triangles and eight UV witnesses. Four legacy apron-edge
faces use the adjoining chart frame within the bounded verification fringe
(0.00562 m²); their original mesh and UVs are retained unchanged. The
network-free preflight (`work/selected_paving_preservation_plan_20261215_v3.json`)
no longer reports a rendering-repair blocker. All 28 other finish/controller
fields, including the later broad ground finish, still block assembly.
`cities/reno_street_height_v3/city.json` remains selected; no reload is needed.

## Legacy terrain surface refinement slice (after `127e04f`)

Reviewed expansion now binds the refined mesh, ground triangle collision and
fine support grid to the original hashed map, scene, support and repair report.
The archived normal repair must identify the input scene and stays historical.
The active scene keeps the refined mesh and material arrays; its inherited
ground collision and fine-grid overlap stay exact. Refined terrain preserves
the active height range from actual assembled ground faces. Legacy refinements
without the archived normal-pass input need a separately pinned source-scene
contract.

On constrained maps, the original support grid defines the tessellation planes
for inherited bridge collision replay. Lifts use the active fine grid, and
all inherited bridge collision faces still have to replay exactly. Subdividing
the old decks with the fine grid changed their collision triangle topology even
where elevations were identical. The coarse grid is not used for new land or
installed as the active support. Repeat expansion reserves the authored and
native-precision footprints of refined constrained terrain, including old
join fringes, under the existing land/water coverage and rounding budgets.

The synthetic fixture uses the actual normal and refinement producers on two
ground meshes, going from 12 m to 4 m support. Godot import, integration and
native preservation passed for 13 inherited meshes, one building collider and
6,965 ground and 2,022 road faces. Ordinary driving, both inherited bridges in
both directions, and the east and west seams passed. Matched frozen-clock
views retain the inherited refined surface and show the additional terrain.
`work/refined_terrain_native_20261215_v2/verification.json` passed freshness
and receipt-required installation; a rehashed receipt that undercounted the
refined ground collision failed. `cities/refined_terrain_preview_20261215_v2`
remains unselected.

Reordered repeat expansion also passed the native gates and matched captures
with 15 inherited meshes, 12,557 ground faces, and 3,793 road faces. Its fresh
receipt is `work/refined_terrain_repeat_native_20261215_v1/verification.json`.
Rehashed package changes to the inherited fine support, ground collision, and
historical approval claim were rejected. The focused expansion, repair and
coverage regression passed **105 tests, zero skipped**
(`work/refined_terrain_tests_20261215_v2/summary.json`). Another 18 support
and elevation tests (`work/refined_terrain_support_tests_20261215_v2/summary.json`)
and 32 map-layout and river-layout tests passed, also with no skips.

The network-free Reno audit
(`work/selected_refined_terrain_audit_20261215_v1.json`) binds all 81,791
refined triangles and the original evidence. The checked preflight
(`work/selected_refined_terrain_plan_20261215_v2.json`) now lists only
`paving_uv` under rendering repairs. Paving still requires the street
override, `road_uv` presentation and collision binding. The 28 unrelated
finish/controller fields remain unsupported. No Reno candidate was built;
`cities/reno_street_height_v3/city.json` remains selected and needs no reload.

## Legacy terrain normal repair slice (after `e7ae758`)

`--preserve-reviewed` accepts a legacy `terrain_normals` report when its hashed
source and repaired glTFs differ only by appended ground normal accessors, and
the repaired scene is still active in the base scene. Expansion keeps that
scene prefix, inherited materials, support overlap, collision and original
hashed files. The historical radius and source manifest digest are provenance;
the legacy report does not pin a support grid or include an approval receipt.
The repair is not replayed. Fresh native evidence must cover all repaired mesh
surfaces and both inherited ground and road collision bodies.

Synthetic expansion retained two repaired ground meshes in the same pass and
again on a larger map with reordered source records. Tests reject missing
assets or hashes, changed report bytes, rehashed false mesh and source-scene
claims, superseded outputs and forged historical approval. Additional frozen
parent checks refused rehashed changes to support, ground collision and the
archived normal report. The focused regression passed **93 tests, zero skipped**
(`work/rendering_normals_tests_20261215_v1/summary.json`); the prior 926-test
full run remains the baseline.

The constrained fixture passed Godot import, integration, inherited rendering
(13 meshes and one building collider), and exact native ground and road
collision (4,780 and 4,676 inherited triangles). Ordinary driving, both
directions on each of two inherited bridges, and east and west seam driving
passed. Matched frozen-clock overview, spawn and inspection captures show the
inherited land, road and bridge appearance retained, with visibly different
material detail on the added land. The first at-grade native fixture passed
render and collision checks and the east drive, but had no supported west
seam route; that attempt did not receive a passing receipt.
`work/rendering_normals_native_20261215_v2/verification.json` passed freshness
and receipt-required installation; a rehashed receipt missing one repaired
mesh was rejected. `cities/rendering_normals_preview_20261215_v1` is unselected.

The selected-map audit (`work/selected_rendering_repairs_audit_20261215_v1.json`)
found three distinct owners:

* **Paving UVs:** the first `ground_finish` run binds `paving_uv.json` to its sibling
  `report.json`, `design.json` and replacement `streets.gltf`. The archived input
  street came from `terrain/`, and `riverfront/charts.json` supplies the 13 road
  charts. The repaired override still replaces `mapped_roads`; the later
  presentation still uses `road_uv` on the sidewalk and current coverage retains
  six assignments for that street scene. The UV pass owns no support or collision.
  Expansion still needs a street-override and material-selector contract that
  ties the UV evidence to the active road deck and reserves the inherited paving.
* **Terrain normals:** `terrain_shading/report.json` names `terrain/base.gltf`
  as input. The archived `terrain_shading/ground.gltf` changes only the normals
  on 33,867 vertices of `inferred_land`, sampled against the then-active
  `terrain/support.json`. It owns no collision. Reno's later refinement replaced
  that ground mesh and normals; the archive passes the normal-only audit, but
  is not eligible as active terrain. Carry it forward with the refinement, never
  by restoring the old glTF.
* **Terrain surface:** `terrain_refinement/report.json` binds the old
  `terrain/map.json` and records the refined ground. The active
  `terrain_refinement/{ground.gltf,map.json,support.json}` use the same archived
  DEM and a refined 4 m support grid (previously 12 m). Ground collision went
  from 11,289 to 81,791 triangles. The 14,776 road and 572 bridge collision faces,
  building records, rails and water are unchanged. This needs a coupled
  render/support/collision contract proving the refined ground stays active and
  the refined support and seams survive constrained expansion.

Network-free preflight (`work/selected_rendering_repairs_plan_20261215_v2.json`)
still blocks paving UV and terrain surface repair, plus 28 unsupported
finish/controller fields (including ground finish, riverfront, and natural
canopy and placement passes). The later `landscape` presentation and the
non-building street replacement also remain outside the bounded reviewed
descriptor/presentation contract. No Reno candidate was built.
`cities/reno_street_height_v3/city.json` remains selected; no reload is needed.

## Historical terrain migration archive slice (after `4a543a2`)

Reviewed expansion retains the original flat-map manifest and assets, DEM and
support files, migrated map and scene, and migration report. The archive is
bound to the inherited building and road records, the original DEM samples
and the water/bridge profiles. The active support and collision still use the
independent constrained expansion checks. An old migration receipt never
approves a new candidate.

A synthetic parent produced by `tools.city_elevation` passed expansion and
repeat expansion with reordered sources, and checks rejected rehashed false
baseline and verification claims. Godot verified 12 inherited meshes and one
building collider, both bridges in both directions, ordinary driving and seam
driving. Matched captures showed the two bridges and water profiles retained
as land expanded. The receipt is
`work/terrain_migration_native_20261215_v1/verification.json`; the verified
synthetic preview at `cities/terrain_migration_archive_preview_20261215_v1`
remains unselected.
The full regression passed **926 tests, zero skipped**:
`work/terrain_migration_release_20261215_v1/summary.json`.

The selected Reno archive audit binds 50 inherited buildings and 65 road
records (`work/selected_terrain_migration_audit_20261215_v1.json`). The plan
still reports unsupported finish and controller contracts, including rendering
repair metadata. `cities/reno_street_height_v3/city.json` remains selected and
unchanged; no reload is needed.

## Historical design archive slice (after `5f1f758`)

Reviewed expansion preserves archived building-only design passes and offline
review cameras. It binds original input maps and scenes, plan selections,
report rows, attribution and inherited per-building override records without
rerunning any design. Camera labels and order are kept verbatim; the first two
cameras are used for matched native captures and the remainder are accounted
for as uncaptured. Camera records stay separate from in-game inspection views.

Focused tests passed for actual two-pass design archives, repeated expansion,
invalid camera/archive/selection refusals, and receipt evidence. Native
verification at `work/design_archive_native_20261215_v1/verification.json`
passed import, inherited rendering (17 meshes and two building colliders),
ordinary and seam drives, and matched design captures. A verified synthetic
copy was installed at `cities/design_archive_preview_20261215_v1` and remains
unselected.
The full regression passed **924 tests, zero skipped**:
`work/design_archive_release_20261215_v1/summary.json`.

The selected-map audit at `work/selected_design_archive_audit_20261215_v1.json`
validated two archived design passes, 22 building selections and 50 camera
entries. The network-free plan is at
`work/selected_design_archive_plan_20261215_v1.json`. Other legacy finish and
controller contracts still block expansion.
`cities/reno_street_height_v3/city.json` remains selected and unchanged;
no reload is needed.

## Legacy roof blockout slice (after `51708d1`)

Reviewed expansion now retains source-bound enclosed roof blockouts through a
separate bounded inventory. The current importer still omits these sources
while replaying the base layout; old building rows, scene meshes and colliders
remain exact. New mapped open structures follow the existing roof adapter.
Native preservation independently checks the inventory and refuses overlapping
new paving. Coverage labels the retained enclosures as legacy blockouts.

The synthetic batch exercises retained roof/carport enclosures, unbuilt new
roof/canopy candidates, repeat expansion with reordered input, and rejection of
changed evidence, invalid collision and forged proofs. Native verification at
`work/legacy_roof_native_20261215_v2/verification.json` retained 21 meshes and
three building colliders, with passing ordinary and seam drives. A matched
close-up confirms the coarse enclosure is preserved as terrain expands.
Receipt-required installation passed at `cities/legacy_roof_preservation_preview_20261215_v1`.
That fixture remains unselected.
The full frozen-code regression passed **921 tests, zero skips**:
`work/legacy_roof_release_20261215_v1/summary.json`.

The selected-map audit at `work/selected_legacy_roof_audit_20261215_v1.json`
verified all nine old blockouts. The network-free plan is recorded at
`work/selected_legacy_roof_plan_20261215_v2.json`. Legacy finish/controller contracts still
prevent building a candidate for `cities/reno_street_height_v3/city.json`.
Selection is unchanged and no reload is needed.

## Current glazing slice (after `c2cd891`)

Reviewed expansion preserves the original analytic glazing batch, the frozen
presentation profile and exact inherited material selectors. Package descriptors
outside the historical batch are counted separately and must match the actual
eligible glTF slots. Unannotated overrides and excluded facades stay unglazed.
Expansion generates no new glazing. The existing presentation gate still rejects
landscape and unsupported controller contracts.

Native inherited-render verification checks that the architectural shader is
active on exactly the expected surfaces, then compares shader code, uniforms
and inherited mesh/collider state. The fresh receipt also requires the per-building
surface counts. Tests cover repeat expansion, descriptor-only selections,
excluded and unannotated buildings, changed uniforms/counts and incomplete
native evidence. The focused suite passed 62 tests.
The full regression passed **918 tests, zero skips**:
`work/glazing_preservation_release_20261215_v1/summary.json`.

`work/glazing_preservation_native_20261215_v3/verification.json` passed import,
integration, inherited rendering, ordinary and seam drives. The fixture retained
four active glazed surfaces across two buildings, three colliders and 36 inherited
meshes. Matched facade captures retain the same materials; the fixture uses
intentionally coarse box faces. Initial Godot imports hit a Windows access
violation; running the same verifier with one logical CPU passed. The package
installed with that fresh receipt at `cities/glazing_preservation_preview_20261215_v1`
and remains unselected.

The read-only selected-map audit at
`work/selected_glazing_preservation_20261215_v1.json` validated 66 slots on 33
buildings, including 16 surfaces covered by the historical report. The full
presentation and remaining legacy finish/controller and enclosed-roof contracts
still block expansion (`work/selected_glazing_expansion_plan_20261215_v1.json`).
`cities/reno_street_height_v3/city.json` remains selected;
no selected-map candidate was built and no reload is needed.

## Current traffic-archive slice (after `53fdecb`)

The shared `map_traffic_preservation` adapter now retains a verified historical
`traffic_data` archive separately from active base-geometry sources, in explicit
reviewed expansion. It reuses the original mapped-fact/association replay from
`city_traffic_data`, checks complete licensed/hash-bound snapshots and original
road/control scope, and pins full inherited rows without moving them.
The generic assembler, coordinator, source-backed baseline and native receipts
all use this contract; it is not a blanket legacy metadata allowlist.

Preflight recognizes exact already-owned controls reappearing in new base
captures. Changed archive evidence is blocked even when moved into new
geography; unknown inherited-area points and conflicting continuation-road
facts still require source-authority review. New base controls are separately
accounted for and old associations/report counts remain historical.
One known old conservative lane-count warning can be retained only for its
exact unknown-both-way-lane source pattern with otherwise identical facts.
No lane completion, proximity association or vertical-support approval occurs.

Ten focused tests cover the linked/unresolved control batch, exact carry-over,
changed/unknown/relocated source refusal, repeated expansion with new base
controls, coordinator resume/export, road-fact conflicts, hashed dependencies/
budgets/forged counts, pinned historical diagnostics, tampered positions/
associations/proof and required native render evidence on generator-owned
parents without layers. The first focused run exposed traffic metadata being
compared by the older base geometry replay; only separately inventoried traffic
fields are now excluded there, while every geometric/profile/property field
and the actual inherited traffic rows remain exact.
The frozen-code full regression passed **914 tests, zero skips**, in 878.5 s:
`work/traffic_preservation_release_20261207_v1/summary.json`.

At-grade and constrained native fixtures passed at
`work/traffic_at_grade_native_20261207_v1/verification.json` and
`work/traffic_constrained_native_20261207_v1/verification.json`. Captures,
complete metrics and receipt freshness are reviewed separately below.
Both receipts passed freshness checks. Native inherited-render comparison
retained nine/twelve meshes, one original building collider and lighting.
Ordinary/east-west seam drives passed, and the constrained pair also passed
both directions on both bridges. Captures were inspected: coarse profiles
and the known clean-parent/textured-new-land boundary remain visible, with no
new sign/light geometry or traffic-behavior approval inferred.
Receipt-required portable installation passed at
`cities/traffic_preservation_portable_preview_20261207_v1`; it remains an
unselected synthetic preview.

Application was attempted against the selected
`cities/reno_street_height_v3/city.json` at
`work/selected_traffic_preservation_plan_20261207_v2.json`.
The archive and source-backed baseline now assess successfully
(`work/selected_traffic_archive_audit_20261207_v2.json`), binding all 58 controls
to the later archive and retaining six historical diagnostic rows without
changing lane facts. Remaining assembly blockers are unrelated legacy finish/
controller contracts and nine enclosed-roof blockouts; their assets and
metadata are not stripped. No real-map candidate was built or selected.
The current selection is unchanged; no reload is needed.

See [TRAFFIC_ARCHIVE_PRESERVATION.md](TRAFFIC_ARCHIVE_PRESERVATION.md). Further
finish/controller families and legacy roof preservation need explicit adapters,
not automatic source merging, regenerated assets or a permissive allowlist.

## Current source-backed baseline slice (after `710b3b5`)

The generic expansion assembler/coordinator now accepts a separate
`source_backed_static_baseline_v1` contract in explicit reviewed mode for
eligible standalone DEM imports. It never fabricates `generator.json`,
historical source locks or current-recipe ownership of old inferred choices.
Complete licensed source discovery, mapped horizontal building/road/control
bindings and the shared static embedded-export layout are required. Unknown
map contracts and incomplete coordinator provenance still block.

The hashed `source_baseline` inventory records map/scene/file/source evidence,
bound and unmodeled IDs and exact static baseline counts. Native preservation
recreates it and rejects missing/forged proofs. Actual inherited render/collision
comparison and current receipts are mandatory even without visual layers.
Unmodeled sources are not generated and independent finish/terrain gates are
unchanged. See [SOURCE_BACKED_BASELINES.md](SOURCE_BACKED_BASELINES.md).

Six focused tests cover genuine standalone importer/packager parents on both
at-grade and constrained terrain, two inherited bridges/water bodies, repeated
expansion with reordered sources, coordinator export/resume, missing/changed
source geometry and unknown map-contract refusal, forged inventory rejection
and required inherited-render receipt evidence without layers.
The frozen-code full regression passed **904 tests, zero skips**, in 679.4 s:
`work/source_baseline_release_20261207_v1/summary.json`.

Native at-grade and constrained fixtures passed respectively at
`work/source_baseline_at_grade_native_20261207_v1/verification.json` and
`work/source_baseline_constrained_native_20261207_v1/verification.json`.
They retained nine/twelve original meshes, one original building collider and
lighting; ordinary/east-west seam drives passed. The constrained fixture also
passed bidirectional driving on both inherited bridges. The at-grade overview
and constrained bridge close-up were inspected: geometry remains a coarse
inferred blockout with the known inherited/new-ground material boundary.
This is not whole-map reconstruction, structural or finished-map visual approval.
Both native receipts passed freshness checks. Receipt-required portable
installation also passed at `cities/source_baseline_portable_preview_20261207_v1`;
this remains an unselected synthetic preview with no fabricated generator record.

Application to the selected map is recorded at
`work/selected_source_baseline_plan_20261207_v1.json` and
`work/selected_source_baseline_audit_20261207_v1.json`.
The source-baseline audit refuses to bind its traffic controls to the initial
base archive. Read-only investigation at
`work/selected_source_baseline_control_review_20261207_v1.json` found all 58
controls within the existing tolerance in later traffic/scenery archives,
not in the initial base archive. They are not necessarily misplaced and were
not moved. Multi-archive source ownership needs its own preservation contract.
Unsupported legacy finish/controllers and enclosed-roof blockouts remain
independent blockers. No real-map candidate was built/promoted;
`cities/reno_street_height_v3/city.json` is still selected and unchanged.
No reload is needed.

## Current coverage-precision slice (after `5d3f08b`)

The shared `tools.map_terrain_coverage` assessment now distinguishes authored
coverage from Godot Vector3 float32 coverage without changing old geometry or
raising the original 0.001 m² area budget. It measures the whole bounded
land/water inventory, limits conversion displacement to 0.0001 m, records
collapsed projected face counts and requires error locality at existing
envelope/shoreline/land-join edges. Real native holes/overlaps remain blocked.

The generic constrained expansion path records a replayed hashed proof only
when the native-precision route is needed. It reserves both old representations
and checks appended ground for overlap in both. Expanded metadata retains a
bounded native boundary fringe; it does not fill a discrepancy with geometry.
Authored strict parents keep their prior inventory and assembly gates.

Ten focused tests cover numeric equivalence, another axis and feature order,
real holes/overlaps/boundary gaps, missing/budget-exceeded inventories, excessive
rounding, both reservations, a two-bridge batch, repeated expansion and forged
proof/overlap/envelope refusal. Repeated expansion exposed newly clipped native
zero-footprint vertical shards; the shared clipper now excludes only those new
unsupported additions, leaving every inherited face unchanged.
The frozen-code full regression passed **898 tests, zero skips**, in 614.7 s:
`work/native_coverage_release_20261207_v1/summary.json`.

The synthetic archived-support/native-precision candidate passed native gates
at `work/native_coverage_native_20261207_v1/verification.json`: 12 inherited
meshes, one building collider and lighting retained, both bridges driven each
way for about 17.17 m with zero airborne/off-road frames, contacts or resets,
plus ordinary and east/west seam drives. The two bridge close-ups were inspected;
coarse inferred structures and the clean-parent/textured-new-land boundary remain
limitations, not structural or finished-map approval.
Receipt freshness and receipt-required installation passed at
`cities/native_coverage_portable_preview_20261207_v1`; all 38 installed asset
hashes match the verified candidate. Baseline images exactly match the previous
archived-support fixture. Candidate images are not pixel-identical to that
older candidate because the new boundary reservation changes added terrain;
the native inherited-render comparison passes and both bridge views were
inspected. This remains an unselected synthetic preview.

The selected-map application attempt is recorded at
`work/selected_native_precision_plan_20261207_v1.json`, with whole-inventory
measurements at `work/selected_native_precision_coverage_20261207_v1.json`.
Native coverage difference is about 0.000658 m² and overlap about 0.000560 m²,
within the original budget; the prior 0.0177 m² authored discrepancy is not
repaired or hidden. This removes the numeric coverage blocker, not the
independent ownership, legacy finish/controller and enclosed-roof blockers.
`cities/reno_street_height_v3/city.json` remains selected and unchanged; no
real-map candidate was built/promoted and no reload is needed.

See [TERRAIN_COVERAGE_PRECISION.md](TERRAIN_COVERAGE_PRECISION.md). Next work
should address explicit source-backed legacy ownership/finish preservation,
not fake generator provenance, blanket metadata allowlists or geometry repair.

## Current archived-support slice (after `0fea9ac`)

Constrained expansion now uses `terrain_elevation.load_city_state` for both
inline and separately archived terrain support, instead of assuming an inline
grid. All protected-region and overlap checks use the resolved support without
mutating the original map, sidecar, elevation source, assets or collision.
Archived support gets explicit path/file/resolved-state hash bindings in the
preservation inventory. Inline inventories retain their original shape.

The shared loader now requires hashed source/support assets, validates grids,
rejects conflicting inline/archived representations and checks consistent
horizontal/vertical references. Acquisition spacing and refined support spacing
may differ. This is format compatibility, not generator ownership, terrain
adoption or legacy finish migration.

Six synthetic tests cover a two-water/two-bridge batch, exact equivalence of
inline/archived expansion additions, read-only loading/inventory, repeated
expansion with changed storage form and source order, at-grade compatibility,
resumable coordinator export and missing/unhashed/conflicting/invalid/
reference-changed state refusal. Focused terrain/elevation regressions passed;
full release results are recorded when complete.
The first full run (`work/archived_support_release_20261207_v1`) ran 888 tests
with zero skips but exposed one preflight integration error: rejecting an
unhashed terrain asset raised before returning the existing structured blocker.
Preflight now records `invalid_parent_terrain_state` alongside the unhashed
dependency blocker and leaves terrain unassessed; it does not bypass loader
validation. All 18 expansion-preflight tests and the archived-state refusal
matrix then passed. A fresh full/native run covers the final frozen code.
The final full regression passed **888 tests, zero skips**, in 596.1 s:
`work/archived_support_release_20261207_v2/summary.json`.

The archived-support native fixture passed at
`work/archived_support_native_20261207_v1/verification.json`. Captures,
bridge metrics and final receipt freshness are reviewed separately below.
It retained 12 inherited meshes, one building collider and lighting. Both
bridges drove about 17.17 m each way with zero airborne/off-road frames,
contacts or resets; ordinary and east/west seam drives passed too.
The two bridge close-ups were inspected, and all eight frozen baseline/
candidate images exactly match the prior inline-support fixture. The known
coarse inferred profiles and clean-parent/textured-new-land boundary remain,
not structural or finished-map visual approval. Receipt-required installation
to `cities/archived_support_portable_preview_20261207_v1` passed; all 37
installed asset hashes match the verified candidate. This is an unselected
synthetic preview only.
The final-code native run at
`work/archived_support_native_20261207_v2/verification.json` also passed.
Receipt freshness and all eight image hashes were rechecked against the
inspected first run with no image changes. The first receipt remains archived
but is stale after the preflight integration fix; use the final-code receipt.
Final-code receipt-required installation also passed at
`cities/archived_support_portable_preview_20261207_v2`; it remains unselected.

Application was attempted against the current
`cities/reno_street_height_v3/city.json`, with explicit reviewed blockers at
`work/selected_archived_support_blockers_20261207_v1.json`. The storage mismatch
is resolved, exposing the separate land/water envelope coverage check.
Read-only measurements at `work/selected_archived_support_coverage_20261207_v1.json`
record about 0.01056 m² missing and 0.00711 m² outside the declared envelope;
no geometry was filled, changed or reclassified to bypass this gate.
Generator ownership, unsupported legacy finish/controllers, legacy enclosed
roofs and constrained-boundary migration remain independent blockers.
No selected-map candidate was built or promoted; selection is unchanged and
no reload is needed.

## Current inherited constrained-support slice (after `1467588`)

The generic assembler can now preserve wholly inherited water/bridge islands
while expanding distant land in explicit `--preserve-reviewed` mode.
`tools.map_constrained_preservation` discovers and pins all inherited water,
bridges and affected approach roads. It checks unchanged source evidence,
exact profile replay, land/water cutout coverage and full support containment
inside the old ground envelope. Actual source rows, scene/collision arrays,
water reset metadata, rails, assumptions and overlapping support stay unchanged.
New geometry and road tails must avoid the complete support envelope.

Constrained replay can produce machine-epsilon coincident-edge differences.
Boolean face inventories now use a 1e-8 m precision grid; no exported vertices,
collision arrays, inherited assets or clearance thresholds are changed. New
paving is never published inside the inherited source-query area.

Focused tests cover two water bodies/two bridges, reordered
sources and repeated expansion, changed/new-source refusal, explicit-mode
gating and coherently rehashed collision/water/support/inventory tampering.
Coordinator resume/export, boundary-support refusal and complete native-receipt
bridge/direction/metric requirements are also tested. A first broad regression
passed 878 tests with zero skips (538.3 s); the final tree adds the remaining
receipt/continuation tests and is reverified separately.
Native gates passed at
`work/constrained_expansion_native_20261207_v1/verification.json`: 12 inherited
meshes, the original building collider and lighting were retained. Both bridges
drove both ways for about 17.17 m, with zero airborne/off-road frames, contacts
or resets. Ordinary and east/west seam drives also passed. Matched bridge
captures were inspected: the same coarse inferred banks, decks and rails remain
visible. This is preservation evidence, not structural/reconstruction approval.
The final frozen-code regression passed **882 tests, zero skips**, in 564.6 s:
`work/constrained_expansion_release_20261207_v2/summary.json`.

The final-code native run passed at
`work/constrained_expansion_native_20261207_v2/verification.json`; complete
per-bridge/per-direction metrics and receipt freshness were rechecked. All
eight frozen baseline/candidate images exactly match the inspected first run.
The engineering review is recorded beside that receipt; the known clean-parent/
textured-new-land boundary and coarse inferred structures remain limitations.
A receipt-required portable install also passed at
`cities/constrained_portable_preview_20261207_v2`. It remains an unselected
synthetic preview, not application or visual approval of the selected real map.

Application was attempted with the selected
`cities/reno_street_height_v3/city.json` at
`work/selected_constrained_expansion_audit_20261207_v1.json`. The selected legacy
map is still not a supported generator-owned constrained parent, and unrelated
finish/controller and enclosed-roof blockers remain. No selected-map candidate
was built or promoted; no reload is needed.
The explicit reviewed-mode blocker inventory is also recorded at
`work/selected_constrained_reviewed_blockers_20261207_v1.json`; reviewed mode
does not waive the independent legacy contracts.

See [CONSTRAINED_EXPANSION.md](CONSTRAINED_EXPANSION.md). Boundary-spanning
water/bridges, new constrained sources, curved/large bridge verification,
legacy ownership/finish migration and constrained roof placement remain
separate follow-ups.

## Current new-area roof loop (after `07e3451`)

The generic offline expansion build and resumable coordinator now discover
added mapped roof polygons and keep them as reserved source omissions instead
of blocking the whole build merely for missing/unsupported roof dimensions.
Parents with an enabled roof visual recipe automatically assess new-ground
shells using the same shared placement/export implementation and inherited
cumulative budget. Blockout-only parents remain omission-only.

`tools.map_roof_additions` records a bounded multi-pass assessment, retained and
added rows, unsupported cases, budget deferrals and unscanned IDs. New roof
triangles count against the whole expansion budget as well as the family budget.
Only whole footprints outside inherited ground can produce new visual shells.
All inherited assets, collision, terrain, rows, descriptors and material choices
remain protected.

The native preservation checker independently regenerates the exact expected
roof delta in temporary storage before permitting appended layer/report
references. Missing proofs, extra layers and coherently rehashed altered
geometry/materials fail. Its dependencies now include the roof recipe/export
and proposal helpers in receipt freshness. See [NEW_AREA_ROOFS.md](NEW_AREA_ROOFS.md).

Eight focused tests passed (108.2 s): two new roofs plus three unsupported
reservations, omission-only parents, multi-pass/scan accounting, shared and
whole-expansion budgets, reordered/repeated expansion, coordinator export/
resume, proof forgery refusal and verifier dependency freshness.
Full release regression passed: **873 tests, zero skips**, 550.4 s,
`work/new_area_roofs_release_20261207_v1/summary.json`.

Native retry passed at `work/new_area_roofs_native_20261207_v2/verification.json`:
import, integration, exact inherited rendering/collision, ordinary driving,
east/west seam driving and matched frozen-camera captures. It retained 11
inherited meshes, two old roof instances, one building collider and lighting,
and appended exactly two roof instances. The initial attempt at
`work/new_area_roofs_native_20261207_v1` failed during bootstrap asset import
with Windows access-violation exit code 3221225477; the fresh retry required no
code or package changes. New-roof captures were inspected: both shells are
visible, with no invented columns. Their visibly floating appearance is an
explicit shell-only limitation, not structural or finished-map visual approval.

This does not generate supports/collision or approve access, legacy roof
replacement, constrained terrain or general iteration/controller migration.
Deferred work has explicit review actions; an automatic post-promotion
continuation publisher is not implemented. Never rebuild an older parent over
newer selected/reviewed work to continue a budget.
Application was attempted against the selected
`cities/reno_street_height_v3/city.json` using the network-free plan at
`work/selected_new_roofs_audit_20261207_v1.json`. Existing legacy finish,
ownership, enclosed-roof and constrained river/bridge terrain blockers remain.
No real-map candidate was built or selected; no reload is needed.

## Current roof-preservation slice (after `5b52b2f`)

The bounded dimensioned visual roof contract can now continue through explicit
`--preserve-reviewed` at-grade expansion. The roof adapter and finish
preservation use the same replay validator for original report/source/omission
bindings, dimensions, recipe, exact scene hashes and layer descriptors, and
whole-footprint exported support. The original report rows/assets/material
pins and cumulative triangle inventory remain unchanged. Generic native
preservation requires the report reference and the complete finish inventory
and rechecks it on the expanded package.

Seven dedicated tests passed (61.7 s), including two retained shells alongside
two unsupported omissions, a real generic-pipeline parent, source reordering,
another expansion shape and repeated expansion, resumable coordinator
export/resume, changed/new-source refusal, tampered source/support/recipe/
approval/descriptor/omission records and missing native inventory rejection.
The first focused run exposed a synthetic output-name collision with its own
capture job; the fixture path was corrected without weakening destination
safety. Broader release/native results are recorded below when complete.

The final combined release tree passed all **865 Python tests, zero skips**, in
520.6 s (`work/roof_preservation_release_20261207_v1/summary.json`).

The combined generic-pipeline/roof expansion fixture passed actual Godot 4.6.3
native gates at `work/roof_preservation_native_20261207_v1/verification.json`,
and receipt freshness was rechecked. It retained 11 inherited meshes, both roof
instances, the original building collider and lighting. The expanded candidate
still has only the same 24 roof-layer triangles; ordinary and east/west seam
drives passed, about 35 m per seam direction with zero airborne/off-road frames,
contacts or resets. North remains explicitly uncovered, not full-map drive
coverage. Matched frozen roof close-ups and overview were inspected: roofs and
materials remain unchanged as terrain extends; baseline ground-texture aliasing
and unmodeled/floating supports remain visible. No structural, rights or
finished-map visual approval was inferred, and no fixture was selected.
A receipt-required install also passed at
`cities/roof_preservation_portable_preview_20261207_v1`; all 53 installed file
hashes exactly match the native-verified candidate. This remains an unselected
synthetic preview, not application to the real local map.

No new roof geometry, supports, collision, access or approval are generated.
New roofs, changed evidence, legacy enclosed blockouts, constrained terrain and
unsupported iteration/controller contracts remain explicit blockers.
This does not make the currently selected Reno map expandable.
The current selection was re-read as `cities/reno_street_height_v3/city.json`
and application was attempted through the network-free expansion plan at
`work/selected_roof_preservation_audit_20261207_v1.json`. It remains blocked by
legacy finish/ownership/constrained-terrain contracts and legacy enclosed roof
blockouts. No selected-map candidate was built or promoted; no reload is needed.

## Subsequent dimensioned open-roof visuals (2026-12-07)

After `dfba093`, `tools.city_open_roofs` adds bounded **visual-only** flat roof
volumes using explicit mapped rectangular outlines, `roof:shape=flat`, metric
`height`/`min_height` and qualified unconstrained DEM ground. Material and the
highest-local-ground height reference remain inferred. It fabricates no columns,
foundations, collision, access or site associations; supporting structure is
unknown and the roof can visibly float. This is not complete reconstruction.

The same adapter runs first in the opt-in shared scenery batch, so generic
pipeline/generator scenery jobs and selected-map batch iteration discover
eligible features automatically. `config/open_roofs.json` owns the recipe and
budgets. Existing rows, scene hashes, descriptors, evidence and support are
pinned; scan, per-pass and cumulative deferrals are reported separately.
Reviewed/unowned visuals, constrained terrain, missing dimensions and legacy
enclosed roof blockouts remain review cases. Expansion migration of the new
roof report was unsupported in the initial `5b52b2f` slice; the bounded
continuation described above is the subsequent extension.
See [OPEN_ROOF_VISUALS.md](OPEN_ROOF_VISUALS.md).

Thirteen dedicated tests passed, covering bulk eligibility, missing evidence,
whole-footprint holes/grade, overlap rejection, changed source order, pipeline
integration, per-pass/scan continuation, inherited recipe/material/transform
protection and a concurrent source-change refusal. Broader release/native
results are recorded separately below when complete.

The final combined release tree passed all **858 Python tests, zero skips**, in
424.6 s (`work/open_roof_visuals_release_20261207_v1/summary.json`).

The invented native pair at
`cities/open_roof_visual_{source,candidate}_review_20261207_v1` has two eligible
shells and two unsupported examples, with matched named inspection cameras.
No real sources were acquired, no imagery/paid calls were made, and neither
fixture is selected.

Both source and candidate passed actual Godot 4.6.3 isolated import, integration,
bounded drive and capture gates:
`work/open_roof_visual_{source,candidate}_native_20261207_v1`. Both receipts were
rechecked and are current. The candidate imported 24 added layer triangles
while retaining the same single building collider and identical collision
signature. Both drove 25.04/25.05 m with zero airborne/off-road frames or
contacts. Matched close-ups and the overview were inspected: two textured roof
slabs are present without enclosure, but they visibly float because supports
are unknown. This is evidence of the limited visual shell, **not structural or
finished-map visual approval**. No candidate was promoted.

Application to `cities/reno_street_height_v3` was explicitly attempted with the
standalone adapter. It discovered nine mapped open structures but refused the
constrained river/bridge terrain before generating anything. No candidate
package was created, no legacy/reviewed asset was replaced and the local
selection remains unchanged. No reload is needed. Structural supports,
collision and safe inherited constrained-support migration remain next, not
an allowlist waiver or automatic replacement of those nine legacy blockouts.

## Current checkout follow-up (2026-12-07)

The diagnostic slice was committed/pushed as `832ff80`. Subsequent work found
that the initial source importer enclosed mapped roofs/carports/canopies before
the finish pipeline could preserve them. Fresh imports now omit that unsupported
geometry, retain its source archive and emit actionable
`mapped_open_structure_geometry_v1` review records. This is not a roof generator.
The shared scenery reservation helper still reserves their complete mapped
polygons; unknown structure geometry does not become empty space for planting,
paving, sidewalks or fixtures.

Supported at-grade expansion can carry exact omission records for unchanged
source features. It records retained IDs separately from generated geometry,
and native preservation checks the inventory, original source evidence and
review-row prefixes. Tests exercise a roof/carport/canopy batch, DEM export,
multipart omission, retained exclusions, changed ordering, repeated expansion,
missing records and a tampered inventory. New roofs and legacy enclosed
blockouts still block expansion; no reviewed asset is removed.

The pre-reservation combined tree passed all 845 tests, zero skips
(`work/open_structures_full_20261207_v1/summary.json`). The initial native
source/expansion fixture passed at `work/open_structures_native_20261207_v1`;
its matched frozen overview was inspected, retaining the known clean/textured
ground boundary. Final reservation-focused/native checks are recorded separately.
The final reservation/expansion tests passed both focused cases (14.2 s).
The final combined release tree passed all **845 tests, zero skips**, in
374.4 s (`work/open_structures_release_20261207_v1/summary.json`), including the
shared reservation changes.
The refreshed native receipt at
`work/open_structures_native_release_20261207_v1/verification.json` passed and
was rechecked for freshness. Both east/west seams drove about 35 m in both
directions; north remains explicitly uncovered. All four frozen parent/candidate
overview/spawn PNGs match the initial inspected captures byte-for-byte. The
visible clean-parent/textured-new-ground boundary remains a warning, not a fix.
An earlier focused run overlapped implementation edits and correctly failed
the immutable-framework stale-plan check; it is not a passing result
(`work/open_structures_focused_20261207_v1`).

Application was attempted with the current selection via the network-free plan
at `work/selected_open_structures_audit_20261207_v2.json`. The selected
`cities/reno_street_height_v3` still contains legacy roof blockouts and retains
all previously identified constrained-terrain/finish/ownership blockers.
Nothing was reimported, rebuilt or selected in place; no reload is needed.
The later visual adapter above does not resolve structural/collision geometry
or inherited constrained-support preservation; neither is an allowlist waiver.

The initial full regression of `0e058e1` ran 838 tests: 836 passed, two failed,
zero skipped. Both failures were optional local snapshot expectations that
still counted an unqualified elevated connector as a grounded building; the
first also expected the old warning count. The assertions now explicitly check
the protected connector exclusion and current passage-review records. This
baseline result must not be described as a passing full suite.

`plan-expansion` now includes a separate `assembly_preflight` inventory using
the same parent gates as the assembler. It collects unsupported contracts,
ownership, constrained terrain, unsupported roads and open roofs with required
actions, rather than exposing only the first refusal. It does not authorize
assembly, relax preservation or block otherwise safe source capture.

The local selection was read as `cities/reno_street_height_v3/city.json`.
Its network-free audit found 34 unsupported finish/runtime contracts, missing
generator ownership, constrained water/bridge support, six unsupported road
records and nine open roofs. Local evidence is under
`work/selected_expansion_audit_20261207_v3.json`; it is a diagnostic plan with
illustrative larger bounds, not a user-approved acquisition or expansion.
The selected package was not changed. Native verification was attempted under
`work/selected_generator_native_audit_20261207_v1`, but stopped before engine
import because a native resource/package exceeds the verifier's byte budget.
No native, visual or drive approval is claimed; do not raise limits or strip
assets merely to bypass this refusal.

The affected expansion/acquisition/job/layout/river regression passed all 87
tests with zero skips (`work/generator_preflight_focused_20261207_v1`).
The final combined full regression passed all **840 tests, zero skips**, in
391.2 seconds (`work/generator_preflight_full_20261207_v1/summary.json`).
The first invented expansion passed native import, integration, ordinary drive
and east-seam drives but correctly required review for the unsupported west
route (`work/generator_preflight_native_20261207_v1`). Its failed receipt is
retained. A second shape with a longer western approach passed all native gates
and receipt freshness (`work/generator_preflight_native_wide_20261207_v1`).
Both east/west seams drove about 35 m in each direction with zero airborne or
off-road frames, contacts or resets. The north side remains explicitly uncovered;
this is not whole-map traversability. Matched frozen overview/spawn captures
were inspected: inherited geometry is retained while the map grows; the known
clean-parent/textured-new-ground material boundary remains visible. Neither
synthetic package is selected, and neither receipt approves the real map.

The next actual migration slice needs a bounded inherited constrained-support
contract (including water, bridge decks/approaches and open structures), not a
claim that another static finish adapter makes this map expandable. Broader
legacy finish/controller state remains a separate blocker. Older sections
below describe historical checkouts without a local selection.

## What we are building

A **separate offline tool** that takes a location and exports a playable,
data-only map package for the game. It should eventually run mostly unattended,
be reproducible from frozen inputs, and enlarge an existing map without losing
reviewed work. Generation, inference and network requests never run in gameplay.

The user accepts randomness in decorative trees/props if contextual density stays
fairly consistent. Exact decorative positions need not match reality. That does
not authorize invented parks, access, entrances or site associations. Existing
reviewed placements and choices must survive expansion.

The implementation is currently a CLI in this repository, not a packaged desktop
generator or location-picker UI. Mapped geometry, inferred procedural blockouts
and photographic reconstruction must remain distinct. No automatic imagery/AI
reconstruction has been implemented.

Read `AGENTS.md`, [framework architecture](FRAMEWORK_ARCHITECTURE.md) and
[pipeline contracts](CITY_PIPELINE.md) before changing generation behavior.
The longer-term design is in [AUTOMATED_MAP_GENERATION.md](AUTOMATED_MAP_GENERATION.md).

## Completed

| Area | What works | Important boundary |
|---|---|---|
| Standalone coordinator | Cached sources → blockout → Python validation → export/install; atomic journals, single-writer locking, checkpoint/resume | No in-game generation or automatic selection |
| Reproducibility | Frozen sources/configuration/toolchain, canonical stable-ID ordering, fixed-input repeatable exports and checked completed artifacts | Toolchain changes intentionally invalidate jobs; do not silently update their fingerprints |
| Acquisition | Explicitly authorized, bounded OSM/DEM capture; separate OSM/elevation/source checkpoints | No live provider calls without permission; real-area jobs require elevation |
| Expansion preflight | Parent preservation inventory, source-overlap/terrain checks, stale-plan detection | A preflight is not a build or approval |
| Parent capture | Frozen parent assets, inherited origin/settings/terrain, portable integrity-checked source caches | Finished-map sources can be captured without implying their layers can be migrated |
| Blockout expansion | New candidate with appended ground, mapped road continuations and eligible buildings; repeated expansion supported | Strict generator-owned, at-grade DEM blockouts only |
| Preservation | Inherited asset bytes, glTF array prefixes, feature/collision prefixes, spawn, overlapping support and existing finishes retained | Unsupported changes block publication instead of dropping/moving inherited content |
| Expansion jobs | `expand` connects capture, cache export and assembly; separate attempts and reusable completed stages | Interrupted assembly restarts as a whole, not triangle-by-triangle |
| Native gates | Explicit `verify` for a job/package: isolated imports, integration, bounded drive, frozen captures; `check-verification` rejects stale evidence | Opt-in, not yet mandatory generation/export stages; no visual approval |
| Native resources | Separate bounded glTF/GLB snapshot with hashed local BIN/PNG/JPEG dependencies and unchanged asset bytes | No scripts, native Godot resources, extensions or unknown extras; export/install remains stricter |
| Expansion seam gate | Stable same-source road-join/terrain-boundary routes with native whole-car support/clearance probes and bidirectional crossing evidence | One straight or gently curved route per planned side; absent, unsafe, short or sharply curved coverage can require review |
| Verified handoff | Opt-in final-byte native-verified export/install, retained candidate/parent snapshots, failed attempts and resumable receipt reuse | Defaults remain unreviewed; no visual/rights approval or automatic selection |
| Static reviewed expansion | Explicit `--preserve-reviewed` for bounded static embedded-glTF building overrides/scenery on otherwise supported DEM blockouts; pinned jobs, envelopes, native render preservation | Not general finished-map migration; controllers, GLB, other finish contracts and outside-support objects still block |
| Pipeline/static finish continuation | Same explicit mode can retain validated generic-pipeline rows/seed/catalogs/material signatures and static opaque presentation/lighting; new features stay review-required | Does not finish new geography or preserve/regenerate every prop family's state; broader render/controller contracts still block |
| Grounding fix | New source-blockout wall bottoms receive foundation height once | Previously generated/reviewed assets are not silently rebuilt |
| Exported prop support | Shared whole-base clipped-triangle coverage/grade/relief/height checks, local support fingerprints and native imported-base gate; consumed by explicit street-fixture placement | Requires real exported paving; no automatic sidewalk creation, DEM substitution or complete persistent prop migration |
| Street-fixture continuation | Qualified-state street slots via explicit iteration or the opt-in scenery batch; frozen inherited rows/assets/supports, cumulative budgets and native additive preservation | New street slots only; no legacy migration, new wall attachments, general street-replacement expansion or other prop-family state |
| Mapped terrain sidewalks | Opt-in pipeline/iteration adapter with mapped side/width evidence, full-width straight tiles, actual exported DEM support, exclusions, coverage and native vertex checks | Visual-only; no inferred widths, access, ramps, crossings, constrained terrain or automatic continuation/expansion migration |
| Sidewalk expansion state | Explicit reviewed at-grade DEM expansion retains road-side and separate-path tiles, assets and original report bindings; active frame and layout hashes rebase and added roads/paths stay unassessed | No new paving; changed path alignment/width, constrained terrain, fixture roots and general finished-map migration still block |
| New-area sidewalk planning/publication | Review-only plan plus explicit standalone or scoped selected-map publication; frozen recipe/cumulative budgets, immutable bindings and dedicated additive proof | No automatic continuation or general iteration-root migration; native support/preservation/seam drives and matched review required |
| Historical publication iteration state | Explicit reviewed DEM expansion archives scoped publication reports, retains framework inventories, rebases active map/support state and marks new areas unassessed | No approval transfer; other old iteration modes, fixture roots and constrained terrain remain unsupported |

Related shared work is also committed: selected-map iteration
(`tools.city_iterate`), explicit additive lamp fixtures, opt-in urban mineral
surfaces, and reviewed tree-anatomy/street-clearance adapters. These are **not**
proof that the standalone generator can automatically detail arbitrary terrain
or migrate every finished map.

### Preserved implementation decisions

* Implement small CLI end-to-end slices before a polished UI or AI enrichment.
* Keep acquisition, assembly, verification, visual review and selection distinct.
* Build new packages; never edit the parent or automatically select test output.
* Expanded geography belongs in the base scene, not optional decorative layers:
  F6/F9 must not hide ground while its collision remains active.
* Active expanded sources live behind `generation_sources`; historical source
  assets remain untouched. Do not read an older source bbox as the current extent.
* Keep contextual rules in shared registries/tools, not a particular city's
  script. Existing reviewed assets win over new procedural templates.

## Current engineering focus

The explicit native gate, bounded GLB snapshot, initial straight expansion-seam
gate and opt-in required-verification handoff are implemented. The next bounded
work is **broadening preservation-aware finished-map expansion**, with broader route
coverage remaining a separate quality milestone.
Do not restart the coordinator or build a location-picker UI as the next slice.

The bounded choice/static-finish continuation milestone is implemented. Its
synthetic package passed native preservation, both tested seam directions,
verified export, receipt-required installation and receipt-reusing replay.
Export/replay/install bytes match. The installed preview at
`cities/finish_state_portable_preview_v1` is unselected; evidence lives under
`work/finish_state_handoff_v1/`. There is still no `city.local.json`.
Broader regression/release-suite results must be checked separately; native
success is not a substitute for them. Next close those checks, then broaden
mapped seam coverage with explicit synthetic/native fixtures rather than
claiming that one straight route establishes whole-map traversability.

The `e8ef598` release baseline completed all 679 Python tests: 652 passed,
27 optional/private-fixture/platform skips. The later seam/support milestones
also passed their focused/native checks and are integrated on `main` at
`999ae36`; that baseline run must not be misreported as a full-suite run of
those later commits. The integrated seam/support commit `999ae36` subsequently
completed all 699 Python tests: 672 passed, 27 skips. Fixture continuation
`4053ca1` is now also integrated on `main`, with 91 passing focused tests,
one Windows symlink-privilege skip and separate synthetic/iteration/native
preservation evidence. The 699-test result does not cover that later change.
The later integrated `816eba7` suite completed all 711 tests: 684 passed,
27 optional/private/platform skips. Terrain sidewalks are a subsequent isolated
slice and must not be included in that earlier full-suite claim.
The terrain-sidewalk commit `c8f3a1a` subsequently passed all 725 Python tests:
698 passed, 27 optional/private/platform skips, and is integrated on `main`.
Sidewalk expansion-state work is a later isolated slice, not part of that run.

### Recommended next slices

1. **Exercise the bounded native snapshot on an available finished package.**
   GLB/resource-dependency support is now implemented separately from transfer,
   without stripping or rewriting assets. Unsupported extras/extensions/resources
   remain explicit blockers. This checkout has no local selection or city assets;
   verify a supported finished package when those are available, without selecting
   it or weakening the resource policy. See `MAP_NATIVE_VALIDATION.md`.
2. **Broaden route coverage beyond one straight seam.**
   The verifier now additionally requires a stable same-source road-join and
    inherited terrain-boundary crossing in both directions for expansion packages.
     Bounded coverage now groups eligible routes by boundary side and
    requires one passing route per planned side (up to four); uncovered sides are
    explicit, and a passing side cannot hide another blocked side.
   Whole-car collision/support preflight and actual grounded/on-road driving
    gate that route. Gentle curves have tangent-aligned support probes and use
    native path-following in both directions. Missing safe coverage remains
    review-required. Sharper bends, short roads, junctions, every crossing on a
    side and whole-map coverage remain future work.
3. **Exercise the explicit required-verification handoff.**
   `export --require-verification` now freezes and verifies the **final exported
   package identity**, retains parent/candidate artifacts and failed native
   receipts, and rechecks staged bytes before atomic publication. Resume may
   reuse a fresh receipt or obtain a new one for the same immutable package.
   `install --require-verification` requires a current receipt and exact expansion
   parent. Defaults remain unreviewed, and visual/rights approval and selection
   stay separate; this is not mandatory unattended promotion.
4. **Broaden the narrow finished-map preservation adapter.**
   The first static embedded-glTF override/layer adapter now exists for otherwise
   eligible generator-owned DEM blockouts, behind explicit `--preserve-reviewed`.
   It reserves whole envelopes, retains exact assets/descriptors/material choices,
   source collision and terrain, and requires actual native render-preservation
   evidence. Next exercise one supported real package when available and broaden
    explicitly tested finish/controller contracts. Bounded pipeline-choice and
    static opaque-presentation/lighting continuation now exist; added rows are
    explicitly unassessed, never newly templated. GLB migration, broader
    presentation, controllers and out-of-support objects remain blockers. A larger procedural
   blockout is not a replacement for reviewed content.
5. **Connect terrain-aware detailing.**
    The first shared whole-base exported-support qualifier is now connected to
    explicit street-fixture placement and the existing iteration/native gates.
    It rejects hidden holes/folds/height ambiguity and publishes local support
     records without changing reviewed props. The opt-in scenery batch can also
     use this support; no new DEM sidewalk adapter is implied.
   Inventory support requirements for buildings, sidewalks, vegetation and
   props; add shared adapters with whole-object clearances, contextual budgets
     and persistent placement state. Bounded street-fixture
    continuation now exists for new qualified-state reports, preserving old rows
    and assets while adding only safe new slots. It is not general expansion or
    state migration for every prop family. Reuse existing kits rather than adding
   competing generators.

### Larger remaining milestones

* Water, bridges, tunnels, open roofs/carports, complex sites and other unsupported
  structures need dedicated evidence/geometry adapters.
* Regional climate, vegetation, architecture and road-convention profiles;
  consistent contextual density without copying one test city's palette.
* Complete per-anchor choice/placement state across all prop families.
* Source-delta acquisition, immutable asset reuse, bounded dependency rebuilds,
  storage efficiency, chunking and streaming. Current expansion copies packages.
* Broader reconstruction quality checks, imagery rights/evidence handling and
  optional AI enrichment. Do not conflate procedural finish with reconstruction.
* Location-picker UI and separate-tool distribution after the core workflow
  and preservation contracts are reliable.

## Known limits and traps

* Default blockout assembly rejects reviewed overrides/layers. The explicit static
  adapter accepts only its bounded contract. Unsupported presentation/finish
  contracts, controllers, water/bridges/tunnels, open roofs/carports, GLB migration
  and constrained-support terrain still block. No private finished map was
  migrated in this checkout.
* Existing untextured parent surfaces can meet newly finished geometry at a
  visible material boundary. Preservation takes precedence over silent retrofit.
* `--replan` belongs to the lower-level cache assembler. It rechecks the same
  frozen parent/source evidence; it never waives source conflicts or terrain
  blockers. The resumable expansion job does not automatically replan.
* Godot imports must not mutate immutable checkpoints. The native verifier uses
  a private project and restores exact project settings after cold font import.
* Job fingerprints conservatively include offline tools/configuration. Concurrent
  unrelated tool edits can make a job stale. Do not weaken this check to reuse a
  development job; use an isolated snapshot or verify its exported package.
* Native receipts are external, unsigned integrity records bound to package,
   parent, runtime, verifier, engine and evidence hashes. They are not visual,
   source-rights or reconstruction approvals.
* The capture helper freezes nodes after its first process frame. The verifier
  now also supplies `--fixed-fps 60` to pin startup frame timing. Use that flag
  for direct isolated-script comparisons too; otherwise a few car pixels can
  differ even when map geometry is unchanged.
* Ordinary initial-job export adds a Python-validation record and changes the
  package manifest. A receipt for its internal stage is not automatically a
  receipt for the exported manifest.
* A job/package report may still say `native_validation=not_run` after external
  verification. Do not rewrite immutable content to hide that distinction;
  consult the separately bound receipt.

## Verification already performed

These are historical results, **not a substitute for checking a changed HEAD**:

* Latest native-gate focused suite: **15 tests passed**, including isolation,
  errors/timeouts/nonzero exits, structured evidence, preservation and freshness.
* Isolated native-gate development snapshot: **606-test run passed, 3 skipped**
  because optional private/local source fixtures were absent. This was not a
  combined full-suite run of every later lamp/iteration/tree change.
* Earlier expansion work passed a 600-test full suite, followed by 104 focused
  isolated coordinator tests and real CLI status/resume/export checks.
* Native flat and terrain-expansion gates passed with over 25 m driven in each
  direction, zero airborne frames, and inspected frozen captures. A genuinely
  shortened-road fixture returned review-required rather than success.
* The separate expansion fixture preserved nine inherited imported meshes and
  collision/data prefixes, verified new building collision/grounding and F6
  geography visibility, and drove 37.07 m across the seam without airborne
  frames, contacts or resets.
* A finished selected-map baseline passed direct integration and bounded driving,
   but the new full sandbox gate stopped at unsupported GLB resources. No assets
   were stripped and no candidate was selected.
* The subsequent native-resource adapter passed actual Godot 4.6.3 isolated
  import/integration/drive/capture gates on a synthetic GLB base scene, driving
  25.05 m each way with zero airborne frames; its receipt freshness check passed.
  Equivalent embedded glTF and external-BIN GLB packages passed the same native
  gates. Supplemental fixed-60-FPS frozen captures matched pixel-for-pixel across
  all three representations, for both overview and spawn.
  The overview shows the expected blockouts. The generic spawn camera is
  obstructed by a fixture building, so that capture is not a useful street view
  or visual approval. No local selection/package is available in this checkout.
* Current native-resource focused suite: 22 tests run, 21 passed, one skipped
  because this Windows account cannot create symlinks. Literal/encoded traversal,
  missing/unhashed dependencies, malformed GLB, unsafe metadata, executable
  resources, size budgets, byte preservation and receipt freshness were exercised.
* The initial generic seam gate passed actual Godot 4.6.3 import, integration,
  ordinary driving, bidirectional seam driving and fixed-rate frozen captures.
  It drove 35.05/35.03 m across both road and terrain boundaries, with zero
  airborne/off-road frames, contacts or resets and under 9 mm lateral error.
  Its final receipt freshness check passed. A second terrain-expansion fixture
  with no added road records passed ordinary driving but correctly returned
  `review_required` for missing seam coverage. Neither package was selected.
  Matched parent/candidate cameras retain the known clean-parent/new-finish
  material boundary; ordinary overview road aliasing is visible in both.
* Combined route/native focused suite: 30 tests run, 29 passed, one
  Windows symlink-privilege skip. Coverage includes alternate expansion shape,
  reordered/reversed features, finite budgets, unsupported/short/curved/gapped
  roads, missing seam evidence and unchanged inherited records.
* Required-verification handoff focused suite: 12 tests passed, including final
  export identity versus internal-stage receipts, retained failures, continuation
  after the original job is moved, current/stale receipt reuse, staged-byte
  freshness checks, snapshot preservation, CLI behavior and expansion parents.
  Actual Godot 4.6.3 verified exports and receipt-required installs passed for
  flat and terrain-expansion fixtures. Raw exports, verified outputs and installed
  assets were byte-identical; an explicit replay reused the single existing
  native attempt. A no-road-seam job failed two explicit handoff attempts,
  retained both review-required receipts and one unchanged final snapshot, and
  never published its output. No local map selection is configured here.
* Latest combined generator/expansion-job/native/route/handoff regression:
  64 tests run, 63 passed, one Windows symlink-privilege skip. This focused run
  checks the stable verified-handoff tree; it is not a completed full-suite result.
* Static reviewed preservation: 11 focused tests passed, covering budgets,
  unsupported formats/transforms/controllers, explicit associations, whole-object
  acquisition-buffer conflicts, source-change refusal, pinned job pause/resume,
  repeated expansion with reordered sources, asset/material/collision preservation,
  new-area redistribution approval reset and missing native proof rejection.
  Actual Godot 4.6.3 verification retained 17 inherited meshes, two reviewed
  instances and one source building collider; ordinary/seam driving passed.
  The final receipt freshness check passed. Matched frozen close-ups of the
  reviewed building and shared-kit bench were inspected; their geometry/materials
  remain unchanged while background terrain expands. A durable reviewed expansion
  job also passed required-verification export and receipt-required installation.
  All previews remain unselected; broad finished-map support is not implied.
  A later cold-import attempt exited `0xC0000005`; its failed receipt remains
  under the handoff attempts and did not publish an output. Do not strip assets
  or suppress nonzero engine exits to work around this unresolved engine warning.
  A subsequent explicit attempt passed with the same frozen asset bytes, and
  receipt-required installation passed again. Final portable-profile regression:
  27 tests passed (reviewed preservation, generator transfer and the earlier
  stale-preflight case). Full-suite validation of this final tree is separate.

Recent implementation checks used invented/mocked provider fixtures; they do
not establish live geographic coverage or redistribution rights. Existing source
warnings/skipped unsupported features are not resolved by passing smoke tests.

Useful local evidence prefixes: `work/generator_assembly_*`,
`work/generator_expansion_workflow_*`, `work/generator_native_gate_*`.
These are ignored and may not exist in another checkout. Older receipts can
correctly become stale after code/runtime changes.

## How to resume safely

1. Read this guide and the contracts above. Run `git status --short` and inspect
   recent commits; preserve unrelated or concurrent work.
2. Read **`city.local.json` again** before application. Other tasks have advanced
   the selected package during this work. No package name in a chat or old log
   is authoritative. Local cities, selection, imagery and caches stay out of Git.
3. Choose one bounded next slice with synthetic acceptance tests. If working on
   generation, review [MAP_EXPANSION.md](MAP_EXPANSION.md) and
   [TERRAIN_ELEVATION.md](TERRAIN_ELEVATION.md); for native changes read
   [MAP_NATIVE_VALIDATION.md](MAP_NATIVE_VALIDATION.md).
4. Test the current combined tree, then run relevant native import/integration,
   drive and identical frozen-camera comparisons. Record skips and review limits.
   Do not make live acquisitions or paid calls just to reproduce fixtures.
5. For selected-map application use [MAP_ITERATION.md](MAP_ITERATION.md) where
   supported. New generated content needs a fresh candidate and current receipt;
   recheck selection before any explicit reviewed promotion. If unsupported,
   retain selection and state the blocker. Documentation-only changes need no
   map rebuild or reload.
6. Update this guide with what changed, actual verification scope and the next
   unresolved capability. Commit/push when requested.

### Useful commands (PowerShell)

Use new output directories and log names; do not overwrite prior candidates.
See [MAP_GENERATOR.md](MAP_GENERATOR.md) for request/acquisition examples.

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator --help
.\.venv\Scripts\python.exe -m tools.map_generator status --job work\YOUR_JOB

.\.venv\Scripts\python.exe -m unittest tests.test_map_native_validation -v
.\.venv\Scripts\python.exe -m unittest tests.test_map_expansion_job tests.test_map_expansion_build -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --job work\YOUR_JOB --godot $Godot --output work\NEW_NATIVE_CHECK

# Expansion package verification requires its exact frozen parent:
.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --package cities\YOUR_CANDIDATE\city.json `
  --parent work\YOUR_EXPANSION_JOB\capture\parent\city.json `
  --godot $Godot --output work\NEW_PACKAGE_CHECK
```

### Relevant files

| Responsibility | Files |
|---|---|
| CLI, journals, transfer | `tools/map_generator.py`, `tools/map_acquisition.py` |
| Expansion planning/capture | `tools/map_expansion.py`, `tools/map_expansion_acquisition.py` |
| Expansion assembly/coordinator | `tools/map_expansion_build.py`, `tools/map_expansion_job.py` |
| Blocked passages and footbridge exclusions | `tools/map_passage_preservation.py`, `tools/map_constrained_preservation.py`, `tools/city_finish.py`, `tests/test_map_passage_preservation.py`, `tests/test_map_inherited_constraints.py` |
| Bridge support and drive evidence | `tests/godot_constrained_preservation.gd`, `tests/test_map_constrained_expansion.py`, `tests/export_constrained_expansion_fixture.py`, `tests/export_preservation_fixture.py` |
| Opt-in bridge approach paving and source validation | `tools/river_layout.py`, `tools/bridge_approaches.py`, `tests/test_bridge_approaches.py` |
| Native gates/resources/routes | `tools/map_native_validation.py`, `tools/map_native_resources.py`, `tools/map_drive_routes.py`, `tests/godot_generator_drive.gd`, `tests/test_map_native_validation.py`, `tests/test_map_drive_routes.py`, `tests/export_native_glb_fixture.py` |
| Required-verification handoff | `tools/map_handoff.py`, `tools/map_generator.py`, `tests/test_map_handoff.py` |
| Static reviewed preservation | `tools/map_reviewed_preservation.py`, `tests/test_map_reviewed_preservation.py`, `tests/export_reviewed_expansion_fixture.py`, `tests/godot_generator_preservation.gd` |
| Planter vegetation and wind | `tools/map_vegetation_preservation.py`, `tests/test_map_vegetation_preservation.py`, `game/foliage_wind.gd` |
| Pipeline/static finish state | `tools/map_finish_preservation.py`, `tests/test_map_finish_preservation.py`, `tools/city_pipeline.py` |
| Capability limits | `config/map_generator.json` |
| Synthetic expansion fixtures | `tests/export_expansion_build_fixture.py`, `tests/export_expansion_job_fixture.py`, `tests/godot_expansion_build_smoke.gd` |
| Selected-map iteration | `tools/city_iterate.py`, `docs/MAP_ITERATION.md` |
| Shared templates/props/materials | `config/building_templates.json`, `config/prop_kits.json`, `config/scenery_materials.json` |

### Commit landmarks

* `80f73c7`: standalone resumable generator and automation roadmap.
* `b503aa0`: bounded resumable OSM/elevation acquisition.
* `cb2d26b`: preservation-safe expansion capture and limited assembly.
* `3a498d4`: resumable expansion coordinator and offline export.
* `0aa5fc9`, `07b64fc`: related tree anatomy and street-height/clearance work.
* `40c1979`: native gates, selected-map iteration, lamps and urban surfaces;
   all then-outstanding tracked/untracked work committed and pushed.
* `1378f62`: bounded GLB/native dependencies, bidirectional expansion-seam gates
  and fixed-rate captures. Verified-handoff policy is the subsequent work slice.
* `37ad174`: resumable opt-in native-verified final export/install handoff.
