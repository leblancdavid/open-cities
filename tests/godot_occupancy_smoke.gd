extends SceneTree
## Optional --capture-output=res://work/occupancy_capture for fixed-camera pairs.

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


func capture(path: String) -> void:
	for i in range(8):
		await process_frame
	await RenderingServer.frame_post_draw
	check(root.get_texture().get_image().save_png(path) == OK, "capture " + path.get_file())


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	for i in range(12):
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
	if not world.city_manifest.has("occupancy"):
		check(false, "occupancy package selected")
		quit(1)
		return
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		CityPackage.asset_path(world.city_manifest_path, world.city_manifest.occupancy)))
	check(not report.collision_changed and not report.source_map_changed, "map and collision preserved")
	check(not report.access_verified and not report.vehicles_drivable, "visual-only parking limitations recorded")
	var cars: Node3D
	var scenery: Node3D
	var original_active := 0
	for index in range(world.city_manifest.visual_layers.size()):
		var path: String = world.city_manifest.visual_layers[index].scene
		if path == "occupancy/cars.glb":
			cars = world.detail_layers[index]
		elif path == "occupancy/scenery.gltf":
			scenery = world.detail_layers[index]
		elif path == "scenery/scenery.gltf":
			original_active += 1
	check(cars != null and scenery != null and original_active == 0, "trees replaced, not stacked over old scenery")
	if cars == null or scenery == null:
		quit(1)
		return
	check(cars.find_children("*", "CollisionObject3D", true, false).is_empty(), "parked cars add no collision")
	check(cars.find_children("*", "Light3D", true, false).is_empty(), "parked cars add no lights")
	var meshes := cars.find_children("*", "MeshInstance3D", true, false)
	check(meshes.size() <= 20, "parked cars batched to at most 20 material meshes")
	var triangles := 0
	var min_y := INF
	for mesh: MeshInstance3D in meshes:
		for surface in range(mesh.mesh.get_surface_count()):
			var arrays: Array = mesh.mesh.surface_get_arrays(surface)
			var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
			var indices: Variant = arrays[Mesh.ARRAY_INDEX]
			triangles += indices.size()/3 if indices is PackedInt32Array and not indices.is_empty() else vertices.size()/3
			for vertex: Vector3 in vertices:
				min_y = minf(min_y, (mesh.global_transform * vertex).y)
	check(triangles == report.vehicles.size()*1938, "parked cars reuse complete shared compact visual")
	check(absf(min_y-.055) < .003, "parked-car wheels grounded on parking surface")
	world.set_replacement_enabled(false)
	check(not cars.visible and not scenery.visible, "F6 hides cars and varied trees")
	world.set_replacement_enabled(true)
	world.finish_enabled = false
	world.set_replacement_enabled(true)
	check(not cars.visible and not scenery.visible, "F9 hides cars and varied trees")
	world.finish_enabled = true
	world.set_replacement_enabled(true)
	if not capture_output.is_empty():
		DirAccess.make_dir_recursive_absolute(capture_output)
		var old: Node3D = load(CityPackage.asset_path(
			world.city_manifest_path, "scenery/scenery.gltf")).instantiate()
		world.add_child(old)
		old.visible = false
		var camera := Camera3D.new()
		camera.near = .3
		camera.far = 1200
		camera.fov = 60
		world.add_child(camera)
		camera.make_current()
		var first: Dictionary = report.vehicles[0]
		var point := Vector3(first.position[0], 0, first.position[2])
		# Unobstructed lot view plus park view: compare only the changed layers.
		var trees: Array = report.trees
		var park_center := Vector3.ZERO
		var count := 0
		for tree: Dictionary in trees:
			if tree.candidate_id == trees[0].candidate_id:
				park_center += Vector3(tree.position[0], 0, tree.position[1])
				count += 1
		park_center /= max(1, count)
		for view: Dictionary in [
				{"name": "parking", "target": point+Vector3(6, 0, 0), "offset": Vector3(9, 8, 11)},
				{"name": "park", "target": park_center, "offset": Vector3(16, 20, 32)}]:
			camera.position = view.target+view.offset
			camera.look_at(view.target)
			old.visible = true
			cars.visible = false
			scenery.visible = false
			await capture(capture_output.path_join(view.name+"_before.png"))
			old.visible = false
			cars.visible = true
			scenery.visible = true
			await capture(capture_output.path_join(view.name+"_after.png"))
		old.queue_free()
	print("GODOT_OCCUPANCY_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
