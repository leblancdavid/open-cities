extends SceneTree
## Visual-only vehicle contract, with optional native-rendered previews.

var failures: Array[String] = []


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ")+message)


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	var car: CharacterBody3D = world.car
	car.automated = true
	car.set_physics_process(false)
	var visual: Node3D = car.visual
	check(visual.find_children("*", "CollisionObject3D", true, false).is_empty()
		and visual.find_children("*", "CollisionShape3D", true, false).is_empty(),
		"vehicle visual adds no collision bodies or shapes")
	var shapes := car.find_children("*", "CollisionShape3D", true, false)
	check(shapes.size() == 1, "original single vehicle hull retained")
	var expected := PackedVector3Array()
	for y in [-0.45, -0.33, 0.45]:
		for x in [-0.72 if y == -0.45 else -0.825, 0.72 if y == -0.45 else 0.825]:
			for z in [-1.45 if y == -0.45 else -1.6, 1.45 if y == -0.45 else 1.6]:
				expected.append(Vector3(x, y, z))
	check(shapes[0].shape.points == expected, "original chamfered collision coordinates unchanged")
	check(visual.wheels.size() == 4 and visual.front_axles.size() == 2, "four wheels and two steering pivots")
	var triangles := 0
	var finite_meshes := true
	var correct_winding := true
	var meshes := visual.find_children("*", "MeshInstance3D", true, false)
	for instance: MeshInstance3D in meshes:
		for s in instance.mesh.get_surface_count():
			var arrays: Array = instance.mesh.surface_get_arrays(s)
			var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
			var normals: PackedVector3Array = arrays[Mesh.ARRAY_NORMAL]
			var indices := PackedInt32Array()
			if arrays[Mesh.ARRAY_INDEX] != null:
				indices = arrays[Mesh.ARRAY_INDEX]
			triangles += (indices.size() if not indices.is_empty() else vertices.size())/3
			for p: Vector3 in vertices:
				finite_meshes = finite_meshes and p.is_finite()
			if instance.mesh is ArrayMesh:
				for i in range(0, vertices.size(), 3):
					var cross := (vertices[i+1]-vertices[i]).cross(vertices[i+2]-vertices[i])
					correct_winding = correct_winding and cross.length() > 0.0000001 and cross.dot(normals[i]) < 0
	check(finite_meshes and correct_winding, "custom body/window faces finite, nondegenerate and outward clockwise")
	check(triangles < 3000 and meshes.size() < 60, "bounded lightweight vehicle: %d triangles / %d meshes" % [triangles, meshes.size()])
	check(visual.find_children("*", "Light3D", true, false).is_empty(), "no extra real-time lights")
	var start: Transform3D = car.transform
	visual.update_motion(4, 0.5, 1, 0.1)
	check(is_equal_approx(visual.wheels[0].rotation.x, 4*0.1/0.35), "wheel rotation follows actual speed")
	check(is_equal_approx(visual.front_axles[0].rotation.y, -0.26), "visual front wheels follow steering")
	check(not visual.braking, "accelerating does not light brake lenses")
	visual.update_motion(4, 0, -1, 0.1)
	check(visual.braking, "opposing throttle lights brake lenses")
	visual.update_motion(-2, 0, -1, 0.1)
	check(not visual.braking, "reversing under throttle is not braking")
	check(car.transform == start and car.speed == 0, "cosmetic updates never write vehicle transform or speed")
	car.reset_car()
	check(visual.wheel_angle == 0 and not visual.braking and visual.front_axles[0].rotation.y == 0,
		"vehicle reset clears cosmetic wheel/brake state")
	if DisplayServer.get_name() != "headless":
		# Let the original physics settle the reset spawn onto the road.
		car.set_physics_process(true)
		for i in range(30):
			await physics_frame
		car.set_physics_process(false)
		var folder := "res://work/car_visual"
		DirAccess.make_dir_recursive_absolute(folder)
		var camera := Camera3D.new()
		car.add_child(camera)
		camera.fov = 48
		for view: Dictionary in [
				{"name": "front_three_quarter", "position": Vector3(-4.2, 2.5, -5)},
				{"name": "rear_three_quarter", "position": Vector3(4.2, 2.5, 5)},
				{"name": "side", "position": Vector3(-6, 1.5, 0)}]:
			camera.position = view.position
			camera.look_at(car.to_global(Vector3(0, 0.20, 0)))
			camera.make_current()
			for i in range(8):
				await process_frame
			await RenderingServer.frame_post_draw
			root.get_texture().get_image().save_png(folder+"/"+view.name+".png")
		world.chase_camera.make_current()
		for i in range(8):
			await process_frame
		await RenderingServer.frame_post_draw
		root.get_texture().get_image().save_png(folder+"/clean_chase.png")
	print("GODOT_CAR_VISUAL_SMOKE: ", failures.size(), " failures")
	quit(0 if failures.is_empty() else 1)
