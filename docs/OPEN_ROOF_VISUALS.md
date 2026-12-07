# Dimensioned mapped open-roof visuals

`tools.city_open_roofs` adds **visual-only roof volumes**, not complete
carports, engineered structures or photographic reconstructions. The same
adapter runs first in the opt-in shared scenery batch, including generic
pipeline/generator scenery jobs and selected-map batch iteration.

## Evidence and support

Eligibility requires:

* An archived `building=roof`, `carport` or `canopy` polygon and the exact
  source-import omission record. Existing enclosed blockouts are not replaced.
* Explicit `roof:shape=flat`, metric `height` and `min_height`; no default
  thickness, storey conversion or inferred roof form.
* One rectangular four-corner polygon without holes, within
  `config/open_roofs.json` area/span/height limits.
* Full exported-ground coverage on unconstrained at-grade DEM terrain.
  Holes, height ambiguity, excessive slope/relief and conflicts require review.

The mapped heights are referenced to the highest local ground under the roof;
that anchor and the neutral membrane palette are **inferences**. The report
retains mapped dimensions, source-evidence hashes, local support fingerprints,
recipe signature, conservative footprints and bounds. Roof geometry stays
inside the mapped polygon, with open space below; no columns or foundations
are fabricated.

No collision, lights, animation, interiors, fuel-site associations or legal
access are added. The roof may appear to float because its structural supports
are unknown. `supports_verified`, `access_verified` and `collision_changed`
remain false, and review remains required even when every eligible shell built.
Do not promote it as a complete structural reconstruction.

## Preservation and bounded continuation

Inherited rows, scene bytes and layer descriptors are pinned and replay-checked.
Changed dimensions, support, recipes, meshes or transforms require review,
never regeneration. Source/candidate asset hashes and the source manifest are
rechecked before publication to a new output.

A pass adds at most eight roofs, scans at most 256 remaining source IDs and
retains a cumulative 384-triangle budget. Each rectangular shell uses 12
triangles. Reports separate retained, applied, unsupported, budget-deferred and
unscanned work, with a next source ID when the scan is incomplete. Rerun an
otherwise supported candidate for per-pass work; scan/cumulative caps require
reviewed budget changes or source review, not clearance relaxation.

Reviewed overrides and unrelated visual layers currently block new roof
placement because the adapter cannot qualify their whole envelopes. A batch
that added other scenery may therefore need envelope-aware continuation review.
Missing source archives are explicitly unassessed, not zero eligible features.

**Bounded reviewed expansion can retain these existing visual shells.** On an
otherwise supported generator-owned at-grade DEM parent, explicit
`--preserve-reviewed` replays the same shared roof contract and retains the
original reports, source archives, row/scene hashes, layer descriptors, material
pins, local support and cumulative triangle inventory. It generates no roof
geometry and transfers no structural, access, visual or native approval.

The finish-preservation inventory is checked again on the expanded package and
by the native preservation gate. Reordered input features and repeated expansion
retain the same bindings. Existing unmodeled roof omissions remain distinct
from actual visual shells.

[New-area roof publication](NEW_AREA_ROOFS.md) can now assess newly mapped
polygons inside the same expansion build. If the parent enabled this visual
kit, eligible shells can be appended outside inherited ground; unsupported
polygons remain reserved and unbuilt. A separate additive proof protects the
original rows/assets and accounts for unsupported and budget-deferred work.
Changed inherited dimensions/geometry/support, recipe or asset changes,
water/bridge terrain, legacy enclosed roofs, controllers and unsupported
iteration metadata still block. The selected Reno package must not be
reimported or stripped of assets just to obtain this bounded capability.

## Commands and review

```powershell
.\.venv\Scripts\python.exe -m tools.city_open_roofs `
  --city cities\source\city.json --output cities\roof_candidate

.\.venv\Scripts\python.exe -m tests.export_open_roof_visual_fixture `
  --suffix NEW_SYNTHETIC_SUFFIX

.\.venv\Scripts\python.exe -m tests.export_roof_preservation_fixture `
  --suffix NEW_EXPANSION_SUFFIX --pipeline
```

The fixture includes two eligible roofs and unsupported missing-dimension and
non-flat examples, plus matched named inspection cameras. Verify source and
candidate independently with the native generator gate, compare identical
frozen cameras and unchanged collision/drive evidence, and review the
`scenery_finish` and refreshed `detail_coverage` reports. The material role
`OpenRoof_membrane` reuses the shared roof-membrane recipe.
