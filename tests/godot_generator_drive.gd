extends SceneTree
## Bounded mapped-road/seam smoke, not full route coverage or legal access.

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


func mapped_span(world: Node3D) -> Array:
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
	return chosen


func road_hit(world: Node3D, point: Vector3) -> Dictionary:
	var ray := PhysicsRayQueryParameters3D.create(point+Vector3.UP*3, point-Vector3.UP*3)
	ray.exclude = [world.car.get_rid()]
	var hit := world.get_world_3d().direct_space_state.intersect_ray(ray)
	if hit.is_empty() or not hit.collider.is_in_group("roads"):
		return {}
	return hit


func clear_seam(world: Node3D, route: Dictionary) -> bool:
	var a: Vector3 = world.vec(route.start)
	var b: Vector3 = world.vec(route.end)
	var travel := Vector3(b.x-a.x, 0, b.z-a.z).normalized()
	var side := Vector3(-travel.z, 0, travel.x)
	var space := world.get_world_3d().direct_space_state
	var samples: Array = route.samples
	if samples.size() < 2 or samples.size() > 81:
		return false
	for sample: Array in samples:
		var point: Vector3 = world.vec(sample)
		var hit := road_hit(world, point)
		if hit.is_empty() or absf(hit.position.y-point.y) > .4:
			return false
		# Whole-car support, not just a clear center ray.
		for along in [-1.7, 0.0, 1.7]:
			for across in [-.9, 0.0, .9]:
				var support := road_hit(world, point+travel*along+side*across)
				if support.is_empty() or absf(support.position.y-point.y) > .9:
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
	if args.size() not in [2, 3]:
		quit(1)
		return
	var seam_mode := args.size() == 3
	var plan: Dictionary = {}
	if seam_mode:
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[2]))
		if not parsed is Dictionary or parsed.get("kind") != "MAP_GENERATOR_SEAM_ROUTES":
			quit(1)
			return
		plan = parsed
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	if world.car == null:
		quit(1)
		return
	world.car.automated = true
	var chosen: Array = []
	var examined := 0
	if seam_mode:
		for route: Dictionary in plan.get("candidates", []):
			examined += 1
			if clear_seam(world, route):
				chosen = [world.vec(route.start), world.vec(route.end), route.source_feature_id, route]
				break
			if examined >= 64:
				break
	else:
		chosen = mapped_span(world)
	var cases: Array = []
	if not chosen.is_empty():
		var a: Vector3 = chosen[0]
		var b: Vector3 = chosen[1]
		for reverse in [false, true]:
			var origin: Vector3 = b if reverse else a
			var end: Vector3 = a if reverse else b
			var travel := Vector3(end.x-origin.x, 0, end.z-origin.z).normalized()
			var start := (origin if seam_mode else origin.lerp(end, .1))+Vector3.UP*.9
			var target_distance: float = float(chosen[3].length_m) if seam_mode else 25.0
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
			var off_road := 0
			var lateral := 0.0
			var road_join_crossed := false
			var terrain_seam_crossed := false
			var previous := car.position
			car.throttle_override = .3
			for frame in range(1800):
				if (car.position-start).dot(travel) >= target_distance:
					break
				await physics_frame
				if not car.is_on_floor():
					airborne += 1
				if seam_mode:
					if road_hit(world, car.position).is_empty():
						off_road += 1
					var delta := car.position-start
					lateral = maxf(lateral, (delta-travel*delta.dot(travel)-Vector3.UP*delta.y).length())
					var join: Vector3 = world.vec(chosen[3].road_join)
					var seam: Vector3 = world.vec(chosen[3].terrain_seam)
					road_join_crossed = road_join_crossed or (
						(previous-join).dot(travel) < 0 and (car.position-join).dot(travel) >= 0)
					terrain_seam_crossed = terrain_seam_crossed or (
						(previous-seam).dot(travel) < 0 and (car.position-seam).dot(travel) >= 0)
					previous = car.position
			var distance: float = (car.position-start).dot(travel)
			var passed: bool = (settled and distance >= target_distance and airborne == 0 and
				not car.hit_building and not car.hit_barrier and car.reset_count == resets)
			if seam_mode:
				passed = passed and off_road == 0 and lateral <= .75 and road_join_crossed and terrain_seam_crossed
			cases.append({"reverse": reverse, "driven_m": distance, "airborne_frames": airborne, "passed": passed,
				"off_road_frames": off_road, "maximum_lateral_error_m": lateral,
				"road_join_crossed": road_join_crossed, "terrain_seam_crossed": terrain_seam_crossed,
				"contacts": car.hit_building or car.hit_barrier, "resets": car.reset_count-resets})
			if not passed:
				failures.append("Mapped-road drive lost support, contacted an obstacle or failed its travel budget.")
	var receipt := {"kind": "MAP_GENERATOR_NATIVE_DRIVE", "passed": not chosen.is_empty() and failures.is_empty(),
		"status": "review_required" if chosen.is_empty() else "failed" if not failures.is_empty() else "passed",
		"reason": ("No supported mapped seam route within the bounded search; review required." if seam_mode
			else "No clear straight 40m mapped road span found within the bounded search.") if chosen.is_empty() else "",
		"road_id": chosen[2] if not chosen.is_empty() else "", "cases": cases, "failures": failures,
		"support_mode": "mapped_road_deck" if world.map_data.has("ground_collision_faces") else "flat_ground_under_mapped_road",
		"route_id": chosen[3].id if seam_mode and not chosen.is_empty() else "",
		"examined_seam_routes": examined,
		"coverage": plan.get("coverage", "") if seam_mode else "One straight mapped segment, both directions; not full-map or expansion-seam coverage."}
	var output := FileAccess.open(args[1], FileAccess.WRITE)
	if output == null:
		quit(1)
		return
	output.store_string(JSON.stringify(receipt, "  ")+"\n")
	print("GENERATOR_DRIVE: ", JSON.stringify(receipt))
	quit(0 if failures.is_empty() else 1)
