# Three architectural identities

The local `cities/reno_architecture_variety_v4/` package builds on
`cities/reno_signals_v5/`, retaining its vegetation, mapped intersections,
traffic signals, previous architecture, paving and presentation.
Earlier packages remain untouched.

## Visible changes

* **Historic retail:** rust-red walls, cream projecting piers, narrow tall upper
  windows, deeper recesses, broad shopfront glazing and green sign bands.
* **Office tower near the start:** charcoal-blue walls, light vertical piers,
  three-part upper window groups and a street-facing lobby. The entrance edge
  is deliberately authored rather than using the nearest-road heuristic.
* **Apartments beyond the bridge:** warm ochre walls, paired upper windows,
  belts every two upper storeys and a deeper recessed roof.

All three retain source footprints and maximum heights (9, 48 and 18 metres).
Each has a capped parapet and recessed roof, without adding height above the
mapped envelope. These are artist-inferred designs, not surveyed façades or
claims about real entrances. No new photographs, textures or external assets
were used. Doors remain visual-only; balconies, interiors, weathering and
additional street props are not part of this pass.

The first retail candidate was rejected after rendering revealed neighbouring
blockouts obscured it. The selected retail building has a clear inspection view.
The initial chase direction is unchanged; the office is visible when looking
toward the adjoining First Street corner, not directly ahead at spawn.

## Reusable implementation

* `config/architecture_styles.json`: `heritage_shopfront`, `framed_office` and
  `warm_residential`.
* `tools/regularized_building.py`: bounded `upper_window_columns` (1–3) and
  optional `upper_window_column_gap_m` (0.12–0.5 m). Subdivision preserves the
  outer opening width, ground-floor layout and closed-shell construction.
  Too-narrow columns and ambiguous column/pair settings fail explicitly.
  Existing styles are unchanged.
* `tools/city_design.py`: new buildings inherit the existing architectural
  glazing finish when enabled; parking recesses remain excluded.
* `examples/architecture_variety_plan.json`: synthetic, public example.
* `tests/godot_architecture_variety_capture.gd`: identical fixed cameras across
  two packages, including the starting chase view. Takes `--view-plan=...`
  and `--capture-output=...`; normal city selection accepts `--city=...`.

```powershell
.\.venv\Scripts\python.exe -m tools.city_design `
  --city examples\demo_city\city.json `
  --plan examples\architecture_variety_plan.json `
  --output cities\my_architecture_demo --allow-private-design
```

Import assets before running Godot checks. Generate renderable packages under
`cities/`, not `work/`, which intentionally has `.gdignore`.

## Verification

* 283 Python tests pass, including profile topology, height, grouped-window
  spacing, invalid settings and later-pass glazing inheritance/exclusion.
* All three generated shells are connected, closed and consistently oriented;
  their triangle counts are 15,712 / 58,464 / 24,452.
* Godot integration passes for the final local package and the synthetic example.
* All 50 original building colliders remain; collision signature is
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* Final package: 852 non-target source meshes unchanged, nine inspection views,
  22 glazing surfaces; visual comparison, inspection cycling and finish checks pass.
* Final full driving loop: 705.71 m actual travel, maximum lateral error 0.863 m,
  all four bridge sections, no airborne/off-road frames or loop failures.
  Deliberate river-reset and bridge-rail probes pass.
* Source map/base scene, inherited visual overrides and additive layers are
  unchanged, including the newer traffic-signal additions.

Local evidence: `work/architecture_variety_v1/` holds the private plan, before
and final fixed-camera renders and comparison sheet. The final package's
`verification/` directory contains integration and route results.
F6 compares to the original blockout, not the previous detailed package;
fixed-camera before/after renders provide the latter comparison.
