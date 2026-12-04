extends SceneTree
## Use --city=<street-life manifest>; optional --capture-output=res://work/street_life_capture.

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


func render(path: String) -> Image:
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
	if not world.city_manifest.has("street_life"):
		check(false, "street-life package selected")
		quit(1)
		return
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
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		CityPackage.asset_path(world.city_manifest_path, world.city_manifest.street_life)))
	check(not report.collision_changed and not report.source_map_changed and not report.source_shells_changed,
		"source map, collision and building shells unchanged")
	check(not report.interiors_modeled, "opaque vignette limitation recorded")
	var additions: Array[Node3D] = []
	var extension_additions: Array[Node3D] = []
	var triangles := 0
	for index in range(world.city_manifest.visual_layers.size()):
		if not str(world.city_manifest.visual_layers[index].scene).begins_with("street_life/"):
			continue
		var model: Node3D = world.detail_layers[index]
		additions.append(model)
		if report.has("previous_report") and str(world.city_manifest.visual_layers[index].scene).begins_with(
			str(world.city_manifest.street_life).get_base_dir()+"/"):
			extension_additions.append(model)
		check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "new layer adds no collision")
		check(model.find_children("*", "Light3D", true, false).is_empty(), "new layer adds no runtime lights")
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				var arrays: Array = mesh.mesh.surface_get_arrays(surface)
				var indices: Variant = arrays[Mesh.ARRAY_INDEX]
				var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
				triangles += indices.size()/3 if indices is PackedInt32Array and not indices.is_empty() else vertices.size()/3
	check(not additions.is_empty() and triangles == int(report.triangles), "all budgeted detail triangles imported")
	check(triangles <= 18000, "cumulative scenery stays inside triangle budget")
	if report.has("previous_report"):
		check(not extension_additions.is_empty() and int(report.added_displays) > 0, "additive display extension loaded")
	world.set_replacement_enabled(false)
	check(additions.all(func(layer: Node3D) -> bool: return not layer.visible), "F6 hides street-life layers")
	world.set_replacement_enabled(true)
	world.finish_enabled = false
	world.set_replacement_enabled(true)
	check(additions.all(func(layer: Node3D) -> bool: return not layer.visible), "F9 hides street-life layers")
	world.finish_enabled = true
	world.set_replacement_enabled(true)
	if not capture_output.is_empty():
		DirAccess.make_dir_recursive_absolute(capture_output)
		var camera := Camera3D.new()
		camera.near = .15
		camera.far = 1200
		camera.fov = 55
		world.add_child(camera)
		camera.make_current()
		var views: Array[Dictionary] = []
		var first_display: int = report.displays.size()-int(report.get("added_displays", report.displays.size()))
		for index in range(first_display, mini(first_display+3, report.displays.size())):
			views.append({"name": "display_"+str(index), "view": report.displays[index].camera})
		var mounted_index := -1
		for index in range(first_display, report.displays.size()):
			if report.displays[index].get("mode") == "opaque_mounted_vignette":
				if mounted_index < 0:
					mounted_index = index
				if report.displays[index].theme == "plants":
					mounted_index = index
					break
		if mounted_index >= first_display+3:
			views.append({"name": "display_"+str(mounted_index), "view": report.displays[mounted_index].camera})
		for kind: String in ["cover", "drain", "patch"]:
			for detail: Dictionary in report.details:
				if detail.kind != kind:
					continue
				var target := Vector3(detail.position[0], detail.surface_y, detail.position[1])
				# Near-overhead inspection keeps the camera on the road, not inside a nearby facade.
				views.append({"name": kind, "view": {"position": [target.x, 4, target.z+.6],
					"target": [target.x, .025, target.z]}})
				break
		for record: Dictionary in views:
			camera.position = world.vec(record.view.position)
			camera.look_at(world.vec(record.view.target))
			var highlighted: Array[Node3D] = extension_additions if (
				record.name.begins_with("display_") and not extension_additions.is_empty()) else additions
			for model: Node3D in highlighted:
				model.visible = false
			var before := await render(capture_output.path_join(record.name+"_before.png"))
			for model: Node3D in highlighted:
				model.visible = true
			var after := await render(capture_output.path_join(record.name+"_after.png"))
			check(before.get_data() != after.get_data(), record.name+" details visibly affect native render")
		world.chase_camera.make_current()
		for model: Node3D in additions:
			model.visible = false
		var initial_before := await render(capture_output.path_join("initial_chase_before.png"))
		for model: Node3D in additions:
			model.visible = true
		var initial_after := await render(capture_output.path_join("initial_chase.png"))
		check(initial_before.get_data() != initial_after.get_data(), "street life is visible from normal starting camera")
	print("GODOT_STREET_LIFE_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
