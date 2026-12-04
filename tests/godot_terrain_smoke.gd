extends SceneTree
## Pass -- <res://path/to/synthetic/terrain/city.json>. Never changes selection.

var failures: Array[String] = []


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 1:
		push_error("Pass a synthetic elevation-aware city.json after --")
		quit(1)
		return
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	var car: CharacterBody3D = world.car
	if car == null:
		quit(1)
		return
	car.automated = true
	check(world.map_data.terrain.status == "applied", "DEM terrain loaded")
	check(world.map_data.provenance.kind == "SYNTHETIC_MAP_FIXTURE", "invented source fixture")
	check(get_nodes_in_group("water").is_empty(), "non-river terrain needs no water volume")
	check(world.imported.find_child("elevation_ground", true, false) != null, "batched terrain rendered")
	check(world.shadow_caster_depth < 100, "shadow depth fits terrain relief, not absolute altitude")
	var ground: Node3D = get_first_node_in_group("ground")
	var collision: CollisionShape3D = ground.get_child(0)
	check(collision.shape is ConcavePolygonShape3D, "triangle terrain collision, not flat box")
	check(collision.shape.get_faces().size() == world.map_data.ground_collision_faces.size()*3,
		"all terrain triangles loaded for collision")
	for entry: Dictionary in world.map_data.buildings:
		if not entry.has("foundation"):
			continue
		var body: Node3D = world.get_node(str(entry.id).replace("/", "_"))
		var hull: ConvexPolygonShape3D = body.get_child(0).shape
		var minimum := INF
		var maximum := -INF
		for point in hull.points:
			minimum = minf(minimum, point.y)
			maximum = maxf(maximum, point.y)
		check(absf(minimum-float(entry.foundation.collision_bottom_y)) < 0.001,
			"foundation collider extends below ground")
		check(absf(maximum-(float(entry.footprint[0][1])+float(entry.height_m))) < 0.001,
			"foundation collider retains upright building roof height")
	var road: Dictionary = world.map_data.roads[0]
	var a: Vector3 = world.vec(road.centerline[0])
	var b: Vector3 = world.vec(road.centerline[-1])
	var direction := Vector3(b.x-a.x, 0, b.z-a.z).normalized()
	for reverse in [false, true]:
		var start := a if not reverse else b
		var travel := direction if not reverse else -direction
		start += travel*10
		# The fixture's first road is a constant-grade plane.
		var t := Vector2(start.x-a.x, start.z-a.z).length()/Vector2(b.x-a.x, b.z-a.z).length()
		start.y = lerpf(a.y, b.y, t)+0.8
		car.position = start
		car.rotation.y = atan2(-travel.x, -travel.z)
		car.velocity = Vector3.ZERO
		car.speed = 0
		car.throttle_override = 0
		var resets: int = car.reset_count
		for frame in range(60):
			await physics_frame
		check(car.is_on_floor(), "slope spawn grounded")
		var initial_y: float = car.position.y
		car.throttle_override = 0.4
		for frame in range(700):
			if (car.position-start).dot(travel) > 30:
				break
			await physics_frame
		check((car.position-start).dot(travel) > 30, "drives 30m across terrain triangle seams")
		check(car.is_on_floor() and not car.hit_building and car.reset_count == resets,
			"grade drive grounded without contacts or erroneous fall reset")
		check(absf(car.position.y-initial_y) > 0.5, "car follows elevation instead of flat ground")
	car.throttle_override = 0
	car.reset_car()
	check(car.transform.is_equal_approx(car.spawn_transform), "reset restores elevated spawn")
	print("GODOT_TERRAIN_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
