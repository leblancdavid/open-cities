extends SceneTree
## Generate work/facade_relief_review/{house,shop}_{before,after}.gltf first.
## Identical cameras/light, no animated scene content or local city selection.

var failures := 0


func _initialize() -> void:
	call_deferred("run")


func check(condition: bool, message: String) -> void:
	print(("PASS " if condition else "FAIL ") + message)
	if not condition:
		failures += 1


func run() -> void:
	root.size = Vector2i(1000, 750)
	var stage := Node3D.new()
	root.add_child(stage)
	var light := DirectionalLight3D.new()
	stage.add_child(light)
	light.rotation_degrees = Vector3(-45, -30, 0)
	light.shadow_enabled = true
	var environment := WorldEnvironment.new()
	environment.environment = Environment.new()
	environment.environment.background_mode = Environment.BG_COLOR
	environment.environment.background_color = Color(0.24, 0.29, 0.34)
	environment.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.environment.ambient_light_color = Color.WHITE
	environment.environment.ambient_light_energy = 0.6
	stage.add_child(environment)
	var camera := Camera3D.new()
	stage.add_child(camera)
	camera.position = Vector3(13, 8, -17)
	camera.look_at(Vector3(0, 2, 0))
	camera.fov = 43
	camera.make_current()
	for family in ["house", "shop"]:
		var images: Array[Image] = []
		for version in ["before", "after"]:
			var path := "res://work/facade_relief_review/%s_%s.gltf" % [family, version]
			var document := GLTFDocument.new()
			var state := GLTFState.new()
			var error := document.append_from_file(path, state)
			check(error == OK, "native glTF load " + path)
			if error != OK:
				quit(1)
				return
			var model := document.generate_scene(state)
			stage.add_child(model)
			check(model.find_children("*", "CollisionObject3D", true, false).is_empty(),
				"no collision added")
			check(model.find_children("*", "Light3D", true, false).is_empty(),
				"no building lights added")
			for i in range(5):
				await process_frame
			await RenderingServer.frame_post_draw
			var image := root.get_texture().get_image()
			check(image.save_png("res://work/facade_relief_review/%s_%s.png" % [family, version]) == OK,
				"comparison capture saved")
			images.append(image)
			stage.remove_child(model)
			model.free()
		check(images[0].get_data() != images[1].get_data(), family + " relief affects native render")
	print("GODOT_FACADE_RELIEF_SMOKE: %d failures" % failures)
	quit(0 if failures == 0 else 1)
