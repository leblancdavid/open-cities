extends SceneTree
## Run against the bundled SYNTHETIC_MAP_FIXTURE generated from GeoJSON.

var failures: Array[String] = []


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	check(world.map_data.provenance.kind == "SYNTHETIC_MAP_FIXTURE", "map fixture explicitly labeled")
	check(get_nodes_in_group("buildings").size() == 3, "three separate building colliders")
	check(world.map_data.roads.size() == 2, "two road centerlines imported")
	var overview: Camera3D = world.get_node("Overview")
	check(overview.projection == Camera3D.PROJECTION_ORTHOGONAL, "orthographic top-down map view")
	check((-overview.global_basis.z).dot(Vector3.DOWN) > 0.99, "top-down camera faces ground")
	var mesh: MeshInstance3D = world.imported.find_child("demo_building_concave_inferred_wall_0", true, false)
	check(mesh != null, "stable named map building mesh imported")
	if mesh:
		check(absf(mesh.get_aabb().size.x - 22.2639) < .02, "geographic footprint imports at meter scale")
		check(absf(mesh.get_aabb().size.y - 9) < .01, "building levels converted to inferred height")
	var car: CharacterBody3D = world.car
	car.automated = true
	car.position = Vector3(-45, .8, 0)
	car.rotation.y = -PI / 2
	var targets: Array[Vector3] = [Vector3(-7, .8, 0), Vector3(0, .8, -7), Vector3(0, .8, -45)]
	var target_index := 0
	for frame in range(2500):
		if target_index >= targets.size():
			break
		var offset: Vector3 = targets[target_index] - car.position
		offset.y = 0
		if offset.length() < 2:
			target_index += 1
			continue
		var error := wrapf(atan2(-offset.x, -offset.z) - car.rotation.y, -PI, PI)
		car.steering_override = clampf(-error * 2, -1, 1)
		car.throttle_override = .4
		await physics_frame
	check(target_index == targets.size(), "car drives and turns through mapped intersection")
	check(not car.hit_building, "intersection route avoids mapped footprints")
	check(absf(car.position.y - .45) < .15, "flat map ground supports car")
	# Into the L-shaped building's left face.
	car.position = Vector3(3, .8, 16)
	car.rotation.y = -PI / 2
	car.speed = 0
	car.velocity = Vector3.ZERO
	car.steering_override = 0
	car.throttle_override = 1
	car.hit_building = false
	for frame in range(240):
		await physics_frame
	check(car.hit_building and car.position.x < 10, "extruded footprint blocks car")
	# Convex-hull collision would incorrectly fill this building's concave recess.
	var query := PhysicsShapeQueryParameters3D.new()
	var shape := BoxShape3D.new()
	shape.size = Vector3.ONE
	query.shape = shape
	query.transform.origin = Vector3(28, .8, 28)
	var hits := world.get_world_3d().direct_space_state.intersect_shape(query)
	check(hits.is_empty(), "concave footprint recess is not filled by collision")
	car.reset_car()
	check(car.transform.is_equal_approx(car.spawn_transform), "reset returns to map-selected road spawn")
	print("GODOT_MAP_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
