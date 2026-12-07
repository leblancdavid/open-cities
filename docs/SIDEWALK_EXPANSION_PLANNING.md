# New-area sidewalk planning

`tools.city_sidewalk_expansion` produces **review-only proposals**, not a
finished map or permission to generate new layers. The capability is registered
as `review_required`; neither the pipeline nor selected-map iteration enables
it automatically.
The separate explicit [publisher](SIDEWALK_EXPANSION_PUBLICATION.md) can now
consume a fresh plan and build a new additive candidate. Planning itself remains
review-only and never exports scene geometry.

```powershell
.\.venv\Scripts\python.exe -m tools.city_sidewalk_expansion `
  --parent cities\previous\city.json `
  --city cities\expanded\city.json --output work\sidewalk_plan.json

# Exact recomputation: changed input, recipe, framework or proposal is stale.
.\.venv\Scripts\python.exe -m tools.city_sidewalk_expansion `
  --parent cities\previous\city.json `
  --city cities\expanded\city.json --output work\sidewalk_plan.json --check
```

Use a new report path outside both immutable packages. Planning performs no
network activity, adds no assets, updates no package/report/support pointers,
and never changes local selection or inherited redistribution approval.
Nothing from this report is visible as new pavement in gameplay.

## Scope and evidence

The exact parent/expansion pair must pass the existing strict map, scene,
collision, finish-state and descriptor preservation checks. This does not waive
native verification or approve unsupported root contracts.

Only added **road records and separately mapped sidewalk ways** are considered;
inherited records remain untouched. Separate ways need explicit numeric widths
and straight, supported alignment just as in the initial build. The entire prior
ground envelope plus 0.25 m is reserved, including its empty acquisition buffer.
Whole-object, actual road collision, greenery, entrance, crossing and other
shared reservations also apply.
This conservative policy can intentionally leave gaps.

The shared sidewalk generator uses the inherited, frozen profile and mapped
side/width/source-direction evidence. Support is qualified against actual
exported triangulated ground, not a DEM height guess. The shared ground reader
now recognizes the exact `expansion_<16 lowercase hex>_` exporter namespace;
arbitrary/custom scene prefixes remain unsupported. The corresponding native
sidewalk support check recognizes the same names.

Retained tile and triangle counts consume the cumulative budgets before any
new proposal is considered. Plans and publication reports list budget deferrals
separately from evidence and support rejections. If a scan stops, its deferral
identifies where it stopped and records the remaining work. Feature ID lists
describe the plan's scope; deferred portions still require review. The publisher
uses the frozen budget and does not automatically resume the scan or raise its
limits. No quota filling, narrower/sliver tiles or removal
of previous choices is allowed. Stable road-side or path-slot anchors accompany
observed evidence, footprints and support qualification. Path plans also bind
the expanded source layout hash.
Proposals contain no published scene or approved access claim.

Plan freshness binds both manifests/file inventories, retained support inventory,
the frozen recipe and the shared offline toolchain/config/dependency versions.
Checking a plan recomputes all proposals and review records, not merely a checksum
supplied by the report itself.

## Publication boundary

Ordinary expansion verification still requires exact descriptor equality and
unchanged sidewalk rows. Do **not** append scenes and loosen that equality.
The explicit publisher supplies a separate additive contract covering:

* immutable inherited rows/assets/descriptors and original report bindings;
* new per-row producer bindings, active support-report lineage and future expansion;
* deterministic exported geometry and cumulative placement/material budgets;
* native additive preservation, imported vertex support and seam-drive checks;
* isolated identical-camera visual review and receipt freshness;
* safe integration with the offline build/verify/review/promote loop.

Automatic continuation remains unsupported. Selected-map publication uses the
separate explicit [iteration adapter](SIDEWALK_PUBLICATION_ITERATION.md).
Existing iteration/fixture root
migration, curves, crossings/ramps and constrained water/bridge terrain are
separate follow-up adapters.

## Synthetic evidence

The original expansion fixture initially proposed zero tiles because namespaced
exported ground was omitted by the reader. With exact shared-name recognition,
the same preserved package proposed 14 full-width tiles, retaining 12 old tiles
and their 480 triangles in the cumulative budget. The failed-support plan remains
preserved as `work/sidewalk_new_area_plan_v1.json`; the later diagnostic plan is
`work/sidewalk_new_area_plan_v2.json`. Plans are local evidence, can become stale
as this adapter changes, and are not packages or native visual approvals.
The final toolchain-bound plan is `work/sidewalk_new_area_plan_release_v4.json`;
its exact recomputation check passed with 14 proposals. A native verification
attempt under `work/sidewalk_new_area_support_native_v1/` was invalidated when
the verifier fingerprint changed during the run; no approval is taken from it.
The fresh `work/sidewalk_new_area_support_native_v2/` run passed native import,
integration, inherited rendering/lighting, sidewalk-support and seam-drive
gates; its receipt was checked current. This verifies the preserved expansion
and expanded-ground indexing, **not** native support for the 14 unpublished
proposals. Visual approval/selection remains separate.
The combined affected-module regression passed 61 tests with one platform skip,
including six new planning tests. Its four-worker replay had identical counts.
The earlier `sidewalk_new_area_regression_v3.log` failed because of a misspelled
test-module name; corrected serial `sidewalk_new_area_regression_v4.log` and
parallel `work/sidewalk_parallel_benchmark_v1/summary.json` both passed.
The full four-worker suite at `6980908` subsequently passed 742 tests:
715 passed, 27 optional/private/platform skips in 18m15s
(`work/parallel_full_release_v1/summary.json`). This covers the planning and
expanded-ground reader slice, not an unfinished geometry publisher.

`cities/sidewalk_expansion_candidate_new_area_plan_v1` is an unselected
synthetic expansion with **only the inherited sidewalks**, not those proposals.
No selected real map is available (`city.local.json` is absent).
