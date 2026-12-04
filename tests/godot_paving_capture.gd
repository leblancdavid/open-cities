extends SceneTree
## Render package street views without changing any geometry or game controls.

func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var output := "user://paving_capture"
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
	world.car.set_physics_process(false)
	world.set_process(false)
	for layer: CanvasLayer in world.find_children("*", "CanvasLayer", true, false):
		layer.visible = false
	var camera := Camera3D.new()
	camera.far = 600
	world.add_child(camera)
	camera.make_current()
	var views: Array = world.city_manifest.get("design_views", [])
	if not views_path.is_empty():
		var custom: Variant = JSON.parse_string(FileAccess.get_file_as_string(views_path))
		assert(custom is Array, "Capture views must be a data-only JSON array.")
		views = custom
	for view: Dictionary in views:
		camera.position = world.vec(view.position)
		camera.fov = float(view.get("fov", 65))
		camera.look_at(world.vec(view.target))
		for i in range(6):
			await process_frame
		await RenderingServer.frame_post_draw
		var error := root.get_texture().get_image().save_png(output.path_join(str(view.name).validate_filename()+".png"))
		assert(error == OK)
	print("Paving views saved: ", output)
	quit()
