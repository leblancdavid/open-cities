extends SceneTree
## Selected package surface-detail integration, preservation and optional capture.


func _initialize() -> void:
	call_deferred("run")


func image() -> Image:
	for i in range(8):
		await process_frame
	await RenderingServer.frame_post_draw
	return root.get_texture().get_image()


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	assert(world.integration_ready)
	world.car.set_physics_process(false)
	world.set_process(false)
	world.set_vegetation_time(0, false)
	if world.landscape_controller:
		world.landscape_controller.animated = false
		world.landscape_controller.update_time(0)
		world.landscape_controller.set_process(false)
	for node: Node in world.find_children("*", "Node", true, false):
		if node.has_method("update_lenses"):
			node.set_process(false)
			node.update_lenses(0)
	for overlay: CanvasLayer in world.find_children("*", "CanvasLayer", true, false):
		overlay.visible = false
	var edits: Array = world.material_edits.filter(func(edit: Dictionary) -> bool: return edit.get("category") == "surface_detail")
	assert(not edits.is_empty(), "Choose a surface-detail candidate.")
	var count := 0
	for index in range(world.replacements.size()):
		var names: Dictionary = world.city_manifest.visual_overrides[index].get("surface_materials", {})
		for mesh: MeshInstance3D in world.replacements[index].find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				var source: Material = mesh.mesh.surface_get_material(surface)
				var matches: Array = edits.filter(func(edit: Dictionary) -> bool: return edit.mesh == mesh and edit.surface == surface)
				if source and names.has(source.resource_name):
					count += 1
					assert(matches.size() == 1)
					assert(matches[0].styled.get_shader_parameter("base_color").is_equal_approx(source.albedo_color))
				else:
					assert(matches.is_empty(), "Untargeted material was changed.")
	assert(edits.size() == count)
	world.set_presentation_enabled(false)
	for edit: Dictionary in edits:
		assert(edit.mesh.get_surface_override_material(edit.surface) == edit.original)
	world.set_presentation_enabled(true)
	for edit: Dictionary in edits:
		assert(edit.mesh.get_surface_override_material(edit.surface) == edit.styled)
	var capture := ""
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			capture = arg.trim_prefix("--capture-output=")
	if not capture.is_empty():
		DirAccess.make_dir_recursive_absolute(capture)
		var camera := Camera3D.new()
		camera.far = 600
		world.add_child(camera)
		camera.make_current()
		var changed_total := 0
		var records := []
		var views: Array = world.city_manifest.visual_overrides.filter(
			func(entry: Dictionary) -> bool: return entry.has("surface_materials") and entry.has("inspection_camera"))
		for i in range(mini(views.size(), 5)):
			var view: Dictionary = views[i].inspection_camera
			camera.position = world.vec(view.position)
			camera.fov = float(view.fov)
			camera.look_at(world.vec(view.target))
			for edit: Dictionary in edits:
				edit.mesh.set_surface_override_material(edit.surface, edit.original)
			var before: Image = await image()
			assert(before.save_png(capture.path_join("view_%s_before.png" % i)) == OK)
			for edit: Dictionary in edits:
				edit.mesh.set_surface_override_material(edit.surface, edit.styled)
			var after: Image = await image()
			assert(after.save_png(capture.path_join("view_%s_after.png" % i)) == OK)
			var changed := 0
			for y in range(0, before.get_height(), 4):
				for x in range(0, before.get_width(), 4):
					var a := before.get_pixel(x, y)
					var b := after.get_pixel(x, y)
					if absf(a.r-b.r)+absf(a.g-b.g)+absf(a.b-b.b) > 0.015:
						changed += 1
			changed_total += changed
			records.append({"view": i, "changed_samples": changed})
		assert(changed_total > 100)
		var file := FileAccess.open(capture.path_join("result.json"), FileAccess.WRITE)
		file.store_string(JSON.stringify({"passed": true, "surface_count": count, "views": records}, "  "))
	print("City surface-detail integration passed: ", count, " selected surfaces; untargeted materials and colors preserved.")
	quit()
