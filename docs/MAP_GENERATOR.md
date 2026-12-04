# Separate offline map generator: first CLI slice

`python -m tools.map_generator` is the first implementation of the
[unattended-generation plan](AUTOMATED_MAP_GENERATION.md). It is a separate
offline CLI entry point sharing the framework repository, **not yet a packaged
desktop application**. The game does not invoke it.

## Supported now

* Cached normalized GeoJSON + licensed source manifest -> generated blockout ->
  Python validation -> portable data-only directory export.
* Cached DEM dependencies are copied and hashed; real-area requests require
  elevation. Only explicitly synthetic fixtures may omit it.
* Frozen source snapshots, configuration and toolchain fingerprints.
* Canonical stable-ID feature ordering, fixed-input byte-reproducible exports.
* Atomic journals, completed-stage hash checks, independent attempt directories,
  interruption/resume and an OS-owned single-writer job lock.
* Installation into a new game `cities/` revision without selecting it.
  Only manifest-listed files are copied.
* Fresh hashed detail-coverage JSON/SVG inventory for each new blockout.

**Not implemented:** live acquisition coordination, location picker, AI/imagery,
terrain-aware detailing, props/density generation, expansion, automatic native
quality gates or promotion. The existing acquisition/finish tools remain separate.
No new provider requests, paid inference or rights approvals occur here.

## Try the network-free synthetic handoff

From the framework root, using new job/export/install directories:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator run `
  --request examples\generator_fixture\request.json `
  --job work\generator_fixture_job --output work\generator_fixture_export

.\.venv\Scripts\python.exe -m tools.map_generator install `
  --package work\generator_fixture_export\city.json `
  --output cities\generator_fixture_preview

$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path . --import --quit
& $Godot --path . -- --city=res://cities/generator_fixture_preview/city.json
```

The last command opens the imported map for **one launch**. It does not change
`city.local.json` or replace the selected map. It is an invented CC0 blockout,
not a reconstruction of a real location.

Use `install --game-root <project>` when installing into another compatible game
project. Export directories can be copied to another machine; playing an
installed export does not require the generator's Python environment, original
source folders, job cache or credentials. It still requires the compatible
game/runtime and its normal shared assets.

## Request schema, version 1

Paths are relative to the request file (absolute local paths are also accepted):

```json
{
  "schema_version": 1,
  "id": "my_map",
  "name": "My Map",
  "input": "capture/layout.geojson",
  "manifest": "capture/manifest.json",
  "config": "../../config/map.json",
  "quality": "blockout",
  "seed": "my-scenery-seed"
}
```

`config` is optional and defaults to the shared map configuration. `quality`
defaults to `blockout`, the only accepted tier. `seed` defaults to
`open-corners-v1`; it is recorded for future scenery, **not used to randomize
mapped geometry**. Unknown fields/tiers and duplicate/missing feature IDs fail.

The cached manifest must supply attribution, license, source URL and a fixed
`origin_lon_lat`. Elevation and its declared tile dependencies must be local,
valid and hash-consistent. Terrain inheritance requests are explicitly rejected:
this coordinator does not yet preserve reviewed assets during expansion.
The initial aggregate cached-input budget is 128 MiB.

## Jobs and replay

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator status --job work\generator_fixture_job

.\.venv\Scripts\python.exe -m tools.map_generator resume `
  --job work\generator_fixture_job --output work\generator_fixture_reexport
```

`run` requires a new job directory. `resume` uses its frozen inputs, not the
original request or source paths, and requires a new export destination.
Successful stages are verified and reused; failed/running stages retry into new
attempt directories. Old attempts remain available for diagnostics.
Ctrl+C records interruption where possible; process death releases the OS lock
and an abandoned running stage can be resumed.

Changes to locked inputs, completed stage files or the recorded framework/
Python/dependency fingerprint fail rather than silently regenerate different
results. The initial fingerprint conservatively covers all Python generators
and shared JSON configuration, so even unrelated changes may require a new job.
This is a scoped same-toolchain guarantee, not cross-platform GPU equivalence.

The journal records failures by exception type, not provider bodies or secrets.
Initialization failures leave an inspection directory but may have no resumable
journal; fix the request and use a new job directory.
This slice has no parallel stage execution, retry loop or network access.

## Output and review boundary

Exports retain the existing version-1 `city.json` package contract, plus:

* `generator.json`: recipe, source hashes and generator/toolchain identity.
* `generator_validation.json`: Python validation, terrain status, counts,
  skipped features, source warnings and remaining quality limitations.
* `sources/original_layout.geojson`: original source order/bytes, alongside the
  canonical generation input already archived by the package builder.

Different raw feature orders intentionally produce different source hashes even
when canonical geometry and spawn agree. Paths, attempt names and timestamps
do not enter the deterministic export metadata.

Completed jobs are marked `completed_with_review`. Export/install **does not**
approve native behavior, appearance or redistribution. The report explicitly
marks native validation `not_run` and visual review `pending`; separate native
checks do not silently rewrite that historical receipt.

The initial transfer profile accepts JSON/GeoJSON, Markdown, PNG, coverage SVG and embedded
glTF 2.0, retaining only known `inferred`/`surface_roles` extras and rejecting
extensions, external glTF dependencies, scripts, invalid hashes and escaping
paths. It is deliberately narrower than the general runtime package format.
This is directory transfer, not arbitrary archive extraction or a general
untrusted-asset sandbox. Only import sources you trust; manifests are integrity
records, not authenticated signatures.

For this particular synthetic fixture:

```powershell
& $Godot --headless --fixed-fps 60 --path . `
  --script res://tests/godot_map_smoke.gd `
  -- --city=res://cities/generator_fixture_preview/city.json

& $Godot --headless --path . `
  --script res://tests/godot_building_integration_smoke.gd `
  -- --city=res://cities/generator_fixture_preview/city.json
```

The map smoke tests fixture-specific driving, collision and reset behavior;
it is not a generic route validator for arbitrary maps. Real-area exports need
appropriate native route/support tests and frozen-camera visual review before
explicit selection. Existing selected content is never rebuilt or replaced by
this blockout-only tool.

**Selected-map integration limit:** this entry point creates fresh packages; it
is not a `tools.city_iterate` adapter and cannot safely regenerate a selected
finished package's reviewed layers. Use selected-map iteration tools where
available for that workflow. Their framework inventory can record this new shared tool
without rebuilding or replacing existing geometry.

## Next increment

Add a bounded, explicitly authorized acquisition stage with source-lock/cache
replay and failure tests. Next, establish a parent-package expansion contract
and terrain-aware detail adapters. Do not add AI or a location-picker UI until
the job, portable handoff and preservation behavior are established.

## Initial verification (2026-12-04)

* Full Python suite: 532 tests passed; latest targeted generator run: 14 passed.
* Fresh-job exports and completed-job reexports matched byte-for-byte.
* Native Godot 4.6.3 import, fixture intersection driving/collision/reset and
  package integration checks passed.
* A cached synthetic DEM handoff passed 25 m graded driving in both directions,
  grounded without contact/reset and following approximately 0.63 m of relief.
* Frozen overview/street captures were inspected; repeated flat-fixture captures
  had identical pixels on the same renderer/machine.
* The unchanged selected local map passed its 705.63 m reference loop with zero
  airborne/off-road frames or loop contacts/resets. Selection was retained.

Logs/captures are local under `work/generator_*`; these manually executed checks
are not an automatic generic native-validation stage or a promotion receipt.
