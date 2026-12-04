# Additive street furniture

Bicycle racks extend the shared kit in `tools/city_finish.py` and its ownership
entry in `config/prop_kits.json`; there is no city-specific rack generator.
The rack assembly consists of two capped rectangular metal hoops with mounting
plates. It adds no bicycles, collision, lights, animation or gameplay behavior.

## Opt-in generation

```powershell
.\.venv\Scripts\python.exe -m tools.city_finish `
  --city cities\my_finished_city\city.json --output cities\my_rack_candidate `
  --add-bicycle-racks
```

Alternatively enable `bicycle_racks` in a pipeline profile. It is disabled by
default. Placement is illustrative/inferred, not evidence of mapped bicycle
parking, a cycling route, public access or local design-standard compliance.

The adapter requires existing finished, flat, untranslated sidewalk geometry
and hashed street/finish metadata. It reserves a **3.3 × 1.3 m envelope** for
each two-hoop assembly, including bicycle space rather than only the metal.
It protects inherited prop/display footprints, recorded pedestrian connections,
driveways, authored door-approach exclusion strips, walking strips, crossings,
junctions, buildings, water and bridge/ramp corridors. Door exclusion strips
are safety masks, not invented paths. Missing crossing metadata or unsupported
support produces an actionable failure instead of relaxed clearances.

There is a finite eight-assembly/4,000-triangle budget. Geometry is localized per
assembly and batched by shared material. Source-road/side/distance anchors,
support elevations, conservative envelopes, kit version and inferred basis are
recorded. Source order does not change the result; persisted per-anchor migration
through changed road geometry remains future work.

The new package references `furniture_extension/report.json`; later placement
passes reserve its envelopes. All inherited files, overrides and additive layers
are retained unchanged. Existing destinations and duplicate rack passes are
rejected. Selection is never changed by the builder.

## Local validation

`cities/reno_bicycle_scenery_v3/` adds **two assemblies / 240 triangles** to
`cities/reno_storefront_scenery_v1/`. Earlier four-assembly candidates are not
selected: visual review motivated wider entrance/path exclusions.

Native runtime, frozen-camera before/after captures, source/collision integration
and the 705.71 m driving loop pass. Evidence:

* `work/bicycle_scenery_capture_v3/`
* `work/bicycle_scenery_runtime_v3.log`
* `work/bicycle_scenery_integration_v3.log`
* `work/bicycle_scenery_route_v3.log`

The full Python run encountered two errors in concurrently edited terrain
acquisition code; no full-suite pass is claimed for that snapshot. Targeted
furniture, pipeline and storefront tests pass.
