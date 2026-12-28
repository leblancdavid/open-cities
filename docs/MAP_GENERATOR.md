# Separate offline map generator

`python -m tools.map_generator` is the first implementation of the
[unattended-generation plan](AUTOMATED_MAP_GENERATION.md). It is a separate
offline CLI entry point sharing the framework repository, **not yet a packaged
desktop application**. The game does not invoke it.

For the current engineering handoff, completed work and prioritized next tasks,
see [GENERATOR_CONTINUATION.md](GENERATOR_CONTINUATION.md).

## Supported now

* Cached normalized GeoJSON + licensed source manifest -> generated blockout ->
  Python validation -> portable data-only directory export.
* Opt-in `scenery` quality adds the shared city template and additive scenery
  pipeline as a resumable stage between blockout and final validation.
* Cached DEM dependencies are copied and hashed; real-area requests require
  elevation. Only explicitly synthetic fixtures may omit it.
* Frozen source snapshots, configuration and toolchain fingerprints.
* Canonical stable-ID feature ordering, fixed-input byte-reproducible exports.
* Atomic journals, completed-stage hash checks, independent attempt directories,
  interruption/resume and an OS-owned single-writer job lock.
* Installation into a new game `cities/` revision without selecting it.
  Only manifest-listed files are copied.
* Fresh hashed detail-coverage JSON/SVG inventory for each new blockout.
* Explicitly authorized bounded bbox acquisition: OSM -> DEM -> frozen sources
  -> the same blockout/export workflow, with acquisition checkpoints.
* Network-free [expansion preflight](MAP_EXPANSION.md): parent preservation,
  cached source/terrain comparisons and stale-plan detection.
* Parent-aware `acquire-expansion`: bounded frozen-parent snapshots, inherited
  OSM/DEM capture, resumable source-cache export and `validate-expansion-cache`.
* Offline `assemble-expansion` for supported generator-owned at-grade blockouts:
  additive base geometry, immutable inherited assets/collision and repeat expansion.
  Explicit `--preserve-reviewed` also supports bounded building overrides,
  scenery layers, [bridge rail coping](MAP_EXPANSION.md#inherited-bridge-rail-coping),
  [base ground materials](MAP_EXPANSION.md#inherited-base-ground-materials),
  [planter vegetation](MAP_EXPANSION.md#inherited-planter-vegetation)
  and [shared natural planting](MAP_EXPANSION.md#inherited-natural-planting)
  when their individual preservation checks pass. Large generated visual
  batches and archives have a [separate import profile](MAP_NATIVE_VALIDATION.md#large-embedded-scenes).
* Resumable `expand` jobs coordinate capture, cache export and limited assembly;
  `resume`, `status` and `export` support the same job directory.
* `export --job ... --output ...` performs handoff only, without generation-stage execution.
  Optional `--require-verification --godot ... --verification-work ...` retains
  the final candidate/parent and native attempts, then publishes only after
  current native checks. `run`, `acquire`, `expand`, and playable-job `resume`
  accept the same options, so generation and verified export can run together.
  See [native handoff policy](MAP_NATIVE_VALIDATION.md).
* Explicit [isolated native smoke verification](MAP_NATIVE_VALIDATION.md) for
  completed jobs/exported packages: import, integration, bounded drive, an
  additional bidirectional road-join/terrain-seam gate for expansions, captures
  and stale-receipt detection. No automatic selection or visual approval.

**Not implemented:** location picker, AI/imagery, general terrain-aware
reconstruction, full contextual scenery density, general finished-map expansion
migration, mandatory native gates during generation, or automatic promotion.
No paid inference or rights approvals occur here.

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
defaults to `blockout`. Choose `"quality": "scenery"` to freeze the shared city
pipeline profile with the request, run the [bulk pipeline](CITY_PIPELINE.md#finish-adapters-and-safety)
after blockout, and export the finished candidate and its review report in one
job. The profile and completed checkpoints are hashed; resume uses the frozen
input. `seed` defaults to `open-corners-v1` and feeds template choices in scenery
mode; it does not randomize mapped geometry. Unknown fields or tiers and
duplicate or missing feature IDs fail.

For a new water-aware map, an optional
[`river.bridge_join_max_turn_deg`](CONSTRAINED_EXPANSION.md#angled-bridge-approaches-on-new-imports)
in the map configuration enables inferred paving at verified bridge
endpoints. Set a positive limit up to 30 degrees. Leaving it out preserves
the previous recipe. Native verification of an opted-in bridge map requires
whole-car support, bidirectional drives and close-ups of applied joins.

With scenery quality, set `"lane_markings": "us_urban_oneway"` only when that
regional paint profile suits the requested area. It applies to eligible
mapped paved one-way roads with explicit lane counts. Leave the field out to
defer lane paint. The generator never infers the regional profile.

Set `"scenery_passes": 4` to let one scenery job continue for up to four additive
passes. The allowed range is 1–8; the default is one. Each pass preserves the
previous candidate's content. The builder stops early if a pass adds nothing,
and the pipeline report separates earlier rounds from the final review and
budget deferrals. The limit is frozen with the request. If the scenery stage is
interrupted, `resume` reuses the layout and package checkpoints and retries the
scenery stage.

The cached manifest must supply attribution, license, source URL and a fixed
`origin_lon_lat`. Elevation and its declared tile dependencies must be local,
valid and hash-consistent. Fresh runs reject terrain inheritance requests.
Use the [parent-aware expansion commands](MAP_EXPANSION.md) to carry forward
reviewed assets and the original terrain state.
The initial aggregate cached-input budget is 128 MiB.

## Acquire a new bounded area

`acquire` accepts a new selection, not an expansion of a finished map. Replace
the variables with the desired WGS84 west/south/east/north bounds:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator acquire `
  --bbox $West $South $East $North --id my_area --name "My area" `
  --job work\area_job --output work\area_export --allow-download
```

This performs one default-provider Overpass GET (up to 30 MB, 70-second socket
timeout), then the shared buffered Terrarium DEM acquisition. Existing limits
apply: at most 1 km per bbox dimension and 0.5 km²; terrain sample/tile budgets
and per-tile size/time limits come from the shared elevation adapter.
Terrain is mandatory. No flat fallback, provider crawling, paging, automatic
retry or credentials are added. Provider coverage/rights limitations remain.
The normalizer and terrain implementation are shared with the existing tools,
not copied into the coordinator.

Pass `--quality scenery` to that command to use the same opt-in finishing stage.
Use `--scenery-passes 4` for a bounded series of additive passes.
Use `--lane-markings us_urban_oneway` only if the profile is appropriate for
the area. The choice is frozen before downloading and retained by `resume`.

## Build and verify in one command

Add `--require-verification` to check the final exported bytes in an isolated
Godot project before the output appears. For example, with a request using
`"quality": "scenery"`:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator run `
  --request work\area_request.json --job work\area_job `
  --output work\area_export --require-verification --godot $Godot `
  --verification-work work\area_handoff
```

After an interruption or a failed native check, use `resume` with the same
`--job`, `--output`, and verification options. Completed generation stages
are reused, and verification attempts are retained in the handoff directory.
Visual review and local selection remain explicit.

Without `--allow-download`, the job records an awaiting-download state and
refuses network access. Continue explicitly with:

```powershell
.\.venv\Scripts\python.exe -m tools.map_generator resume `
  --job work\area_job --output work\area_export --allow-download
```

The bbox, origin, recipe, configuration and toolchain are frozen before requests.
Completed OSM acquisition is reused if terrain fails. A failed network stage
is retried only by an explicit authorized resume; an incomplete terrain attempt
may refetch tiles, but never reissues a completed OSM request. Completed captures
and generation checkpoints replay without `--allow-download`.
Malformed/incomplete responses and changed checkpoints block publication.

`acquisition.json` tracks OSM, elevation and source assembly before the
generation journal exists. Source assembly produces the cached-input request;
layout and packaging are followed by the optional scenery stage and validation.
Exports retain `sources/overpass.json` and its manifest hash when available.
`generator.json.network_used` describes acquisition in this job; the validation
receipt's `network_used: false` describes only the network-free validation stage.
Acquisition remains opt-in even when a pending job is resumed.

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
There is no parallel stage execution or automatic retry loop. Cached-input runs
and completed-capture replay perform no network access.

## Output and review boundary

Exports retain the existing version-1 `city.json` package contract, plus:

* `generator.json`: recipe, source hashes and generator/toolchain identity.
* `generator_validation.json`: Python validation, terrain status, counts,
  skipped features, source warnings and remaining quality limitations.
* `sources/original_layout.geojson`: original source order/bytes, alongside the
  canonical generation input already archived by the package builder.

Different raw feature orders intentionally produce different source hashes even
when canonical geometry and spawn agree. Machine paths, attempt names and
fresh operational timestamps do not enter deterministic export metadata;
original source acquisition dates remain frozen provenance.

Completed jobs are marked `completed_with_review`. Export/install **does not**
approve native behavior, appearance or redistribution. The report explicitly
marks native validation `not_run` and visual review `pending`; separate native
checks do not silently rewrite that historical receipt.

The initial transfer profile accepts JSON/GeoJSON, Markdown, PNG, coverage SVG and embedded
glTF 2.0, retaining only known `inferred`/`surface_roles` extras and rejecting
extensions, external glTF dependencies, scripts, invalid hashes and escaping
paths. It is deliberately narrower than the general runtime package format.
Both snapshot and transfer check the 2 GiB package budget. Generated visual
histories above the ordinary 128 MiB file limit must fit the
[large embedded scene profile](MAP_NATIVE_VALIDATION.md#large-embedded-scenes).
The installer copies original bytes after inspection. Required verification
also checks Godot readback for each large file, including archived revisions.
This is directory transfer, not arbitrary archive extraction or a general
untrusted-asset sandbox. Only import sources you trust; manifests are integrity
records, not authenticated signatures.

Native verification uses a separate bounded snapshot profile that also accepts
GLB and hashed local BIN/PNG/JPEG dependencies; see
[MAP_NATIVE_VALIDATION.md](MAP_NATIVE_VALIDATION.md). This does not broaden
`export`/`install` or authorize package scripts.

An explicit `export --require-verification` workflow can verify the final export
and atomically publish it with an external receipt, retaining failed attempts for
resume. `install --require-verification --godot ... --receipt ...` checks that
receipt again before publication; expansions also need their exact `--parent`.
Default transfers remain unreviewed. See [MAP_NATIVE_VALIDATION.md](MAP_NATIVE_VALIDATION.md).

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

Expansion preflight and parent-aware source acquisition are now available.
Limited at-grade blockout assembly and its resumable coordinator are available.
Next, broaden migration beyond the narrow static reviewed-asset adapter and add
terrain-aware detail adapters.
Explicit native smoke gates and opt-in required-verification handoff are available.
Broaden resource/route coverage and preservation-aware migration before considering
unattended promotion.
See the [continuation guide](GENERATOR_CONTINUATION.md) for the next bounded slices.
Do not add AI or a location-picker UI ahead of reliable preservation and review.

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

### Acquisition follow-up verification

* Full Python suite: 544 tests passed; latest targeted acquisition/generator/
  download/coverage run: 36 passed, including interruption at capture handoff.
* OSM and DEM HTTP fixtures exercised the real normalization/elevation adapters
  with network responses mocked. No live provider requests were made for this
  follow-up; production source coverage has not been newly verified.
* Mocked acquisition exports replayed byte-for-byte offline. Native import,
  package integration and graded driving in both directions passed.
* Inspected frozen captures; repeated captures were pixel-identical on this
  machine. The currently selected local map's 705.63 m reference loop passed
  unchanged, and selection was retained.
