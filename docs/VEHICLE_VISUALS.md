# Shared compact-car visual

`game/car_visual.gd` replaces the three-box placeholder with an original,
lightweight compact car: open wheel arches, sloped cabin, inset opaque windows,
two-tone roof, mirrors, handles, bumpers, grille, lamps and wheel hubs.
It is common framework code, independent of city packages and mapped data.
No downloaded models, textures, logos, fonts or real vehicle designs are used.

`game/car.gd` still owns the original chamfered collision hull and all motion.
The visual child only reads speed, steering, throttle and elapsed time:

* Four wheels roll in either direction; only the front pair steer.
* Rear lenses brighten while coasting to a stop or applying opposing throttle.
  This is a cosmetic indication of the existing arcade deceleration, not a new
  braking system. There are no additional real-time lights.
* Reset clears wheel and brake state.

The visual contains **1,938 triangles / 35 mesh instances**, eight shared
per-vehicle materials and no collision shapes. Windows are opaque stylized
glazing, not interiors or scene reflections. No suspension, physics wheel
simulation, new input actions or handling changes are introduced.

## Verification

```powershell
& $Godot --headless --path . --script res://tests/godot_car_visual_smoke.gd -- --city=res://examples/demo_city/city.json
& $Godot --windowed --resolution 1280x720 --fixed-fps 60 --path . --script res://tests/godot_car_visual_smoke.gd
```

The native-rendered variant saves front/rear/side and clean chase previews to
`work/car_visual/`, after letting the unchanged physics settle onto the road.
The test checks original hull coordinates, lack of added collision/lights,
finite outward-clockwise nondegenerate custom mesh triangles, geometry budget,
wheel/steering directions, brake state and reset. Cosmetic updates must not
write the car transform or speed. Both synthetic and selected real city pass.

Additional checks:

* **250 Python tests pass.**
* Full route: **705.71 m**, **0.863 m** maximum lateral error, four bridge
  sections, zero airborne/off-road frames or loop contacts/resets.
  River-reset and rail-impact checks pass.
* Driven native capture: **113.57 m**, no contact/reset or position writes;
  evidence in `work/car_driven/`.
* H/F11, fullscreen restoration, wide/tall resizing and clean HUD defaults pass
  `tests/godot_display_smoke.gd`.
* Both existing camera-only shadow probes pass: First Street **1,259**
  observations / **348** shared samples, pedestrian area **915 / 147**,
  both **zero errors or camera-dependent samples**.
  Evidence: `work/shadow_car_first_street_fixed/` and
  `work/shadow_car_pedestrian_fixed/`.

The shadow probe now explicitly renders a 1280×720 unscaled window. Maximizing
the interactive game had scaled screenshot pixels differently from projected
sample coordinates; fixing the test viewport restores the exact prior sample
counts without changing lighting, sample exclusions or thresholds.
