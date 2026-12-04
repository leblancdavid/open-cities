extends SceneTree
## Actual bicycle controls; no teleporting, route-following rail or position writes
## during the full loop. Later water/barrier probes deliberately reposition car.

var failures: Array[String] = []
var world: Node3D
var car: CharacterBody3D


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func ray_at(point: Vector3, top: float = 10, bottom: float = -1) -> Dictionary:
	var query := PhysicsRayQueryParameters3D.create(
		Vector3(point.x, top, point.z), Vector3(point.x, bottom, point.z))
	query.exclude = [car.get_rid()]
	return world.get_world_3d().direct_space_state.intersect_ray(query)


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	world = load("res://game/main.tscn").instantiate()
	var arguments := OS.get_cmdline_user_args()
	if arguments.size() == 1:
		world.city_manifest_path = arguments[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	car = world.car
	if car == null or not world.map_data.has("reference_route"):
		push_error("This route regression needs a city with a river reference loop. Select the local Reno package.")
		quit(1)
		return
	car.automated = true
	check(world.map_data.has("water") and world.map_data.has("reference_route"), "river and generated reference loop loaded")
	check(world.map_data.bridge_assumptions.surveyed_elevations == false, "bridge elevations explicitly inferred")
	var route: Dictionary = world.map_data.reference_route
	var points: Array = route.points
	check(route.closed and route.bridge_ids.size() == 4, "closed route crosses both mapped bridges (four OSM sections)")
	var unsupported := 0
	for p: Array in points:
		var hit := ray_at(world.vec(p))
		if hit.is_empty() or not hit.collider.is_in_group("roads"):
			unsupported += 1
	check(unsupported == 0, "every reference route sample has road/deck collision")
	print("UNSUPPORTED_ROUTE_SAMPLES: ", unsupported)
	for frame in range(30):
		await physics_frame
	var start_resets: int = car.reset_count
	var cursor := 0
	var max_error := 0.0
	var airborne_frames := 0
	var offroad_frames := 0
	var bridge_ids := {}
	var travelled := 0.0
	var previous := car.position
	var steps := 0
	var completed := false
	var lookahead_steps := maxi(1, ceili(float(route.test_config.lookahead_m) / float(route.test_config.route_sample_spacing_m)))
	for frame in range(int(route.test_config.max_physics_steps)):
		steps += 1
		# Local monotone progress search cannot jump ahead to another loop leg.
		var closest := INF
		var nearest := cursor
		for index in range(maxi(0, cursor-1), mini(points.size()-1, cursor+9)):
			var a: Vector3 = world.vec(points[index])
			var b: Vector3 = world.vec(points[index+1])
			a.y = 0
			b.y = 0
			var position := Vector3(car.position.x, 0, car.position.z)
			var projected := Geometry3D.get_closest_point_to_segment(position, a, b)
			var distance := projected.distance_to(position)
			if distance < closest:
				closest = distance
				nearest = index
		cursor = maxi(cursor, nearest)
		max_error = maxf(max_error, closest)
		var target: Vector3 = world.vec(points[mini(cursor+lookahead_steps, points.size()-1)])
		var offset := target-car.position
		offset.y = 0
		var error := wrapf(atan2(-offset.x, -offset.z)-car.rotation.y, -PI, PI)
		var curvature := 2*sin(error)/maxf(offset.length(), 1)
		car.steering_override = clampf(-curvature*2.5/tan(.52), -1, 1)
		car.throttle_override = float(route.test_config.test_speed_mps)/15.0
		await physics_frame
		travelled += Vector2(car.position.x-previous.x, car.position.z-previous.z).length()
		previous = car.position
		if not car.is_on_floor():
			airborne_frames += 1
		var below := ray_at(car.position, car.position.y+.1, car.position.y-1.2)
		if below.is_empty() or not below.collider.is_in_group("roads"):
			offroad_frames += 1
		for road: Dictionary in world.map_data.roads:
			if not road.is_bridge or car.position.y < 1.7:
				continue
			var line: Array = road.centerline
			for i in range(line.size()-1):
				var a: Vector3 = world.vec(line[i])
				var b: Vector3 = world.vec(line[i+1])
				var position := Vector3(car.position.x, a.y, car.position.z)
				if Geometry3D.get_closest_point_to_segment(position, a, b).distance_to(position) < 2:
					bridge_ids[road.source_feature_id] = true
		if car.hit_building or car.hit_barrier or car.reset_count != start_resets:
			break
		if cursor >= points.size()-5 and car.position.distance_to(world.vec(points[0])+Vector3.UP*.45) < float(route.test_config.finish_tolerance_m):
			completed = true
			break
	check(completed and travelled > route.length_m*.95, "car completes entire reference loop using steering and throttle")
	check(not car.hit_building and not car.hit_barrier, "loop avoids buildings and bridge rails")
	check(car.reset_count == start_resets, "no reset/fall/river entry during loop")
	check(bridge_ids.size() == 4, "car physically traverses all four bridge sections")
	check(max_error <= float(route.test_config.max_lateral_error_m), "route tracking stays within configured lateral tolerance")
	check(airborne_frames == 0, "bridge approaches keep car grounded")
	check(offroad_frames == 0, "car remains over actual road/deck collision throughout loop")
	print("ROUTE_METRICS: distance=%.2f m, steps=%d, max_error=%.3f m, airborne=%d, offroad=%d, bridges=%d" % [
		travelled, steps, max_error, airborne_frames, offroad_frames, bridge_ids.size()])
	if not completed:
		print("ROUTE_STOP: cursor=", cursor, " position=", car.position, " velocity=", car.velocity, " speed=", car.speed)
		for i in car.get_slide_collision_count():
			var collision := car.get_slide_collision(i)
			print("CONTACT: ", collision.get_collider().name, " normal=", collision.get_normal())

	# Confirm land collision is absent in water away from all bridge/road decks.
	var water_probe := Vector3.ZERO
	var found_water := false
	for face: Array in world.map_data.water.triangles:
		var center: Vector3 = (world.vec(face[0])+world.vec(face[1])+world.vec(face[2]))/3
		var clear := true
		for offset in [Vector3.ZERO, Vector3(3, 0, 0), Vector3(-3, 0, 0), Vector3(0, 0, 3), Vector3(0, 0, -3)]:
			if not ray_at(center+offset).is_empty():
				clear = false
		if clear:
			water_probe = center
			found_water = true
			break
	check(found_water, "unbridged river has no invisible ground collision")
	car.throttle_override = 0
	car.steering_override = 0
	if found_water:
		car.position = Vector3(water_probe.x, .8, water_probe.z)
		car.velocity = Vector3.ZERO
		car.speed = 0
		var resets: int = car.reset_count
		for frame in range(120):
			await physics_frame
			if car.reset_count > resets:
				break
		check(car.reset_count > resets and car.last_reset_reason == "river", "falling into river resets car")

	var bridge: Dictionary = {}
	for road: Dictionary in world.map_data.roads:
		if road.source_feature_id == "osm/way/306732652":
			bridge = road
			break
	check(not bridge.is_empty(), "Virginia bridge available for barrier impact test")
	if not bridge.is_empty():
		var line: Array = bridge.centerline
		var index: int = line.size()/2
		var a: Vector3 = world.vec(line[index])
		var b: Vector3 = world.vec(line[index+1])
		var tangent := (b-a).normalized()
		var outward := Vector3(-tangent.z, 0, tangent.x)
		car.position = a+Vector3.UP*.8
		car.rotation.y = atan2(-outward.x, -outward.z)
		car.velocity = Vector3.ZERO
		car.speed = 0
		car.hit_barrier = false
		car.throttle_override = .3
		var resets: int = car.reset_count
		for frame in range(180):
			await physics_frame
		check(car.hit_barrier and car.reset_count == resets, "bridge rail blocks deliberate drive toward river")
	car.reset_car()
	check(car.transform.is_equal_approx(car.spawn_transform), "reset restores reference loop start")
	var record := {
		"kind": "REAL_OSM_REFERENCE_LOOP_GODOT_PHYSICS",
		"godot": Engine.get_version_info().string,
		"timestamp_utc": Time.get_datetime_string_from_system(true),
		"physics_ticks_per_second": Engine.physics_ticks_per_second,
		"time_scale": Engine.time_scale,
		"map_sha256": FileAccess.get_sha256(world.map_path),
		"mesh_sha256": FileAccess.get_sha256(world.mesh_path),
		"car_script_sha256": FileAccess.get_sha256("res://game/car.gd"),
		"world_script_sha256": FileAccess.get_sha256("res://game/world.gd"),
		"test_script_sha256": FileAccess.get_sha256("res://tests/godot_route_smoke.gd"),
		"route_length_m": route.length_m, "travelled_m": travelled,
		"physics_steps": steps, "completed": completed,
		"max_lateral_error_m": max_error, "airborne_frames": airborne_frames,
		"offroad_frames": offroad_frames, "bridge_sections_traversed": bridge_ids.keys(),
		"failures": failures, "model_inference_used": false,
		"elevations_surveyed": false
	}
	var result_directory: String = world.city_manifest_path.get_base_dir() + "/verification"
	DirAccess.make_dir_recursive_absolute(result_directory)
	var file := FileAccess.open(result_directory + "/route_smoke_result.json", FileAccess.WRITE)
	file.store_string(JSON.stringify(record, "  ")+"\n")
	print("GODOT_ROUTE_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
