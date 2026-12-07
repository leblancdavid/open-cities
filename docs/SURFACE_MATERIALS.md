# Shared scenery materials

The library has **45 original, stylized procedural materials**: plaster,
stucco, concrete, brick/block/stone, wood, painted/corrugated/panel metal,
shingles/membrane, asphalt, gravel, soil, short grass, bark, leaves, petals,
canvas, paper, rubber, molded plastic, brushed metal, paint, optical glass and
ceramic glaze.
These are approximations, not observed reconstruction or photographic scans.

## Review the look

Run `game/material_gallery.tscn` in Godot. **Space** compares flat/textured surfaces;
**L** cycles daylight, low sun and an overcast approximation; the mouse wheel
zooms. Samples use the same base color within each family so differences come
from texture, not an unrelated palette. The overcast preset is a simple lighting
test, not a weather simulation.

```powershell
& $Godot --path . res://game/material_gallery.tscn
& $Godot --headless --path . --script tests/godot_surface_materials_smoke.gd
& $Godot --path . --windowed --resolution 1280x720 `
  --script tests/godot_surface_materials_smoke.gd -- `
  --capture-output=res://work/surface_review
```

Captures compare identical cameras and lighting with no animated clock. The
gallery and close views are captured with three lighting setups.

## Ownership and performance

* `config/surface_materials.json`: catalog, metric scale and bounded strengths.
* `tools/surface_materials.py`: deterministic, offline map baking.
* `assets/materials/surfaces/`: original artwork, attribution and bake hashes.
* `game/surface_materials.gd`, `game/shaders/surface_detail.gdshader`: shared
  runtime rendering, no inference/network/generation jobs.
* `tools/city_surface_materials.py`: explicit reviewed package adapter.
* `config/scenery_materials.json`: shared prop/material semantic contracts.
* `tools/scenery_materials.py`: offline coverage audit and scenery finish adapter.
* `game/scenery_finish.gd`: replay of hashed, explicit scenery assignments.

Each 512×512 RGBA texture packs linear luminance, warm/cool chroma, height and
roughness. One sampler, three world-aligned projections, mipmaps and anisotropic
filtering avoid a separate color/normal/roughness texture set and work without
UVs or tangents. Derivative bump mapping adds lighting response, not geometry.
Broad low-amplitude world-space variation reduces obvious repetition.
Colors, metallic response and sidedness come from the original material.
Textures are shared; shader materials are cached per source material/selection.
All 45 packed maps together require about 60 MiB uncompressed with mipmaps,
excluding driver overhead; individual packages load only selected maps. Six
controller-owned standard material families additionally have baked color/normal
maps (up to about 16 MiB). These keep signal/brake/emission controllers on the
same StandardMaterial3D objects. There are 57 PNG maps in total.

### Ground alignment and texture aliasing

The default `ground_finish` stage follows scenery coverage. It uses
`config/ground_finish.json` for a restrained, **inferred art palette**, not a
regional/climate or land-use classifier. Existing reviewed assignments are
preserved; new eligible scenes receive the revised meadow, earth, asphalt and
concrete recipes. No parks, access routes or terrain are invented.

Sidewalk UVs are clipped into road strips and explicit affine junction aprons.
Each output triangle retains the source triangle's height field and interpolated
normal, including graded sidewalks; collision and other street primitives stay
unchanged. Unsupported inputs or exceeded budgets require review.

For an explicitly requested retrofit, build a separate unselected candidate:

```powershell
.\.venv\Scripts\python.exe -m tools.ground_finish `
  --city cities\source\city.json --output cities\ground_candidate --retrofit
```

Packed maps have mipmaps and anisotropic sampling; project filtering is 16×.
Derivative bump fades as its texels become subpixel, and procedural sidewalk
joints use derivative-based smoothing and reduced subpixel contrast. This targets
texture shimmer; screen-space/MSAA alone does not fix shader-detail aliasing.
Meadow ground additionally uses deterministic world-space clumps and fine
mottling, with restrained warm/dry color variation. These cross mesh boundaries
without seams and fade by pixel footprint to avoid procedural-detail shimmer;
soil keeps its separate, quieter treatment. This is visual variation only,
not an inference of vegetation condition or added grass geometry.
Shared `mineral_variation.gdshaderinc` now adds filtered earth/gravel mottling
and lighter asphalt/concrete tone and roughness variation. Only explicit ground
recipes participate; structural concrete, paint, lettering and authored textures
are not blanket-weathered. Generic ground materials restrict this treatment to
horizontal/sloped ground-facing surfaces. Finished urban paving retains its
existing joints and UVs, with small whole-slab tone differences using those same
coordinates; curbs receive half-strength variation. No cracks, potholes, stains,
road markings, collision or placements are generated.
This runtime shader update applies to already selected recipes without a city
rebuild. The native aliasing smoke test includes earth, gravel, asphalt, concrete
and both world-axis/road-UV paving, verifies visible but bounded A/B differences,
and writes isolated comparisons to `work/mineral_variation_fixture/`.
The native `tests/godot_ground_aliasing_smoke.gd` checks a small camera translation
over isolated grazing-angle surfaces. It is a regression check, not a guarantee
against every distance, GPU or scene artifact.

Regenerate maps and pinned linear-data/mipmap import settings:

```powershell
.\.venv\Scripts\python.exe -m tools.surface_materials
```

## Explicit city opt-in

No blanket material replacement runs on load. An offline, package-local plan
names stable source building IDs and existing glTF material names:

```json
{
  "schema_version": 1,
  "selections": [
    {
      "building_id": "fixture/house",
      "material_name": "wall",
      "material": "stucco_fine",
      "strength": 0.75,
      "basis": "inferred",
      "approved": true
    }
  ]
}
```

```powershell
.\.venv\Scripts\python.exe -m tools.city_surface_materials `
  --city cities\source\city.json --plan work\surface_plan.json `
  --output cities\surface_candidate
```

This copies all inherited hashed assets unchanged, annotates only approved
materials, records evidence/catalog/texture hashes, validates the new package and
**does not select it**. Existing surface assignments, glazing, paving finishes,
textured/custom/emissive/transparent and vertex-colored materials are protected.
No geometry, collision, openings or placement changes. Selections are keyed by
building ID and material name, never list order, location or a random process
hash. Expansion preserves annotations in inherited overrides; reapplying a plan
to a fresh expanded source targets only the same stable IDs.
Use F9 for finish comparison in packages with a presentation profile; F6 also
restores original visuals. On packages without presentation, F6 still restores
the original visuals.

The building-specific adapter supports named materials in inspectable glTF
**building overrides**. The separate scenery adapter below covers props, base-map
surfaces, special shaders and inspected GLB vehicle batches.
Automated imagery classification and geographic/regional material selection
remain unsupported.

## Automatic finishes and future expansions

The generic pipeline enables **`surface_materials`** by default. It textures
only **newly generated shared templates**, never all inherited meshes.
`config/surface_material_policy.json` maps inferred architectural styles and
low-rise layouts to coordinated wall, roof and base-course finishes. Pitched
low-rise roofs have a separate recipe. This is an artist-authored material
policy, not observed construction or a worldwide regional palette. Supply a full
`surface_material_policy` object in a pipeline profile for another art direction.
Custom stage profiles must explicitly include the new stage switch.

Variation is chosen by seed + stable feature ID + material role, independent of
feature order. Applied selections and per-material definition/texture signatures
are saved in the normal pipeline `choices.json`. A fresh expansion using
**`--state`** reuses those exact choices—even after candidate materials are added
to the policy. A changed/removed chosen material, missing signature or vanished
named role requires review instead of quietly choosing something else.
An expanded build from an existing finished package preserves its annotations
and only textures new generated buildings. Reviewed reconstructions must still
be reattached when rebuilding from raw sources; choices are not an asset archive.

Explicit retrofits also archive an updated pipeline report and expansion state
without modifying old report bytes. Use the selected package's **current**
`pipeline` report to find the updated `choices` path.

For an existing map, generate a proposal explicitly, review it, then apply it:

```powershell
.\.venv\Scripts\python.exe -m tools.city_surface_materials `
  --city cities\source\city.json --plan-existing-templates `
  --output work\retrofit_plan.json
.\.venv\Scripts\python.exe -m tools.city_surface_materials `
  --city cities\source\city.json --plan work\retrofit_plan.json `
  --output cities\textured_candidate
```

Retrofit proposals recognize hashed shared inferred-design reports and retain
bespoke/unrecognized overrides. They record skips/review items and bind to the
source manifest hash so a stale proposal cannot texture a newer source silently.
This explicit retrofit command is separate from the pipeline's automatic
**new-template-only** rule. Neither command changes the local city selection.

## Whole-scene coverage: required for new development

The default **`scenery_materials`** pipeline stage runs after all new geometry,
building finishes and glazing annotations. It audits every visible mesh surface
in the base scene, visual overrides and additive layers; hidden source meshes
replaced by overrides do not inflate coverage. The hashed report referenced by
the manifest's `scenery_finish` field contains exact scene/mesh/surface selectors,
material choices, signatures, coverage counts and actionable unknown-role items.
Gameplay only replays these selections; it does not classify materials.

Supported finishes include:

| Family | Surface treatment |
|---|---|
| Furniture / bicycle racks / poles | Painted metal, weathered bench wood, cast planter concrete |
| Trees / shrubs / flowers | Ridged bark, leaf structure, petal grain; foliage wind retained |
| Parks / banks / paving | Grass, soil, asphalt aggregate, concrete grain; existing joints retained |
| Vehicle kit | Fine paint, rubber, molded trim, brushed alloy and clean optical surfaces |
| Signs / traffic controls | Painted panels, molded housing, prismatic lenses; signal emission retained |
| Storefront displays | Wood shelves, ceramic objects, paper, pots and soil |
| Building life / frontages | Canvas shades/awnings, painted equipment, brushed vents, lamp optics |
| Plain blockouts / structural trim | Conservative color-preserving microfinish, not reconstruction |

Already authored textures and custom materials remain protected. Clear glass
receives extremely restrained optical variation; lettering is intentionally clean
to avoid damaging readability. Mapped blockout water keeps its authored flat
material until a landscape finish is applied. Finished river water retains its existing animated ripple
normal/color shader. These are explicit coverage categories, not missing textures
silently counted as successes. Unknown roles become `review_required` entries.

**For every new prop or scenery generator:**

1. Use the existing kit owner from `config/prop_kits.json`.
2. Keep a semantic material role, registered in `config/scenery_materials.json`;
   do not discard material meaning while batching by color. The frontage/detail
   exporters preserve `extras.surface_roles` while retaining existing names.
3. Register the appropriate existing texture or add an original/licensed texture
   to the shared catalog. Document deliberate clean/special-shader exceptions.
4. Run the generic pipeline's coverage stage; review its unknown/preserved
   categories. Never add a blanket random-noise fallback to hide missing recipes.
5. Run synthetic preservation/expansion tests, native import/controller checks,
   fixed-camera comparisons with animation clocks frozen, and drive checks.

Exact compatibility adapters recognize the shared legacy color-batched kits and
parked-car exporter contracts. They do **not** classify arbitrary RGB colors or
third-party materials by a coincidental name. New vehicle exports preserve
`Car_<role>` names; moving vehicle textures use local triplanar coordinates to
avoid swimming. Static objects use metric world coordinates. Shader materials
are cached by visual properties rather than allocating one per face.

An explicit current-map retrofit, still building a new package:

```powershell
.\.venv\Scripts\python.exe -m tools.scenery_materials `
  --city cities\source\city.json --output cities\fully_finished --retrofit
```

Without `--retrofit`, inherited building overrides are protected. The generic
pipeline similarly preserves inherited building overrides while finishing new
templates and known shared kit layers. Existing scenery assignments remain
pinned across reruns/layer reordering; new kit assets get the same semantic
recipes automatically. No placement, elevation, collision, geometry, source
palette, animation amplitude or light source is added or changed.
Changing a pinned scenery material definition raises a review record rather
than selecting a different recipe. Keep published catalog IDs immutable; use a
new material ID for a revised appearance, then approve its migration explicitly.
Explicit terrain migration rebases the assignment report to relocated scene
paths while preserving every selected texture and archiving the old report;
it must not lose finishes or regress an elevation-aware map to flat ground.

Use F9 for the overall finish comparison. Tests can use
`world.set_scenery_detail_enabled(false/true)` to compare only this pass while
holding lighting, original building textures, wind pose and water time fixed.

## Street imagery: evidence, not pasted photos

There is **no street-view download or automatic image classifier** in this
change. Use only imagery with permission to process it, reviewed offline. Choose
a reusable material and record only the visible surface; a facade photo cannot
establish unseen side/rear/roof materials. Leave unclear surfaces unchanged.
For such a selection, set `"basis": "imagery_review"` and include:

```json
"evidence": {
  "source": "package-local licensed capture identifier",
  "license": "the actual license or permission reference",
  "permission_to_process": true,
  "reviewer": "reviewer identifier",
  "surface": "visible front facade only",
  "confidence": 0.85
}
```

Evidence and imagery remain package-local. This is a human-reviewed annotation,
not verification of rights by the tool, automatic inference, or a claim that a
whole named material represents one photographed facade. If a material is shared
across observed and unobserved faces, split it offline in an explicitly reviewed
asset first, or keep the selection labeled inferred. Never use building names or
unmapped empty space as material evidence.

## Verification

`tests/test_surface_materials.py` checks reproducible artwork, edge continuity,
validation, source-byte preservation, protected finishes, imagery-review
requirements, selection stability after reorder/expansion and overwrite refusal.
`tests/test_surface_pipeline.py` exercises default automatic finishes, changed
recipes, state replay on differently shaped/reordered expansions, inherited
override preservation, disabled stages and explicit retrofit state migration.
Native resource tests and rendered A/B checks are in
`tests/godot_surface_materials_smoke.gd`. City integration/drive tests must also
be run on a new candidate before promotion; the gallery does not prove city-wide
performance or reconstructive accuracy.
`tests/test_scenery_materials.py` verifies semantic recipes, unknown-role reviews,
preservation, validation, protected overrides and reordered/differently shaped
expansions. `tests/godot_scenery_materials_smoke.gd` verifies imported assignments,
controller-owned signals, wind shaders, moving-car mapping and optional frozen
before/after scenery captures.
