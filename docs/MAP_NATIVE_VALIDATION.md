# Native smoke gates for generator packages

Native verification is an explicit offline operation. It never generates content,
downloads sources, changes `city.local.json`, or supplies visual/rights approval.

```powershell
# Verify a completed generator/expansion job:
.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --job work\my_expansion_job --godot $Godot --output work\native_check_1

# Or verify an exported package. Expansions require the exact frozen parent:
.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --package cities\expanded\city.json --parent work\my_expansion_job\capture\parent\city.json `
  --godot $Godot --output work\native_check_2

.\.venv\Scripts\python.exe -m tools.map_generator check-verification `
  --package cities\expanded\city.json --parent work\my_expansion_job\capture\parent\city.json `
  --godot $Godot --receipt work\native_check_2\verification.json
```

Use a new output directory for every attempt. In-project outputs must be under
ignored `work/`, outside the immutable job/package. External output directories
are also supported. Capture-only acquisition jobs have no playable candidate.
Job verification uses the normal strict job source/toolchain checks. Exported
package verification does not require its old offline generator to be unchanged.

## What runs automatically

1. Python package validation; expansion parent identity, inherited asset hashes,
   map/collision prefixes, glTF array prefixes, spawn and coordinate-frame checks.
2. A private project snapshot under the output folder, with copied runtime,
   materials, verifier scripts and manifest-listed package resources. The
   [surface texture generator](SURFACE_MATERIALS.md) authors a `.png.import`
   file for each packed map under `assets/materials/surfaces/`. These runtime
   settings are hashed, copied and checked after import. Default editor
   settings change mipmaps, alpha processing and normal maps. No import
   settings come from city packages. The selected project and immutable
   job checkpoints receive no engine-generated files.
3. Cold import with the custom UI theme temporarily disabled in the sandbox
   until its fonts are imported. Restore the exact project configuration,
   import any [large batches](#large-embedded-scenes) individually, and run
   a final import of the complete project. Engine errors fail verification.
4. Native integration: package initialization, visual toggles and collision
   consistency using the existing generic integration smoke.
5. Deterministically choose one clear straight 40 m mapped-road span. Sample
   native road support and a conservative car envelope, then use throttle/steering
   to drive at least 25 m in both directions. Floor loss, contacts or resets fail.
   Legacy synthetic flat maps use their ground collider beneath the mapped road;
   terrain-aware maps require actual road-deck support. The receipt records which.
6. For expansions, a separate seam gate joins only explicitly same-source
   inherited/added road endpoints (0.1 mm numerical tolerance). It plans stable
   straight routes crossing both that road join and the inherited rectangular
   terrain boundary. Native collision probes check whole-car road support and
    obstacle clearance before driving one chosen route **both ways for each
    planned boundary side** (up to four). Both crossings,
   grounded/on-road travel, lateral error, contacts and resets are recorded.
   A passing ordinary road smoke cannot substitute for missing seam coverage.
7. Fixed-60-FPS, frozen-clock overview/spawn captures. Expansion baseline and candidate use
    the identical camera plan. The overview uses the map's elevation-aware
    target and terrain height range, and scales its near plane to the view
    extent to improve depth precision. Capture existence/PNG integrity is
    checked; image quality still requires a person to inspect it.

For explicit static-reviewed expansion, `inherited_visuals` is an additional
mandatory native gate. It compares actual inherited imported geometry, transforms,
visibility, material/texture signatures and source building colliders across parent
and candidate, not just file hashes. Missing/failed evidence cannot be replaced by
an ordinary integration/drive pass. Up to four deterministic reviewed-object
close-up cameras supplement the identical parent/candidate frozen views.
Supported pipeline/presentation parents require this gate even with no visual
overrides. It also checks unchanged sun/ambient settings and non-shrinking fitted
shadow coverage. Python preservation checks require exact inherited choice rows,
frozen recipe/catalog snapshots, valid continuation lineage and explicit new-area
reviews; a copied archive with a silently changed active state is insufficient.

For [blocked building passages](MAP_EXPANSION.md#inherited-blocked-passages),
the same native gate compares base meshes and building colliders even on a
parent without visual overrides. Up to four `blocked_passage_` cameras are
chosen in source ID order. Each looks toward a mapped end along the road
line. If a building blocks that sightline, the planner tries the other
end. If neither is clear, it records an overhead view and lists the source
in `overview_only_source_ids` for closer inspection. `uncaptured_source_ids`
lists roads beyond the camera budget. Both frozen images and each planned
camera must be present when rechecking the receipt. Only already modeled
passages receive a passage drive.

The inherited render check requires one active building body per inherited
building with matching source metadata. Each footprint triangle must have
an enabled six-point convex collision shape. A previously split building
uses its surviving wing triangles. The verifier compares the actual body
and shape data and checks the reported collider count against the parent
map on receipt replay. Bridge-bearing expansions also require the complete
[whole-car support report](CONSTRAINED_EXPANSION.md#verification-and-review).

Water-aware imports with modeled bridges that opt into
[angled bridge approaches](CONSTRAINED_EXPANSION.md#angled-bridge-approaches-on-new-imports)
run the bridge gate on the first package, including when all ends are
straight or require review. The verifier checks `bridge_drive.json` and
both drive directions for every modeled bridge. Expansions continue to use
`inherited_bridge_drive.json`. Each applied join needs its `bridge_join_`
camera and frozen PNG, with both images required on expansion. A missing
camera, incomplete support batch or altered drive record prevents verified
handoff.

Standalone packages with `bridge_finish` also require `bridge_drive.json`,
including on older road layouts without approach joins. Each new rail layer
needs its `bridge_` close-up. The [selected-map workflow](MAP_ITERATION.md)
runs the same support and drive test when it applies coping. It captures
both the original and finished rails before running the support test so
that the images remain available if an approach needs review.

For [inherited rail coping](MAP_EXPANSION.md#inherited-bridge-rail-coping),
`inherited_visuals.json` records the imported triangle count, detail
texture and shader strength for each coping scene. For
[base ground materials](MAP_EXPANSION.md#inherited-base-ground-materials)
it records the active texture and strength on every changed mesh. The
verifier checks these readings against the offline inventory on both
verification and receipt replay. Each `bridge_finish_` and `ground_finish_`
camera requires a baseline and candidate PNG. Inspect the rail tops and
bank faces in the paired images. A historical no-op ground pass has no
visible change to capture. The bridge support and drive checks still apply.

The verifier also checks added road collision faces and building footprints
against the same reviewed reservations used during assembly. For
[planter vegetation](MAP_EXPANSION.md#inherited-planter-vegetation), the
native report lists triangle counts by role, the surfaces controlled by
wind and the leaf-spray setting for each scene. The gate exercises the
controller clock, checks textures and bending parameters, and requires
static trunks and bases. The receipt includes matching `vegetation_` views
from the parent and candidate.

For [shared natural planting](MAP_EXPANSION.md#inherited-natural-planting),
Godot checks the static park and riverbank meshes for visible, textured
surfaces, two-sided park foliage and absence of wind shaders and added
collision. Physics rays check each tree and cluster anchor and each park
root tip. The imported triangle totals by material role, anchor counts
and root counts must match the independently measured batch. Up to six
`natural_planting_` cameras sample mapped sources and bank kinds. Both
images from each matched pair and the camera plan are required at handoff.

Each native process has a 240-second timeout. Runtime snapshots are bounded to
10,000 files/512 MiB; each package is bounded to 8,192 assets/2 GiB. Drive search
examines at most 64 sufficiently long candidate spans. Curved, short, obstructed
or unsupported roads can leave no suitable span: that records `review_required`,
not a passing drive. The output retains logs and a failed/pending receipt.

Seam planning considers at most 64 same-source record pairs from 8,192 road
records (512 points per centerline), with 25–80 m routes, 8 m approach/departure
margins and support samples no more than 1 m apart. Native checking examines at
most 64 routes per planned side, including a conservative 1.8 × 3.4 m car envelope
and corner support probes. Stable east/north/south/west groups use the package's
`x=east, z=south` frame. Every planned group must pass; one passing side cannot
hide another blocked side. An exhausted planning budget blocks coverage even
when an earlier candidate is drivable. Expanded sides without supported planned
routes are listed as `uncovered_boundaries`, not silently counted as tested.
Straight routes are tried first. A gently curved seam route follows the mapped
centerline, with at most 12° of turn at any vertex and headings within 35° of
the overall route direction. Godot aligns the car-envelope probes to the local
path and steers the car along that path in both directions. The car must cross
the road join and the actual terrain boundary with no off-road or airborne
frames, contacts or resets, and at most 0.75 m of lateral error.

This samples one route per planned side. Sharp bends, junctions, short or
disconnected approaches, unsupported support grids and exhausted search
budgets can still require review. No nearest-road association or access claim
is inferred.
The external receipt hashes `seam_routes.json`, aggregate `seam_drive.json` and
per-side plans/results under `seams/<side>/`. Aggregate results retain partial
evidence on a later failure. Freshness checking recomputes the obligations,
requires each side's native gate and rejects omitted/duplicated/cross-side
evidence. Runtime/planner/terrain changes invalidate earlier receipts.

```powershell
# Larger synthetic acquisition leaves whole-car room beyond both seam windows.
.\.venv\Scripts\python.exe -m tests.export_reviewed_expansion_fixture `
  --suffix boundary_coverage --finished --wide-seams
```

The earlier narrow fixture is intentionally not repaired in place: under this
broader gate its east side passes but its west side needs review because the
car envelope extends beyond the road endpoint. Keep that failed evidence;
do not reduce support clearances to recover the old one-route approval.
The wider finished fixture passed actual Godot 4.6.3 east and west drives in both
directions (four cases), ordinary drive/integration and inherited-render/lighting
preservation. The north side remains explicitly uncovered. A fresh receipt was
accepted; evidence is under `work/boundary_coverage_native_wide_v1/` in the seam
coverage worktree. The narrower fixture's retained failed attempt is under
`work/boundary_coverage_native_v1/`. Matched overview captures retain the baseline
road/ground speckling; this work does not claim to resolve that visual warning.

To build and verify an isolated gently curved east seam:

```powershell
.\.venv\Scripts\python.exe -m tests.export_expansion_build_fixture `
  --curved-seam --suffix curved_review
.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --package cities\generator_assembly_expanded_preview_curved_review\city.json `
  --parent cities\generator_assembly_parent_preview_curved_review\city.json `
  --godot $Godot --output work\curved_review
```

The synthetic `curved_seam_v4` package passed Godot 4.6.3 native verification:
35.12 m in each direction, with 5.3 cm peak lateral error and zero airborne or
off-road frames, contacts or resets. Its matched captures show the curved
extension and inherited spawn area; terrain and road speckling remain visible.
The earlier bend was correctly rejected for missing car-envelope support in
the exported road collision. A separate two-sided straight fixture also passed
all four seam drives. Current receipts are under `work/curved_seam_native_v6/`
and `work/straight_seam_curve_regression_wide_v3/`; no package was selected.
The stable-tree Python regression across route planning, seam coverage, native
verification, expansion assembly and verified handoff ran 65 tests: 64 passed
and one Windows symlink-privilege test was skipped. Evidence:
`work/curved_seam_regression_v2/summary.json`.
The full four-worker Python regression on `2fe11d6` ran 762 tests in 1217.5 s:
735 passed, 27 skipped, and zero failures. Evidence:
`work/curved_seam_full_release_v1/summary.json`. This run predates the separate
road-bend geometry change.

The native snapshot has its own bounded data-only profile, separate from the
stricter generator export/install profile. It accepts glTF 2.0 and GLB 2.0,
embedded buffers/images, and explicitly hashed package-local `.bin`, PNG and JPEG
dependencies. Bytes and resource associations are copied unchanged; unlisted
files and package import sidecars are never copied. No URL fetching, traversal, encoded
path aliases, package scripts, Godot scenes/resources, extensions or unknown glTF
extras are accepted. Only the existing `inferred`/`surface_roles` extras are
supported. Unsupported packages are rejected, not stripped or converted.

### Matched water and approved building checks

For a reviewed expansion with inherited water presentation, the native
probe checks the visible surface, river shader, shoreline texture and bounds.
It advances and resets the flow clock, disables the controller to check
restoration of the original materials and sky, then re-enables it with the
clock frozen. The recorded backdrop determines whether Godot must retain
the original sky or bind the inherited basin shader. A receipt must match
the shoreline hash, triangle count, backdrop and clock result, and include
both sides of the shore and horizon views.

For each [packaged replacement](MAP_EXPANSION.md#previously-approved-building-replacements),
the probe checks the visible shell and its translation, counts imported
triangles and original collider shapes, and verifies that all replaced
meshes remain hidden. The receipt must preserve those counts by building ID
and both images from each recorded inspection camera. A total across the
batch cannot establish the correct bindings.

### Combined expansion bases

`indexed_expansion_base_v1` covers `expansions/<key>/combined.gltf` files
over 16 MiB and up to 32 MiB, including archived bases. Portable transfer
and isolated native inspection check the assembly namespace, report,
source cache binding and scene ownership. They index the archived parent,
additions and result and repeat the merge on metadata and fingerprints of
the original encoded buffers. A different order, payload or merge fails.
These files must use the flat offline exporter layout with at most 4,096
nodes, meshes and materials each and 16,384 accessors. The 16 MiB metadata
and existing buffer limits still apply. Visual descriptors cannot use
these combined files as replacement or scenery assets.

### Large embedded scenes

The ordinary file limit is 128 MiB. Manifests, GLB JSON chunks and ordinary
glTF documents are limited to 16 MiB. For larger flat triangle scenes from
the offline exporter, `tools.embedded_geometry` memory-maps the original
file, fingerprints its embedded buffers and parses up to 16 MiB of metadata.
It accepts at most 64 buffers of up to 40 MiB decoded each. Apart from
[combined expansion bases](#combined-expansion-bases), the limits are
128 nodes and 2,048 accessors. Geometry checks decode individual buffers after confirming
their fingerprints.

Above 128 MiB, `large_embedded_scene_import_v1` accepts only flat `.gltf`
visual batches and archived revisions from the offline exporter. The maximum
file size is 384 MiB. Base scenes, GLB, transforms, external dependencies,
import hints, shared or overlapping arrays and unaccounted payload tails are
outside this profile. Each mesh must have its own named two-sided material
and a single position/normal/index triple with sequential triangle indices.
The reader checks every buffer, including superseded arrays, for finite
values, exact extrema, unit normals and valid indices. A superseded original
mesh can contain indexed quads.

Per package, the large scenes together have these limits:

| Measure | Maximum |
|---|---:|
| Files, including inactive archives | 4 |
| Decoded buffers, including superseded geometry | 640 MiB |
| Imported triangles per scene | 1,200,000 |
| Imported triangles across all large files | 3,000,000 |
| Active triangles across all large scene placements, counting repeats | 1,200,000 |

The native snapshot and portable transfer share these checks and the
8,192-asset, 2 GiB package limit, including the manifest's bytes. Both copy
the original files with all their history. The final generator validation
record must fit too. Reviewed expansion applies its own cumulative geometry
limits to the complete visual inventory.

During isolated verification, the bootstrap project contains only ordinary
files. Each subsequent `large_import_NN` process sees one additional large
file, in sorted snapshot path order. Copies of the same asset in the parent
and candidate require separate imports. The `large_scenes` gate loads every
imported scene, including inactive history. Godot checks the visible mesh
children, identity transforms and two-sided materials and reports the source
hash and triangle count per mesh in `large_scenes.json`. Receipt checks
recompute the expected inventory, file hashes and counts from both packages
and require the ordered import gates, logs, matching readback, camera plan
and captures for both sides of an expansion. The limits bound input size
and simultaneous new imports. The editor's memory use still depends on the
imported content and host.

Use the same Godot build to import both sides of a visual comparison.
The local project may still load scenes imported by an older editor.
Godot 4.5 and 4.6 can produce different vertex order and automatic levels
of detail from identical glTF bytes. A matching renderer version alone
does not establish a matching import. Compare the two fresh snapshots
first and preserve the local cache for diagnosis if it differs.

To exercise this with the shared street-furniture kit, a historical batch
and two placements of the active scene, use a fresh suffix. The fixture
subdivides the same surfaces and appends revisions in different triangle
orders. Both generated files exceed 128 MiB. The second expansion reverses
source enumeration. Allow several GiB of free disk space for the copies.

```powershell
.\.venv\Scripts\python.exe -m tests.export_large_scene_fixture --suffix sample
$Map = "work\large_expansion_sample"
.\.venv\Scripts\python.exe -m tools.map_generator verify --godot $Godot `
  --parent "$Map\parent\city.json" --package "$Map\first\city.json" --output "$Map\check_first"
.\.venv\Scripts\python.exe -m tools.map_generator verify --godot $Godot `
  --parent "$Map\first\city.json" --package "$Map\repeat\city.json" --output "$Map\check_repeat"
```

### GLB dependencies

GLB headers, chunk layout and embedded BIN lengths are checked before import.
Godot still validates mesh and image semantics. This profile assumes trusted
sources. Export and install reject general GLB; the inactive archived occupancy
export has its own narrow evidence contract.

Network-free native fixture:

```powershell
.\.venv\Scripts\python.exe -m tests.export_native_glb_fixture `
  --job work\glb_fixture_job --output work\glb_fixture_export
.\.venv\Scripts\python.exe -m tools.map_generator verify `
  --package work\glb_fixture_export\city.json --godot $Godot --output work\glb_check
```

## Receipt and approval boundaries

`verification.json` records checks, bounded drive metrics, integration results,
package/parent identity, runtime and verifier fingerprints, executable hash and
log/capture hashes. `check-verification` rejects stale inputs or changed evidence.
These are unsigned integrity records, not attestations.

Receipts remain outside the package. Job reports and previously exported Python
validation records are immutable and may still say `native_validation=not_run`;
the separate receipt identifies the exact bytes actually checked. In particular,
ordinary initial-job export adds a Python-validation record, so verify the final
exported package when its identity is needed for downstream handoff.

Default `export`/`install` still permit unreviewed candidates and do not assert
native approval. An **opt-in required-verification handoff** is now available:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator export `
  --job work\my_completed_job --output work\verified_export `
  --require-verification --godot $Godot --verification-work work\my_handoff
```

The same three options are accepted by `run`, `acquire`, `expand`, and `resume`
for playable jobs. They apply the same handoff gate to the result of generation.
Use `export` by itself to verify an already completed job or reuse a retained
handoff snapshot after the original job is archived.

`--verification-work` retains an immutable **final exported** candidate (including
the ordinary Python-validation record), an exact parent snapshot for expansion,
separate native attempts/failed receipts and an atomic `handoff.json`. Only after
native verification and a freshness check on the staged copied bytes does the
new output directory appear. No receipt is inserted into the package manifest,
which would change its checked identity. The command prints its external receipt.

Rerun the same command/work directory after failure, or choose a new output
directory to hand off the same verified revision again. A current receipt is
reused without invoking Godot; stale evidence/engine/runtime results in a retained
reuse-rejection record and a new explicit native attempt. Failed receipts and
unrecorded attempts are never overwritten or adopted as completed work. Once the
final candidate/parent snapshot is recorded, continuation needs those frozen
artifacts, not the original job or source folders. Snapshot changes block instead
of regenerating them. New snapshots still use the ordinary strict job checks and
do not run acquisition/generation or weaken stale-job fingerprints.

For required-verification installation:

```powershell
$Handoff = Get-Content work\my_handoff\handoff.json -Raw | ConvertFrom-Json
$Receipt = Join-Path work\my_handoff $Handoff.current_receipt
.\.venv\Scripts\python.exe -m tools.map_generator install `
  --package work\verified_export\city.json --output cities\verified_revision `
  --require-verification --godot $Godot --receipt $Receipt
# Expansions also require:
# --parent (Join-Path work\my_handoff $Handoff.snapshot.parent)
```

Install checks the receipt before copying and again on staged bytes before
atomic publication. Missing, failed, stale or internal-stage-only receipts cannot
authorize a changed final export. The strict export/install resource profile
still excludes general GLB, even after a successful native check. The CLI
rejects verification arguments without the explicit flag.

The focused handoff suite passed 12 tests. Actual Godot 4.6.3 verified exports and
receipt-required installs passed for flat and terrain-expansion fixtures, with
byte-identical raw/verified/installed package files. Replay reused the same native
attempt. A terrain expansion with no road seam failed two explicit attempts,
retained both review-required receipts and its unchanged candidate, and published
no output. Evidence is under `work/verified_handoff_*`; packages remain unselected.
The combined generator/expansion-job/native/route/handoff regression subsequently
ran 64 tests: 63 passed, one Windows symlink-privilege skip.

The static reviewed adapter adds 11 passing focused tests. Actual Godot 4.6.3
preservation evidence retained 17 inherited meshes, two reviewed instances and
one source building collider, alongside passing ordinary/seam drives and a
current receipt. Matched frozen building/bench close-ups were inspected. A
durable reviewed expansion job passed verified export and receipt-required
installation as well. Local evidence is under `work/reviewed_expansion_native_final_v1/`
and `work/reviewed_adapter_handoff_v1/`; no selected real map was migrated.
One later cold import exited with Windows access violation `0xC0000005` without
an engine error message. Its failed receipt/log were retained and publication
was blocked; this engine-level failure is not suppressed or treated as approval.
A subsequent explicit attempt passed without changing the frozen assets and was
installed with a fresh receipt. The final portable-profile/generator/preservation
regression passed 27 tests, including archived-resource/external-texture rejection.

The bounded pipeline/static-finish fixture also passed actual Godot 4.6.3
verification, retaining 17 inherited meshes, two reviewed instances, one building
collider and effective lighting. Both directions of the tested straight seam
passed. Matched frozen building/bench captures were inspected; this is a
synthetic preservation review, not real-map reconstruction or rights approval.
Verified export, replay and receipt-required installation were byte-identical;
replay reused the single passing native attempt. Evidence is under
`work/finish_state_native_final_v2/` and `work/finish_state_handoff_v1/`.
`cities/finish_state_portable_preview_v1` is an installed, **unselected** preview.
No local map application was possible because `city.local.json` was absent.

This policy does not apply implicitly to `run`, `acquire`, `resume` or capture-only
cache export. Generate first, then use the explicit verified export when desired.
There is still no promotion command, implicit `--reviewed` flag, visual/rights
approval or selection change.

This bounded drive does **not** establish full-map traversability, legal access,
turning/junction quality or coverage of every expansion seam. The separate
expansion fixture remains useful for preservation/grounding/toggle checks.
Fixed-camera PNGs are evidence for review, not automated reconstruction scoring.

## Verification exercised

The new runner has 15 focused Python tests covering isolation, job resolution,
expansion preservation, timeouts/nonzero exits, structured reports, required
captures, runtime/package/engine freshness and evidence tampering. Actual native
checks passed on both a synthetic flat blockout and a mocked-provider terrain
expansion, with over 25 m driven in each direction and zero airborne frames.
A shortened-road fixture correctly required review instead of passing.

The GLB follow-up runs 22 focused tests (21 passed, one symlink-privilege skip).
Actual Godot 4.6.3 gates passed for embedded glTF, embedded GLB and external-BIN
GLB fixtures; fixed-60-FPS supplemental captures were pixel-identical. The initial
comparison without fixed startup timing differed in 38 car pixels; the verifier
now also supplies `--fixed-fps 60` for captures. The generic spawn view
is obstructed in this fixture, so neither capture equality nor gate success
constitutes visual approval.

The straight-seam follow-up passed actual Godot 4.6.3 gates with 35.05/35.03 m
driven across both boundaries, zero airborne/off-road frames, contacts or resets,
and less than 9 mm lateral error. A fresh receipt check passed. The negative
fixture with no added road records passed ordinary road driving but correctly
returned `review_required` for seam coverage. Matched frozen parent/candidate
views were inspected; the inherited clean/new-finish material boundary remains.
Evidence is local under `work/native_seam_routes_final/` and
`work/native_seam_missing_route/`; these are synthetic, unselected packages.
The combined route/native Python suite ran 30 tests: 29 passed, one skipped
because Windows symlink creation was unavailable. Existing receipts predate the
new planner/runtime fingerprints and need fresh verification, not edited hashes.

Historically, the selected finished map was retained. Its direct integration and
bounded drive checks passed, but full sandbox verification stopped at GLB assets.
The new native resource adapter removes that specific format limit; it does not
establish support for every resource/extension in that private package. This
checkout has no `city.local.json` or local city packages, so selected-map
application/verification remains unavailable here.
Logs, failed attempts, receipts and captures remain under
`work/generator_native_gate_*`; no live source acquisition or map promotion occurs.
