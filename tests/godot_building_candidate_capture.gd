extends SceneTree
## Drive from the verified spawn using real controls, then capture a fixed comparison.

var capture_directory := "res://docs"
var active_project := false
var maximum_drive_steps := 2500
var capture_distance_m := 18.0

func _initialize() -> void:
	call_deferred("run")


func front_edge(world: Node3D) -> Array:
	return world.candidate_data.front_edge_world


func capture_extra_views(_world: Node3D) -> void:
	pass


func save_frame(name: String) -> void:
	for i in range(6):
		await process_frame
	await RenderingServer.frame_post_draw
	var error := root.get_texture().get_image().save_png("%s/%s.png" % [capture_directory, name])
	assert(error == OK, "Could not write candidate screenshot.")


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	var car: CharacterBody3D = world.car
	car.automated = true
	var route: Dictionary = world.map_data.reference_route
	var points: Array = route.points
	var edge := front_edge(world)
	var a: Vector3 = world.vec(edge[0])
	var b: Vector3 = world.vec(edge[1])
	var front := (a + b) / 2
	var cursor := 0
	var driven := 0.0
	var previous := car.position
	var captured := false
	for i in range(30):
		await physics_frame
	var start_resets: int = car.reset_count
	var lookahead := maxi(1, ceili(float(route.test_config.lookahead_m) / float(route.test_config.route_sample_spacing_m)))
	for step in range(maximum_drive_steps):
		var closest := INF
		var nearest := cursor
		for index in range(maxi(0, cursor - 1), mini(points.size() - 1, cursor + 9)):
			var p: Vector3 = world.vec(points[index])
			var q: Vector3 = world.vec(points[index + 1])
			p.y = 0
			q.y = 0
			var here := Vector3(car.position.x, 0, car.position.z)
			var error := Geometry3D.get_closest_point_to_segment(here, p, q).distance_to(here)
			if error < closest:
				closest = error
				nearest = index
		cursor = maxi(cursor, nearest)
		var destination: Vector3 = world.vec(points[mini(cursor + lookahead, points.size() - 1)])
		var offset := destination - car.position
		offset.y = 0
		var heading := wrapf(atan2(-offset.x, -offset.z) - car.rotation.y, -PI, PI)
		car.steering_override = clampf(-2 * sin(heading) / maxf(offset.length(), 1) * 2.5 / tan(.52), -1, 1)
		car.throttle_override = float(route.test_config.test_speed_mps) / 15.0
		await physics_frame
		driven += Vector2(car.position.x - previous.x, car.position.z - previous.z).length()
		previous = car.position
		if car.hit_building or car.hit_barrier or car.reset_count != start_resets:
			break
		if driven > 35 and Vector2(car.position.x - front.x, car.position.z - front.z).length() < capture_distance_m:
			captured = true
			break
	assert(captured, "Did not reach a clear driven inspection point.")
	# Freeze ONLY after actual driving; both visual variants get identical view/car state.
	car.set_physics_process(false)
	world.set_process(false)
	# Also suppress the large panel if a caller has enabled diagnostic overlays.
	# Interactive play now defaults to a clean view; H restores HUD and credits.
	for panel: PanelContainer in world.find_children("*", "PanelContainer", true, false):
		panel.visible = false
	world.chase_camera.make_current()
	await save_frame("driven_replacement")
	world.set_replacement_enabled(false)
	await save_frame("driven_original")
	world.set_replacement_enabled(true)
	world.inspection_camera.make_current()
	await save_frame("context_replacement")
	world.set_replacement_enabled(false)
	await save_frame("context_original")
	await capture_extra_views(world)
	var result := {"kind": "ACTIVE_GAME_DRIVEN_VISUAL_CAPTURE" if active_project else "PRIVATE_CANDIDATE_DRIVEN_VISUAL_CAPTURE",
		"driven_m": driven, "car_position": [car.position.x, car.position.y, car.position.z],
		"no_position_writes_during_drive": true, "contact": car.hit_building or car.hit_barrier,
		"capture_only_controls_panel_hidden": true,
		"resets_during_drive": car.reset_count - start_resets, "active_source_modified": active_project}
	var file := FileAccess.open(capture_directory + "/candidate_capture.json", FileAccess.WRITE)
	file.store_string(JSON.stringify(result, "  ") + "\n")
	print(JSON.stringify(result))
	quit()
