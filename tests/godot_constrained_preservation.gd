extends SceneTree
## Whole-car support and bidirectional inherited bridge drive, no generation.

const MAX_BRIDGES := 16
var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func ray_hit(world: Node3D, point: Vector3) -> Dictionary:
	var ray := PhysicsRayQueryParameters3D.create(point+Vector3.UP*4, point-Vector3.UP*4)
	ray.exclude = [world.car.get_rid()]
	return world.get_world_3d().direct_space_state.intersect_ray(ray)


func road_hit(world: Node3D, point: Vector3) -> Dictionary:
	var hit := ray_hit(world, point)
	if hit.is_empty() or not hit.collider.is_in_group("roads"):
		return {}
	return hit


func probe_support(world: Node3D, road: Dictionary, a: Vector3, b: Vector3, travel: Vector3, length: float) -> Dictionary:
	var side := Vector3(-travel.z, 0, travel.x)
	var issues: Array[String] = []
	if not (length >= 5 and length <= 80):
		issues.append("Bridge length outside 5–80 m.")
	if not (float(road.width_m) >= 4):
		issues.append("Bridge width below 4 m.")
	for vertex: Array in road.centerline:
		if Geometry3D.get_closest_point_to_segment(world.vec(vertex), a, b).distance_to(world.vec(vertex)) > .1:
			issues.append("Centerline deviates from the straight test route by more than 0.1 m.")
			break
	var misses: Array[Dictionary] = []
	var rays := 0
	var max_error := 0.0
	for index in range(41):
		var point := a.lerp(b, float(index)/40)+travel*(-3+6.0*index/40)
		for along in [-1.7, 0.0, 1.7]:
			for across in [-.9, 0.0, .9]:
				var sample: Vector3 = point+travel*along+side*across
				var hit := ray_hit(world, sample)
				rays += 1
				var reason := "no_hit"
				if not hit.is_empty():
					reason = "not_road"
					if hit.collider.is_in_group("roads"):
						var error := absf(hit.position.y-point.y)
						max_error = maxf(max_error, error)
						if error <= .9:
							continue
						reason = "height"
				misses.append({"index": index, "along_m": along, "across_m": across,
					"position": [sample.x, sample.y, sample.z], "reason": reason,
					"collider": null if hit.is_empty() else str(hit.collider.name),
					"hit_y": null if hit.is_empty() else hit.position.y})
	return {"bridge_id": road.id, "shape_issues": issues, "ray_count": rays,
		"maximum_height_error_m": max_error, "misses": misses}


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
	world.car.automated = true
	var bridges: Array = []
	for road: Dictionary in world.map_data.roads:
		if road.get("is_bridge", false):
			bridges.append(road)
	bridges.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a.id) < str(b.id))
	if bridges.is_empty() or bridges.size() > MAX_BRIDGES:
		failures.append("Bridge gate requires 1..16 explicitly retained bridges; review larger batches.")
	var support: Array[Dictionary] = []
	var deferred: Array[String] = []
	var cases: Array = []
	for road: Dictionary in bridges:
		if support.size() >= MAX_BRIDGES:
			deferred.append(road.id)
			continue
		var a: Vector3 = world.vec(road.centerline[0])
		var b: Vector3 = world.vec(road.centerline[-1])
		var travel := Vector3(b.x-a.x, 0, b.z-a.z).normalized()
		var length := Vector2(b.x-a.x, b.z-a.z).length()
		var side := Vector3(-travel.z, 0, travel.x)
		var probes := probe_support(world, road, a, b, travel, length)
		support.append(probes)
		if not probes.shape_issues.is_empty() or not probes.misses.is_empty():
			failures.append("Unsupported bridge/approach car envelope: "+str(road.id))
			continue
		for reverse in [false, true]:
			var direction := -travel if reverse else travel
			var origin := (b if reverse else a)-direction*3
			var hit := road_hit(world, origin)
			if hit.is_empty():
				failures.append("Missing bridge drive start support: "+str(road.id))
				continue
			var car: CharacterBody3D = world.car
			car.position = hit.position+Vector3.UP*.9
			car.rotation.y = atan2(-direction.x, -direction.z)
			car.speed = 0
			car.velocity = Vector3.ZERO
			car.throttle_override = 0
			car.steering_override = 0
			car.hit_building = false
			car.hit_barrier = false
			var resets: int = car.reset_count
			for frame in range(60):
				await physics_frame
			var airborne := 0
			var off_road := 0
			var lateral := 0.0
			var progress := 0.0
			car.throttle_override = .3
			for frame in range(900):
				await physics_frame
				var delta := car.position-origin
				progress = delta.dot(direction)
				lateral = maxf(lateral, absf(delta.dot(side)))
				if not car.is_on_floor():
					airborne += 1
				if road_hit(world, car.position).is_empty():
					off_road += 1
				if progress >= length+6 or car.hit_building or car.hit_barrier or car.reset_count != resets:
					break
			car.throttle_override = 0
			var passed: bool = (progress >= length+6 and airborne == 0 and off_road == 0 and
				lateral <= .5 and not car.hit_building and not car.hit_barrier and car.reset_count == resets)
			cases.append({"bridge_id": road.id, "reverse": reverse, "passed": passed,
				"driven_m": progress, "airborne_frames": airborne, "off_road_frames": off_road,
				"maximum_lateral_error_m": lateral, "contacts": car.hit_building or car.hit_barrier,
				"resets": car.reset_count-resets})
			if not passed:
				failures.append("Inherited bridge drive failed: "+str(road.id))
	var passed := failures.is_empty() and cases.size() == bridges.size()*2
	var report := {"kind": "INHERITED_CONSTRAINED_BRIDGE_DRIVE", "passed": passed,
		"bridge_count": bridges.size(), "support": support, "deferred_bridge_ids": deferred,
		"cases": cases, "failures": failures}
	if not passed:
		print("Bridge review required: inspect support, deferred IDs and drive cases in ", args[1])
	var file := FileAccess.open(args[1], FileAccess.WRITE)
	file.store_string(JSON.stringify(report, "\t")+"\n")
	file.close()
	world.queue_free()
	await process_frame
	quit(0 if passed else 1)
