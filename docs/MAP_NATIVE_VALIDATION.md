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
6. Frozen-clock overview/spawn captures. Expansion baseline and candidate use
   the identical camera plan. Capture existence/PNG integrity is checked; image
   quality still requires a person to inspect it.

Each native process has a 240-second timeout. Runtime snapshots are bounded to
10,000 files/512 MiB; each package is bounded to 8,192 assets/2 GiB. Drive search
examines at most 64 sufficiently long candidate spans. Curved, short, obstructed
or unsupported roads can leave no suitable span: that records `review_required`,
not a passing drive. The output retains logs and a failed/pending receipt.

This first native adapter uses the strict generator package-transfer profile:
embedded glTF and registered data/image formats, now including plain-text licence
files. Packages carrying GLB or other unsupported resources require a broader
native snapshot adapter; they are not silently rewritten or stripped.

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
turning/junction quality or expansion-seam coverage. The separate expansion seam
fixture remains useful; automatic generic seam-route planning is still needed.
Fixed-camera PNGs are evidence for review, not automated reconstruction scoring.

## Verification exercised

The new runner has 15 focused Python tests covering isolation, job resolution,
expansion preservation, timeouts/nonzero exits, structured reports, required
captures, runtime/package/engine freshness and evidence tampering. Actual native
checks passed on both a synthetic flat blockout and a mocked-provider terrain
expansion, with over 25 m driven in each direction and zero airborne frames.
A shortened-road fixture correctly required review instead of passing.

The selected finished map was retained. Its direct integration and bounded drive
checks passed, but full sandbox verification stopped at its unsupported GLB
assets. This is an adapter limitation, not a licence to strip those assets.
Logs, failed attempts, receipts and captures remain under
`work/generator_native_gate_*`; no live source acquisition or map promotion occurs.
