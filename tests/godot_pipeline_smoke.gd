extends SceneTree
## Generic runtime validation and optional inspection captures for pipeline packages.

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


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	for i in range(15):
		await physics_frame
	if not world.city_manifest.has("pipeline"):
		check(false, "pipeline package selected")
		quit(1)
		return
	world.car.set_physics_process(false)
	world.set_process(false)
	world.set_vegetation_time(0)
	if world.landscape_controller:
		world.landscape_controller.animated = false
		world.landscape_controller.update_time(0)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		CityPackage.asset_path(world.city_manifest_path, world.city_manifest.pipeline)))
	var choices: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		CityPackage.asset_path(world.city_manifest_path, report.choices)))
	check(not report.network_used and not report.collision_changed, "offline pipeline/collision policy retained")
	check(choices.has("prop_kits") and choices.has("registry"), "shared capability catalogs included in build provenance")
	var applied := 0
	var lowrise := 0
	for row: Dictionary in choices.buildings:
		var entry_index := -1
		for index in range(world.city_manifest.visual_overrides.size()):
			if world.city_manifest.visual_overrides[index].get("building_id") == row.id:
				entry_index = index
				break
		if row.get("applied", false):
			applied += 1
			check(entry_index >= 0, "applied feature has a visual override: " + row.id)
			if entry_index < 0:
				continue
			var model: Node3D = world.replacements[entry_index]
			check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "template adds no collision")
			if row.template.generator == "lowrise":
				lowrise += 1
				var maximum_y := -INF
				var minimum_y := INF
				for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
					for surface in range(mesh.mesh.get_surface_count()):
						var arrays: Array = mesh.mesh.surface_get_arrays(surface)
						var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
						for vertex: Vector3 in vertices:
							var y := (mesh.global_transform * vertex).y
							maximum_y = maxf(maximum_y, y)
							minimum_y = minf(minimum_y, y)
				check(absf(maximum_y-float(row.source_height_m)) < .005 and absf(minimum_y) < .005,
					"low-rise import preserves source maximum height and ground")
		elif row.status in ["review_required", "deferred"]:
			check(entry_index < 0, "unsupported/deferred feature stays a source blockout: " + row.id)
	check(applied > 0, "pipeline produced usable template instances")
	print("PIPELINE_TEMPLATE_COUNTS: applied=%d lowrise=%d" % [applied, lowrise])
	if not capture_output.is_empty():
		DirAccess.make_dir_recursive_absolute(capture_output)
		var index := 0
		for camera: Camera3D in world.inspection_cameras:
			camera.make_current()
			for i in range(8):
				await process_frame
			await RenderingServer.frame_post_draw
			check(root.get_texture().get_image().save_png(
				capture_output.path_join("template_%02d.png" % index)) == OK, "template capture saved")
			index += 1
	print("GODOT_PIPELINE_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
