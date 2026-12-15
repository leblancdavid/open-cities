extends "res://tests/godot_building_candidate_smoke.gd"


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var baseline: Node3D = load("res://game/baseline.tscn").instantiate()
	root.add_child(baseline)
	await physics_frame
	await physics_frame
	if baseline.car == null:
		quit(1)
		return
	baseline.car.automated = true
	var manifest: Dictionary = baseline.city_manifest
	var selected := []
	for entry: Dictionary in manifest.get("visual_overrides", []):
		selected.append_array(entry.original_visual_names)
	var baseline_collision := collision_signature(baseline)
	var baseline_render := render_signature(baseline, selected)
	var baseline_buildings := get_nodes_in_group("buildings").size()
	baseline.queue_free()
	await process_frame
	await physics_frame
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	world.car.automated = true
	check(world.integration_ready, "selected city initialized")
	check(collision_signature(world) == baseline_collision, "all static/water collision shapes and masks match baseline")
	check(get_nodes_in_group("buildings").size() == baseline_buildings, "building collider count unchanged")
	check(render_signature(world, selected) == baseline_render, "all non-target visuals retain transform/visibility/bounds")
	check(world.original_building_meshes.size() == selected.size(), "only manifest-selected render nodes overridden")
	check(world.replacements.size() == manifest.visual_overrides.size(), "every package override loaded")
	check(world.detail_layers.size() == manifest.get("visual_layers", []).size(), "every additive visual layer loaded")
	if not world.detail_layers.is_empty():
		check("F6 original / detailed" in world.city_label.text and " / DETAILED" in world.city_label.text,
			"HUD shows when additive scenery is visible")
	var layer_triangles := 0
	for model: Node3D in world.detail_layers:
		check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "additive layer imports no collision")
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				layer_triangles += mesh.mesh.surface_get_arrays(surface)[Mesh.ARRAY_INDEX].size() / 3
	if not world.presentation_data.is_empty():
		if not world.presentation_data.get("materials", {}).is_empty():
			check(not world.material_edits.is_empty(), "procedural surface materials applied")
		check(world.material_edits.all(func(edit: Dictionary) -> bool:
			return edit.mesh.get_surface_override_material(edit.surface) == edit.styled),
			"all styled surfaces use cached presentation materials")
		var lighting: Dictionary = world.presentation_data.get("lighting", {})
		check(is_equal_approx(world.presentation_sun.light_energy,
			float(lighting.get("sun_energy", world.baseline_lighting.sun_energy))),
			"package lighting applied or baseline preserved")
		check(world.presentation_sun.directional_shadow_pancake_size >= world.shadow_caster_depth and
			world.presentation_sun.directional_shadow_max_distance >= world.minimum_shadow_distance and
			world.presentation_sun.directional_shadow_blend_splits,
			"art profile preserves city-fitted shadow coverage")
	var glazing_edits: Array = world.material_edits.filter(
		func(edit: Dictionary) -> bool: return edit.get("category") == "glazing")
	if world.presentation_data.has("architectural_glazing"):
		var expected_glazing := 0
		for i in range(world.replacements.size()):
			var allowed: Array = manifest.visual_overrides[i].get("glazing_materials", [])
			var actual := 0
			for mesh: MeshInstance3D in world.replacements[i].find_children("*", "MeshInstance3D", true, false):
				for surface in range(mesh.mesh.get_surface_count()):
					var source: Material = mesh.mesh.surface_get_material(surface)
					var matches: Array = glazing_edits.filter(
						func(edit: Dictionary) -> bool: return edit.mesh == mesh and edit.surface == surface)
					if source and source.resource_name in allowed:
						expected_glazing += 1
						actual += 1
						check(matches.size() == 1, "only explicitly selected glazing receives a shader")
						if matches.size() == 1:
							check(matches[0].styled.get_shader_parameter("base_color").is_equal_approx(source.albedo_color),
								"architectural glazing retains the imported building colour")
					else:
						check(matches.is_empty(), "non-glazed materials and parking recesses remain untouched")
			if not allowed.is_empty():
				check(actual > 0, "annotated building has real imported glazing surfaces")
		check(glazing_edits.size() == expected_glazing and expected_glazing > 0, "glazing surface count matches package selections")
		check(not world.CityPackage.valid_glazing({}), "runtime rejects incomplete glazing settings")
		var invalid: Dictionary = world.presentation_data.architectural_glazing.duplicate(true)
		invalid.roughness = -1
		check(not world.CityPackage.valid_glazing(invalid), "runtime rejects unbounded glazing settings")
		check(not world.CityPackage.valid_material_names(["window", "window"]), "runtime rejects duplicate glazing selections")
	else:
		check(glazing_edits.is_empty(), "legacy city has no implicit glazing changes")
	if manifest.get("rendering_repairs", {}).has("paving_uv"):
		var report_path: String = world.CityPackage.asset_path(world.city_manifest_path, manifest.rendering_repairs.paving_uv)
		var uv_report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(report_path))
		for edit: Dictionary in world.material_edits:
			if edit.get("category") == "glazing":
				continue
			if not edit.styled.get_shader_parameter("use_paving_uv"):
				continue
			var arrays: Array = edit.mesh.mesh.surface_get_arrays(edit.surface)
			var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
			var texcoords: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
			check(texcoords.size() == vertices.size(), "curb-local metre UVs survive actual Godot import")
			for witness: Dictionary in uv_report.uv_witnesses:
				var found := false
				var point: Vector3 = world.vec(witness.position)
				var uv := Vector2(witness.uv[0], witness.uv[1])
				for vi in range(vertices.size()):
					# Godot's default mesh compression quantizes metre-scale
					# positions and UVs by a few millimetres on this city batch.
					if vertices[vi].distance_to(point) < 0.01 and texcoords[vi].distance_to(uv) < 0.01:
						found = true
						break
				check(found, "imported paving coordinate matches offline road/curb witness")
	var expected_views := 0
	for entry: Dictionary in manifest.visual_overrides:
		if not entry.has("inspection_camera"):
			continue
		expected_views += 1
		if not entry.has("building_id"):
			continue
		var origin: Vector3 = world.vec(entry.inspection_camera.position)
		var target: Vector3 = world.vec(entry.inspection_camera.target)
		var query := PhysicsRayQueryParameters3D.create(origin, target + (target-origin).normalized()*0.5)
		query.exclude = [world.car.get_rid()]
		var hit: Dictionary = world.get_world_3d().direct_space_state.intersect_ray(query)
		check(not hit.is_empty() and hit.collider == world.get_node(str(entry.building_id).replace("/", "_")),
			"inspection view reaches selected building, not an occluding neighbor")
	for view: Dictionary in manifest.get("inspection_views", []):
		check(expected_views < world.inspection_cameras.size(), "named inspection view loaded")
		if expected_views < world.inspection_cameras.size():
			var camera: Camera3D = world.inspection_cameras[expected_views]
			var target: Vector3 = world.vec(view.target)
			check(camera.position.is_equal_approx(world.vec(view.position)) and is_equal_approx(camera.fov, view.fov)
				and (-camera.global_basis.z).dot((target-camera.global_position).normalized()) > 0.999
				and camera.get_meta("inspection_title") == view.name, "inspection camera matches its authored view")
		expected_views += 1
	check(world.inspection_cameras.size() == expected_views, "all package inspection views loaded")
	var next_view_key := InputEventKey.new()
	next_view_key.physical_keycode = KEY_N
	check(InputMap.action_has_event("city_next_view", next_view_key), "N is bound to next inspection view")
	var stop_key := InputEventKey.new()
	stop_key.physical_keycode = KEY_F8
	check(not InputMap.action_has_event("city_next_view", stop_key), "F8 is not bound to inspection cycling")
	if expected_views > 0:
		var original_camera: Camera3D = world.inspection_camera
		for inspecting: bool in [true, false]:
			Input.action_press("city_inspect")
			await process_frame
			await process_frame
			Input.action_release("city_inspect")
			check(original_camera.current == inspecting, "F7 toggles between inspection and driving")
			await process_frame
		Input.action_press("city_next_view")
		await process_frame
		await process_frame
		Input.action_release("city_next_view")
		check(world.inspection_camera.current, "N activates a street inspection camera")
		check(expected_views == 1 or world.inspection_camera != original_camera, "N cycles to the next building")
		await process_frame
	var triangle_count := 0
	for index in range(world.replacements.size()):
		var model: Node3D = world.replacements[index]
		var entry: Dictionary = manifest.visual_overrides[index]
		check(model.position.is_equal_approx(world.vec(entry.translation)), "override translation restored")
		check(model.rotation.is_zero_approx() and model.scale.is_equal_approx(Vector3.ONE), "no accidental rotation/scale")
		check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "visual override adds no collision")
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				triangle_count += mesh.mesh.surface_get_arrays(surface)[Mesh.ARRAY_INDEX].size() / 3
	world.set_replacement_enabled(false)
	if not world.detail_layers.is_empty():
		check(" / ORIGINAL" in world.city_label.text, "HUD shows when additive scenery is hidden")
	check(world.replacements.all(func(model: Node3D) -> bool: return not model.visible), "comparison hides replacements")
	check(world.detail_layers.all(func(model: Node3D) -> bool: return not model.visible), "comparison hides additive furniture")
	if not world.presentation_data.is_empty():
		check(is_equal_approx(world.presentation_sun.light_energy, float(world.baseline_lighting.sun_energy)) and
			is_equal_approx(world.presentation_environment.ambient_light_energy, float(world.baseline_lighting.ambient_energy)),
			"comparison restores baseline lighting")
		check(world.material_edits.all(func(edit: Dictionary) -> bool:
			return edit.mesh.get_surface_override_material(edit.surface) == edit.original),
			"comparison restores original materials")
	check(world.original_building_meshes.all(func(mesh: MeshInstance3D) -> bool: return mesh.visible), "comparison restores originals")
	world.set_replacement_enabled(true)
	check(world.replacements.all(func(model: Node3D) -> bool: return model.visible), "replacement enabled by default")
	check(world.detail_layers.all(func(model: Node3D) -> bool: return model.visible), "detail toggle restores furniture")
	check(world.original_building_meshes.all(func(mesh: MeshInstance3D) -> bool: return not mesh.visible), "no double rendering")
	check(collision_signature(world) == baseline_collision, "visual toggles never change collision")
	if not world.presentation_data.is_empty():
		Input.action_press("city_finish_compare")
		await process_frame
		await process_frame
		Input.action_release("city_finish_compare")
		check(not world.finish_enabled and world.replacements.all(func(model: Node3D) -> bool: return model.visible),
			"F9 compares finish without hiding designed buildings/streets")
		check(world.detail_layers.all(func(model: Node3D) -> bool: return not model.visible), "F9 hides only additive furniture")
		check("F9 finish OFF" in world.city_label.text, "HUD shows when finish is off")
		check(is_equal_approx(world.presentation_sun.light_energy, float(world.baseline_lighting.sun_energy)),
			"F9 restores previous-pass lighting")
		check(world.material_edits.all(func(edit: Dictionary) -> bool:
			return edit.mesh.get_surface_override_material(edit.surface) == edit.original),
			"F9 restores previous-pass surface and glazing materials")
		await process_frame
		Input.action_press("city_finish_compare")
		await process_frame
		await process_frame
		Input.action_release("city_finish_compare")
		check(world.finish_enabled and world.detail_layers.all(func(model: Node3D) -> bool: return model.visible),
			"F9 restores finish")
		check("F9 finish ON" in world.city_label.text, "HUD shows when finish is on")
		check(collision_signature(world) == baseline_collision, "F9 comparison preserves collision")
	var result := {"kind": "CITY_PACKAGE_INTEGRATION", "city_id": manifest.id,
		"failures": failures, "passed": failures.is_empty(), "godot": Engine.get_version_info().string,
		"collision_signature": baseline_collision, "building_colliders": baseline_buildings,
		"non_target_meshes_unchanged": baseline_render.size(), "original_target_meshes": selected.size(),
		"replacement_triangles": triangle_count}
	result["inspection_views"] = expected_views
	result["additive_layer_triangles"] = layer_triangles
	result["presentation_material_surfaces"] = world.material_edits.size()
	result["glazing_material_surfaces"] = glazing_edits.size()
	# Do not dirty the tracked demo package when running its smoke test.
	var folder: String = "user://verification/" + str(manifest.id)
	if world.city_manifest_path.begins_with("res://cities/"):
		folder = world.city_manifest_path.get_base_dir() + "/verification"
	DirAccess.make_dir_recursive_absolute(folder)
	var file := FileAccess.open(folder + "/integration_smoke.json", FileAccess.WRITE)
	file.store_string(JSON.stringify(result, "  ") + "\n")
	print(JSON.stringify(result))
	quit(0 if failures.is_empty() else 1)
