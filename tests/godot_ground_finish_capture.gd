extends SceneTree
## Package-independent frozen ground/paving review cameras.


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var output := "user://ground_finish_review"
	var views_path := ""
	var ground_mode := ""
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			output = arg.trim_prefix("--capture-output=")
		if arg.begins_with("--capture-views="):
			views_path = arg.trim_prefix("--capture-views=")
		if arg.begins_with("--ground-mode="):
			ground_mode = arg.trim_prefix("--ground-mode=")
	assert(not views_path.is_empty())
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	assert(world.integration_ready)
	for edit: Dictionary in world.material_edits:
		if str(edit.mesh.name) in ["inferred_land", "Scenery_park", "Scenery_grass", "Scenery_woodland"]:
			if ground_mode == "source":
				edit.mesh.set_surface_override_material(edit.surface, edit.original)
			if ground_mode == "no_bump":
				edit.styled.set_shader_parameter("relief_m", 0.0)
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
	var camera := Camera3D.new()
	camera.far = 600
	world.add_child(camera)
	camera.make_current()
	DirAccess.make_dir_recursive_absolute(output)
	var views: Array = JSON.parse_string(FileAccess.get_file_as_string(views_path))
	for view: Dictionary in views:
		camera.position = world.vec(view.position)
		camera.fov = float(view.get("fov", 65))
		camera.look_at(world.vec(view.target))
		for i in range(8):
			await process_frame
		await RenderingServer.frame_post_draw
		assert(root.get_texture().get_image().save_png(output.path_join(str(view.name).validate_filename()+".png")) == OK)
	var diagnostics := []
	for setting: Dictionary in ProjectSettings.get_property_list():
		if setting.name == "rendering/textures/default_filters/anisotropic_filtering_level":
			diagnostics.append({"anisotropic_value": ProjectSettings.get_setting(setting.name),
				"anisotropic_hint": setting.hint_string})
	for edit: Dictionary in world.material_edits:
		if str(edit.mesh.name) in ["inferred_land", "Scenery_park", "Scenery_grass", "sidewalk"]:
			var source: Material = edit.mesh.mesh.surface_get_material(edit.surface)
			diagnostics.append({"mesh": str(edit.mesh.name), "source_color": str(source.albedo_color),
				"shader_color": str(edit.styled.get_shader_parameter("base_color")),
				"category": edit.get("category"), "aabb": str(edit.mesh.get_aabb())})
			if str(edit.mesh.name) == "sidewalk":
				var arrays: Array = edit.mesh.mesh.surface_get_arrays(edit.surface)
				var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
				var uvs: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
				var samples := []
				for i in range(0, vertices.size(), maxi(1, vertices.size() / 128)):
					samples.append({"position": [vertices[i].x, vertices[i].y, vertices[i].z],
						"uv": [uvs[i].x, uvs[i].y]})
				diagnostics.append({"sidewalk_format": edit.mesh.mesh.surface_get_format(edit.surface),
					"compressed": bool(edit.mesh.mesh.surface_get_format(edit.surface) & Mesh.ARRAY_FLAG_COMPRESS_ATTRIBUTES),
					"uv_samples": samples})
	var file := FileAccess.open(output.path_join("diagnostics.json"), FileAccess.WRITE)
	file.store_string(JSON.stringify(diagnostics, "  "))
	print("Frozen ground/paving views saved: ", output)
	quit()
