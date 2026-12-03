extends CharacterBody3D
## Arcade bicycle steering, in meters/seconds. No physics dependency on generation.

const MAX_SPEED := 15.0
const WHEELBASE := 2.5
var speed := 0.0
var throttle_override := 0.0
var steering_override := 0.0
var automated := false
var spawn_transform := Transform3D.IDENTITY
var hit_building := false
var hit_barrier := false
var reset_count := 0
var last_reset_reason := ""


func _ready() -> void:
	name = "Car"
	floor_snap_length = 0.4
	var collision := CollisionShape3D.new()
	# A 12 cm lower chamfer avoids snagging a box nose on triangle seams
	# where an inferred approach slope meets a flat bridge deck.
	var shape := ConvexPolygonShape3D.new()
	var points := PackedVector3Array()
	for y in [-0.45, -0.33, 0.45]:
		var half_width := 0.72 if y == -0.45 else 0.825
		var half_length := 1.45 if y == -0.45 else 1.6
		for x in [-half_width, half_width]:
			for z in [-half_length, half_length]:
				points.append(Vector3(x, y, z))
	shape.points = points
	collision.shape = shape
	add_child(collision)
	add_box(Vector3(1.7, 0.55, 3.3), Vector3(0, 0, 0), Color("#df6c42"))
	add_box(Vector3(1.4, 0.5, 1.6), Vector3(0, 0.49, 0.2), Color("#354b57"))
	add_box(Vector3(1.5, 0.08, 1.5), Vector3(0, 0.77, 0.2), Color("#f4cc80"))
	for x in [-0.9, 0.9]:
		for z in [-1.05, 1.05]:
			var wheel := MeshInstance3D.new()
			var cylinder := CylinderMesh.new()
			cylinder.top_radius = 0.36
			cylinder.bottom_radius = 0.36
			cylinder.height = 0.22
			cylinder.radial_segments = 10
			wheel.mesh = cylinder
			wheel.rotation.z = PI / 2.0
			wheel.position = Vector3(x, -0.09, z)
			wheel.material_override = material(Color("#26313a"))
			add_child(wheel)
	spawn_transform = transform


func material(color: Color) -> StandardMaterial3D:
	var result := StandardMaterial3D.new()
	result.albedo_color = color
	result.roughness = 0.85
	return result


func add_box(size: Vector3, at: Vector3, color: Color) -> void:
	var instance := MeshInstance3D.new()
	var box := BoxMesh.new()
	box.size = size
	instance.mesh = box
	instance.position = at
	instance.material_override = material(color)
	add_child(instance)


func reset_car(reason: String = "manual") -> void:
	transform = spawn_transform
	velocity = Vector3.ZERO
	speed = 0.0
	hit_building = false
	hit_barrier = false
	reset_count += 1
	last_reset_reason = reason


func _physics_process(delta: float) -> void:
	if not automated and Input.is_action_just_pressed("reset"):
		reset_car()
	var throttle := throttle_override if automated else Input.get_axis("reverse", "accelerate")
	var steering := steering_override if automated else Input.get_axis("steer_left", "steer_right")
	if absf(throttle) > 0.01:
		speed = move_toward(speed, throttle * MAX_SPEED, delta * 6.0)
	else:
		speed = move_toward(speed, 0.0, delta * 3.5)
	speed = clampf(speed, -6.0, MAX_SPEED)
	rotate_y(-steering * speed / WHEELBASE * tan(0.52) * delta)
	var forward := -global_basis.z
	velocity.x = forward.x * speed
	velocity.z = forward.z * speed
	if is_on_floor():
		velocity.y = -0.5
	else:
		velocity.y -= 22.0 * delta
	move_and_slide()
	for i in get_slide_collision_count():
		var collision := get_slide_collision(i)
		if collision.get_collider().is_in_group("buildings"):
			hit_building = true
			speed *= 0.8
		if collision.get_collider().is_in_group("barriers"):
			hit_barrier = true
			speed *= 0.8
	if global_position.y < -10:
		reset_car("fall")
