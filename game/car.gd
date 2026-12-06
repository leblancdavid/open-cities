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
var fall_reset_y := -10.0
var visual: Node3D
const CarVisual = preload("res://game/car_visual.gd")


func _ready() -> void:
	name = "Car"
	floor_snap_length = 0.4
	floor_constant_speed = true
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
	visual = Node3D.new()
	visual.set_script(CarVisual)
	add_child(visual)
	spawn_transform = transform


func reset_car(reason: String = "manual") -> void:
	transform = spawn_transform
	velocity = Vector3.ZERO
	speed = 0.0
	hit_building = false
	hit_barrier = false
	reset_count += 1
	last_reset_reason = reason
	visual.reset_motion()
	reset_physics_interpolation()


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
	visual.update_motion(speed, steering, throttle, delta)
	if global_position.y < fall_reset_y:
		reset_car("fall")
