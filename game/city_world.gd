extends "res://game/world.gd"
## City-independent visual overrides. Collision always comes from the base map.

var original_building_meshes: Array[MeshInstance3D] = []
var original_visibility: Dictionary = {}
var replacements: Array[Node3D] = []
var replacement_enabled := true
var integration_ready := false
var inspection_camera: Camera3D
var inspection_cameras: Array[Camera3D] = []
var inspection_index := 0
var city_label: Label
var detail_layers: Array[Node3D] = []
var presentation_data: Dictionary = {}
var finish_enabled := true
var material_edits: Array[Dictionary] = []
var presentation_sun: DirectionalLight3D
var presentation_environment: Environment
var baseline_lighting: Dictionary = {}
var foliage_controllers: Array[Node] = []
const UrbanSurface = preload("res://game/shaders/urban_surface.gdshader")
const ArchitecturalGlazing = preload("res://game/shaders/architectural_glazing.gdshader")
const TrafficSignal = preload("res://game/traffic_signal.gd")
const FoliageWind = preload("res://game/foliage_wind.gd")
const LandscapePresentation = preload("res://game/landscape_presentation.gd")
const SurfaceMaterials = preload("res://game/surface_materials.gd")
const SceneryFinish = preload("res://game/scenery_finish.gd")
var scenery_shader_edits: Array[ShaderMaterial] = []
var scenery_standard_edits: Array[StandardMaterial3D] = []
var scenery_finish_targets := 0
var landscape_controller: Node


func _ready() -> void:
	super._ready()
	if imported == null:
		return
	var claimed := {}
	# Validate the complete override set before hiding any original visuals.
	for entry: Dictionary in city_manifest.get("visual_overrides", []):
		for mesh_name: String in entry.original_visual_names:
			var matches: Array = imported.find_children(mesh_name, "MeshInstance3D", true, false).filter(
				func(node: Node) -> bool: return str(node.name) == mesh_name)
			if matches.size() != 1 or claimed.has(mesh_name):
				push_error("City override has ambiguous/missing/duplicate mesh: " + mesh_name)
				get_tree().quit(1)
				return
			claimed[mesh_name] = true
			var mesh: MeshInstance3D = matches[0]
			original_building_meshes.append(mesh)
			original_visibility[mesh_name] = mesh.visible
		var packed: PackedScene = load(CityPackage.asset_path(city_manifest_path, entry.scene))
		if packed == null:
			push_error("Import city override first: " + str(entry.scene))
			get_tree().quit(1)
			return
		var model: Node3D = packed.instantiate()
		if model is CollisionObject3D or not model.find_children("*", "CollisionObject3D", true, false).is_empty():
			model.free()
			push_error("City visual overrides must not add collision.")
			get_tree().quit(1)
			return
		model.position = vec(entry.translation)
		# Imported automatic LODs can collapse narrow facade bevels. Keep these
		# small authored replacements detailed without changing background LOD.
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			mesh.lod_bias = 16.0
		add_child(model)
		replacements.append(model)
		if entry.has("inspection_camera"):
			add_inspection_camera(entry.inspection_camera)
	for view: Dictionary in city_manifest.get("inspection_views", []):
		add_inspection_camera(view)
	for entry: Dictionary in city_manifest.get("visual_layers", []):
		var packed: PackedScene = load(CityPackage.asset_path(city_manifest_path, entry.scene))
		if packed == null:
			push_error("Import city visual layer first: " + str(entry.scene))
			get_tree().quit(1)
			return
		var model: Node3D = packed.instantiate()
		if model is CollisionObject3D or not model.find_children("*", "CollisionObject3D", true, false).is_empty():
			model.free()
			push_error("City visual layers must not add collision.")
			get_tree().quit(1)
			return
		model.position = vec(entry.get("translation", [0, 0, 0]))
		add_child(model)
		detail_layers.append(model)
		if entry.has("signal_axis"):
			var controller := Node.new()
			controller.set_script(TrafficSignal)
			model.add_child(controller)
			controller.configure(model, int(entry.signal_axis))
		if entry.has("foliage_wind"):
			var controller := Node.new()
			controller.set_script(FoliageWind)
			model.add_child(controller)
			controller.configure(model, entry.foliage_wind, entry.get("leaf_sprays", false))
			foliage_controllers.append(controller)
	if not prepare_presentation():
		return
	if not prepare_surface_materials():
		return
	if not SceneryFinish.prepare(self):
		get_tree().quit(1)
		return
	if presentation_data.has("landscape"):
		landscape_controller = Node.new()
		landscape_controller.set_script(LandscapePresentation)
		add_child(landscape_controller)
		landscape_controller.configure(self, presentation_data.landscape)
	var bindings := {"city_compare": KEY_F6, "city_inspect": KEY_F7, "city_next_view": KEY_N, "city_finish_compare": KEY_F9}
	for action: String in bindings:
		if not InputMap.has_action(action):
			InputMap.add_action(action)
			var binding := InputEventKey.new()
			binding.physical_keycode = bindings[action]
			InputMap.action_add_event(action, binding)
	var layer := CanvasLayer.new()
	register_overlay(layer)
	city_label = Label.new()
	city_label.position = Vector2(570, 26)
	city_label.add_theme_font_size_override("font_size", 14)
	city_label.add_theme_constant_override("outline_size", 5)
	city_label.add_theme_color_override("font_outline_color", Color("#172329"))
	layer.add_child(city_label)
	set_replacement_enabled(true)
	integration_ready = true


func add_inspection_camera(view: Dictionary) -> void:
	var camera := Camera3D.new()
	camera.fov = float(view.fov)
	camera.far = 500
	camera.set_meta("inspection_title", view.get("name", ""))
	add_child(camera)
	camera.position = vec(view.position)
	var target: Vector3 = vec(view.target)
	var direction := (target - camera.position).normalized()
	var up := Vector3.FORWARD if absf(direction.dot(Vector3.UP)) > 0.999 else Vector3.UP
	camera.look_at(target, up)
	inspection_cameras.append(camera)
	if inspection_camera == null:
		inspection_camera = camera


func set_replacement_enabled(enabled: bool) -> void:
	replacement_enabled = enabled
	for mesh: MeshInstance3D in original_building_meshes:
		mesh.visible = false if enabled else bool(original_visibility[str(mesh.name)])
	for model: Node3D in replacements:
		model.visible = enabled
	for model: Node3D in detail_layers:
		model.visible = enabled and finish_enabled
	set_presentation_enabled(enabled and finish_enabled)
	update_city_label()


func update_city_label() -> void:
	if city_label:
		city_label.text = str(city_manifest.name)
		if not replacements.is_empty() or not detail_layers.is_empty():
			city_label.text += " / " + ("DETAILED" if replacement_enabled else "ORIGINAL")
			city_label.text += "\nF6 original / detailed"
		if not inspection_cameras.is_empty():
			city_label.text += "\nF7 street view  ·  N next view"
			if inspection_camera.current and not str(inspection_camera.get_meta("inspection_title")).is_empty():
				city_label.text += "  ·  " + str(inspection_camera.get_meta("inspection_title"))
		if not presentation_data.is_empty():
			city_label.text += "\nF9 finish " + ("ON" if replacement_enabled and finish_enabled else "OFF")
		city_label.text += "\n" + str(city_manifest.get("credits", ""))
		city_label.text += "\nCredits / rights: " + CityPackage.asset_path(city_manifest_path, city_manifest.attribution)


func set_vegetation_time(seconds: float, animated: bool = false) -> void:
	for controller: Node in foliage_controllers:
		controller.animated = animated
		controller.update_time(seconds)


func _process(delta: float) -> void:
	super._process(delta)
	if not integration_ready:
		return
	if Input.is_action_just_pressed("city_compare"):
		set_replacement_enabled(not replacement_enabled)
	if Input.is_action_just_pressed("city_inspect") and inspection_camera:
		if inspection_camera.current:
			chase_camera.make_current()
		else:
			inspection_camera.make_current()
		update_city_label()
	if Input.is_action_just_pressed("city_next_view") and not inspection_cameras.is_empty():
		inspection_index = (inspection_index+1) % inspection_cameras.size()
		inspection_camera = inspection_cameras[inspection_index]
		inspection_camera.make_current()
		update_city_label()
	if Input.is_action_just_pressed("city_finish_compare") and not presentation_data.is_empty():
		finish_enabled = not finish_enabled
		set_replacement_enabled(replacement_enabled)


func prepare_presentation() -> bool:
	if not city_manifest.has("presentation"):
		return true
	presentation_data = JSON.parse_string(FileAccess.get_file_as_string(
		CityPackage.asset_path(city_manifest_path, city_manifest.presentation)))
	presentation_sun = find_children("*", "DirectionalLight3D", true, false)[0]
	var environment_node: WorldEnvironment = find_children("*", "WorldEnvironment", true, false)[0]
	presentation_environment = environment_node.environment
	baseline_lighting = {"sun_energy": presentation_sun.light_energy, "sun_color": presentation_sun.light_color,
		"ambient_energy": presentation_environment.ambient_light_energy,
		"ambient_color": presentation_environment.ambient_light_color,
		"shadow_distance_m": presentation_sun.directional_shadow_max_distance}
	var cached_materials := {}
	var axis_data: Array = presentation_data.get("paving_axis", [1, 0])
	var axis := Vector2(axis_data[0], axis_data[1]).normalized()
	# Apply only to named surfaces inside replacement assets, never untouched
	# background meshes. Shader materials are shared per role, not per triangle.
	for model: Node3D in replacements:
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			var role := str(mesh.name)
			if not presentation_data.get("materials", {}).has(role):
				continue
			if not cached_materials.has(role):
				var spec: Dictionary = presentation_data.materials[role]
				var material := ShaderMaterial.new()
				material.shader = UrbanSurface
				material.set_shader_parameter("base_color", color_from_array(spec.color))
				material.set_shader_parameter("surface_kind", {"asphalt": 0, "concrete": 1, "curb": 2}[spec.kind])
				material.set_shader_parameter("variation", float(spec.get("variation", 0.04)))
				material.set_shader_parameter("joint_spacing", float(spec.get("joint_spacing_m", 1.6)))
				material.set_shader_parameter("joint_width", float(spec.get("joint_width_m", 0.012)))
				material.set_shader_parameter("paving_axis", axis)
				material.set_shader_parameter("use_paving_uv", spec.get("coordinates", "world") == "road_uv")
				cached_materials[role] = material
			for surface in range(mesh.mesh.get_surface_count()):
				var spec: Dictionary = presentation_data.materials[role]
				if spec.kind == "concrete" and spec.get("coordinates", "world") == "road_uv":
					var arrays: Array = mesh.mesh.surface_get_arrays(surface)
					var texcoords: Variant = arrays[Mesh.ARRAY_TEX_UV]
					if not texcoords is PackedVector2Array or texcoords.size() != arrays[Mesh.ARRAY_VERTEX].size():
						push_error("Road-local concrete requires offline paving UVs; rebuild the city rendering assets.")
						get_tree().quit(1)
						return false
				material_edits.append({"mesh": mesh, "surface": surface,
					"original": mesh.get_surface_override_material(surface), "styled": cached_materials[role], "category": "surface"})
	return prepare_glazing()


func prepare_glazing() -> bool:
	if not presentation_data.has("architectural_glazing"):
		return true
	var settings: Dictionary = presentation_data.architectural_glazing
	var cached := {}
	for index in range(replacements.size()):
		var names: Array = city_manifest.visual_overrides[index].get("glazing_materials", [])
		if names.is_empty():
			continue
		var found := {}
		for mesh: MeshInstance3D in replacements[index].find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				var source: Material = mesh.mesh.surface_get_material(surface)
				if source == null or not source.resource_name in names:
					continue
				if not source is StandardMaterial3D:
					push_error("Architectural glazing requires a standard glTF material.")
					get_tree().quit(1)
					return false
				found[source.resource_name] = true
				var color: Color = source.albedo_color
				if not cached.has(color):
					var styled := ShaderMaterial.new()
					styled.shader = ArchitecturalGlazing
					styled.set_shader_parameter("base_color", color)
					for key: String in ["sky_color", "horizon_color", "ground_color"]:
						styled.set_shader_parameter(key, color_from_array(settings[key]))
					for key: String in ["reflection_strength", "interior_band_strength", "band_spacing_m"]:
						styled.set_shader_parameter(key, float(settings[key]))
					styled.set_shader_parameter("glass_roughness", float(settings.roughness))
					styled.set_shader_parameter("glass_specular", float(settings.specular))
					cached[color] = styled
				material_edits.append({"mesh": mesh, "surface": surface, "original": mesh.get_surface_override_material(surface),
					"styled": cached[color], "category": "glazing", "source_material": source})
		for name: String in names:
			if not found.has(name):
				push_error("Named glazing material missing from imported building: " + name)
				get_tree().quit(1)
				return false
	return true


func color_from_array(value: Array) -> Color:
	return Color(value[0], value[1], value[2])


func prepare_surface_materials() -> bool:
	var cached := {}
	for index in range(replacements.size()):
		var selections: Dictionary = city_manifest.visual_overrides[index].get("surface_materials", {})
		if selections.is_empty():
			continue
		var found := {}
		for mesh: MeshInstance3D in replacements[index].find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				var source: Material = mesh.mesh.surface_get_material(surface)
				if source == null or not selections.has(source.resource_name):
					continue
				var conflict := mesh.get_surface_override_material(surface) != null
				for edit: Dictionary in material_edits:
					conflict = conflict or (edit.mesh == mesh and edit.surface == surface)
				if conflict or not SurfaceMaterials.eligible(source):
					push_error("Surface detail would replace a custom/textured/finished material: " + source.resource_name)
					get_tree().quit(1)
					return false
				var selection: Dictionary = selections[source.resource_name]
				var key := str(source.get_instance_id()) + JSON.stringify(selection)
				if not cached.has(key):
					cached[key] = SurfaceMaterials.create(source, selection)
				material_edits.append({"mesh": mesh, "surface": surface,
					"original": mesh.get_surface_override_material(surface), "styled": cached[key], "category": "surface_detail"})
				found[source.resource_name] = true
		for material_name: String in selections:
			if not found.has(material_name):
				push_error("Named surface material missing from imported asset: " + material_name)
				get_tree().quit(1)
				return false
	return true


func set_presentation_enabled(enabled: bool) -> void:
	set_scenery_detail_enabled(enabled)
	if landscape_controller:
		landscape_controller.set_enabled(enabled)
	for edit: Dictionary in material_edits:
		edit.mesh.set_surface_override_material(edit.surface, edit.styled if enabled else edit.original)
	if baseline_lighting.is_empty():
		return
	var lighting: Dictionary = presentation_data.get("lighting", {}) if enabled else {}
	presentation_sun.light_energy = float(lighting.get("sun_energy", baseline_lighting.sun_energy))
	presentation_sun.light_color = color_from_array(lighting.sun_color) if lighting.has("sun_color") else baseline_lighting.sun_color
	# An older art profile must not shrink coverage back to the clipping-prone
	# 100 m default. Rendering correctness applies to F6/F9 comparisons too.
	presentation_sun.directional_shadow_max_distance = maxf(minimum_shadow_distance,
		float(lighting.get("shadow_distance_m", baseline_lighting.shadow_distance_m)))
	presentation_environment.ambient_light_energy = float(lighting.get("ambient_energy", baseline_lighting.ambient_energy))
	presentation_environment.ambient_light_color = color_from_array(lighting.ambient_color) if lighting.has("ambient_color") else baseline_lighting.ambient_color


func set_scenery_detail_enabled(enabled: bool) -> void:
	for edit: Dictionary in material_edits:
		if edit.get("category") == "scenery_detail":
			edit.mesh.set_surface_override_material(edit.surface, edit.styled if enabled else edit.original)
	for material: ShaderMaterial in scenery_shader_edits:
		material.set_shader_parameter("finish_enabled", enabled)
	# Emission and color stay controller-owned, including while comparing.
	for material: StandardMaterial3D in scenery_standard_edits:
		material.normal_enabled = enabled
		material.albedo_texture = material.get_meta("scenery_color") if enabled else null
