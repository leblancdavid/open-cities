extends SceneTree
## Small synthetic-demo drive check; no real city, imagery, Python or network.


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	if world.car == null:
		quit(1)
		return
	var car: CharacterBody3D = world.car
	car.automated = true
	var start: Vector3 = car.position
	var resets: int = car.reset_count
	car.throttle_override = 0.3
	car.steering_override = 0
	for frame in range(240):
		await physics_frame
	var distance := start.distance_to(car.position)
	var passed: bool = distance > 8 and car.is_on_floor() and not car.hit_building and car.reset_count == resets
	print("CITY_DEMO_DRIVE: ", JSON.stringify({"passed": passed, "driven_m": distance,
		"grounded": car.is_on_floor(), "contact": car.hit_building, "city": world.city_manifest.id}))
	quit(0 if passed else 1)
