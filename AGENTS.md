# Open Corners: build a location-independent reconstruction framework

The long-term goal is that someone can select a location anywhere in the world
and produce a playable reconstructed/approximated map with few or no custom code
changes. Reno is a private test input, **not** the framework's architecture.

## Required design approach

* Read `docs/FRAMEWORK_ARCHITECTURE.md` and `docs/CITY_PIPELINE.md` before adding
  generation stages, building templates, common props or city-specific behavior.
* When map expansion or reconstruction reveals a **reusable** building type,
  prop or placement pattern, implement it in the shared framework, register its
  capability, and test it with synthetic data. Do not copy its logic into a Reno
  script or a generated package. Bespoke landmarks may use explicit data/assets.
* Keep building archetypes/templates in `config/building_templates.json` and
  shared generators; keep common prop ownership and placement contracts in
  `config/prop_kits.json`. Extend existing kits before adding competing systems.
* Common runtime behavior belongs in `game/`; offline geometry/placement belongs
  in `tools/`; shared configuration belongs in `config/`; reusable art belongs in
  `assets/` with attribution. Generated city packages are **data only**.
* No real-city IDs, coordinates, local file paths, building names, or tokens in
  shared rules. Those belong in ignored package-local plans/overrides/provenance.
* Integrate new reusable capabilities with the generic pipeline where safe.
  If an adapter is unfinished, record a review-required capability honestly;
  do not imply automatic support because a standalone tool exists.

## Build the whole map through the pipeline

* Treat a single crossing, building, or prop as a test case for a reusable
  improvement. For every reusable improvement, wire the same implementation into
  the location-independent offline pipeline so one build can apply it to all
  eligible features in the requested map. A manual selection or a Reno preview
  does not complete that integration.
* Discover candidates across the requested area from source data. Process them
  deterministically by stable identity, preserve reviewed results on reruns and
  expansion, and account for applied, retained, unsupported, and budget-deferred
  work separately. Give deferred work an actionable reason and a way to continue
  or review it; never treat an incomplete scan as full coverage.
* Test multiple eligible features in one run alongside unsupported examples.
  Verify the resulting package as a batch before publishing. If the generic path
  cannot safely run a capability yet, document the blocker and the required
  integration. Keep one-off reconstructions and exceptions as package data.
* Follow the [whole-map improvement pattern](docs/FRAMEWORK_ARCHITECTURE.md#whole-map-improvement-pattern).
  The end goal is one offline build from an area and its inputs to one playable
  map candidate, with review focused on exceptions rather than on setting up
  each feature by hand.

## Automatic generation and reconstruction

* Separate mapped/observed facts from inferred template/style choices and
  photo/survey reconstruction. A procedural template is not a reconstruction.
* Existing reviewed visual overrides win. Preserve inherited assets, collision,
  map data and reviewed placements unless the user explicitly requests changes.
* Key choices by stable source feature IDs, not list order, random process hashes
  or spawn position. Preserve previous choices through map expansion.
* Use contextual, configurable regional/style policies. Do not apply Reno's
  basin backdrop, climate, road conventions or architectural palette worldwide.
* Never invent parks, legal access, driveways, fuel pumps, site associations or
  interiors from empty space or a building name. Unsupported geometry/data should
  stay a blockout or existing override, with an actionable review record.
* Build new packages, not in-place edits. Do not select a candidate before
  validation/review. Gameplay must not run generation, inference or network jobs.
* Include elevation in new area acquisitions. For expansion, pass the prior
  city's `--terrain-state` to the acquisition adapter and reuse terrain-aware
  pipeline choices. Preserve overlapping support, origin and processing settings;
  never silently regress an elevation-aware map to flat ground. See
  `docs/TERRAIN_ELEVATION.md` for inherited-map migration and water/bridge limits.

## Props and placement

* Reuse one shared visual kit and shared behavior for each common prop family.
* Every new prop/scenery material must retain a semantic role registered in
  `config/scenery_materials.json`, an authored texture, or a documented clean/
  special-shader exception. Run the default `scenery_materials` coverage stage;
  unknown roles require review, not blanket noise. Keep material meaning while
  batching and preserve wind, emission, optics and controller ownership.
  See `docs/SURFACE_MATERIALS.md`.
* Placement is a separate layer: use map evidence, whole-object envelopes,
  correct ground/support, walking space, entrances, crossings, sightlines,
  water/bridge/ramp exclusions, deterministic anchors and finite budgets.
* Record inferred positions and conservative footprints so later stages reserve
  them. Do not weaken clearances or fill a quota when nothing safe fits.
* Batch materials and keep small geometry local enough for Godot compression.
  New collision/lights/animation must be deliberate, opt-in and tested.

## Apply changes to the current map

* For every change, automatically attempt to make the result viewable on the
  currently selected local map; do not stop at shared code, tests or an unselected
  candidate. Documentation-only changes need no map rebuild.
* Read `city.local.json` at the start of application. Build from that selected
  package, not an older test candidate, preserving all newer improvements,
  reviewed overrides, terrain, collision and placements outside the requested scope.
* If generated data/assets must change, build a new package, run the relevant
  validation and native visual/integration checks, review the result, then update
  the local selection to the validated package. Runtime-only changes can be
  verified against the selected package without rebuilding it.
* Recheck the local selection before switching it. If another task has changed
  it, incorporate that newer package rather than overwriting its progress.
* Use `tools.city_iterate` for the selected-map plan/build/verify/review/promote
  loop where supported; see `docs/MAP_ITERATION.md`. Refresh `detail_coverage`
  after new geometry/placements, record framework content changes, and keep
  imagery review, reconstruction/texture permissions and native visual approval
  separate. Shared-code changes do not authorize replacing reviewed assets.
  New adapters must either join this offline loop or report their integration
  limit explicitly. Never promote with a stale verification receipt.
* If application is unsafe, unsupported or blocked, retain the current selection
  and explicitly explain what is not applied and why. Never imply that an
  unselected candidate is visible in the running map.
* Report which map is selected, what was applied, and whether restarting/reloading
  the game is needed to see it. Keep this local preview workflow separate from
  shared location-independent generation rules.

## Verification and local content

* Add synthetic classification, geometry, placement, preservation and expansion
  tests. Test another map shape/feature order, not only the current Reno snapshot.
* Run Python tests and relevant native Godot import, visual/integration and drive
  checks. Compare identical cameras with animation clocks frozen.
* Report skipped stages, unsupported types and unresolved baseline warnings.
* Keep `cities/`, `work/`, imagery, credentials and `city.local.json` out of Git.
  Never overwrite unrelated user work or discard old city packages.
