# Deterministic, unattended map generation

Status: **target workflow and implementation plan**. The full workflow is not
implemented; the first [generator CLI slice](MAP_GENERATOR.md) provides opt-in
bounded acquisition, resumable blockout generation and portable package handoff.
Assessment date: 2026-12-04. This complements
[FRAMEWORK_ARCHITECTURE.md](FRAMEWORK_ARCHITECTURE.md) and
[CITY_PIPELINE.md](CITY_PIPELINE.md); their preservation and safety contracts apply.

## Product goal

A user selects a location and initial area, chooses a quality/resource profile,
and starts one offline job. With previously authorized providers and policies,
the job acquires sources, builds a playable map, enriches supported details,
validates the result and publishes a new package with an honest quality report.
The user can later enlarge that map without losing earlier work or changing
unchanged streets, buildings, terrain, materials or prop placements.

The intended sequence is:

1. Select location, extent and quality/budget policy.
2. Acquire licensed streets, footprints, available parcels/land cover and elevation.
3. Normalize evidence and establish a persistent geographic/support frame.
4. Generate terrain, connected supported roads, building shells and land surfaces.
5. Where permitted and suitable, use street-level imagery to refine building
   form, facade layout and materials; otherwise retain labeled approximations.
6. Generate supported sidewalks, entrance connections, vegetation and props.
7. Finish materials and lighting, then validate geometry, collision, appearance,
   preservation, attribution and performance.
8. Publish a versioned candidate and report; select it only under the applicable
   promotion policy.
9. Expand by acquiring the additional area and rebuilding only affected outputs.

These are dependencies, not one rigid pass: sidewalk space and prop reservations
must be planned before detailing; final lighting comes after geometry/materials.
Gameplay only loads completed package data. It never performs this generation.

## Product boundary: separate generator and game

**The intended product is a separate map-generation tool**, not an in-game
generation feature. Its UI/CLI owns location selection, acquisition credentials,
long-running jobs, optional AI, preview/review, expansion and package export.
The game owns package import/installation, runtime loading and gameplay.

The generator may initially share this repository's `tools/`, configuration and
asset libraries. A separate application does not require an immediate repository
split or duplicated generators. It should ultimately be runnable without
launching the game or modifying the game's source/project configuration.
Native validation may invoke a pinned Godot executable offline.

The handoff is a portable, versioned, **data-only map package** based on the
existing `city.json` contract:

* Include runtime geometry, collision, materials/textures, terrain/support data,
  placements, manifest hashes, required attribution and validation receipts.
* Declare package schema, coordinate frame and required runtime capabilities;
  reject incompatible versions or missing dependencies with clear diagnostics.
* Use package-relative resource references. Do not depend on the generator's
  working directories, machine-specific paths, API tokens or model installations.
  Shared runtime assets must be included where permitted or declared as versioned
  dependencies that the importer can resolve.
* Never include executable city scripts, credentials or unapproved source imagery.
  Retain evidence/rights records; keep large private raw caches in the generator's
  project store unless export is explicitly permitted and requested.
* The importer validates schema, hashes, paths, resource types and compatibility,
  stages installation without overwriting installed revisions, then offers
  selection. External packages are untrusted data; archive traversal, arbitrary
  script loading and unsupported resources must be rejected.

Current packaging and local selection are foundations, **not an implemented
external-package import UI or standalone generator distribution**. Define and
test the export/import boundary before committing to an archive format.

Expansion happens in the generator: reopen its project/parent revision, choose
larger bounds, build a new package, then import that revision into the game.
The game must not need acquisition caches or inference tools to play it.
Keep sufficient lineage/decision state for continuation in the generator project
and document what can be resumed from an exported package alone.

## Is it possible, and how far away are we?

**Yes for an unattended, playable approximation within supported conditions.**
Accurate reconstruction of every location is a different, much harder promise.
More processing time cannot recover missing source data, hidden facades,
unavailable imagery rights or unknown engineered structures.

We have a useful offline foundation, not an almost-finished one-click product.
A bounded blockout workflow is mainly integration work. A reliably detailed,
terrain-aware unattended workflow needs substantial shared capability work.
Automatic photo-derived geometry remains an experimental track, and worldwide
coverage plus large-map streaming requires further architecture.

There is no defensible completion percentage or delivery date yet: we have not
benchmarked the end-to-end target across representative locations. Estimate effort
after the first vertical slice measures stage failures, coverage, time and cost.

### Capability assessment

| Area | Present foundation | Gap to the target |
|---|---|---|
| Location and acquisition | Bounded OSM/DEM acquisition connected to a resumable blockout CLI; cached replay | Location picker, provider selection, larger-area sources, detailed enrichment integration |
| Streets/buildings/terrain | Map blockouts, inferred heights/widths, terrain/collision support, constrained water/bridge cases | Broader topology/structures, unsupported footprints and reliable connected coverage |
| Lots and land | Mapped land-use/park/parking handling and source provenance | General parcel adapters, boundary confidence, parcel/site/building associations |
| Building detail | Shared bounded templates, stable building choices, protected overrides | Broader geometry/regional coverage and automatic terrain-aware template integration |
| Sidewalks and props | Shared generators, clearance rules, material coverage and some additive adapters | Terrain-aware integration and persistent per-anchor state for every kit |
| Imagery | Mapillary discovery/private review capture; separate undistortion, pose and depth experiments | Rights-policy ingestion, automated visibility/masking/calibration, reliable map alignment and fusion |
| Materials and lighting | Semantic material registry/audits, inferred finishes, runtime lighting controls | General image-derived material fitting, exposure/de-lighting and repeatable quality checks |
| Validation/publication | Resumable blockout coordinator, package hashes, review queues, separate native smoke/drive/capture checks | Generic route coverage and native quality gates integrated with the coordinator |
| Expansion | Resumable parent capture/cache/blockout assembly; stable material choices and inherited terrain | Finished-map asset/placement migration, broader structures and streaming |

Evidence: `tools/fetch_osm.py`, `tools/fetch_osm_xml.py`,
`tools/map_layout.py`, `tools/city_pipeline.py`, `tools/city_package.py`,
`config/building_templates.json` and `config/prop_kits.json`; see
[terrain](TERRAIN_ELEVATION.md), [imagery](MAPILLARY.md) and
[surface materials](SURFACE_MATERIALS.md).
Local iteration tooling is being developed; it is not evidence of a complete
location-to-reconstruction orchestrator.

**Critical integration gap:** `tools.city_pipeline` currently defers new building
templates and several legacy finish/placement stages on DEM maps. Inherited
detailed layers can be preserved or explicitly migrated; that does not mean a
fresh hilly location automatically receives those details.

## Define “deterministic” explicitly

Automatic means no stage-by-stage intervention. Deterministic means the same
frozen inputs, versions and choices produce the same relevant result. Neither
implies that the result is geographically accurate.

Required contracts:

* **Replay:** fixed source bytes, recipe, dependency/toolchain versions and
  recorded decisions reproduce canonical geometry, identities and placement.
  Hash deterministic artifacts; keep timestamps and operational logs separate.
* **Order independence:** feature enumeration, worker count, scheduling, retries
  and resume points cannot change accepted choices or budget winners.
* **Expansion stability:** unchanged inherited features retain their assets,
  materials, support and placements. Stable source/anchor IDs, not bbox centers,
  list order or process hashes, key decisions.
* **Explicit updates:** live source refreshes, model changes and generator
  revisions create a new revision with a diff/migration policy, not silent drift.
* **Scoped numerical guarantees:** define tolerances for supported platforms.
  Bit-identical Godot screenshots, GPU inference and physics across arbitrary
  GPUs/drivers are not assumed. Freeze cameras, clocks, renderer and exposure for
  visual comparisons and distinguish semantic equality from file-byte equality.

A seed alone is insufficient. Freeze raw acquisitions and their hashes, origins,
terrain/support state, provider versions, regional profiles, generator revisions,
asset/material definitions, model weights, prompts and accepted AI outputs.
Record source dates: the same location queried later is not the same input.

For each reusable improvement, follow the [whole-map improvement pattern](FRAMEWORK_ARCHITECTURE.md#whole-map-improvement-pattern):
integrate it into the area-wide build, verify multiple features in one run, and
report unsupported and budget-deferred work separately. One-off previews are
development evidence; they do not substitute for generic build integration.

### Controlled randomness and consistent scenery density

Exact decorative positions are not a product requirement across independently
generated maps. Random variation in inferred trees, props, rotations, sizes and
visual variants is welcome; the goal is natural-looking scenery with reasonably
consistent density in comparable contexts, not identical arrangements everywhere.
This does not permit random changes to mapped streets, footprints, terrain facts
or evidence-backed objects.

Use these placement contracts:

* Configure density by prop family and regional/site context: for example, trees
  per eligible planted area or street furniture per eligible sidewalk length.
  A park, commercial street and residential frontage need not share a density.
* Measure eligible space after support checks and exclusions, not total map area.
  Respect mapped evidence, whole-object envelopes, walking space, entrances,
  crossings, sightlines and water/bridge/ramp exclusions.
* Use minimum spacing and bounded clustering/jitter to avoid both rigid grids and
  accidental dense piles. Define acceptable density ranges at a meaningful
  neighborhood scale; small patches need not have identical counts.
* Prefer seeded randomness with independent stable feature/anchor streams. Save
  the seed and accepted placements so replay, resume and expansion remain stable.
  A new decorative seed may produce a different, equally acceptable arrangement;
  retain reviewed/inherited placements unless a reroll is explicitly requested.
* Report target and achieved density, eligible area/length, rejected placements
  and budget limits. Where nothing safe fits, leave space empty and explain the
  shortfall; do not weaken clearances, invent eligible land or fill a quota.
* Validate density ranges across multiple seeds and synthetic map shapes, plus
  support/clearance checks for every accepted placement. Keep fixed-seed replay,
  feature-order and expansion-preservation tests as separate guarantees.

Thus, **reproducibility is a debugging/preservation capability, while consistent
contextual density is the visual acceptance criterion for inferred scenery**.
This is a target contract; it does not imply all legacy prop kits implement it.

## Evidence, fallbacks and the role of AI

Keep mapped/observed facts, measured photo reconstruction and inferred procedural
choices distinct at feature/property level, with provenance and uncertainty.

Street-level imagery can help estimate rooflines, facade divisions, window
patterns and finish families. It cannot generally establish full footprints,
rear walls, hidden roofs, cadastral lots or legal access. Use mapped footprints
as the initial constraint; only change them with a validated, explicit evidence
policy. Land-use polygons, visible paving and legal parcels are different things.
Absent parcel data must remain unknown, not become invented property boundaries.

Use permission-cleared providers or user imagery. “Street view” does not imply
permission to scrape Google Street View or reuse its outputs. Processing and
distribution rights are separate policy checks, with attribution retained.

Recommended fidelity ladder:

1. Supported source geometry and terrain blockout.
2. Evidence-compatible regional procedural approximation.
3. Photo-guided procedural fit, still labeling inferred/unseen details.
4. Metric photo reconstruction only when calibration, scale, alignment, coverage
   and held-out validation pass.
5. Existing reviewed reconstruction/override, protected from automatic replacement.

AI is optional assistance, not the authority for topology, rights or safety:

* Useful tasks: segmentation/occluder masks, image-quality and facade-visibility
  scoring, building-family suggestions, facade parameters and material families.
* Research tasks: multi-view depth/pose and geometry proposals. Single-view depth
  is not a verified metric mesh; our existing trials do not establish that.
* Require typed outputs with evidence references, versioned models, bounded
  attempts and deterministic validators. Do not accept model confidence alone.
* Freeze and hash accepted predictions/assets. Replay consumes those artifacts
  without requerying a model; a fresh model request is a new proposal revision.
  A hosted model identifier or temperature zero does not guarantee exact replay.
* Do not bake photographed shadows, vehicles, people or plates into facades.
  Separate reflectance from illumination where possible; use shared inferred
  materials when fitting is unreliable. Physical light intensity is not
  recoverable from an arbitrary street photo alone.

For unsupported detail, finish with the existing safe blockout and an actionable
review record. For unsafe road/support/collision, invalid sources or disallowed
rights, block the affected operation; do not publish an unsafe playable result.
An unattended job can complete with omissions. It cannot promise complete
reconstruction everywhere.

## Target job architecture

Add a shared offline coordinator around existing tools, not a second set of
city-specific generators. The following records/states are **proposed**:

* **Request:** geographic selection, quality tier, provider permissions, inference
  opt-in, regional policy, finite time/disk/network/GPU/cost budgets and parent
  package revision for expansion.
* **Source lock:** immutable source snapshots, hashes, dates, coverage, rights,
  geographic/vertical references and terrain processing settings.
* **Dependency graph:** versioned stage inputs/outputs and content hashes;
  separate acquire, normalize, support, generate, enrich, place, finish and verify.
* **Decision state:** building/material choices plus every prop/entrance anchor,
  association, envelope, support owner and accepted inference artifact.
* **Job journal:** pending/running/succeeded/deferred/blocked/failed stages,
  atomic checkpoints, bounded provider-respecting retry/backoff, cancellation,
  restart recovery and deterministic budget allocation.
* **Result:** immutable data-only candidate, provenance/attribution, coverage and
  fidelity inventory, review queue, validation receipt, timings/costs and diff.

Preflight provider credentials/permissions once; do not prompt at each building.
Do not let “run however long it takes” mean unbounded retries or spending.
Exhausted optional stages degrade explicitly; missing mandatory support blocks.
Partial caches may survive interruption but are not valid published packages.

Keep **build completion, validation, local selection and redistribution approval**
separate. Initially retain explicit visual review before selection. A later
opt-in automatic promotion policy may select only revisions that pass an
established gate suite; it must not waive unresolved safety or rights failures.
Recheck the selected parent immediately before promotion to avoid overwriting
another task's newer map.

## Implementation roadmap

Phases are ordered deliverables, not calendar estimates. Imagery research can
proceed independently once source/decision contracts exist.

### 1. Reproducible unattended blockout vertical slice

Create the separate generator's shared job/recipe schema and CLI coordinator
invoking acquisition, normalization, terrain, packaging and validation.
Specify its portable export contract and the game's import/compatibility checks.
Add source locks, stage hashes,
resume, budgets and explicit result states. Start with small supported at-grade
areas; no new imagery reconstruction or auto-selection.

**Exit:** one request yields a validated portable playable candidate or an
actionable blocked result; the game can load an installed export without the
generator's source caches, credentials or Python/AI environment.
Offline replay and interruption/resume reproduce canonical
artifacts. Tests cover reordered synthetic inputs, failed downloads, partial
caches, missing elevation, rights refusal and stale selection. Exercise a second
map shape and a contrasting terrain/source profile, not only the local city.

### 2. Terrain-aware complete procedural baseline

Extend the shared support contract to eligible templates, sidewalks, entrance
approaches, vegetation and props; integrate adapters only after their contracts
pass. Add persistent per-anchor placement state and deterministic reservations/
budgets. Preserve reviewed assets. Make regional architecture, vegetation and
road conventions explicit profiles; report unknown profiles.

Add licensed parcel/land-cover adapters where available, keeping unknown lots
unknown. Expand building coverage with synthetic tests rather than one-off fixes.
Implement contextual scenery-density profiles and achieved-density reporting,
with seeded variation and multi-seed tests as specified above.

**Exit:** fresh supported DEM areas receive eligible detail without manual
stage chaining; all placements satisfy whole-object support/clearance and
walking-space checks. Native import, collision/drive and frozen-camera checks
pass; unsupported types remain separately counted.

### 3. Expansion as a first-class operation

Accept a parent package plus enlarged bounds. Acquire only missing source/support
coverage using inherited terrain state; carry reviewed assets, all choices and
placements forward. Add dependency invalidation, boundary halos and cross-boundary
feature ownership. New sources conflicting with protected overlap require an
explicit update/migration, not replacement.

**Exit:** expand in different directions/orders and compare unchanged overlap
identities, asset hashes, terrain, collision, materials and anchors. Include
features straddling boundaries, changed/removed IDs and conflicting source tiles.
Where preservation makes a final result history-dependent, record that parent
lineage rather than claiming equivalence to a fresh whole-area build.

### 4. Optional imagery-assisted enrichment

Add provider/rights policies, discovery caching, coverage/occlusion assessment,
camera correction, evidence-linked AI proposals and constrained facade/material
fitting. Prefer photo-guided clean templates before attempting general meshes.
Keep metric reconstruction experimental until it passes independent geometry,
scale and held-out-view checks.

**Exit:** both imagery-enabled and imagery-absent runs finish safely; rejected
images fall back without changing authoritative geometry. Accepted cached model
outputs replay offline, and benchmark results distinguish observed detail from
inference. No experiment's private permission becomes blanket asset approval.

### 5. Product UI, quality automation and scale

Add the separate generator's location/extent picker, job progress/cancel/resume
UI and coverage/fidelity viewer, plus the game's package import/selection UI.
Benchmark several regions and supported/unsupported feature mixes.
Measure p50/p95 build time, peak memory/disk, inference/network cost, review rate,
supported-detail coverage, drive failures and visual defects by area and tier.
Define quality thresholds from those results, not from a successful process exit.

Before exceeding current acquisition/local-projection limits, design regional
projection/chunk frames, seam ownership, LOD, streaming and suitable bulk-data
providers. Unlimited expansion is not a safe extension of today's small-area API.

**Exit:** users can build and enlarge within declared coverage/size limits,
understand omissions and resource costs, and reproduce a revision. Consider
opt-in auto-promotion only after repeatable gate performance is demonstrated.

## Next engineering slice

The **network-free replay fixture, thin coordinator and opt-in bounded acquisition**
now establish the initial phase-1 path. A [parent-preservation expansion preflight](MAP_EXPANSION.md)
defines the initial contract; parent-aware acquisition now captures a source cache
using a frozen parent and inherited terrain. A limited additive at-grade
blockout assembler now publishes a larger candidate while retaining inherited
assets, collision and support. Finished-map migration remains unsupported.
The expansion stages also have a resumable job coordinator. Explicit
[isolated native smoke gates](MAP_NATIVE_VALIDATION.md) now connect import,
integration, bounded straight-road driving and frozen captures to job/package
verification. Mandatory gate policy and broader route/seam coverage remain next.
Inventory each
DEM-deferred adapter's support requirements; phase 2 remains the main blocker
to the requested detailed unattended experience.

Implementation tracking: [`tools.map_generator`](MAP_GENERATOR.md) now
coordinates cached-source blockouts or bounded OSM/DEM acquisition, immutable
inputs, resume, Python validation, and export. Its opt-in scenery quality adds
the shared template and additive scenery passes in the same job. The build
command can require native checks before export; visual review and selection
remain explicit. Expansion preflight and parent-aware source
capture are available; broader detail coverage, full-map driving, mandatory
native gates, and general finished-map expansion remain open.
