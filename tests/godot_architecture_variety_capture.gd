extends SceneTree
## Fixed-pose views shared by two packages; compare current detail, not only F6 blockout.

var output := "res://work/architecture_variety_capture"
var plan_path := "res://examples/architecture_variety_plan.json"


func _initialize() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			output = arg.trim_prefix("--capture-output=")
		elif arg.begins_with("--view-plan="):
			plan_path = arg.trim_prefix("--view-plan=")
	call_deferred("run")


func save_frame(name: String) -> void:
	for i in range(12):
		await process_frame
	await RenderingServer.frame_post_draw
	var error := root.get_texture().get_image().save_png(output.path_join(name + ".png"))
	assert(error == OK, "Could not save architecture comparison.")


func run() -> void:
	DirAccess.make_dir_recursive_absolute(output)
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	for i in range(30):
		await physics_frame
	world.car.set_physics_process(false)
	world.set_process(false)
	world.set_vegetation_time(0)
	if world.landscape_controller:
		world.landscape_controller.animated = false
		world.landscape_controller.update_time(0)
	for node: Node in world.find_children("*", "Node", true, false):
		if node.has_method("update_lenses"):
			node.set_process(false)
			node.update_lenses(0)
	world.chase_camera.make_current()
	await save_frame("starting_chase")
	var camera := Camera3D.new()
	camera.near = .4
	camera.far = 600
	world.add_child(camera)
	var plan: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(plan_path))
	for view: Dictionary in plan.get("capture_views", []):
		camera.position = world.vec(view.position)
		camera.fov = float(view.get("fov", 65))
		camera.look_at(world.vec(view.target))
		camera.make_current()
		await save_frame(str(view.name).validate_filename())
	quit()
