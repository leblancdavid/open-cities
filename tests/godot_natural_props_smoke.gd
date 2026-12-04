extends SceneTree
## Explicit candidate preview, fixed cameras/time; never changes local selection.

var failures := 0


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, message: String) -> void:
	print(("PASS " if ok else "FAIL ") + message)
	if not ok:
		failures += 1


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3:
		quit(1)
		return
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	check(world.integration_ready, "candidate integration ready")
	check(world.scenery_finish_targets > 0, "registered texture assignments loaded")
	world.car.automated = true
	world.car.set_physics_process(false)
	world.set_process(false)
	world.set_vegetation_time(0, false)
	if world.landscape_controller:
		world.landscape_controller.animated = false
		world.landscape_controller.update_time(0)
	for node: Node in world.find_children("*", "Node", true, false):
		if node.has_method("update_lenses"):
			node.set_process(false)
			node.update_lenses(0)
	for layer: CanvasLayer in world.find_children("*", "CanvasLayer", true, false):
		layer.visible = false
	for controller: Node in world.foliage_controllers:
		for material: ShaderMaterial in controller.materials:
			check(material.get_shader_parameter("finish_map") is Texture2D,
				"wind retains leaf texture")
	if DisplayServer.get_name() != "headless":
		root.size = Vector2i(1200, 900)
		root.content_scale_size = Vector2i.ZERO
		var camera := Camera3D.new()
		world.add_child(camera)
		camera.make_current()
		var views: Array = JSON.parse_string(FileAccess.get_file_as_string(args[1]))
		DirAccess.make_dir_recursive_absolute(args[2])
		for view: Dictionary in views:
			camera.position = world.vec(view.position)
			camera.fov = 55
			camera.look_at(world.vec(view.target))
			for frame in range(16):
				await process_frame
			await RenderingServer.frame_post_draw
			var image := root.get_texture().get_image()
			check(not image.is_empty(), "rendered " + str(view.name))
			image.save_png(args[2] + "/" + str(view.name) + ".png")
			for frame in range(8):
				await process_frame
			await RenderingServer.frame_post_draw
			var repeated := root.get_texture().get_image()
			check(image.get_data() == repeated.get_data(),
				"frozen clocks produce identical " + str(view.name) + " frames")
	print("NATURAL_PROPS_SMOKE: ", failures, " failures")
	quit(0 if failures == 0 else 1)
