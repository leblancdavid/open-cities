extends SceneTree
## Native runtime and optional rendered comparisons for an atmosphere package.

const CityPackage = preload("res://game/city_package.gd")
var failures: Array[String] = []
var capture_output := ""


func _initialize() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			capture_output = arg.trim_prefix("--capture-output=")
	call_deferred("run")


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func capture(path: String) -> Image:
	for i in range(8):
		await process_frame
	await RenderingServer.frame_post_draw
	var image := root.get_texture().get_image()
	check(image.save_png(path) == OK, "capture " + path.get_file())
	return image


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	for i in range(12):
		await physics_frame
	world.car.set_physics_process(false)
	world.set_process(false)
	check(world.integration_ready, "city integration ready")
	var controller: Node = world.landscape_controller
	if controller == null:
		check(false, "landscape package selected")
		quit(1)
		return
	controller.animated = false
	controller.update_time(0)
	world.set_vegetation_time(0)
	for node: Node in world.find_children("*", "Node", true, false):
		if node.has_method("update_lenses"):
			node.set_process(false)
			node.update_lenses(0)
	check(controller.edits.size() == 1, "only mapped river surface styled")
	check(controller.environment.background_mode == (
		Environment.BG_SKY if controller.use_backdrop else controller.original_background),
		"explicit backdrop policy applied; water-only mode retains original sky")
	check(controller.get_child_count() == 0, "landscape adds no scene geometry or collision")
	var invalid := {"schema_version": 1, "landscape": {
		"schema_version": 1, "shoreline": "shoreline.png", "water_bounds": [0, 0, 0, 10]}}
	check(not CityPackage.valid_presentation(invalid), "runtime rejects invalid water bounds")
	world.set_replacement_enabled(false)
	check(controller.environment.background_mode == controller.original_background, "F6 restores background")
	for edit: Dictionary in controller.edits:
		check(edit.mesh.get_surface_override_material(edit.surface) == edit.original, "F6 restores river material")
	world.set_replacement_enabled(true)
	world.finish_enabled = false
	world.set_replacement_enabled(true)
	check(not controller.is_processing(), "F9 disables river animation")
	world.finish_enabled = true
	world.set_replacement_enabled(true)
	if not capture_output.is_empty():
		DirAccess.make_dir_recursive_absolute(capture_output)
		var camera := Camera3D.new()
		camera.near = .5
		camera.far = 1500
		camera.fov = 65
		world.add_child(camera)
		camera.make_current()
		var bounds: Array = world.presentation_data.landscape.water_bounds
		var center := Vector3(bounds[0]+bounds[2]*.5, float(world.map_data.water.surface_y), bounds[1]+bounds[3]*.5)
		# Along-river view from above the banks: horizon plus a large water region.
		camera.position = center + Vector3(65, 12, 22)
		camera.look_at(center + Vector3(-85, 3, -20))
		controller.set_enabled(false)
		await capture(capture_output.path_join("river_before.png"))
		controller.set_enabled(true)
		controller.update_time(0)
		var first := await capture(capture_output.path_join("river_after.png"))
		var repeat := await capture(capture_output.path_join("river_repeat.png"))
		check(first.get_data() == repeat.get_data(), "fixed-time landscape render deterministic")
		controller.update_time(4)
		var moving := await capture(capture_output.path_join("river_flow.png"))
		check(first.get_data() != moving.get_data(), "river flow changes rendered pixels")
		world.chase_camera.make_current()
		controller.update_time(0)
		await capture(capture_output.path_join("initial_chase.png"))
	print("GODOT_LANDSCAPE_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
