extends SceneTree
## Identical-camera glass-only comparison; lighting, furniture and paving stay on.


func _initialize() -> void:
	call_deferred("run")


func frame() -> Image:
	for i in range(6):
		await process_frame
	await RenderingServer.frame_post_draw
	return root.get_texture().get_image()


func run() -> void:
	var output := "user://glazing_capture"
	var views_path := ""
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			output = arg.trim_prefix("--capture-output=")
		if arg.begins_with("--capture-views="):
			views_path = arg.trim_prefix("--capture-views=")
	DirAccess.make_dir_recursive_absolute(output)
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	assert(world.integration_ready)
	world.car.set_physics_process(false)
	world.set_process(false)
	for layer: CanvasLayer in world.find_children("*", "CanvasLayer", true, false):
		layer.visible = false
	var edits: Array = world.material_edits.filter(func(edit: Dictionary) -> bool: return edit.get("category") == "glazing")
	assert(not edits.is_empty(), "Choose a glazing-enabled package.")
	var camera := Camera3D.new()
	camera.far = 600
	world.add_child(camera)
	camera.make_current()
	var views: Array = world.city_manifest.get("design_views", [])
	if not views_path.is_empty():
		views = JSON.parse_string(FileAccess.get_file_as_string(views_path))
	var records := []
	var total_changed := 0
	for view: Dictionary in views:
		camera.position = world.vec(view.position)
		camera.fov = float(view.get("fov", 65))
		camera.look_at(world.vec(view.target))
		var name := str(view.name).validate_filename()
		for edit: Dictionary in edits:
			edit.mesh.set_surface_override_material(edit.surface, edit.original)
		var before: Image = await frame()
		assert(before.save_png(output.path_join(name+"_before.png")) == OK)
		for edit: Dictionary in edits:
			edit.mesh.set_surface_override_material(edit.surface, edit.styled)
		var after: Image = await frame()
		assert(after.save_png(output.path_join(name+"_after.png")) == OK)
		var changed := 0
		for y in range(0, after.get_height(), 4):
			for x in range(0, after.get_width(), 4):
				var a := before.get_pixel(x, y)
				var b := after.get_pixel(x, y)
				if absf(a.r-b.r)+absf(a.g-b.g)+absf(a.b-b.b) > 0.02:
					changed += 1
		total_changed += changed
		records.append({"view": name, "changed_grid_samples": changed})
	var result := {"kind": "GLASS_ONLY_FIXED_CAMERA_COMPARISON", "surfaces": edits.size(), "views": records,
		"lighting_and_geometry_unchanged": true, "passed": total_changed > 100}
	var file := FileAccess.open(output.path_join("result.json"), FileAccess.WRITE)
	file.store_string(JSON.stringify(result, "  ")+"\n")
	print(JSON.stringify(result))
	quit(0 if result.passed else 1)
