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
   materials, verifier scripts and manifest-listed package resources. Neither the
   selected project nor immutable job checkpoints receive engine import sidecars.
3. Cold import with the custom UI theme temporarily disabled in the sandbox
   until its fonts are imported; then exact project configuration is restored and
   a second import must pass. Engine errors are not suppressed.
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
   obstacle clearance before driving a chosen route **both ways**. Both crossings,
   grounded/on-road travel, lateral error, contacts and resets are recorded.
   A passing ordinary road smoke cannot substitute for missing seam coverage.
7. Fixed-60-FPS, frozen-clock overview/spawn captures. Expansion baseline and candidate use
   the identical camera plan. Capture existence/PNG integrity is checked; image
   quality still requires a person to inspect it.

Each native process has a 240-second timeout. Runtime snapshots are bounded to
10,000 files/512 MiB; each package is bounded to 8,192 assets/2 GiB. Drive search
examines at most 64 sufficiently long candidate spans. Curved, short, obstructed
or unsupported roads can leave no suitable span: that records `review_required`,
not a passing drive. The output retains logs and a failed/pending receipt.

Seam planning considers at most 64 same-source record pairs from 8,192 road
records (512 points per centerline), with 25–80 m routes, 8 m approach/departure
margins and support samples no more than 1 m apart. Native checking examines at
most 64 routes, including a conservative 1.8 × 3.4 m car envelope and corner
support probes. Only one safe route is driven; this does not cover every seam,
curves, junctions or the complete road network. Missing/short/curved/unconnected
routes, unsupported support-grid formats and exhausted search budgets remain
review-required. No nearest-road association or access claim is inferred.
The external receipt hashes `seam_routes.json` and `seam_drive.json`; freshness
checking also requires the seam gate and fingerprints its planner/terrain inputs.

The native snapshot has its own bounded data-only profile, separate from the
stricter generator export/install profile. It accepts glTF 2.0 and GLB 2.0,
embedded buffers/images, and explicitly hashed package-local `.bin`, PNG and JPEG
dependencies. Bytes and resource associations are copied unchanged; unlisted
files and import sidecars are never copied. No URL fetching, traversal, encoded
path aliases, package scripts, Godot scenes/resources, extensions or unknown glTF
extras are accepted. Only the existing `inferred`/`surface_roles` extras are
supported. Unsupported packages are rejected, not stripped or converted.

Each resource is limited to 128 MiB and glTF JSON chunks/manifests to 16 MiB,
within the package-wide limits above. GLB headers, chunk layout and embedded BIN
lengths are checked before import. Godot still validates mesh/image semantics;
this is a narrow trusted-source snapshot adapter, not a general hostile-file
sandbox. Export/install policy is unchanged and still rejects GLB.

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

Existing `export`/`install` commands still permit unreviewed candidates; they do
not assert native approval. There is no new promotion command, implicit
`--reviewed` flag, or automatic visual-review state. Explicit native invocation
and receipt checking are connected to the CLI, not yet mandatory pipeline stages.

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
