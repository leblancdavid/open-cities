extends SceneTree
## Isolated generated preview. No driving scene imports, edits or collision changes.

var world: Node3D
var camera: Camera3D
var report: Dictionary
var orbit := 0.0
var distance := 65.0
var target := Vector3.ZERO
var model: Node3D
var zoom_in_was_pressed := false
var zoom_out_was_pressed := false


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	report = JSON.parse_string(FileAccess.get_file_as_string("res://building_preview.json"))
	world = Node3D.new()
	root.add_child(world)
	var packed: PackedScene = load("res://building.gltf")
	if packed == null:
		push_error("Import the isolated preview project before running.")
		quit(1)
		return
	model = packed.instantiate()
	world.add_child(model)
	root.msaa_3d = Viewport.MSAA_4X
	root.mesh_lod_threshold = 0.0 # Inspect audited full mesh, not independently simplified material LODs.
	for action: String in ["preview_zoom_in", "preview_zoom_out"]:
		InputMap.add_action(action)
		var binding := InputEventMouseButton.new()
		binding.button_index = MOUSE_BUTTON_WHEEL_UP if action == "preview_zoom_in" else MOUSE_BUTTON_WHEEL_DOWN
		InputMap.action_add_event(action, binding)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-46, -32, 0)
	sun.light_color = Color("#fff3db")
	sun.light_energy = 0.9
	sun.shadow_enabled = true
	world.add_child(sun)
	var environment := WorldEnvironment.new()
	var settings := Environment.new()
	settings.background_mode = Environment.BG_COLOR
	settings.background_color = Color("#b4c7ce")
	settings.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	settings.ambient_light_color = Color("#d1d9dc")
	settings.ambient_light_energy = 0.35
	settings.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	environment.environment = settings
	world.add_child(environment)
	var ground := MeshInstance3D.new()
	var plane := PlaneMesh.new()
	plane.size = Vector2(180, 180)
	ground.mesh = plane
	ground.position.y = -0.035
	var material := StandardMaterial3D.new()
	material.albedo_color = Color(0.15, 0.17, 0.18)
	material.roughness = 1
	material.metallic_specular = 0
	ground.material_override = material
	world.add_child(ground)
	camera = Camera3D.new()
	camera.fov = 48
	camera.far = 400
	world.add_child(camera)
	camera.make_current()
	var front: int = int(report.front_edge)
	var a: Array = report.base_footprint_local[front]
	var b: Array = report.base_footprint_local[(front + 1) % report.base_footprint_local.size()]
	var direction := Vector2(float(b[0]) - float(a[0]), float(b[1]) - float(a[1])).normalized()
	var outward := Vector2(direction.y, -direction.x)
	orbit = atan2(outward.x, outward.y) - 0.55
	target = Vector3(0, float(report.height_m) * 0.42, 0)
	set_view("overview")
	build_hud()
	await process_frame
	if "--smoke" in OS.get_cmdline_user_args():
		var meshes := model.find_children("*", "MeshInstance3D", true, false)
		var triangles := 0
		var surfaces := 0
		var height_correct := true
		for node: MeshInstance3D in meshes:
			height_correct = height_correct and absf(node.get_aabb().size.y - float(report.height_m)) < 0.001
			surfaces += node.mesh.get_surface_count()
			for i in range(node.mesh.get_surface_count()):
				var arrays := node.mesh.surface_get_arrays(i)
				triangles += arrays[Mesh.ARRAY_INDEX].size() / 3
		var old_orbit := orbit
		Input.action_press("ui_right")
		await create_timer(0.1).timeout
		Input.action_release("ui_right")
		var orbit_works := orbit > old_orbit
		var old_distance := distance
		Input.action_press("preview_zoom_in")
		await create_timer(0.05).timeout
		Input.action_release("preview_zoom_in")
		var zoom_works := distance < old_distance
		var passed: bool = triangles == int(report.quality.triangles) and surfaces == report.config.palette.size() and height_correct and orbit_works and zoom_works
		var result := {"kind": "ISOLATED_REGULARIZED_BUILDING_GODOT_IMPORT", "passed": passed,
			"godot": Engine.get_version_info().string, "triangles": triangles,
			"surfaces": surfaces, "mesh_instances": meshes.size(), "height_correct": height_correct,
			"orbit_controls": orbit_works, "zoom_controls": zoom_works,
			"full_detail_lod_forced": root.mesh_lod_threshold == 0.0,
			"active_driving_scene_loaded": false}
		var file := FileAccess.open("res://godot_smoke.json", FileAccess.WRITE)
		file.store_string(JSON.stringify(result, "\t") + "\n")
		print(JSON.stringify(result))
		quit(0 if passed else 1)
	elif "--capture" in OS.get_cmdline_user_args():
		for view: String in ["overview", "street", "detail"]:
			set_view(view)
			for i in range(6):
				await process_frame
			await RenderingServer.frame_post_draw
			var image := root.get_texture().get_image()
			var error := image.save_png("res://%s.png" % view)
			if error != OK:
				push_error("Failed to save preview screenshot.")
				quit(1)
				return
		quit()


func set_view(view: String) -> void:
	var front: int = int(report.front_edge)
	var a: Array = report.base_footprint_local[front]
	var b: Array = report.base_footprint_local[(front + 1) % report.base_footprint_local.size()]
	var midpoint := Vector3((float(a[0]) + float(b[0])) / 2, 0, (float(a[1]) + float(b[1])) / 2)
	var edge := Vector3(float(b[0]) - float(a[0]), 0, float(b[1]) - float(a[1])).normalized()
	var outward := Vector3(edge.z, 0, -edge.x)
	if view == "street":
		camera.position = midpoint + outward * 30 - edge * 8 + Vector3.UP * 3.6
		camera.look_at(midpoint + Vector3.UP * 5.5)
	elif view == "detail":
		camera.position = midpoint + outward * 16 + Vector3.UP * 2.5
		camera.look_at(midpoint + Vector3.UP * 2.6)
	else:
		camera.position = target + Vector3(sin(orbit) * distance, distance * 0.52, cos(orbit) * distance)
		camera.look_at(target)


func build_hud() -> void:
	var layer := CanvasLayer.new()
	root.add_child(layer)
	var panel := PanelContainer.new()
	panel.position = Vector2(18, 18)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.035, 0.055, 0.065, 0.9)
	style.content_margin_left = 16
	style.content_margin_right = 16
	style.content_margin_top = 10
	style.content_margin_bottom = 10
	panel.add_theme_stylebox_override("panel", style)
	layer.add_child(panel)
	var text := Label.new()
	text.text = "CLEAN ARCHITECTURAL APPROXIMATION  /  PRIVATE PREVIEW\n%s  ·  %d triangles  ·  one closed shell\nOSM footprint; photo-guided style; unseen details inferred. No raw depth mesh.\n1 overview  ·  2 street  ·  3 detail  ·  arrows orbit  ·  wheel zoom" % [
		report.name, report.quality.triangles]
	text.add_theme_font_size_override("font_size", 15)
	panel.add_child(text)
	var credit := Label.new()
	credit.position = Vector2(18, 745)
	credit.text = "© OpenStreetMap contributors · ODbL   /   Style reference: marker_geo via Mapillary · CC BY-SA 4.0 basis\nArtist-inferred geometry. No publication or game-integration approval. See ATTRIBUTION.md."
	credit.add_theme_font_size_override("font_size", 13)
	credit.add_theme_color_override("font_color", Color("#e0e6e5"))
	credit.add_theme_constant_override("outline_size", 3)
	credit.add_theme_color_override("font_outline_color", Color("#1d282d"))
	layer.add_child(credit)


func _process(delta: float) -> bool:
	if camera == null:
		return false
	var change := Input.get_axis("ui_left", "ui_right")
	if change != 0:
		orbit += change * delta
		set_view("overview")
	if Input.is_physical_key_pressed(KEY_1):
		set_view("overview")
	elif Input.is_physical_key_pressed(KEY_2):
		set_view("street")
	elif Input.is_physical_key_pressed(KEY_3):
		set_view("detail")
	var zoom_in := Input.is_action_pressed("preview_zoom_in")
	var zoom_out := Input.is_action_pressed("preview_zoom_out")
	if zoom_in and not zoom_in_was_pressed:
		distance = maxf(25, distance - 3)
		set_view("overview")
	elif zoom_out and not zoom_out_was_pressed:
		distance = minf(130, distance + 3)
		set_view("overview")
	zoom_in_was_pressed = zoom_in
	zoom_out_was_pressed = zoom_out
	return false
