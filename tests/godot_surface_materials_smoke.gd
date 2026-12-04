extends SceneTree
## Validate native materials; optionally render fixed-camera A/B comparisons.

const Surfaces = preload("res://game/surface_materials.gd")


func _initialize() -> void:
	call_deferred("run")


func image() -> Image:
	for i in range(8):
		await process_frame
	await RenderingServer.frame_post_draw
	return root.get_texture().get_image()


func run() -> void:
	assert(Surfaces.catalog().size() >= 42)
	assert(Surfaces.mineral_kind("soil_dry") == 1)
	assert(Surfaces.mineral_kind("asphalt_dense_v2") == 2)
	assert(Surfaces.mineral_kind("concrete_paving_v2") == 3)
	assert(Surfaces.mineral_kind("gravel_fine") == 4)
	for protected: String in ["concrete_cast", "vehicle_paint", "glass_clean", "paper_fiber", "grass_meadow_v2"]:
		assert(Surfaces.mineral_kind(protected) == 0)
	assert(Surfaces.valid_selection({"wall": {"material": "stucco_fine", "strength": 0.75}}))
	for value: Variant in [null, {}, {"wall": {"material": "../bad", "strength": 1}},
			{"wall": {"material": "stucco_fine", "strength": true}},
			{"wall": {"material": "stucco_fine", "strength": 0}},
			{"wall": {"material": "stucco_fine", "strength": NAN}}]:
		assert(not Surfaces.valid_selection(value))
	var source := StandardMaterial3D.new()
	assert(Surfaces.eligible(source))
	source.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	assert(not Surfaces.eligible(source))
	source.transparency = BaseMaterial3D.TRANSPARENCY_DISABLED
	for id: String in Surfaces.catalog():
		var material := Surfaces.create(source, {"material": id, "strength": 0.75})
		assert(material.get_shader_parameter("detail_map") is Texture2D)
		var spec: Dictionary = Surfaces.catalog()[id]
		if spec.get("shader") == "ground":
			assert(material.get_shader_parameter("grass_variation") == (spec.get("pattern") == "meadow"))
		else:
			assert(material.get_shader_parameter("mineral_kind") == Surfaces.mineral_kind(id))
		var expected: Color = source.albedo_color
		if spec.has("base_color"):
			var color: Array = spec.base_color
			expected = Color(color[0], color[1], color[2])
		assert(material.get_shader_parameter("base_color") == expected)
	var capture := ""
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			capture = arg.trim_prefix("--capture-output=")
	if capture.is_empty():
		print("Surface materials: ", Surfaces.catalog().size(), " native resources and selection validation passed.")
		quit()
		return
	DirAccess.make_dir_recursive_absolute(capture)
	var gallery: Node3D = load("res://game/material_gallery.tscn").instantiate()
	root.add_child(gallery)
	gallery.status.visible = false
	var records := []
	# Include close, identical-camera views: gallery thumbnails alone hide grain.
	for view: String in ["gallery", "close"]:
		if view == "close":
			gallery.camera.position = Vector3(7, 4.5, 8)
			gallery.camera.look_at(Vector3(5, 1.2, 0))
		for lighting in range(3):
			gallery.set_lighting(lighting)
			gallery.set_detail(false)
			var before: Image = await image()
			assert(before.save_png(capture.path_join("%s_%s_flat.png" % [view, lighting])) == OK)
			gallery.set_detail(true)
			var after: Image = await image()
			assert(after.save_png(capture.path_join("%s_%s_detail.png" % [view, lighting])) == OK)
			var changed := 0
			for y in range(0, before.get_height(), 3):
				for x in range(0, before.get_width(), 3):
					var a := before.get_pixel(x, y)
					var b := after.get_pixel(x, y)
					if absf(a.r-b.r)+absf(a.g-b.g)+absf(a.b-b.b) > 0.015:
						changed += 1
			assert(changed > 100, "Detail must be visible in each lighting setup.")
			records.append({"view": view, "lighting": lighting, "changed_samples": changed})
	var file := FileAccess.open(capture.path_join("result.json"), FileAccess.WRITE)
	file.store_string(JSON.stringify({"passed": true, "records": records}, "  "))
	print("Surface material fixed-camera captures passed: ", JSON.stringify(records))
	quit()
