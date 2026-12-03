extends "res://game/world.gd"
## PRIVATE candidate only. Base map/physics code and collision remain unchanged.

var candidate_data: Dictionary
var original_building_meshes: Array[MeshInstance3D] = []
var replacement: Node3D
var replacement_enabled := true
var integration_ready := false
var inspection_camera: Camera3D
var candidate_label: Label
var original_visibility: Dictionary = {}
var manifest_path := "res://candidate.json"
var replacement_path := "res://candidate/building.gltf"


func _ready() -> void:
	candidate_data = JSON.parse_string(FileAccess.get_file_as_string(manifest_path))
	var paths := {"map_sha256": "generated/map.json", "mesh_sha256": "generated/corner.gltf",
			"car_script_sha256": "game/car.gd", "world_script_sha256": "game/world.gd",
			"test_script_sha256": "tests/godot_route_smoke.gd"}
	for key: String in paths:
		assert(FileAccess.get_sha256("res://" + str(paths[key])) == str(candidate_data.baseline_source_hashes[key]),
			"Candidate baseline hash changed: " + key)
	assert(FileAccess.get_sha256(replacement_path) == str(candidate_data.replacement_gltf_sha256))
	super._ready()
	for mesh: MeshInstance3D in imported.find_children("*", "MeshInstance3D", true, false):
		original_visibility[str(mesh.name)] = mesh.visible
		if str(mesh.name) in candidate_data.original_visual_names:
			original_building_meshes.append(mesh)
	assert(original_building_meshes.size() == candidate_data.original_visual_names.size(), "Expected original building meshes.")
	var packed: PackedScene = load(replacement_path)
	assert(packed != null, "Import candidate building.gltf first.")
	replacement = packed.instantiate()
	replacement.name = "RegularizedReplacement"
	replacement.position = vec(candidate_data.replacement_translation)
	add_child(replacement)
	set_replacement_enabled(true)
	get_viewport().msaa_3d = Viewport.MSAA_4X
	get_viewport().mesh_lod_threshold = 0.0
	for action: String in ["candidate_compare", "candidate_inspect"]:
		if not InputMap.has_action(action):
			InputMap.add_action(action)
		var binding := InputEventKey.new()
		binding.physical_keycode = KEY_F6 if action == "candidate_compare" else KEY_F7
		InputMap.action_add_event(action, binding)
	inspection_camera = Camera3D.new()
	inspection_camera.name = "CandidateInspection"
	inspection_camera.fov = float(candidate_data.inspection_camera.fov)
	inspection_camera.far = 500
	add_child(inspection_camera)
	inspection_camera.position = vec(candidate_data.inspection_camera.position)
	inspection_camera.look_at(vec(candidate_data.inspection_camera.target))
	var layer := CanvasLayer.new()
	add_child(layer)
	candidate_label = Label.new()
	candidate_label.position = Vector2(570, 26)
	candidate_label.add_theme_font_size_override("font_size", 14)
	candidate_label.add_theme_color_override("font_color", Color("#fff2d3"))
	candidate_label.add_theme_constant_override("outline_size", 5)
	candidate_label.add_theme_color_override("font_outline_color", Color("#172329"))
	layer.add_child(candidate_label)
	update_candidate_label()
	integration_ready = true


func update_candidate_label() -> void:
	if candidate_label:
		candidate_label.text = "PRIVATE VISUAL CANDIDATE  /  %s\nMasonic Building: artist-inferred facade; original collision.\nF6 original / replacement  ·  F7 inspection camera\nStyle reference: marker_geo via Mapillary · CC BY-SA 4.0 basis\nSource caveats: candidate/ATTRIBUTION.md; no distribution approval." % (
			"REGULARIZED" if replacement_enabled else "ORIGINAL")


func set_replacement_enabled(enabled: bool) -> void:
	replacement_enabled = enabled
	for mesh: MeshInstance3D in original_building_meshes:
		mesh.visible = false if enabled else bool(original_visibility[str(mesh.name)])
	if replacement:
		replacement.visible = enabled
	update_candidate_label()


func _process(delta: float) -> void:
	super._process(delta)
	if not integration_ready:
		return
	if Input.is_action_just_pressed("candidate_compare"):
		set_replacement_enabled(not replacement_enabled)
	if Input.is_action_just_pressed("candidate_inspect"):
		if inspection_camera.current:
			chase_camera.make_current()
		else:
			inspection_camera.make_current()
