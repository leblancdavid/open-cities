extends SceneTree
## Pass -- res://candidate/city.json. Fixed cameras and frozen runtime clocks.

var failures := 0
var folder := "res://work/lamp_props_review"


func check(condition: bool, message: String) -> void:
	print(("PASS " if condition else "FAIL ") + message)
	if not condition:
		failures += 1


func _initialize() -> void:
	call_deferred("run")


func capture(name: String) -> Image:
	for i in range(4):
		await process_frame
	await RenderingServer.frame_post_draw
	var image := root.get_texture().get_image()
	check(image.save_png(folder + "/" + name + ".png") == OK, "saved " + name)
	return image


func run() -> void:
	root.size = Vector2i(1100, 800)
	DirAccess.make_dir_recursive_absolute(folder)
	var world: Node3D = load("res://game/main.tscn").instantiate()
	var args := OS.get_cmdline_user_args()
	if args.size() != 1:
		quit(1)
		return
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	check(world.integration_ready, "candidate initialized")
	world.process_mode = Node.PROCESS_MODE_DISABLED
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		args[0].get_base_dir() + "/" + str(world.city_manifest.lamp_props)))
	var added: Array[Node3D] = []
	var scenes: Array[String] = []
	for item: Dictionary in report.placements:
		scenes.append(item.scene)
	for i in range(world.detail_layers.size()):
		if str(world.city_manifest.visual_layers[i].scene) in scenes:
			var model: Node3D = world.detail_layers[i]
			added.append(model)
			check(model.find_children("*", "Light3D", true, false).is_empty(), "prop adds no active light")
			check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "prop adds no collision")
	check(added.size() == report.placements.size(), "all fixtures loaded")
	var camera := Camera3D.new()
	world.add_child(camera)
	camera.fov = 55
	camera.far = 500
	camera.make_current()
	for i in range(report.placements.size()):
		var item: Dictionary = report.placements[i]
		var p := Vector3(item.position[0], item.position[1], item.position[2])
		var n := Vector3(item.outward[0], 0, item.outward[1])
		var t := Vector3(item.tangent[0], 0, item.tangent[1])
		var street: bool = item.kit == "street_furniture"
		var target := p + Vector3.UP * (2.7 if street else 0.0)
		camera.position = target + n * (10.0 if street else 3.5) + t * (4.0 if street else 1.5) + Vector3.UP
		camera.look_at(target)
		for model in added:
			model.visible = false
		var before: Image = await capture("fixture_%02d_before" % i)
		for model in added:
			model.visible = true
		var after: Image = await capture("fixture_%02d_after" % i)
		check(before.get_data() != after.get_data(), "fixture %d visible in native city render" % i)
	root.remove_child(world)
	world.free()
	var stage := Node3D.new()
	root.add_child(stage)
	var document := GLTFDocument.new()
	var state := GLTFState.new()
	check(document.append_from_file(folder + "/gallery.gltf", state) == OK, "native gallery glTF")
	stage.add_child(document.generate_scene(state))
	var sun := DirectionalLight3D.new()
	stage.add_child(sun)
	sun.rotation_degrees = Vector3(-45, -25, 0)
	sun.shadow_enabled = true
	var environment := WorldEnvironment.new()
	environment.environment = Environment.new()
	environment.environment.background_mode = Environment.BG_COLOR
	environment.environment.background_color = Color(.22, .27, .32)
	environment.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.environment.ambient_light_color = Color.WHITE
	environment.environment.ambient_light_energy = .6
	stage.add_child(environment)
	camera = Camera3D.new()
	stage.add_child(camera)
	camera.position = Vector3(10, 8, 16)
	camera.look_at(Vector3(0, 2.4, 0))
	camera.fov = 46
	camera.make_current()
	await capture("gallery")
	print("GODOT_LAMP_PROPS_SMOKE: %d failures" % failures)
	quit(0 if failures == 0 else 1)
