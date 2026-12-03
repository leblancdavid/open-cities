extends SceneTree
## Compare copied baseline/candidate collision and non-target visuals in-engine.

var failures: Array[String] = []
var manifest_path := "res://candidate.json"
var result_path := "res://docs/candidate_smoke.json"
var active_project := false


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func collision_signature(world: Node3D) -> String:
	var entries: Array = []
	for node: CollisionShape3D in world.find_children("*", "CollisionShape3D", true, false):
		var parent := node.get_parent()
		if not (parent is StaticBody3D or parent is Area3D):
			continue
		var shape: Shape3D = node.shape
		var geometry: Variant
		if shape is ConvexPolygonShape3D:
			geometry = shape.points
		elif shape is ConcavePolygonShape3D:
			geometry = shape.get_faces()
		elif shape is BoxShape3D:
			geometry = shape.size
		else:
			geometry = "UNEXPECTED_SHAPE"
		entries.append([str(parent.name), node.get_index(), shape.get_class(), geometry,
			node.transform, parent.transform, node.disabled, parent.collision_layer, parent.collision_mask])
	return JSON.stringify(entries).sha256_text()


func render_signature(world: Node3D, excluded: Array) -> Dictionary:
	var result := {}
	for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
		if str(mesh.name) not in excluded:
			result[str(mesh.name)] = [mesh.transform, mesh.visible, mesh.get_aabb(), mesh.mesh.get_surface_count()]
	return result


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var manifest: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(manifest_path))
	var baseline: Node3D = load("res://game/baseline.tscn").instantiate()
	root.add_child(baseline)
	await physics_frame
	await physics_frame
	baseline.car.automated = true
	var baseline_collision := collision_signature(baseline)
	var baseline_render := render_signature(baseline, manifest.original_visual_names)
	var baseline_buildings := get_nodes_in_group("buildings").size()
	baseline.queue_free()
	await process_frame
	await physics_frame
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	world.car.automated = true
	check(world.integration_ready, "candidate integration initialized")
	check(collision_signature(world) == baseline_collision, "all static/water collision shapes and masks match baseline")
	check(get_nodes_in_group("buildings").size() == baseline_buildings, "building collider count unchanged")
	check(render_signature(world, manifest.original_visual_names) == baseline_render, "all non-target visuals retain transform/visibility/bounds")
	check(world.original_building_meshes.size() == manifest.original_visual_names.size(), "only expected target render nodes selected")
	check(world.replacement.position.is_equal_approx(world.vec(manifest.replacement_translation)), "replacement translation restores original OSM frame")
	check(world.replacement.rotation.is_zero_approx() and world.replacement.scale.is_equal_approx(Vector3.ONE), "no accidental rotation/scale conversion")
	check(world.replacement.find_children("*", "CollisionObject3D", true, false).is_empty(), "replacement imports no extra collision")
	var expected_min: Vector3 = world.vec(manifest.replacement_bounds_min)
	var expected_max: Vector3 = world.vec(manifest.replacement_bounds_max)
	var mesh_instances: Array = world.replacement.find_children("*", "MeshInstance3D", true, false)
	check(mesh_instances.size() == 1, "replacement is one mesh instance")
	var triangles := 0
	for mesh: MeshInstance3D in mesh_instances:
		var bounds := mesh.get_aabb()
		check(bounds.position.distance_to(expected_min) < 0.001 and bounds.end.distance_to(expected_max) < 0.001,
			"replacement imported bounds match verified building preview")
		for i in range(mesh.mesh.get_surface_count()):
			triangles += mesh.mesh.surface_get_arrays(i)[Mesh.ARRAY_INDEX].size() / 3
	check(triangles == int(manifest.replacement_triangles), "replacement triangle count preserved")
	var target: StaticBody3D = world.get_node(str(manifest.building_id).replace("/", "_"))
	check(target.get_child_count() == int(manifest.target_collision_shape_count), "selected building keeps original collision prisms")
	var a: Vector3 = world.vec(manifest.front_edge_world[0])
	var b: Vector3 = world.vec(manifest.front_edge_world[1])
	var edge := (b - a).normalized()
	var outward := Vector3(edge.z, 0, -edge.x)
	var middle := (a + b) / 2 + Vector3.UP * 1.4
	var query := PhysicsRayQueryParameters3D.create(middle + outward * 3, middle - outward * 2)
	query.exclude = [world.car.get_rid()]
	var hit: Dictionary = world.get_world_3d().direct_space_state.intersect_ray(query)
	check(not hit.is_empty() and hit.collider == target, "source target-wall collider remains at original footprint")
	var sight_end: Vector3 = world.vec(manifest.inspection_camera.target) - outward * 0.5
	var sight := PhysicsRayQueryParameters3D.create(world.inspection_camera.position, sight_end)
	sight.exclude = [world.car.get_rid()]
	var view_hit: Dictionary = world.get_world_3d().direct_space_state.intersect_ray(sight)
	var clear_view: bool = not view_hit.is_empty() and view_hit.collider == target
	check(clear_view, "inspection camera has a clear collision sightline to target, not an opposite building")
	world.set_replacement_enabled(false)
	check(not world.replacement.visible, "comparison toggle hides replacement")
	check(world.original_building_meshes.all(func(mesh: MeshInstance3D) -> bool: return mesh.visible),
		"comparison toggle restores original target visuals")
	world.set_replacement_enabled(true)
	check(world.replacement.visible and world.original_building_meshes.all(func(mesh: MeshInstance3D) -> bool: return not mesh.visible),
		"replacement toggle avoids double rendering/z-fighting")
	check(collision_signature(world) == baseline_collision, "visual comparison toggle never changes collision")
	var result := {"kind": "ACTIVE_RENO_BUILDING_INTEGRATION" if active_project else "PRIVATE_RENO_BUILDING_CANDIDATE_INTEGRATION", "failures": failures,
		"passed": failures.is_empty(), "godot": Engine.get_version_info().string,
		"collision_signature": baseline_collision, "building_colliders": baseline_buildings,
		"non_target_meshes_unchanged": baseline_render.size(), "original_target_meshes": world.original_building_meshes.size(),
		"inspection_sightline_clear": clear_view,
		"replacement_triangles": triangles, "active_source_project_loaded": active_project}
	var file := FileAccess.open(result_path, FileAccess.WRITE)
	file.store_string(JSON.stringify(result, "  ") + "\n")
	print(JSON.stringify(result))
	quit(0 if failures.is_empty() else 1)
