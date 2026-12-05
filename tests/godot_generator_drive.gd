extends SceneTree
## Bounded mapped-road smoke, not route coverage or legal-access validation.

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func clear_span(world: Node3D, a: Vector3, b: Vector3) -> bool:
	var travel := Vector3(b.x-a.x, 0, b.z-a.z).normalized()
	var space := world.get_world_3d().direct_space_state
	for step in range(21):
		var point := a.lerp(b, float(step)/20)
		var ray := PhysicsRayQueryParameters3D.create(point+Vector3.UP*3, point-Vector3.UP*3)
		ray.exclude = [world.car.get_rid()]
		var hit := space.intersect_ray(ray)
		if hit.is_empty():
			return false
		var supported: bool = (hit.collider.is_in_group("roads") or
			(not world.map_data.has("ground_collision_faces") and hit.collider.is_in_group("ground")))
		if not supported or absf(hit.position.y-point.y) > .4:
			return false
		var query := PhysicsShapeQueryParameters3D.new()
		var shape := BoxShape3D.new()
		shape.size = Vector3(1.8, 1.0, 3.4)
		query.shape = shape
		query.transform = Transform3D(Basis(Vector3.UP, atan2(-travel.x, -travel.z)), hit.position+Vector3.UP*.9)
		query.exclude = [world.car.get_rid()]
		if not space.intersect_shape(query).is_empty():
			return false
	return true


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2:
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
	world.car.automated = true
	var roads: Array = world.map_data.roads.duplicate()
	roads.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a.id) < str(b.id))
	var chosen: Array = []
	var examined := 0
	for road: Dictionary in roads:
		if road.get("is_bridge", false) or road.get("is_tunnel", false):
			continue
		var points: Array = road.centerline
		for start in range(points.size()-1):
			var a: Vector3 = world.vec(points[start])
			for end in range(start+1, points.size()):
				var b: Vector3 = world.vec(points[end])
				var span := Vector2(b.x-a.x, b.z-a.z).length()
				if span < 40:
					continue
				examined += 1
				var straight := true
				for index in range(start, end+1):
					var p: Vector3 = world.vec(points[index])
					if Geometry3D.get_closest_point_to_segment(p, a, b).distance_to(p) > .3:
						straight = false
						break
				b = a.lerp(b, 40.0/span)
				if straight and clear_span(world, a, b):
					chosen = [a, b, road.id]
				break
			if not chosen.is_empty() or examined >= 64:
				break
		if not chosen.is_empty() or examined >= 64:
			break
	var cases: Array = []
	if not chosen.is_empty():
		var a: Vector3 = chosen[0]
		var b: Vector3 = chosen[1]
		for reverse in [false, true]:
			var origin: Vector3 = b if reverse else a
			var end: Vector3 = a if reverse else b
			var travel := Vector3(end.x-origin.x, 0, end.z-origin.z).normalized()
			var start := origin.lerp(end, .1)+Vector3.UP*.9
			var car: CharacterBody3D = world.car
			car.position = start
			car.rotation.y = atan2(-travel.x, -travel.z)
			car.speed = 0
			car.velocity = Vector3.ZERO
			car.throttle_override = 0
			car.steering_override = 0
			car.hit_building = false
			car.hit_barrier = false
			var resets: int = car.reset_count
			for frame in range(60):
				await physics_frame
			var settled: bool = car.is_on_floor()
			var airborne := 0
			car.throttle_override = .3
			for frame in range(1800):
				if (car.position-start).dot(travel) >= 25:
					break
				await physics_frame
				if not car.is_on_floor():
					airborne += 1
			var distance: float = (car.position-start).dot(travel)
			var passed: bool = (settled and distance >= 25 and airborne == 0 and
				not car.hit_building and not car.hit_barrier and car.reset_count == resets)
			cases.append({"reverse": reverse, "driven_m": distance, "airborne_frames": airborne, "passed": passed})
			if not passed:
				failures.append("Mapped-road drive lost support, contacted an obstacle or failed its travel budget.")
	var receipt := {"kind": "MAP_GENERATOR_NATIVE_DRIVE", "passed": not chosen.is_empty() and failures.is_empty(),
		"status": "review_required" if chosen.is_empty() else "failed" if not failures.is_empty() else "passed",
		"reason": "No clear straight 40m mapped road span found within the bounded search." if chosen.is_empty() else "",
		"road_id": chosen[2] if not chosen.is_empty() else "", "cases": cases, "failures": failures,
		"support_mode": "mapped_road_deck" if world.map_data.has("ground_collision_faces") else "flat_ground_under_mapped_road",
		"coverage": "One straight mapped segment, both directions; not full-map or expansion-seam coverage."}
	var output := FileAccess.open(args[1], FileAccess.WRITE)
	if output == null:
		quit(1)
		return
	output.store_string(JSON.stringify(receipt, "  ")+"\n")
	print("GENERATOR_DRIVE: ", JSON.stringify(receipt))
	quit(0 if failures.is_empty() else 1)
