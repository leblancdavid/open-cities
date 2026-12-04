extends SceneTree
## Explicit refined candidate: collision agreement and off-road driving.

var failures: Array[String] = []


func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
	print(("PASS " if ok else "FAIL ") + message)


func _initialize() -> void:
	call_deferred("run")


func hit_at(space: PhysicsDirectSpaceState3D, car: CharacterBody3D, point: Vector3) -> Dictionary:
	var query := PhysicsRayQueryParameters3D.create(point+Vector3.UP*20, point-Vector3.UP*20)
	query.exclude = [car.get_rid()]
	return space.intersect_ray(query)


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
	check(world.map_data.terrain.rendering.grid_spacing_m == 4, "fine 4m terrain support loaded")
	var space := world.get_world_3d().direct_space_state
	var faces: Array = world.map_data.ground_collision_faces
	var checked := 0
	var mismatch := 0
	var samples: Array[Vector3] = []
	for i in range(0, faces.size(), maxi(1, faces.size()/500)):
		var face: Array = faces[i]
		var center: Vector3 = (world.vec(face[0])+world.vec(face[1])+world.vec(face[2]))/3
		var hit := hit_at(space, car, center)
		if hit.is_empty() or not hit.collider.is_in_group("ground"):
			continue
		checked += 1
		if absf(hit.position.y-center.y) > 0.02:
			mismatch += 1
		samples.append(center)
	check(checked > 50 and mismatch == 0, "refined triangle heights agree with native terrain collision")
	var start := Vector3.ZERO
	var found := false
	for center in samples:
		var clear := true
		for i in range(19):
			var p: Vector3 = center+Vector3.RIGHT*i*2
			var hit := hit_at(space, car, p)
			if hit.is_empty() or not hit.collider.is_in_group("ground"):
				clear = false
				break
			var query := PhysicsShapeQueryParameters3D.new()
			var shape := BoxShape3D.new()
			shape.size = Vector3(3.4, 0.8, 1.8)
			query.shape = shape
			query.transform.origin = hit.position+Vector3.UP*0.9
			query.exclude = [car.get_rid()]
			if not space.intersect_shape(query).is_empty():
				clear = false
				break
		if clear:
			start = center+Vector3.UP*0.9
			found = true
			break
	check(found, "found open refined terrain for a 25m drive")
	if found:
		car.position = start
		car.rotation.y = -PI/2
		car.velocity = Vector3.ZERO
		car.speed = 0
		car.throttle_override = 0
		car.steering_override = 0
		for frame in range(60):
			await physics_frame
		check(car.is_on_floor(), "car settles on refined ground")
		var resets: int = car.reset_count
		car.throttle_override = 0.3
		for frame in range(800):
			if car.position.x-start.x > 25:
				break
			await physics_frame
		check(car.position.x-start.x > 25, "car drives 25m on refined terrain geometry")
		check(car.is_on_floor() and car.reset_count == resets and not car.hit_building
			and not car.hit_barrier, "refined ground drive stays grounded without collision/reset")
	print("TERRAIN_SURFACE_SMOKE: %d failures; collision samples=%d" % [failures.size(), checked])
	quit(0 if failures.is_empty() else 1)
