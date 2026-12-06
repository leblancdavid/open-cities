extends RefCounted
## Data-only package contract. City assets must be inside the Godot project.

const DEFAULT_CITY := "res://examples/demo_city/city.json"


static func selected_manifest() -> String:
	var args := OS.get_cmdline_user_args()
	for i in range(args.size()):
		if args[i].begins_with("--city="):
			return args[i].trim_prefix("--city=")
		if args[i] == "--city":
			return args[i + 1] if i + 1 < args.size() else ""
	if FileAccess.file_exists("res://city.local.json"):
		var selection: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://city.local.json"))
		if selection is Dictionary and selection.get("city") is String:
			return selection.city
		return "" # An invalid explicit selection must not silently load another city.
	return DEFAULT_CITY


static func asset_path(manifest_path: String, relative: String) -> String:
	if relative.is_empty() or relative.is_absolute_path() or "\\" in relative or ":" in relative:
		return ""
	for part: String in relative.split("/"):
		if part in ["", ".", ".."]:
			return ""
	return manifest_path.get_base_dir().path_join(relative)


static func finite_vector(value: Variant) -> bool:
	if not value is Array or value.size() != 3:
		return false
	for component: Variant in value:
		if not (component is int or component is float) or not is_finite(float(component)):
			return false
	return true


static func bounded_number(value: Variant, low: float, high: float) -> bool:
	return (value is int or value is float) and is_finite(float(value)) and low <= float(value) and float(value) <= high


static func valid_color(value: Variant) -> bool:
	return finite_vector(value) and value.all(func(c: Variant) -> bool: return 0 <= c and c <= 1)


static func valid_foliage_wind(value: Variant) -> bool:
	return (value is Dictionary and value.size() == 3
		and bounded_number(value.get("amplitude_m"), 0, 0.06)
		and bounded_number(value.get("speed"), 0.1, 1.2)
		and bounded_number(value.get("phase"), 0, TAU))


static func valid_glazing(value: Variant) -> bool:
	if not value is Dictionary or value.get("schema_version") != 1 or value.size() != 9:
		return false
	for spec: Array in [["reflection_strength", 0, 0.45], ["roughness", 0.18, 0.65],
			["specular", 0.1, 0.65], ["interior_band_strength", 0, 0.08], ["band_spacing_m", 0.25, 0.75]]:
		if not bounded_number(value.get(spec[0]), spec[1], spec[2]):
			return false
	for name: String in ["sky_color", "horizon_color", "ground_color"]:
		if not valid_color(value.get(name)):
			return false
	return true


static func valid_material_names(value: Variant) -> bool:
	if not value is Array or value.is_empty() or value.size() > 8:
		return false
	var seen := {}
	for name: Variant in value:
		if not name is String or name.is_empty() or name.length() > 64 or seen.has(name):
			return false
		seen[name] = true
	return true


static func valid_presentation(profile: Variant) -> bool:
	if not profile is Dictionary or profile.get("schema_version") != 1:
		return false
	var lighting: Variant = profile.get("lighting", {})
	var materials: Variant = profile.get("materials", {})
	if not lighting is Dictionary or not materials is Dictionary:
		return false
	for spec: Array in [["sun_energy", 0.1, 2], ["ambient_energy", 0, 1], ["shadow_distance_m", 30, 250]]:
		if lighting.has(spec[0]) and not bounded_number(lighting[spec[0]], spec[1], spec[2]):
			return false
	for key: String in ["sun_color", "ambient_color"]:
		if lighting.has(key) and not valid_color(lighting[key]):
			return false
	for material: Variant in materials.values():
		if not material is Dictionary or material.get("kind") not in ["asphalt", "concrete", "curb"] or not valid_color(material.get("color")):
			return false
		if material.get("coordinates", "world") not in ["world", "road_uv"]:
			return false
		for spec: Array in [["variation", 0, 0.12], ["joint_spacing_m", 0.5, 4], ["joint_width_m", 0.003, 0.03]]:
			if material.has(spec[0]) and not bounded_number(material[spec[0]], spec[1], spec[2]):
				return false
	if profile.has("paving_axis"):
		var axis: Variant = profile.paving_axis
		if not axis is Array or axis.size() != 2 or not bounded_number(axis[0], -1, 1) or not bounded_number(axis[1], -1, 1):
			return false
		if Vector2(axis[0], axis[1]).length() < 0.1:
			return false
	if profile.has("architectural_glazing") and not valid_glazing(profile.architectural_glazing):
		return false
	if profile.has("landscape"):
		var spec: Variant = profile.landscape
		if not spec is Dictionary or spec.get("schema_version") != 1:
			return false
		if spec.get("backdrop", "basin") not in ["none", "basin"]:
			return false
		if not spec.get("shoreline") is String or str(spec.shoreline).get_extension() != "png":
			return false
		var bounds: Variant = spec.get("water_bounds")
		if not bounds is Array or bounds.size() != 4:
			return false
		for value: Variant in bounds:
			if not (value is int or value is float) or not is_finite(float(value)):
				return false
		if bounds[2] <= 0 or bounds[3] <= 0:
			return false
	return true


static func read_package(path: String) -> Dictionary:
	if not path.begins_with("res://") or not FileAccess.file_exists(path):
		return {"error": "City manifest not found: %s. Import a package or choose the demo." % path}
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
	if not parsed is Dictionary:
		return {"error": "City manifest must be a JSON object: " + path}
	var data: Dictionary = parsed
	if data.get("schema_version") != 1 or data.get("units") != "meters" or data.get("up") != "+Y" or data.get("forward") != "-Z":
		return {"error": "Unsupported city schema/coordinate system: " + path}
	for key: String in ["id", "name", "map", "scene", "attribution"]:
		if not data.get(key) is String or str(data[key]).is_empty():
			return {"error": "City manifest missing string: " + key}
	if not data.get("files") is Dictionary or not data.get("visual_overrides", []) is Array:
		return {"error": "City manifest requires files and visual_overrides."}
	for key: String in ["map", "scene", "attribution"]:
		if not data[key] in data.files:
			return {"error": "City asset has no hash: " + key}
	for relative: String in data.files:
		var resolved := asset_path(path, relative)
		if resolved.is_empty() or not FileAccess.file_exists(resolved):
			return {"error": "Missing/unsafe city asset: " + relative}
		if FileAccess.get_sha256(resolved) != str(data.files[relative]):
			return {"error": "City asset hash mismatch: " + relative}
	if str(data.scene).get_extension() not in ["gltf", "glb"]:
		return {"error": "City scene must be an imported glTF/GLB asset."}
	for override: Variant in data.get("visual_overrides", []):
		if not override is Dictionary:
			return {"error": "Invalid visual override."}
		for key: String in ["scene", "attribution"]:
			if not override.get(key) is String or not override[key] in data.files:
				return {"error": "Visual override requires a hashed " + key}
		if str(override.scene).get_extension() not in ["gltf", "glb"]:
			return {"error": "Visual overrides must be glTF/GLB assets."}
		if not override.get("original_visual_names") is Array or override.original_visual_names.is_empty():
			return {"error": "Visual override requires original mesh names."}
		for mesh_name: Variant in override.original_visual_names:
			if not mesh_name is String or str(mesh_name).is_empty():
				return {"error": "Invalid override mesh name."}
		if not finite_vector(override.get("translation")):
			return {"error": "Visual override requires a three-component translation."}
		if override.has("glazing_materials") and not valid_material_names(override.glazing_materials):
			return {"error": "Invalid glazing material selection."}
		if override.has("surface_materials"):
			if not preload("res://game/surface_materials.gd").valid_selection(override.surface_materials):
				return {"error": "Invalid surface material selection."}
			for material_name: String in override.surface_materials:
				if material_name in override.get("glazing_materials", []):
					return {"error": "Surface materials must not replace glazing."}
		if override.has("inspection_camera"):
			var view: Variant = override.inspection_camera
			if not view is Dictionary or not finite_vector(view.get("position")) or not finite_vector(view.get("target")):
				return {"error": "Invalid inspection-camera vectors."}
			if not (view.get("fov") is int or view.get("fov") is float) or not 1 <= float(view.fov) or not float(view.fov) <= 179:
				return {"error": "Invalid inspection-camera FOV."}
	var inspection_views: Variant = data.get("inspection_views", [])
	if not inspection_views is Array or inspection_views.size() > 16:
		return {"error": "Expected at most 16 named inspection views."}
	var view_names := {}
	for view: Variant in inspection_views:
		if not view is Dictionary or not view.get("name") is String or view.name.strip_edges().is_empty():
			return {"error": "Invalid named inspection view."}
		if view.name.strip_edges().length() > 80 or view_names.has(view.name):
			return {"error": "Invalid or duplicate inspection view name."}
		if not finite_vector(view.get("position")) or not finite_vector(view.get("target")):
			return {"error": "Invalid named inspection view vectors."}
		var eye := Vector3(view.position[0], view.position[1], view.position[2])
		var target := Vector3(view.target[0], view.target[1], view.target[2])
		var distance := eye.distance_to(target)
		if not distance >= 0.1 or not distance <= 450:
			return {"error": "Invalid named inspection view distance."}
		if not (view.get("fov") is int or view.get("fov") is float) or not 1 <= float(view.fov) or not float(view.fov) <= 179:
			return {"error": "Invalid named inspection view FOV."}
		view_names[view.name] = true
	if not data.get("visual_layers", []) is Array:
		return {"error": "visual_layers must be an array."}
	for layer: Variant in data.get("visual_layers", []):
		if not layer is Dictionary or not finite_vector(layer.get("translation", [0, 0, 0])):
			return {"error": "Visual layer requires finite translation."}
		for key: String in ["scene", "attribution"]:
			if not layer.get(key) is String or not layer[key] in data.files:
				return {"error": "Visual layer requires hashed " + key}
		if str(layer.scene).get_extension() not in ["gltf", "glb"]:
			return {"error": "Visual layers must be glTF/GLB."}
		if layer.has("signal_axis") and (not layer.signal_axis is int and not layer.signal_axis is float
				or not float(layer.signal_axis) in [0.0, 1.0]):
			return {"error": "Visual signal axis must be 0 or 1."}
		if layer.has("foliage_wind") and not valid_foliage_wind(layer.foliage_wind):
			return {"error": "Invalid bounded foliage wind settings."}
		if layer.has("leaf_sprays") and (not layer.leaf_sprays is bool or not layer.has("foliage_wind")):
			return {"error": "Leaf-spray rendering requires explicit bounded wind ownership."}
	if data.has("presentation"):
		if not data.presentation is String or not data.presentation in data.files:
			return {"error": "Presentation profile must be hashed."}
		var profile: Variant = JSON.parse_string(FileAccess.get_file_as_string(asset_path(path, data.presentation)))
		if not valid_presentation(profile):
			return {"error": "Invalid/unsupported presentation profile."}
		if profile.has("landscape") and (asset_path(path, profile.landscape.shoreline).is_empty()
				or not profile.landscape.shoreline in data.files):
			return {"error": "Landscape shoreline requires a safe hashed asset."}
	if data.has("scenery_finish"):
		if not data.scenery_finish is String or not data.scenery_finish in data.files:
			return {"error": "Scenery finish requires a hashed report."}
		var report: Variant = JSON.parse_string(FileAccess.get_file_as_string(asset_path(path, data.scenery_finish)))
		if not preload("res://game/scenery_finish.gd").valid_report(report, data):
			return {"error": "Invalid scenery finish plan."}
	# Check external glTF dependencies too, not just the top-level scene.
	for relative: String in data.files:
		if relative.get_extension() != "gltf":
			continue
		var gltf: Variant = JSON.parse_string(FileAccess.get_file_as_string(asset_path(path, relative)))
		if not gltf is Dictionary:
			return {"error": "Invalid glTF JSON: " + relative}
		for dependency: Dictionary in gltf.get("buffers", []) + gltf.get("images", []):
			var uri: String = dependency.get("uri", "")
			if not uri.is_empty() and not uri.begins_with("data:"):
				var resolved := relative.get_base_dir().path_join(uri)
				if asset_path(path, resolved).is_empty() or not resolved in data.files:
					return {"error": "Unsafe/unhashed glTF dependency: " + uri}
	return data
