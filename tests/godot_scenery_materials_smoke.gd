extends SceneTree
## Full-scene material coverage, animation/controller preservation and A/B renders.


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
	assert(world.scenery_finish_targets > 0)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(world.CityPackage.asset_path(
		world.city_manifest_path, world.city_manifest.scenery_finish)))
	assert(world.scenery_finish_targets >= report.assignments.size())
	var static_edits: Array = world.material_edits.filter(
		func(edit: Dictionary) -> bool: return edit.get("category") == "scenery_detail")
	assert(not static_edits.is_empty())
	for edit: Dictionary in static_edits:
		assert(edit.mesh.get_surface_override_material(edit.surface) == edit.styled)
		assert(edit.styled.get_shader_parameter("detail_map") is Texture2D)
	for material: ShaderMaterial in world.scenery_shader_edits:
		assert(material.get_shader_parameter("finish_enabled") == true)
		assert(material.get_shader_parameter("finish_map") is Texture2D)
	# Signal lenses must still be StandardMaterial3D owned by the controller.
	var signals := 0
	for controller: Node in world.find_children("*", "Node", true, false):
		if controller.has_method("update_lenses"):
			controller.set_process(false)
			controller.update_lenses(0)
			for role: String in controller.lenses:
				var material: StandardMaterial3D = controller.lenses[role]
				assert(material.albedo_texture is Texture2D)
				var texture := material.albedo_texture
				controller.update_lenses(15)
				assert(material.albedo_texture == texture)
				assert(material.emission_enabled == (role == controller.state_at(15, controller.axis)))
			controller.update_lenses(0)
			signals += 1
	# Wind keeps the existing vertex shader/time uniforms, not a static replacement.
	world.set_vegetation_time(1.0, false)
	for controller: Node in world.foliage_controllers:
		for material: ShaderMaterial in controller.materials:
			assert(material.get_shader_parameter("wind_time") == 1.0)
			assert(material.get_shader_parameter("finish_map") is Texture2D)
	world.set_vegetation_time(0, false)
	var car_visual: Node = world.car.find_child("CarVisual", true, false)
	assert(car_visual != null)
	for material: StandardMaterial3D in car_visual.materials.values():
		assert(material.albedo_texture is Texture2D and material.normal_texture is Texture2D)
		assert(not material.uv1_world_triplanar, "Moving vehicle texture must not swim through world space.")
	world.set_scenery_detail_enabled(false)
	for material: ShaderMaterial in world.scenery_shader_edits:
		assert(material.get_shader_parameter("finish_enabled") == false)
	world.set_scenery_detail_enabled(true)
	world.car.set_physics_process(false)
	world.set_process(false)
	if world.landscape_controller:
		world.landscape_controller.animated = false
		world.landscape_controller.update_time(0)
	for layer: CanvasLayer in world.find_children("*", "CanvasLayer", true, false):
		layer.visible = false
	var output := ""
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			output = arg.trim_prefix("--capture-output=")
	if not output.is_empty():
		DirAccess.make_dir_recursive_absolute(output)
		var camera := Camera3D.new()
		camera.far = 600
		world.add_child(camera)
		camera.make_current()
		var views: Array = world.city_manifest.get("design_views", []).slice(0, 5)
		# Authored safe furniture review cameras provide actual close-up props.
		if world.city_manifest.has("furniture_extension"):
			var furniture: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(world.CityPackage.asset_path(
				world.city_manifest_path, world.city_manifest.furniture_extension)))
			for instance: Dictionary in furniture.instances_data:
				views.append(instance.camera)
		var changed_total := 0
		for i in range(views.size()):
			var view: Dictionary = views[i]
			camera.position = world.vec(view.position)
			camera.fov = float(view.get("fov", 65))
			camera.look_at(world.vec(view.target))
			world.set_scenery_detail_enabled(false)
			var before: Image = await image()
			assert(before.save_png(output.path_join("view_%s_before.png" % i)) == OK)
			world.set_scenery_detail_enabled(true)
			var after: Image = await image()
			assert(after.save_png(output.path_join("view_%s_after.png" % i)) == OK)
			for y in range(0, before.get_height(), 4):
				for x in range(0, before.get_width(), 4):
					var a := before.get_pixel(x, y)
					var b := after.get_pixel(x, y)
					if absf(a.r-b.r)+absf(a.g-b.g)+absf(a.b-b.b) > 0.01:
						changed_total += 1
		assert(changed_total > 100, "Scenery detail must be visible in fixed-camera comparison.")
	print("SCENERY_MATERIAL_SMOKE: ", JSON.stringify({"passed": true, "targets": world.scenery_finish_targets,
		"static_materials": static_edits.size(), "special_shaders": world.scenery_shader_edits.size(),
		"signal_controllers": signals, "coverage": report.counts}))
	quit()
