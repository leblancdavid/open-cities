extends SceneTree
## Subpixel camera-motion check on isolated, mipmapped ground at a grazing angle.


func _initialize() -> void:
	call_deferred("run")


func image() -> Image:
	for i in range(10):
		await process_frame
	await RenderingServer.frame_post_draw
	return root.get_texture().get_image()


func run() -> void:
	var world := Node3D.new()
	root.add_child(world)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-38, -30, 0)
	world.add_child(sun)
	var environment := WorldEnvironment.new()
	environment.environment = Environment.new()
	environment.environment.background_mode = Environment.BG_COLOR
	environment.environment.background_color = Color("#a9bbc6")
	environment.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.environment.ambient_light_energy = .4
	world.add_child(environment)
	var mesh := MeshInstance3D.new()
	var plane := PlaneMesh.new()
	plane.size = Vector2(300, 300)
	mesh.mesh = plane
	world.add_child(mesh)
	var camera := Camera3D.new()
	world.add_child(camera)
	camera.make_current()
	root.msaa_3d = Viewport.MSAA_4X
	var records := []
	for id: String in ["grass_meadow_v2", "soil_ground_v2", "asphalt_dense_v2", "concrete_paving_v2"]:
		var source := StandardMaterial3D.new()
		source.albedo_color = Color(.3, .35, .25)
		source.roughness = .95
		mesh.material_override = preload("res://game/surface_materials.gd").create(
			source, {"material": id, "strength": .65})
		camera.position = Vector3(0, 7, 20)
		camera.look_at(Vector3(0, 0, -15))
		var a: Image = await image()
		camera.position.x += .002
		var b: Image = await image()
		var total := 0.0
		var samples := 0
		for y in range(int(a.get_height()*.55), int(a.get_height()*.85), 4):
			for x in range(int(a.get_width()*.3), int(a.get_width()*.7), 4):
				var p := a.get_pixel(x, y)
				var q := b.get_pixel(x, y)
				total += (absf(p.r-q.r)+absf(p.g-q.g)+absf(p.b-q.b))/3
				samples += 1
		var mean := total/maxi(samples, 1)
		assert(mean < .005, "Excessive subpixel texture shimmer: " + id)
		records.append({"material": id, "mean_subpixel_rgb_difference": mean})
	print("GROUND_ALIASING_SMOKE: ", JSON.stringify(records))
	quit()
