# Three more plain buildings completed

Selected local candidate: `cities/reno_architecture_completion_v2/`, based on
`cities/reno_street_life_v2/`. The previous package is retained.

## Visible changes

* **Commercial tower:** slate-grey walls, wide recessed windows, light bands
  every second upper storey and a capped, recessed roof. Source height **48 m**,
  source **16 levels**, **26,528 triangles**.
* **Eastern civic building:** warm sandstone palette, light piers, framed
  openings and a parapet following its irregular source footprint. Source
  height **9 m**, three inferred levels, **30,388 triangles**.
* **Southern apartments:** muted olive walls, cream trim, paired upper
  windows and a recessed roof. Source height **9 m**, three inferred levels,
  **11,144 triangles**.

These are artist-inferred designs, not observed façades or reconstructions of
named landmarks. Ground-floor layouts, entrances, materials, roof treatment and
unmapped level counts are invented. No interiors, new physical entrances,
paths, surveyed access claims or height increases are added.

The first retail candidate was rejected after rendering showed neighbours
hid most of it. The larger civic building gives a more visible result near the
eastern approach. Roof-only features and complex footprints beyond the
generator's existing limits were left untouched.

## Reuse and preservation

Three shared profiles are added to `config/architecture_styles.json`:
`banded_commercial`, `sandstone_civic` and `olive_residential`.
They use the existing bounded, closed-shell generator without changing older
styles. The public synthetic example selects all three:

```powershell
.\.venv\Scripts\python.exe -m tools.city_design `
  --city examples\demo_city\city.json `
  --plan examples\architecture_completion_plan.json `
  --output cities\my_architecture_completion --allow-private-design
```

Later `tools.city_design` passes now put their plan, report and cumulative
attribution into a unique `design/passes/<source-hash>_<plan-hash>/` directory.
Optional `design_passes` manifest records reference this history. The initial
pass retains the existing `design/plan.json` and `design/report.json` locations.
Old reports, attribution files, building assets and streets are not overwritten.
The city's attribution reference points to the new cumulative attribution file.
Normal gameplay does not execute design-history metadata.

The local candidate preserves **all 192 inherited asset hashes**, every old
override and every additive layer. Source map, collision, streets, markings,
displays, wear, typography, planting, cars, river and backdrop are unchanged.
Only the three selected source building visuals are replaced. New windows
inherit the existing opt-in glazing finish.

## Checks

* **349 Python tests pass**, including the new styles' closed topology,
  maximum-height tower, preserved height and parapet checks, and later-pass
  preservation of every inherited file, including plans/reports/attribution.
* Native Godot integration passes for the local candidate and synthetic demo.
  The local city retains all **50 building colliders**, the original collision
  signature and **12 valid inspection views**.
* All three new shells are single, closed, consistently oriented solids:
  **68,060 triangles** total, each within its configured triangle budget.
* Full steering/throttle loop: **705.71 m**, maximum lateral error **0.863 m**,
  all four bridge sections, zero airborne/off-road frames. River reset and
  bridge-rail impact checks pass.
* Matched before/after views were rendered and reviewed. Vegetation, river and
  signal clocks are frozen in the shared capture tool.
* **Unresolved baseline warnings:** the older First Street and pedestrian
  shadow probes each flag one sample. Baseline and candidate have exactly the
  same sample IDs, classifications and summaries; these probes do not pass,
  and no shadow-regression fix is claimed by this architecture pass.

Local plan, comparisons, preservation and baseline-shadow evidence:
`work/architecture_completion_v2/`.
Use **F7 / N** to cycle the new street inspection views; **F6** compares to
the original blockout. Fixed-camera pairs compare to the previous detailed city.
