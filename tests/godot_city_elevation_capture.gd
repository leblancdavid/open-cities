extends SceneTree
## Explicit city, data-only camera plan, output folder. No local-selection edits.


func _initialize() -> void:
	call_deferred("run")


func freeze(node: Node) -> void:
	if node.has_method("update_time"):
		node.update_time(0)
	if node.has_method("update_lenses"):
		node.update_lenses(0)
	node.set_process(false)
	node.set_physics_process(false)
	for child in node.get_children():
		freeze(child)


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3:
		quit(1)
		return
	var views: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[1]))
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await process_frame
	if world.car == null:
		quit(1)
		return
	freeze(world)
	var camera := Camera3D.new()
	root.add_child(camera)
	camera.far = 1600
	DirAccess.make_dir_recursive_absolute(args[2])
	for view: Dictionary in views:
		camera.position = world.vec(view.position)
		camera.fov = float(view.get("fov", 65))
		camera.near = float(view.get("near", .05))
		camera.look_at(world.vec(view.target))
		camera.make_current()
		for frame in range(10):
			await process_frame
		await RenderingServer.frame_post_draw
		var path: String = args[2].path_join(str(view.name).validate_filename()+".png")
		var error := root.get_texture().get_image().save_png(path)
		if error != OK:
			quit(1)
			return
		print("CITY_TERRAIN_CAPTURE: ", path)
	quit(0)
