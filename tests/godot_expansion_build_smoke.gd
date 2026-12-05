extends SceneTree
## Explicit synthetic parent + expanded package; no local selection or network.

var failures: Array[String] = []


func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
	print(("PASS " if ok else "FAIL ") + message)


func _initialize() -> void:
	call_deferred("run")


func mesh_signatures(world: Node3D) -> Dictionary:
	var result := {}
	for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
		var surfaces := []
		for index in range(mesh.mesh.get_surface_count()):
			var arrays: Array = mesh.mesh.surface_get_arrays(index)
			surfaces.append([hash(arrays[Mesh.ARRAY_VERTEX]), hash(arrays[Mesh.ARRAY_NORMAL]),
				hash(arrays[Mesh.ARRAY_INDEX])])
		result[str(mesh.name)] = [mesh.transform, mesh.get_aabb(), surfaces]
	return result


func horizontal(a: Vector3, b: Vector3) -> float:
	return Vector2(a.x-b.x, a.z-b.z).length()


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3:
		push_error("Pass parent city.json, expanded city.json and a new receipt path.")
		quit(1)
		return
	var original: Node3D = load("res://game/main.tscn").instantiate()
	original.city_manifest_path = args[0]
	root.add_child(original)
	await physics_frame
	await physics_frame
	if original.car == null:
		quit(1)
		return
	original.car.automated = true
	var prior: Dictionary = original.map_data.duplicate(true)
	var before := mesh_signatures(original)
	original.queue_free()
	await process_frame
	await physics_frame
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[1]
	root.add_child(world)
	await physics_frame
	await physics_frame
	if world.car == null:
		quit(1)
		return
	world.car.automated = true
	var after := mesh_signatures(world)
	for name: String in before:
		check(after.has(name) and after[name] == before[name], "inherited imported mesh unchanged: "+name)
	for key: String in ["buildings", "roads", "ground_collision_faces", "road_collision_faces", "traffic_controls"]:
		check(world.map_data[key].slice(0, prior[key].size()) == prior[key], "inherited data/collision prefix unchanged: "+key)
	check(world.map_data.spawn == prior.spawn and world.map_data.spawn_yaw == prior.spawn_yaw, "spawn preserved")
	check(world.map_data.buildings.size() > prior.buildings.size(), "new mapped blockout building loaded")
	check(after.size() > before.size(), "additional base geometry imported")
	var building: Dictionary = world.map_data.buildings[prior.buildings.size()]
	var tri: Array = building.collision_triangles[0]
	var center := Vector3.ZERO
	for index: int in tri:
		center += world.vec(building.footprint[index])/3.0
	var roof_query := PhysicsRayQueryParameters3D.create(
		center+Vector3.UP*(float(building.height_m)+3), center-Vector3.UP*3)
	roof_query.exclude = [world.car.get_rid()]
	var roof_hit := world.get_world_3d().direct_space_state.intersect_ray(roof_query)
	check(not roof_hit.is_empty() and roof_hit.collider.is_in_group("buildings"), "new building has native collision")
	var identifier := RegEx.new()
	identifier.compile("[^A-Za-z0-9_]")
	var wall_name: String = identifier.sub(str(building.id), "_", true)+"_inferred_wall_0"
	var grounded_wall := false
	for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
		if str(mesh.name).ends_with(wall_name):
			var wall_bounds := mesh.get_aabb()
			grounded_wall = (absf(wall_bounds.position.y-float(building.support.base_y)) < .001
				and absf(wall_bounds.size.y-float(building.height_m)) < .001)
	check(grounded_wall, "imported wall meets foundation floor and retains full height")
	world.set_replacement_enabled(false)
	var visible_added := 0
	for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
		if str(mesh.name).begins_with("expansion_") and mesh.is_visible_in_tree():
			visible_added += 1
	check(visible_added > 0 and world.detail_layers.is_empty(), "F6 original comparison retains expanded base geography")
	world.set_replacement_enabled(true)

	# Find a long straight mapped continuation connected to an inherited endpoint.
	var best: Array = []
	var longest := 0.0
	for index in range(prior.roads.size(), world.map_data.roads.size()):
		var row: Dictionary = world.map_data.roads[index]
		var points: Array = row.centerline
		var a: Vector3 = world.vec(points[0])
		var b: Vector3 = world.vec(points[-1])
		var length := horizontal(a, b)
		if length < 35 or length <= longest:
			continue
		for anchor: Vector3 in [a, b]:
			var far: Vector3 = b if anchor == a else a
			var travel := Vector3(far.x-anchor.x, 0, far.z-anchor.z).normalized()
			var straight := true
			for point: Array in points:
				if Geometry3D.get_closest_point_to_segment(world.vec(point), a, b).distance_to(world.vec(point)) > .1:
					straight = false
			if not straight:
				continue
			for old: Dictionary in prior.roads:
				for endpoint: Array in [old.centerline[0], old.centerline[-1]]:
					if horizontal(anchor, world.vec(endpoint)) < .05:
						best = [anchor, travel]
						longest = length
	check(not best.is_empty(), "found mapped continuation across inherited boundary")
	var distance := 0.0
	var airborne := 0
	if not best.is_empty():
		var anchor: Vector3 = best[0]
		var travel: Vector3 = best[1]
		var start := anchor-travel*12
		var query := PhysicsRayQueryParameters3D.create(start+Vector3.UP*30, start-Vector3.UP*30)
		query.exclude = [world.car.get_rid()]
		var hit := world.get_world_3d().direct_space_state.intersect_ray(query)
		check(not hit.is_empty() and hit.collider.is_in_group("roads"), "inherited approach has road support")
		if not hit.is_empty():
			var car: CharacterBody3D = world.car
			car.position = hit.position+Vector3.UP*.9
			car.rotation.y = atan2(-travel.x, -travel.z)
			car.speed = 0
			car.velocity = Vector3.ZERO
			car.throttle_override = 0
			car.steering_override = 0
			for frame in range(60):
				await physics_frame
			check(car.is_on_floor(), "approach settles onto inherited collision")
			var resets: int = car.reset_count
			car.throttle_override = .3
			for frame in range(1800):
				distance = (car.position-start).dot(travel)
				if distance >= 37:
					break
				await physics_frame
				if not car.is_on_floor():
					airborne += 1
			check(distance >= 37, "drives from inherited road through continuation and terrain seam")
			check(airborne == 0 and not car.hit_building and not car.hit_barrier and car.reset_count == resets,
				"seam drive stays grounded without contacts/resets")
	var receipt := {"kind": "BLOCKOUT_EXPANSION_NATIVE_SMOKE", "passed": failures.is_empty(),
		"failures": failures, "driven_m": distance, "airborne_frames": airborne,
		"inherited_meshes": before.size(), "expanded_meshes": after.size()}
	var output := FileAccess.open(args[2], FileAccess.WRITE)
	if output == null:
		check(false, "native receipt output is writable")
	else:
		output.store_string(JSON.stringify(receipt, "  ")+"\n")
	print("EXPANSION_BUILD_SMOKE: ", JSON.stringify(receipt))
	quit(0 if failures.is_empty() else 1)
