extends SceneTree
## Verify actual road and overhead collision, then drive each covered segment.

const Drive = preload("res://tests/godot_generator_drive.gd")


func _initialize() -> void:
	call_deferred("run")


func collision_checks(world: Node3D, passage: Dictionary) -> bool:
	var space := world.get_world_3d().direct_space_state
	var underside: Vector3 = world.vec(passage.span_probe)
	var ceiling := PhysicsRayQueryParameters3D.create(underside-Vector3.UP, underside+Vector3.UP)
	ceiling.exclude = [world.car.get_rid()]
	var hit := space.intersect_ray(ceiling)
	if hit.is_empty() or not hit.collider.is_in_group("overhead_structures") or \
			hit.collider.get_meta("source_feature_id") != passage.source_feature_id:
		return false
	var samples: Array = passage.drive_samples
	for i in range(1, samples.size()-1):
		var point: Vector3 = world.vec(samples[i])
		var travel: Vector3 = world.vec(samples[i+1])-world.vec(samples[i-1])
		travel.y = 0
		var side := Vector3(-travel.z, 0, travel.x).normalized()
		for fraction in [-.45, 0.0, .45]:
			var probe := point+side*float(passage.road_width_m)*float(fraction)
			var ray := PhysicsRayQueryParameters3D.create(probe+Vector3.UP*3, probe-Vector3.UP*3)
			ray.exclude = [world.car.get_rid()]
			hit = space.intersect_ray(ray)
			if hit.is_empty() or absf(hit.position.y-point.y) > .95:
				return false
			var group := "roads" if world.map_data.has("road_collision_faces") else "ground"
			if not hit.collider.is_in_group(group):
				print("Missing road support at ", probe, " (", hit.collider.name, ")")
				return false
			var volume := PhysicsShapeQueryParameters3D.new()
			var clearance := BoxShape3D.new()
			clearance.size = Vector3(.20, 4.33, .20)
			volume.shape = clearance
			volume.transform.origin = hit.position+Vector3.UP*2.23
			volume.exclude = [world.car.get_rid()]
			if not space.intersect_shape(volume).is_empty():
				return false
	return true


func drive(world: Node3D, passage: Dictionary) -> bool:
	var track := Drive.CurveTrack.new(passage.drive_samples, false)
	var car: CharacterBody3D = world.car
	var forward := (track.points[1]-track.points[0]).normalized()
	car.position = world.vec(passage.drive_samples[0])+Vector3.UP*.85
	car.rotation.y = atan2(-forward.x, -forward.y)
	car.velocity = Vector3.ZERO
	car.speed = 0
	car.throttle_override = 0
	car.steering_override = 0
	car.hit_building = false
	car.hit_barrier = false
	var resets: int = car.reset_count
	for frame in range(60):
		await physics_frame
	if not car.is_on_floor():
		return false
	car.throttle_override = .24
	var end := track.points[-1]
	var end_tangent := (end-track.points[-2]).normalized()
	for frame in range(1200):
		var current := Vector2(car.position.x, car.position.z)
		var nearest := track.closest(current)
		if (current-end).dot(end_tangent) >= 0 and nearest.x >= track.offsets[-1]-.02:
			print("PASSAGE_DRIVEN: ", passage.source_feature_id, " ", track.offsets[-1], " m")
			return true
		var aim := track.aim(nearest.x+3)-current
		forward = Vector2(-car.global_basis.z.x, -car.global_basis.z.z)
		car.steering_override = clampf(5*sin(forward.angle_to(aim))/maxf(aim.length(), .1)/tan(.52), -1, 1)
		await physics_frame
		if not car.is_on_floor() or car.hit_building or car.hit_barrier or car.reset_count != resets or nearest.y > .8:
			print("Passage drive lost support or hit an obstacle at ", car.position)
			return false
	return false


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
	if world.car == null or world.map_data.get("building_passages", []).is_empty():
		quit(1)
		return
	world.car.automated = true
	for passage: Dictionary in world.map_data.building_passages:
		if not collision_checks(world, passage) or not await drive(world, passage):
			push_error("Native building passage check failed: "+str(passage.source_feature_id))
			quit(1)
			return
	quit()
