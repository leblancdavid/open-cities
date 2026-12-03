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
			var view: Dictionary = entry.inspection_camera
			var camera := Camera3D.new()
			camera.fov = float(view.fov)
			camera.far = 500
			add_child(camera)
			camera.position = vec(view.position)
			camera.look_at(vec(view.target))
			inspection_cameras.append(camera)
			if inspection_camera == null:
				inspection_camera = camera
	for action: String in ["city_compare", "city_inspect", "city_next_view"]:
		if not InputMap.has_action(action):
			InputMap.add_action(action)
			var binding := InputEventKey.new()
			binding.physical_keycode = KEY_F6 if action == "city_compare" else (KEY_F7 if action == "city_inspect" else KEY_F8)
			InputMap.action_add_event(action, binding)
	get_viewport().msaa_3d = Viewport.MSAA_4X
	var layer := CanvasLayer.new()
	add_child(layer)
	city_label = Label.new()
	city_label.position = Vector2(570, 26)
	city_label.add_theme_font_size_override("font_size", 14)
	city_label.add_theme_constant_override("outline_size", 5)
	city_label.add_theme_color_override("font_outline_color", Color("#172329"))
	layer.add_child(city_label)
	set_replacement_enabled(true)
	integration_ready = true


func set_replacement_enabled(enabled: bool) -> void:
	replacement_enabled = enabled
	for mesh: MeshInstance3D in original_building_meshes:
		mesh.visible = false if enabled else bool(original_visibility[str(mesh.name)])
	for model: Node3D in replacements:
		model.visible = enabled
	if city_label:
		city_label.text = str(city_manifest.name)
		if not replacements.is_empty():
			city_label.text += " / " + ("DETAILED" if enabled else "ORIGINAL")
			city_label.text += "\nF6 original / detailed  ·  F7 street view  ·  F8 next view"
		city_label.text += "\n" + str(city_manifest.get("credits", ""))
		city_label.text += "\nCredits / rights: " + CityPackage.asset_path(city_manifest_path, city_manifest.attribution)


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
	if Input.is_action_just_pressed("city_next_view") and not inspection_cameras.is_empty():
		inspection_index = (inspection_index+1) % inspection_cameras.size()
		inspection_camera = inspection_cameras[inspection_index]
		inspection_camera.make_current()
