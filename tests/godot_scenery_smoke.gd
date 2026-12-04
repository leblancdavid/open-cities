extends SceneTree
## Use --city=<scenery city>; optionally --capture-output=res://work/scenery_capture.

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


func collect_points(value: Array, points: Array[Vector2]) -> void:
	if value.size() >= 2 and (value[0] is float or value[0] is int):
		points.append(Vector2(float(value[0]), float(value[1])))
	else:
		for child: Array in value:
			collect_points(child, points)


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	for i in range(30):
		await physics_frame
	if not world.city_manifest.has("scenery"):
		push_error("Select a scenery preview using --city=...")
		quit(1)
		return
	world.car.set_physics_process(false)
	world.set_process(false)
	var report_path: String = CityPackage.asset_path(world.city_manifest_path, world.city_manifest.scenery)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(report_path))
	check(not report.collision_changed and not report.source_map_changed, "report preserves collision and source map")
	check(world.detail_layers.size() == world.city_manifest.visual_layers.size(), "all visual layers loaded")
	var scenery: Node3D
	for index in range(world.city_manifest.visual_layers.size()):
		if str(world.city_manifest.visual_layers[index].scene).get_file() == "scenery.gltf":
			scenery = world.detail_layers[index]
	if scenery == null:
		push_error("Active scenery layer missing.")
		quit(1)
		return
	check(not scenery.find_children("*", "MeshInstance3D", true, false).is_empty(), "scenery layer has imported meshes")
	check(scenery.find_children("*", "CollisionObject3D", true, false).is_empty(), "scenery layer adds no collision")
	check(not report.selections.is_empty(), "approved scenery selections recorded")
	if not capture_output.is_empty():
		DirAccess.make_dir_recursive_absolute(capture_output)
		var camera := Camera3D.new()
		camera.near = .5
		camera.far = 700
		camera.fov = 55
		world.add_child(camera)
		# Largest parking and park are stable, useful visual review targets.
		for kind: String in ["parking", "park"]:
			var chosen: Dictionary = {}
			for item: Dictionary in report.selections:
				if item.kind == kind and float(item.area_m2) > float(chosen.get("area_m2", 0)):
					chosen = item
			if chosen.is_empty():
				continue
			var points: Array[Vector2] = []
			collect_points(chosen.geometry.coordinates, points)
			var bounds := Rect2(points[0], Vector2.ZERO)
			for point: Vector2 in points:
				bounds = bounds.expand(point)
			var center := bounds.get_center()
			var distance := maxf(bounds.size.x, bounds.size.y) * 1.1 + 30
			camera.position = Vector3(center.x, distance * .8, center.y + distance * .6)
			camera.look_at(Vector3(center.x, 0, center.y))
			camera.make_current()
			for i in range(12):
				await process_frame
			await RenderingServer.frame_post_draw
			check(root.get_texture().get_image().save_png(capture_output.path_join(kind + ".png")) == OK,
				kind + " capture saved")
	print("GODOT_SCENERY_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
