# New-area roofs in one offline expansion

The generic assembler and resumable expansion coordinator now discover added
mapped roof/carport/canopy polygons automatically. This runs inside the same
new-package build, not gameplay and not a hand-authored per-roof selection.

* **Parent with roof visuals:** continue the shared `city_open_roofs` recipe
  and cumulative budget. Existing rows, assets, materials and descriptors stay
  unchanged; eligible shells are appended on qualified added ground.
* **Blockout-only parent:** keep new polygons as explicit source omissions
  without silently enabling roof visuals.

The source importer never encloses these polygons or adds building collision.
Missing dimensions, non-flat/complex outlines, clearance failures and budget
stops leave them unbuilt. Their complete mapped polygons remain reserved by
the shared scenery helper. Unreservable/non-polygon source geometry, changed
inherited evidence, constrained terrain and unsupported legacy enclosed blockouts still
require a separate adapter.

## Shared recipe and finite work

`tools.map_roof_additions` calls the same bounded assessment and local-coordinate
export used by ordinary roof finishing. It requires the explicit mapped flat
shape, rectangular outline and metric `height`/`min_height`, actual whole-base
exported support and inherited-object clearances. Every proposed roof must be
outside all inherited ground with conservative margins. It does not fill gaps
or reinterpret old unmodeled sources as new work.

The coordinator performs at most four roof passes within one build. The shared
per-pass limit is eight shells, the cumulative limit is 384 triangles including
old roofs, and at most 256 distinct added source IDs are considered. The total
expansion triangle budget also includes new roof triangles. Existing roofs
are never discarded to make room.

The hashed `new_area_roofs` assessment separates retained, applied, unsupported,
deferred and unscanned work; it records the next source ID and incomplete scan
status. Deferred/unscanned work needs explicit review of stable IDs and budgets.
There is **no automatic post-promotion continuation publisher** yet. Before
promotion, a reviewed budget change can produce a fresh candidate from the same
protected parent/cache; after promotion, do not rebuild from an older parent
and overwrite newer reviewed work.

Supports, columns, collision, access and structural approval remain absent.
The results are visual roof shells, not complete reconstructed structures.

## Additive publication proof

The active roof report may contain the original rows followed by new rows, but
all old reports and scene bytes stay archived. The expansion records a bound
assessment and separate base/roof triangle inventories.

Native preservation does not simply relax layer equality. It replays source
eligibility, old-ground exclusion, actual exported support, shared budgets and
export into a temporary expected-byte tree. Only exact appended scenes, report
rows, hashes and descriptors pass. Missing proofs, extra layers, forged counts
and even coherently rehashed altered meshes/materials are rejected. Existing
strict preservation checks then run against the proved inherited-city view,
and actual Godot additive rendering, driving and seam checks remain required.

The proof and recipe dependencies are included in native-receipt freshness.
This does not enable unrelated sidewalk publication, historical iteration
migration, controllers, bridges or other unsupported finish contracts.

## Synthetic fixture

```powershell
.\.venv\Scripts\python.exe -m tests.export_new_area_roof_fixture --suffix NEW_SUFFIX
```

It contains two inherited roof visuals, two eligible new roofs and three new
unbuilt cases (missing dimensions, unsupported shape and inherited-ground
conflict), plus a normal new building and road expansion. Named matched cameras
cover old and new roofs. No source downloads, paid inference, real-map
selection or automatic promotion occurs.
