extends SceneTree
## Explicit candidate preview, fixed cameras/time; never changes local selection.

var failures := 0


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, message: String) -> void:
	print(("PASS " if ok else "FAIL ") + message)
	if not ok:
		failures += 1


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3:
		quit(1)
		return
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	check(world.integration_ready, "candidate integration ready")
	check(world.scenery_finish_targets > 0, "registered texture assignments loaded")
	world.car.automated = true
	world.car.set_physics_process(false)
	world.set_process(false)
	world.set_vegetation_time(0, false)
	if world.landscape_controller:
		world.landscape_controller.animated = false
		world.landscape_controller.update_time(0)
	for node: Node in world.find_children("*", "Node", true, false):
		if node.has_method("update_lenses"):
			node.set_process(false)
			node.update_lenses(0)
	for layer: CanvasLayer in world.find_children("*", "CanvasLayer", true, false):
		layer.visible = false
	for controller: Node in world.foliage_controllers:
		for material: ShaderMaterial in controller.materials:
			check(material.get_shader_parameter("finish_map") is Texture2D,
				"wind retains leaf texture")
	if world.city_manifest.has("natural_branching"):
		var bark_surfaces := 0
		var static_bark := true
		for model: Node3D in world.detail_layers:
			for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
				if str(mesh.name) not in ["Vegetation_bark", "Scenery_bark", "Riverfront_bark"]:
					continue
				for surface in mesh.mesh.get_surface_count():
					bark_surfaces += 1
					var material := mesh.get_active_material(surface) as ShaderMaterial
					static_bark = static_bark and material != null
					if material:
						static_bark = static_bark and material.shader != load(
							"res://game/shaders/foliage_wind.gdshader")
						static_bark = static_bark and material.get_shader_parameter("detail_map") is Texture2D
		check(bark_surfaces > 0 and static_bark,
			"branch/trunk surfaces retain bark texture and remain outside wind ownership")
	if world.city_manifest.has("natural_planting"):
		var planting: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_planting)))
		var supported := true
		var sidewalk_anchors := true
		var tested := 0
		var objects: Array = planting.trees.duplicate()
		objects.append_array(planting.clusters)
		for item: Dictionary in objects:
			if item.get("cluster") == "street_unchanged":
				sidewalk_anchors = sidewalk_anchors and item.position == item.old_position
				continue
			var point: Vector3 = world.vec(item.position)
			var query := PhysicsRayQueryParameters3D.create(point+Vector3.UP, point-Vector3.UP)
			query.exclude = [world.car.get_rid()]
			var hit := world.get_world_3d().direct_space_state.intersect_ray(query)
			supported = supported and not hit.is_empty()
			if not hit.is_empty():
				supported = supported and absf(hit.position.y-float(item.support_y_m)) < .06
			tested += 1
		check(sidewalk_anchors, "all sidewalk planting anchors remain fixed")
		check(tested > 0 and supported, "relocated trees/bushes/rocks have native ground support: %d" % tested)
	if world.city_manifest.has("natural_bulk"):
		var roots_key := "natural_tree_scale" if world.city_manifest.has("natural_tree_scale") else "natural_bulk"
		if world.city_manifest.has("natural_tree_structure"):
			roots_key = "natural_tree_structure"
		if world.city_manifest.has("natural_tip_foliage"):
			roots_key = "natural_tip_foliage"
		if world.city_manifest.has("natural_crown_resize"):
			roots_key = "natural_crown_resize"
		if world.city_manifest.has("natural_tree_anatomy"):
			roots_key = "natural_tree_anatomy"
		if world.city_manifest.has("natural_street_height"):
			roots_key = "natural_street_height"
		var bulk: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest[roots_key])))
		var root_count := 0
		var grounded_roots := true
		for item: Dictionary in bulk.objects:
			for tree_root: Dictionary in item.roots:
				root_count += 1
				if item.street:
					continue # Authored planter soil is visual support, not new collision.
				var point: Vector3 = world.vec(tree_root.end)
				var query := PhysicsRayQueryParameters3D.create(point+Vector3.UP*.5, point-Vector3.UP*.5)
				query.exclude = [world.car.get_rid()]
				var hit := world.get_world_3d().direct_space_state.intersect_ray(query)
				grounded_roots = grounded_roots and not hit.is_empty()
				if not hit.is_empty():
					grounded_roots = grounded_roots and absf(hit.position.y-(point.y+.006)) < .06
		check(root_count > 0 and grounded_roots, "buttress roots follow native ground support: %d" % root_count)
	if world.city_manifest.has("natural_tree_structure"):
		var structure: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_tree_structure)))
		check(structure.objects.all(func(item: Dictionary) -> bool:
			return item.get("flat_trunk_cap_removed", false) and item.get("foliage_preserved", false)),
			"continuous upper leaders replace flat trunk caps without reshaping foliage")
	if world.city_manifest.has("natural_tip_foliage"):
		var tips: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_tip_foliage)))
		check(tips.objects.all(func(item: Dictionary) -> bool:
			return (item.get("tip_foliage_added", false) and item.get("wood_preserved", false)
				and item.get("inherited_foliage_preserved", false))),
			"branch tips gain additive leaf sprays with inherited wood and foliage retained")
	if world.city_manifest.has("natural_crown_resize"):
		var resized: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_crown_resize)))
		var applied := 0
		for item: Dictionary in resized.objects:
			if item.get("canopy_resized", false):
				applied += 1
				check(item.canopy_dimensions_factors.all(func(value) -> bool: return float(value) >= 2),
					"resized canopy measures double width and height")
		check(applied > 0, "double-dimension crown package loaded: %d" % applied)
	if world.city_manifest.has("natural_tree_anatomy"):
		var anatomy: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_tree_anatomy)))
		var refined := 0
		for item: Dictionary in anatomy.objects:
			if not item.get("anatomy_refined", false):
				continue
			refined += 1
			var radii: Array = item.leader_radii_m
			var taper := true
			for i in range(1, radii.size()):
				taper = taper and float(radii[i]) < float(radii[i-1])
			check(taper, "rebuilt leader tapers monotonically instead of bulging")
		check(refined > 0, "native natural-anatomy trees loaded: %d" % refined)
	if world.city_manifest.has("natural_street_height"):
		var height: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_street_height)))
		var capped := 0
		for item: Dictionary in height.objects:
			if not item.get("street", false):
				continue
			check(float(item.height_after_m) <= float(height.profile.maximum_street_height_m)+.001,
				"street tree remains below the reduced maximum")
			if item.get("street_height_capped", false):
				var radii: Array = item.leader_radii_m
				var taper := true
				for i in range(1, radii.size()):
					taper = taper and float(radii[i]) < float(radii[i-1])
				check(taper and int(item.scaffold_count) >= 3, "capped street tree retains natural taper and attached boughs")
			capped += 1 if item.get("street_height_capped", false) else 0
		check(capped > 0, "native reduced street-height package loaded: %d" % capped)
	if world.city_manifest.has("natural_tree_scale"):
		var scaled: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_tree_scale)))
		var doubled := 0
		for item: Dictionary in scaled.objects:
			if item.get("canopy_doubled", false):
				doubled += 1
				check(float(item.measured_width_factors[0]) >= 2 and float(item.measured_width_factors[1]) >= 2,
					"applied tree crown measures at least double width")
			if item.has("trunk_top_to_base_ratio"):
				check(float(item.trunk_top_to_base_ratio) >= .7,
					"refined trunk retains a substantial upper diameter")
		check(doubled > 0, "native double-width tree package loaded: %d" % doubled)
	if world.city_manifest.has("natural_canopy"):
		var canopy: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
			world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.natural_canopy)))
		check(canopy.objects.all(func(item: Dictionary) -> bool:
			return item.get("opaque_crown_solids", -1) == 0),
			"all tree crowns use leaf sprays rather than opaque solids")
		var two_sided := true
		var spray_surfaces := 0
		for controller: Node in world.foliage_controllers:
			for mesh: MeshInstance3D in controller.get_parent().find_children("*", "MeshInstance3D", true, false):
				if str(mesh.name) not in ["Vegetation_leaf", "Vegetation_leaf_light", "Vegetation_leaf_dark"]:
					continue
				for surface in mesh.mesh.get_surface_count():
					spray_surfaces += 1
					var material := mesh.get_active_material(surface) as ShaderMaterial
					two_sided = two_sided and material != null
					if material:
						two_sided = two_sided and material.shader.code.contains("cull_disabled")
		check(spray_surfaces > 0 and two_sided, "authored leaf sprays retain two-sided wind rendering")
	if DisplayServer.get_name() != "headless":
		root.size = Vector2i(1200, 900)
		root.content_scale_size = Vector2i.ZERO
		var camera := Camera3D.new()
		world.add_child(camera)
		camera.make_current()
		var views: Array = JSON.parse_string(FileAccess.get_file_as_string(args[1]))
		DirAccess.make_dir_recursive_absolute(args[2])
		for view: Dictionary in views:
			camera.position = world.vec(view.position)
			camera.fov = 55
			camera.look_at(world.vec(view.target))
			for frame in range(16):
				await process_frame
			await RenderingServer.frame_post_draw
			var image := root.get_texture().get_image()
			check(not image.is_empty(), "rendered " + str(view.name))
			image.save_png(args[2] + "/" + str(view.name) + ".png")
			for frame in range(8):
				await process_frame
			await RenderingServer.frame_post_draw
			var repeated := root.get_texture().get_image()
			check(image.get_data() == repeated.get_data(),
				"frozen clocks produce identical " + str(view.name) + " frames")
	print("NATURAL_PROPS_SMOKE: ", failures, " failures")
	quit(0 if failures == 0 else 1)
