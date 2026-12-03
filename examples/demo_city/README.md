# Synthetic runtime demo

This small CC0-1.0 city is deliberately tracked as the framework's runnable
default and test fixture. It is invented, not OpenStreetMap or a real location.
It contains no photographs, neural inference, logos or third-party city assets.

Source: `examples/map_fixture/`; generation settings: `config/map.json`.
Regenerate into new directories rather than overwrite this checked fixture:

```powershell
.\.venv\Scripts\python.exe -m tools.map_layout --input examples/map_fixture/layout.geojson --manifest examples/map_fixture/manifest.json --output work/demo_export_new
.\.venv\Scripts\python.exe -m tools.city_package build --input work/demo_export_new --output work/demo_package_new --id demo --name "Synthetic demo — not a real city"
```

Runtime fixture is `city.json`, `map.json`, `corner.gltf`, `ATTRIBUTION.md` and
their hashed source records. Other user-built packages belong in ignored
`cities/`, not here. Godot import state itself stays in ignored `.godot/`.
