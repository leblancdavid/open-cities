extends SceneTree
## Subpixel camera-motion check on isolated, mipmapped ground at a grazing angle.


func _initialize() -> void:
	call_deferred("run")


func image() -> Image:
	for i in range(10):
		await process_frame
	await RenderingServer.frame_post_draw
	return root.get_texture().get_image()


func difference(a: Image, b: Image) -> float:
	var total := 0.0
	var samples := 0
	for y in range(int(a.get_height()*.55), int(a.get_height()*.85), 4):
		for x in range(int(a.get_width()*.3), int(a.get_width()*.7), 4):
			var p := a.get_pixel(x, y)
			var q := b.get_pixel(x, y)
			total += (absf(p.r-q.r)+absf(p.g-q.g)+absf(p.b-q.b))/3
			samples += 1
	return total/maxi(samples, 1)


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
	var arrays := plane.get_mesh_arrays()
	var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var paving_uvs := PackedVector2Array()
	for vertex: Vector3 in vertices:
		paving_uvs.append(Vector2(vertex.x, vertex.z))
	arrays[Mesh.ARRAY_TEX_UV] = paving_uvs
	var metric_plane := ArrayMesh.new()
	metric_plane.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	mesh.mesh = metric_plane
	world.add_child(mesh)
	var camera := Camera3D.new()
	world.add_child(camera)
	camera.make_current()
	root.msaa_3d = Viewport.MSAA_4X
	var records := []
	var output := "res://work/mineral_variation_fixture"
	DirAccess.make_dir_recursive_absolute(output)
	for id: String in ["grass_meadow_v2", "soil_ground_v2", "soil_dry", "gravel_fine",
			"asphalt_dense_v2", "concrete_paving_v2", "urban_asphalt", "urban_sidewalk", "urban_sidewalk_uv", "urban_curb"]:
		var source := StandardMaterial3D.new()
		source.albedo_color = Color(.3, .35, .25)
		source.roughness = .95
		var material: ShaderMaterial
		if id.begins_with("urban_"):
			material = ShaderMaterial.new()
			material.shader = preload("res://game/shaders/urban_surface.gdshader")
			material.set_shader_parameter("base_color", Color(.3, .3, .3))
			material.set_shader_parameter("surface_kind", 0 if id == "urban_asphalt" else 2 if id == "urban_curb" else 1)
			material.set_shader_parameter("use_paving_uv", id == "urban_sidewalk_uv")
			material.set_shader_parameter("paving_axis", Vector2(.8, .6))
			preload("res://game/surface_materials.gd").configure_special(material,
				{"material": "asphalt_dense_v2" if id == "urban_asphalt" else "concrete_paving_v2", "strength": .65})
		else:
			material = preload("res://game/surface_materials.gd").create(source, {"material": id, "strength": .65})
		mesh.material_override = material
		camera.position = Vector3(0, 7, 20)
		camera.look_at(Vector3(0, 0, -15))
		var a: Image = await image()
		var visible := 0.0
		if id != "grass_meadow_v2":
			material.set_shader_parameter("mineral_variation_enabled", false)
			var baseline: Image = await image()
			visible = difference(a, baseline)
			assert(visible > .00005 and visible < .025, "Missing or excessive mineral variation: " + id)
			assert(baseline.save_png(output.path_join(id + "_before.png")) == OK)
			assert(a.save_png(output.path_join(id + "_after.png")) == OK)
			material.set_shader_parameter("mineral_variation_enabled", true)
		camera.position.x += .002
		var b: Image = await image()
		var mean := difference(a, b)
		assert(mean < .005, "Excessive subpixel texture shimmer: " + id)
		records.append({"material": id, "mean_subpixel_rgb_difference": mean, "visible_variation": visible})
	print("GROUND_ALIASING_SMOKE: ", JSON.stringify(records))
	quit()
