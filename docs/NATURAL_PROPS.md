# Natural props: first visual variation pass

`tools.natural_props` is an explicit offline visual retrofit of the existing
street-tree, park-planting and riverbank kits. It does not add a placement system,
infer species, or imply photographic reconstruction.

```powershell
.\.venv\Scripts\python.exe -m tools.natural_props `
  --city cities\selected\city.json --output cities\natural_candidate
```

Known semantic meshes receive coherent irregular profiles, independent bounded
proportions, softer foliage normals, folded leaf sprays, faceted stone shapes
and quieter greens. Added leaves use opaque geometry, not alpha textures.
Trunks and crowns share a height choice. Natural textures are explicitly replayed
at 0.95 strength. Original `foliage_dense_v1` and `stone_natural_v1` packed maps
add closer leaf detail and irregular stone grain without concrete aggregate.
They are baked by the shared surface-material tool and covered by the existing
original-art attribution in `assets/materials/surfaces/`. Other material
assignments remain pinned. The pass has a 300,000 natural-triangle budget.

Every inherited file remains byte-identical. Changed visual layers get new scene
paths and a rebased, freshly audited scenery coverage report. Terrain, map data,
collision, planters, soil, ground beds, placements and wind parameters remain
unchanged. Profiles shrink within original object bounds, not into walking space.
This intentionally cannot produce trees larger than existing reserved envelopes.

Legacy solid/trunk anchors and inherited scene identity are recorded and remain
independent of vertex/feature ordering. Migration between fresh regenerated
legacy scenes is **not** automatic source-feature state. Authored UVs, third-party
assets and unknown mesh formats require review; automatic pipeline application
remains review-required to protect inherited reviewed visuals.

Validate and render the candidate with fixed cameras and frozen animation clocks
before local selection. Existing baseline coverage reviews remain unresolved.
