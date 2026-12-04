extends SceneTree
## Named-surface opt-in, comparisons, bounded animation and native render evidence.

const Wind = preload("res://game/foliage_wind.gd")
var failures: Array[String] = []


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ")+message)


func _initialize() -> void:
	call_deferred("run")


func frame() -> Image:
	for i in range(8):
		await process_frame
	await RenderingServer.frame_post_draw
	return root.get_texture().get_image()


func run() -> void:
	if DisplayServer.get_name() != "headless":
		root.mode = Window.MODE_WINDOWED
		root.content_scale_size = Vector2i.ZERO
		root.size = Vector2i(960, 800)
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	world.car.automated = true
	world.car.set_physics_process(false)
	world.set_process(false)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.vegetation)))
	check(world.foliage_controllers.size() == report.trees.size(), "one opted-in wind controller per reported tree")
	var valid := true
	for controller: Node in world.foliage_controllers:
		valid = valid and controller.materials.size() >= 2
		var model: Node3D = controller.get_parent()
		valid = valid and model.find_children("*", "CollisionObject3D", true, false).is_empty()
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in mesh.mesh.get_surface_count():
				var mat := mesh.get_active_material(surface)
				if str(mesh.name) in Wind.ROLES:
					valid = valid and mat is ShaderMaterial
					if mat is ShaderMaterial:
						valid = valid and mat.get_shader_parameter("amplitude_m") <= 0.06
				else:
					valid = valid and mat is StandardMaterial3D
	check(valid, "only named foliage/flowers animate; bases, soil, trunks and collision remain static")
	world.set_vegetation_time(2.0)
	check(world.foliage_controllers.all(func(c: Node) -> bool:
		return not c.animated and c.materials.all(func(m: ShaderMaterial) -> bool:
			return is_equal_approx(m.get_shader_parameter("wind_time"), 2.0))),
		"shared explicit time freezes every foliage material for camera-only regressions")
	world.set_vegetation_time(2.0, true)
	await process_frame
	await process_frame
	check(world.foliage_controllers.all(func(c: Node) -> bool: return c.elapsed > 2),
		"normal play advances foliage clocks")
	world.set_vegetation_time(0)
	world.set_replacement_enabled(false)
	check(world.foliage_controllers.all(func(c: Node) -> bool: return not c.get_parent().visible),
		"F6 hides new vegetation without restoring duplicate source trees")
	world.set_replacement_enabled(true)
	world.finish_enabled = false
	world.set_replacement_enabled(true)
	check(world.foliage_controllers.all(func(c: Node) -> bool: return not c.get_parent().visible),
		"F9 clean comparison hides vegetation finish")
	world.finish_enabled = true
	world.set_replacement_enabled(true)
	check(world.foliage_controllers.all(func(c: Node) -> bool: return c.get_parent().visible),
		"comparison restores vegetation")
	if report.get("new_placements", 0) > 0:
		var visible_near_spawn := 0
		for tree: Dictionary in report.trees:
			if tree.get("placement") != "new_artist_inferred":
				continue
			var point: Vector3 = world.vec([tree.position[0], tree.base_y+3.4, tree.position[1]])
			if point.distance_to(world.car.global_position) > 60 or world.chase_camera.is_position_behind(point):
				continue
			var pixel: Vector2 = world.chase_camera.unproject_position(point)
			if not root.get_visible_rect().has_point(pixel):
				continue
			var query := PhysicsRayQueryParameters3D.create(world.chase_camera.global_position, point)
			query.exclude = [world.car.get_rid()]
			if world.get_world_3d().direct_space_state.intersect_ray(query).is_empty():
				visible_near_spawn += 1
		check(visible_near_spawn >= 2, "initial driving view contains nearby unoccluded NEW trees: %d" % visible_near_spawn)
	if DisplayServer.get_name() != "headless":
		# Isolate foliage motion from traffic-lens state changes.
		for model: Node3D in world.detail_layers:
			for node: Node in model.get_children():
				if node.has_method("update_lenses"):
					node.set_process(false)
					node.update_lenses(0)
		var folder := "res://work/vegetation_motion"
		DirAccess.make_dir_recursive_absolute(folder)
		world.chase_camera.make_current()
		var chase: Image = await frame()
		chase.save_png(folder+"/initial_chase.png")
		var camera := Camera3D.new()
		world.add_child(camera)
		var view: Dictionary = world.city_manifest.design_views.filter(
			func(v: Dictionary) -> bool: return v.name == "vegetation_0")[0]
		camera.position = world.vec(view.position)
		camera.fov = float(view.fov)
		camera.look_at(world.vec(view.target))
		camera.make_current()
		world.set_vegetation_time(0)
		var still: Image = await frame()
		var repeated: Image = await frame()
		check(still.get_data() == repeated.get_data(), "fixed-time frames remain identical while camera is still")
		world.set_vegetation_time(4)
		var moved: Image = await frame()
		still.save_png(folder+"/time_0.png")
		moved.save_png(folder+"/time_4.png")
		still.convert(Image.FORMAT_RGBA8)
		moved.convert(Image.FORMAT_RGBA8)
		var a := still.get_data()
		var b := moved.get_data()
		var changed := 0
		for i in range(0, a.size(), 4):
			if absi(int(a[i])-int(b[i]))+absi(int(a[i+1])-int(b[i+1]))+absi(int(a[i+2])-int(b[i+2])) > 12:
				changed += 1
		check(changed > 10, "actual rendered foliage/shadows move with wind time: %d pixels" % changed)
	print("GODOT_VEGETATION_SMOKE: ", failures.size(), " failures")
	quit(0 if failures.is_empty() else 1)
