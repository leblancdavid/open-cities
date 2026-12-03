extends SceneTree
## Data-driven physics/import check for the selected real Reno OSM snapshot.
## Finds a clear 20 m road segment and an accessible building wall to test.

var failures: Array[String] = []
var world: Node3D
var car: CharacterBody3D


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func _initialize() -> void:
	call_deferred("run")


func clear_at(point: Vector3, yaw: float) -> bool:
	var query := PhysicsShapeQueryParameters3D.new()
	var box := BoxShape3D.new()
	box.size = Vector3(1.8, 1, 3.5)
	query.shape = box
	query.transform = Transform3D(Basis(Vector3.UP, yaw), point)
	query.exclude = [car.get_rid()]
	return world.get_world_3d().direct_space_state.intersect_shape(query).is_empty()


func run() -> void:
	world = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	car = world.car
	car.automated = true
	check(world.map_data.provenance.kind == "OSM_MAP_BLOCKOUT", "active scene uses real OSM data, not fixture or AI imagery")
	check(get_nodes_in_group("buildings").size() == world.map_data.buildings.size(), "all exported building colliders loaded")
	check(world.map_data.buildings.size() > 0 and world.map_data.roads.size() > 0, "real buildings and road sections present")
	var origin: Array = world.map_data.georeference.origin_lon_lat
	check(absf(origin[0] + 119.812979) < .000001 and absf(origin[1] - 39.525849) < .000001, "Reno user coordinate is the projection origin")
	var first: Dictionary = world.map_data.buildings[0]
	var mesh_name: String = str(first.id).replace("/", "_") + "_inferred_wall_0"
	var mesh: MeshInstance3D = world.imported.find_child(mesh_name, true, false)
	check(mesh != null, "stable real OSM building ID imported")
	if mesh:
		var a: Vector3 = world.vec(first.footprint[0])
		var b: Vector3 = world.vec(first.footprint[1])
		var bounds := mesh.get_aabb()
		check(absf(bounds.size.y - float(first.height_m)) < .01, "real building height imports at intended meter scale")
		check(absf(bounds.size.x - absf(b.x-a.x)) < .01 and absf(bounds.size.z - absf(b.z-a.z)) < .01, "projected east/south footprint dimensions preserved")
	var overview: Camera3D = world.get_node("Overview")
	check(overview.projection == Camera3D.PROJECTION_ORTHOGONAL and (-overview.global_basis.z).dot(Vector3.DOWN) > .99, "north-up top-down map camera")
	for frame in range(60):
		await physics_frame
	check(car.is_on_floor() and absf(car.position.y - .45) < .15, "generated road spawn is grounded")
	check(not car.hit_building, "generated spawn is clear of buildings")

	var road_case: Array = []
	for road: Dictionary in world.map_data.roads:
		var line: Array = road.centerline
		for i in range(line.size()-1):
			var a: Vector3 = world.vec(line[i])
			var end_index := i+1
			while end_index < line.size()-1 and a.distance_to(world.vec(line[end_index])) < 28:
				end_index += 1
			var b: Vector3 = world.vec(line[end_index])
			a.y += .8
			b.y += .8
			if a.distance_to(b) < 28:
				continue
			var direction := (b-a).normalized()
			var start := a + direction * 3
			var yaw := atan2(-direction.x, -direction.z)
			var clear := true
			for sample in range(12):
				if not clear_at(start + direction * sample * 2, yaw):
					clear = false
					break
			if clear:
				road_case = [start, direction, yaw, road.id]
				break
		if not road_case.is_empty():
			break
	check(not road_case.is_empty(), "found collision-clear 20 m mapped road test segment")
	if not road_case.is_empty():
		car.position = road_case[0]
		car.rotation.y = road_case[2]
		car.speed = 0
		car.velocity = Vector3.ZERO
		car.steering_override = 0
		car.throttle_override = .4
		car.hit_building = false
		for frame in range(500):
			if (car.position - road_case[0]).dot(road_case[1]) >= 20:
				break
			await physics_frame
		check((car.position - road_case[0]).dot(road_case[1]) >= 20, "car drives 20 m along real mapped road")
		check(not car.hit_building and car.is_on_floor(), "mapped road drive stays grounded and collision-free")
		print("ROAD_TEST_ID: ", road_case[3])

	var wall_case: Array = []
	for building: Dictionary in world.map_data.buildings:
		var ring: Array = building.footprint
		for i in range(ring.size()):
			var a: Vector3 = world.vec(ring[i])
			var b: Vector3 = world.vec(ring[(i+1) % ring.size()])
			if a.distance_to(b) < 8:
				continue
			var edge := (b-a).normalized()
			var outward := Vector3(edge.z, 0, -edge.x)
			var start := (a+b)/2 + outward * 6
			start.y = .8
			var direction := -outward
			var yaw := atan2(-direction.x, -direction.z)
			if clear_at(start, yaw):
				wall_case = [start, direction, yaw, building.id]
				break
		if not wall_case.is_empty():
			break
	check(not wall_case.is_empty(), "found accessible real building wall for collision check")
	if not wall_case.is_empty():
		car.position = wall_case[0]
		car.rotation.y = wall_case[2]
		car.speed = 0
		car.velocity = Vector3.ZERO
		car.steering_override = 0
		car.throttle_override = 1
		car.hit_building = false
		for frame in range(240):
			await physics_frame
		check(car.hit_building, "real extruded building collides with car")
		check((car.position-wall_case[0]).dot(wall_case[1]) < 5.5, "car cannot pass through real building wall")
		print("BUILDING_TEST_ID: ", wall_case[3])
	car.reset_car()
	check(car.transform.is_equal_approx(car.spawn_transform), "reset restores real map road spawn")
	print("GODOT_LAYOUT_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
