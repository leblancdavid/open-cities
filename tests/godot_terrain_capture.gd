extends SceneTree
## Matched, frozen synthetic-fixture view: -- <city.json> <output.png>.


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2:
		quit(1)
		return
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await process_frame
	if world.car == null or world.map_data.provenance.kind != "SYNTHETIC_MAP_FIXTURE":
		quit(1)
		return
	world.set_process(false)
	world.set_physics_process(false)
	world.car.set_physics_process(false)
	world.car.visual.set_process(false)
	var camera := Camera3D.new()
	root.add_child(camera)
	# Identical invented coordinates for flat/sloped fixtures centered at y=-50.
	camera.position = Vector3(-80, 5, 95)
	camera.look_at(Vector3(0, -50, 0))
	camera.fov = 58
	camera.far = 500
	camera.make_current()
	for frame in range(10):
		await process_frame
	await RenderingServer.frame_post_draw
	var error := root.get_texture().get_image().save_png(args[1])
	print("TERRAIN_CAPTURE: ", args[1], " error=", error, " camera=", camera.global_transform,
		" current=", camera.is_current())
	quit(0 if error == OK else 1)
