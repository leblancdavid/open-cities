extends SceneTree
## Native checks and frozen-clock captures for additive shared furniture.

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
	check(image.save_png(path) == OK, "saved scenery capture")
	return image


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	for i in range(15):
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
	if not world.city_manifest.has("furniture_extension"):
		check(false, "furniture-extension package selected")
		quit(1)
		return
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		CityPackage.asset_path(world.city_manifest_path, world.city_manifest.furniture_extension)))
	check(not report.collision_changed and not report.network_used, "offline visual-only scenery")
	var models: Array[Node3D] = []
	var triangles := 0
	for index in range(world.city_manifest.visual_layers.size()):
		if not str(world.city_manifest.visual_layers[index].scene).begins_with("furniture_extension/"):
			continue
		var model: Node3D = world.detail_layers[index]
		models.append(model)
		check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "no rack collision")
		check(model.find_children("*", "Light3D", true, false).is_empty(), "no rack lights")
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				triangles += mesh.mesh.surface_get_arrays(surface)[Mesh.ARRAY_INDEX].size()/3
	check(models.size() == report.instances_data.size(), "all reserved racks imported")
	check(triangles == int(report.geometry_triangles) and triangles <= 4000, "rack geometry budget retained")
	world.set_replacement_enabled(false)
	check(models.all(func(model: Node3D) -> bool: return not model.visible), "F6 hides additive furniture")
	world.set_replacement_enabled(true)
	if not capture_output.is_empty():
		DirAccess.make_dir_recursive_absolute(capture_output)
		var camera := Camera3D.new()
		camera.near = .15
		world.add_child(camera)
		camera.make_current()
		for index in range(report.instances_data.size()):
			var view: Dictionary = report.instances_data[index].camera
			camera.position = world.vec(view.position)
			camera.fov = float(view.fov)
			camera.look_at(world.vec(view.target))
			for model: Node3D in models:
				model.visible = false
			var before := await capture(capture_output.path_join("rack_%02d_before.png" % index))
			for model: Node3D in models:
				model.visible = true
			var after := await capture(capture_output.path_join("rack_%02d_after.png" % index))
			check(before.get_data() != after.get_data(), "rack visibly affects native render")
	print("GODOT_FURNITURE_EXTENSION_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
