extends SceneTree
## Native graded-road test for any explicit migrated city, without selection.

var failures: Array[String] = []


func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
	print(("PASS " if ok else "FAIL ") + message)


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 1:
		quit(1)
		return
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	if world.car == null:
		quit(1)
		return
	var car: CharacterBody3D = world.car
	car.automated = true
	check(world.map_data.terrain.status == "applied", "DEM migration loaded")
	check(world.map_data.terrain_height_range[1]-world.map_data.terrain_height_range[0] > 1,
		"terrain has measurable relief")
	check(get_nodes_in_group("buildings").size() == world.map_data.buildings.size(),
		"all inherited building colliders retained")
	var test_case: Array = []
	var space := world.get_world_3d().direct_space_state
	for road: Dictionary in world.map_data.roads:
		var points: Array = road.centerline
		for start in range(points.size()-1):
			var a: Vector3 = world.vec(points[start])
			for end in range(start+1, points.size()):
				var b: Vector3 = world.vec(points[end])
				var span := Vector2(b.x-a.x, b.z-a.z).length()
				if span < 38:
					continue
				if span > 55 or absf(b.y-a.y) < 0.8:
					break
				var clear := true
				for index in range(start, end+1):
					var p: Vector3 = world.vec(points[index])
					if Geometry3D.get_closest_point_to_segment(p, a, b).distance_to(p) > 0.3:
						clear = false
						break
					var query := PhysicsShapeQueryParameters3D.new()
					var shape := BoxShape3D.new()
					shape.size = Vector3(1.8, 0.8, 3.4)
					query.shape = shape
					query.transform = Transform3D(Basis(Vector3.UP, atan2(a.x-b.x, a.z-b.z)), p+Vector3.UP*0.9)
					query.exclude = [car.get_rid()]
					if not space.intersect_shape(query).is_empty():
						clear = false
						break
				if clear:
					test_case = [a, b, road.id]
				break
			if not test_case.is_empty():
				break
		if not test_case.is_empty():
			break
	check(not test_case.is_empty(), "found a clear graded road segment")
	if not test_case.is_empty():
		var a: Vector3 = test_case[0]
		var b: Vector3 = test_case[1]
		var forward := Vector3(b.x-a.x, 0, b.z-a.z).normalized()
		for reverse in [false, true]:
			var origin := b if reverse else a
			var travel := -forward if reverse else forward
			var start := origin+travel*4+Vector3.UP*0.9
			start.y += (a.y-b.y if reverse else b.y-a.y)*4/Vector2(b.x-a.x, b.z-a.z).length()
			car.position = start
			car.rotation.y = atan2(-travel.x, -travel.z)
			car.speed = 0
			car.velocity = Vector3.ZERO
			car.throttle_override = 0
			car.steering_override = 0
			var resets: int = car.reset_count
			for frame in range(60):
				await physics_frame
			check(car.is_on_floor(), "grade spawn settles onto collision")
			var initial_y: float = car.position.y
			car.throttle_override = 0.3
			for frame in range(700):
				if (car.position-start).dot(travel) >= 25:
					break
				await physics_frame
			check((car.position-start).dot(travel) >= 25, "drives 25m on migrated graded road")
			check(car.is_on_floor() and not car.hit_building and not car.hit_barrier
				and car.reset_count == resets, "grade drive remains grounded without collision/reset")
			check(absf(car.position.y-initial_y) > 0.3, "car follows real vertical relief")
			print("GRADE_CASE: ", test_case[2], " reverse=", reverse, " y_change=", car.position.y-initial_y)
	print("CITY_ELEVATION_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
