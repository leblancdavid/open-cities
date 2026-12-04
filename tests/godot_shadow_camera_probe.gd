extends SceneTree
## Render diagnostic: a fixed city/sun, changing only the observer camera.
## Input/output are local ignored data, not generated city content in source Git.

var world: Node3D
var data: Dictionary
var output := "user://shadow_camera_probe"


func _initialize() -> void:
	call_deferred("run")


func frame() -> Image:
	for i in range(4):
		await process_frame
	await RenderingServer.frame_post_draw
	return root.get_texture().get_image()


func brightness(image: Image, p: Vector2) -> float:
	var values: Array[float] = []
	for dx in [-1, 0, 1]:
		for dy in [-1, 0, 1]:
			var c := image.get_pixel(int(p.x)+dx, int(p.y)+dy)
			values.append(c.r*0.2126+c.g*0.7152+c.b*0.0722)
	values.sort()
	return values[4]


func building_shadow(point: Vector3, sun: DirectionalLight3D) -> bool:
	var direction := sun.global_basis.z.normalized()
	var query := PhysicsRayQueryParameters3D.create(point+Vector3.UP*0.04, point+direction*500)
	query.exclude = [world.car.get_rid()]
	var hit: Dictionary = world.get_world_3d().direct_space_state.intersect_ray(query)
	return not hit.is_empty() and hit.collider.is_in_group("buildings")


func run() -> void:
	var probe_path := "res://examples/render_regression/probe.json"
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with("--probe="):
			probe_path = arg.trim_prefix("--probe=")
		if arg.begins_with("--probe-output="):
			output = arg.trim_prefix("--probe-output=")
	data = JSON.parse_string(FileAccess.get_file_as_string(probe_path))
	# Keep projected sample coordinates in captured-image pixels. Interactive
	# maximization/stretch must not change this fixed-resolution regression.
	root.mode = Window.MODE_WINDOWED
	root.content_scale_size = Vector2i.ZERO
	root.size = Vector2i(1280, 720)
	DirAccess.make_dir_recursive_absolute(output)
	world = load(data.get("scene", "res://game/main.tscn")).instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	world.car.set_physics_process(false)
	world.set_process(false)
	# This regression moves only the observer, not intentionally animated crowns.
	if world.has_method("set_vegetation_time"):
		world.set_vegetation_time(0)
	for layer: CanvasLayer in world.find_children("*", "CanvasLayer", true, false):
		layer.visible = false
	var sun: DirectionalLight3D = world.find_children("*", "DirectionalLight3D", true, false)[0]
	var initial_sun := sun.global_transform
	var fitted := {"pancake": sun.directional_shadow_pancake_size, "distance": sun.directional_shadow_max_distance,
		"blend": sun.directional_shadow_blend_splits}
	var camera := Camera3D.new()
	camera.fov = 65
	camera.far = 500
	world.add_child(camera)
	camera.make_current()
	var ground_meshes: Array[MeshInstance3D] = []
	for mesh: MeshInstance3D in world.find_children("*", "MeshInstance3D", true, false):
		if str(mesh.name) in ["inferred_land", "mapped_water", "mapped_roads", "reference_route_markings",
				"asphalt", "sidewalk", "white", "yellow"]:
			ground_meshes.append(mesh)
	var expected: Array = []
	var stable: Array = []
	for sample: Array in data.samples:
		var p: Vector3 = world.vec(sample)
		var shaded := building_shadow(p, sun)
		var consistent := true
		for offset: Vector3 in [Vector3(0.6, 0, 0), Vector3(-0.6, 0, 0), Vector3(0, 0, 0.6), Vector3(0, 0, -0.6)]:
			if building_shadow(p+offset, sun) != shaded:
				consistent = false
		expected.append(shaded)
		stable.append(consistent)
	var results: Array = []
	var failures: Array[String] = []
	for variant: Dictionary in data.variants:
		var settings: Dictionary = fitted if variant.get("use_city_settings", false) else variant
		sun.directional_shadow_pancake_size = float(settings.get("pancake", 20))
		sun.directional_shadow_blend_splits = bool(settings.get("blend", false))
		sun.directional_shadow_max_distance = float(settings.get("distance", 100))
		for mesh: MeshInstance3D in ground_meshes:
			mesh.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF if variant.get("no_ground_cast", false) else GeometryInstance3D.SHADOW_CASTING_SETTING_ON
		var records: Array = []
		for index in range(data.cameras.size()):
			var pose: Dictionary = data.cameras[index]
			camera.position = world.vec(pose.position)
			camera.look_at(world.vec(pose.target))
			sun.shadow_enabled = true
			var lit: Image = await frame()
			lit.save_png(output + "/%s_%02d.png" % [variant.name, index])
			sun.shadow_enabled = false
			var reference: Image = await frame()
			var samples: Array = []
			for si in range(data.samples.size()):
				if not stable[si]:
					continue
				var point: Vector3 = world.vec(data.samples[si])
				if camera.is_position_behind(point):
					continue
				var pixel := camera.unproject_position(point)
				if pixel.x < 3 or pixel.y < 3 or pixel.x >= lit.get_width()-3 or pixel.y >= lit.get_height()-3:
					continue
				# Exclude distant/subpixel ground footprints: comparing a 3x3
				# pixel neighborhood there mixes pavement, curbs and facades.
				var ground_forward := Vector3(camera.global_basis.z.x, 0, camera.global_basis.z.z).normalized()*0.6
				if pixel.distance_to(camera.unproject_position(point+ground_forward)) < 0.75:
					continue
				var occluded := false
				for bounds: Dictionary in data.get("occluders", []):
					var minimum: Vector3 = world.vec(bounds.minimum)
					var maximum: Vector3 = world.vec(bounds.maximum)
					if AABB(minimum, maximum-minimum).intersects_segment(camera.position, point) != null:
						occluded = true
						break
				if occluded:
					continue
				var query := PhysicsRayQueryParameters3D.create(camera.position, point+Vector3.DOWN*0.25)
				query.exclude = [world.car.get_rid()]
				var hit: Dictionary = world.get_world_3d().direct_space_state.intersect_ray(query)
				if hit.is_empty() or not (hit.collider.is_in_group("ground") or hit.collider.is_in_group("roads")):
					continue
				var denominator := brightness(reference, pixel)
				if denominator < 0.08:
					continue
				var ratio := brightness(lit, pixel)/denominator
				samples.append({"id": si, "ratio": ratio, "expected_shadow": expected[si],
					"observed_shadow": ratio < 0.72, "pixel": [pixel.x, pixel.y]})
			records.append({"camera": index, "samples": samples})
		var by_point := {}
		var errors := 0
		var observations := 0
		for view: Dictionary in records:
			for sample: Dictionary in view.samples:
				observations += 1
				errors += int(sample.expected_shadow != sample.observed_shadow)
				if not by_point.has(sample.id):
					by_point[sample.id] = []
				by_point[sample.id].append(sample.observed_shadow)
		var flips := 0
		var shared := 0
		for observations_at_point: Array in by_point.values():
			if observations_at_point.size() < 2:
				continue
			shared += 1
			if observations_at_point.has(true) and observations_at_point.has(false):
				flips += 1
		var summary := {"errors": errors, "observations": observations, "camera_dependent_samples": flips, "shared_samples": shared}
		if variant.get("assert_stable", false):
			if observations < int(data.get("minimum_observations", 30)) or shared < 10:
				failures.append("Insufficient visible/shared samples: " + str(variant.name))
			if errors > int(data.get("maximum_errors", 0)) or flips > int(data.get("maximum_flips", 0)):
				failures.append("Camera-dependent/incorrect shadows: " + str(variant.name))
		if not sun.global_transform.is_equal_approx(initial_sun):
			failures.append("Observer movement changed sun transform.")
		print(str(variant.name), ": ", JSON.stringify(summary))
		results.append({"variant": variant, "views": records, "summary": summary})
	var file := FileAccess.open(output+"/result.json", FileAccess.WRITE)
	file.store_string(JSON.stringify({"sun_basis": str(sun.global_basis), "stable_samples": stable.count(true),
		"hud_hidden_for_ground_sampling": true,
		"shadow_atlas_size": ProjectSettings.get_setting("rendering/lights_and_shadows/directional_shadow/size"),
		"shadow_filter_quality": ProjectSettings.get_setting("rendering/lights_and_shadows/directional_shadow/soft_shadow_filter_quality"),
		"fitted_settings": fitted, "failures": failures, "passed": failures.is_empty(),
		"results": results}, "  ")+"\n")
	print("Shadow camera probe saved: ", output)
	quit(0 if failures.is_empty() else 1)
