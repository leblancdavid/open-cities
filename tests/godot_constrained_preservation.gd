extends SceneTree
## Whole-car support and bidirectional inherited bridge drive, no generation.

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func road_hit(world: Node3D, point: Vector3) -> Dictionary:
	var ray := PhysicsRayQueryParameters3D.create(point+Vector3.UP*4, point-Vector3.UP*4)
	ray.exclude = [world.car.get_rid()]
	var hit := world.get_world_3d().direct_space_state.intersect_ray(ray)
	if hit.is_empty() or not hit.collider.is_in_group("roads"):
		return {}
	return hit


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
	if bridges.is_empty() or bridges.size() > 16:
		failures.append("Bridge gate requires 1..16 explicitly retained bridges; review larger batches.")
	var cases: Array = []
	for road: Dictionary in bridges.slice(0, 16):
		var a: Vector3 = world.vec(road.centerline[0])
		var b: Vector3 = world.vec(road.centerline[-1])
		var travel := Vector3(b.x-a.x, 0, b.z-a.z).normalized()
		var length := Vector2(b.x-a.x, b.z-a.z).length()
		var side := Vector3(-travel.z, 0, travel.x)
		var supported := length >= 5 and length <= 80 and float(road.width_m) >= 4
		for point: Array in road.centerline:
			if Geometry3D.get_closest_point_to_segment(world.vec(point), a, b).distance_to(world.vec(point)) > .1:
				supported = false
		for index in range(41):
			var point := a.lerp(b, float(index)/40)+travel*(-3+6.0*index/40)
			for along in [-1.7, 0.0, 1.7]:
				for across in [-.9, 0.0, .9]:
					var hit := road_hit(world, point+travel*along+side*across)
					if hit.is_empty() or absf(hit.position.y-point.y) > .9:
						supported = false
		if not supported:
			failures.append("Unsupported bridge/approach car envelope: "+str(road.id))
			continue
		for reverse in [false, true]:
			var direction := -travel if reverse else travel
			var origin := (b if reverse else a)-direction*3
			var hit := road_hit(world, origin)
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
		"bridge_count": bridges.size(), "cases": cases, "failures": failures}
	var file := FileAccess.open(args[1], FileAccess.WRITE)
	file.store_string(JSON.stringify(report, "\t")+"\n")
	file.close()
	world.queue_free()
	await process_frame
	quit(0 if passed else 1)
