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

## Verification and local content

* Add synthetic classification, geometry, placement, preservation and expansion
  tests. Test another map shape/feature order, not only the current Reno snapshot.
* Run Python tests and relevant native Godot import, visual/integration and drive
  checks. Compare identical cameras with animation clocks frozen.
* Report skipped stages, unsupported types and unresolved baseline warnings.
* Keep `cities/`, `work/`, imagery, credentials and `city.local.json` out of Git.
  Never overwrite unrelated user work or discard old city packages.
