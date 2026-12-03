extends SceneTree
## Actual importer, physics, car steering and collision integration check.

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
	var car: CharacterBody3D = world.car
	car.automated = true
	check(world.imported != null, "glTF imported as PackedScene")
	var facade: MeshInstance3D = world.imported.find_child("facade_a", true, false)
	check(facade != null, "named facade imported")
	if facade != null:
		var bounds := facade.get_aabb()
		check(absf(bounds.size.y - float(world.map_data.height_m)) < 0.01, "+Y height and meter scale preserved")
		check(bounds.size.x > 13 and bounds.size.x < 15, "fixture facade width is 14 meters")
		check(absf(bounds.size.z) < 0.15, "front facade lies along X at Z=0")
	# Drive around the observed corner using the same bicycle controls as WASD.
	car.position = Vector3(-6, 0.8, 14)
	car.rotation.y = 0
	car.speed = 0
	car.hit_building = false
	var targets: Array[Vector3] = [Vector3(-6, 0.8, -7), Vector3(14, 0.8, -7)]
	var target_index := 0
	for frame in range(2200):
		if target_index >= targets.size():
			break
		var offset: Vector3 = targets[target_index] - car.position
		offset.y = 0
		if offset.length() < 2.0:
			target_index += 1
			continue
		var desired_yaw := atan2(-offset.x, -offset.z)
		var error := wrapf(desired_yaw - car.rotation.y, -PI, PI)
		car.steering_override = clampf(-error * 2.0, -1.0, 1.0)
		car.throttle_override = 0.4
		await physics_frame
	check(target_index == targets.size(), "car drives and steers around corner")
	check(not car.hit_building, "around-corner route avoids building")
	check(absf(car.position.y - 0.45) < 0.15, "road supports car at expected height")
	# Hit the left facade head-on; it must not pass through the solid footprint.
	car.position = Vector3(-6, 0.8, 5)
	car.rotation.y = -PI / 2
	car.speed = 0
	car.velocity = Vector3.ZERO
	car.steering_override = 0
	car.throttle_override = 1
	car.hit_building = false
	for frame in range(240):
		await physics_frame
	check(car.hit_building, "building contact detected")
	check(car.position.x < -1.3 and car.position.x > -2.0, "building blocks car instead of tunneling")
	car.reset_car()
	check(car.transform.is_equal_approx(car.spawn_transform) and car.speed == 0, "reset restores spawn")
	print("GODOT_SMOKE: %d failures" % failures.size())
	quit(0 if failures.is_empty() else 1)
