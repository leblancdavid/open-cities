extends SceneTree
## Compare actual inherited render instances and building collision, not file names.

var failures: Array[String] = []
var texture_cache := {}
const GLAZING_SHADER = preload("res://game/shaders/architectural_glazing.gdshader")
const RIVER_SHADER = preload("res://game/shaders/river_surface.gdshader")
const BASIN_SHADER = preload("res://game/shaders/basin_sky.gdshader")
const Wind = preload("res://game/foliage_wind.gd")
const DETAIL_FIELDS := ["facade_relief", "window_shades", "urban_surfaces", "typography", "frontage",
	"lamp_props", "furniture_extension", "intersections", "street_life", "occupancy", "scenery", "vegetation",
	"natural_planting", "landscape", "approved_overrides", "bridge_finish", "ground_finish"]


func _initialize() -> void:
	call_deferred("run")


func freeze(node: Node) -> void:
	if node.has_method("update_time"):
		node.update_time(0)
	if node.has_method("update_lenses"):
		node.update_lenses(0)
	node.set_process(false)
	node.set_physics_process(false)
	for child in node.get_children():
		freeze(child)


func material_value(value: Variant) -> Variant:
	if value is Texture2D:
		var key: int = value.get_instance_id()
		if not texture_cache.has(key):
			var image: Image = value.get_image()
			if image == null:
				failures.append("Cannot inspect inherited texture pixels.")
				return null
			texture_cache[key] = [image.get_size(), image.get_format(), hash(image.get_data())]
		return texture_cache[key]
	if value is Resource:
		failures.append("Unsupported inherited material resource: "+value.get_class())
		return null
	return value


func material_signature(material: Material) -> Array:
	if material == null:
		return []
	var result: Array = [material.get_class(), material.resource_name]
	if material is ShaderMaterial:
		result.append(material.shader.code.sha256_text())
		for uniform: Dictionary in material.shader.get_shader_uniform_list():
			if int(uniform.type) != TYPE_NIL:
				result.append([uniform.name, material_value(material.get_shader_parameter(uniform.name))])
	elif material is StandardMaterial3D:
		for property: String in ["albedo_color", "metallic", "roughness", "transparency", "cull_mode",
				"shading_mode", "vertex_color_use_as_albedo", "emission_enabled", "emission",
				"emission_energy_multiplier", "uv1_scale", "uv1_offset", "normal_enabled", "normal_scale",
				"albedo_texture", "metallic_texture", "roughness_texture", "normal_texture", "emission_texture"]:
			result.append([property, material_value(material.get(property))])
	else:
		failures.append("Unsupported inherited material class: "+material.get_class())
	return result


func meshes(model: Node3D, prefix: String, result: Dictionary) -> void:
	for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
		var surfaces := []
		for index in range(mesh.mesh.get_surface_count()):
			surfaces.append([hash(mesh.mesh.surface_get_arrays(index)), material_signature(mesh.get_active_material(index))])
		var key := prefix+"/"+str(model.get_path_to(mesh))
		if result.has(key):
			failures.append("Ambiguous inherited render instance: "+key)
		result[key] = [mesh.global_transform, mesh.visible, mesh.get_aabb(), surfaces]


func inspect_landscape(world: Node3D) -> Dictionary:
	var controller: Node = world.landscape_controller
	if controller == null or controller.get_child_count() != 0 or controller.edits.size() != 1:
		failures.append("Expected one visual-only landscape water binding.")
		return {}
	var spec: Dictionary = world.presentation_data.landscape
	var backdrop: String = spec.get("backdrop", "basin")
	var edit: Dictionary = controller.edits[0]
	var mesh: MeshInstance3D = edit.mesh
	var water: ShaderMaterial = controller.water_material
	var bounds: Array = spec.water_bounds
	var uri: String = world.CityPackage.asset_path(world.city_manifest_path, spec.shoreline)
	var texture: Texture2D = water.get_shader_parameter("shoreline")
	if (mesh.name != &"mapped_water" or not mesh.is_visible_in_tree() or edit.surface != 0
			or mesh.get_active_material(0) != water or water.shader != RIVER_SHADER
			or texture == null or texture != load(uri) or texture.get_size() != Vector2(256, 256)
			or water.get_shader_parameter("water_bounds") != Vector4(bounds[0], bounds[1], bounds[2], bounds[3])
			or water.get_shader_parameter("flow_time") != 0.0):
		failures.append("Mapped water lost its shader, shoreline texture, bounds or frozen clock.")
	var environment: Environment = controller.environment
	if controller.use_backdrop != (backdrop == "basin") or environment != world.presentation_environment:
		failures.append("Landscape controller does not own the recorded backdrop.")
	if backdrop == "basin":
		if (environment.background_mode != Environment.BG_SKY or environment.sky != controller.styled_sky
				or not environment.sky.sky_material is ShaderMaterial or environment.sky.sky_material.shader != BASIN_SHADER):
			failures.append("Inherited landscape sky shader changed.")
	elif environment.sky != controller.original_sky or environment.background_mode != controller.original_background:
		failures.append("Water-only presentation changed its original sky.")
	controller.update_time(1.25)
	if water.get_shader_parameter("flow_time") != 1.25:
		failures.append("Landscape controller lost its flow clock.")
	controller.update_time(0.0)
	controller.set_enabled(false)
	if (mesh.get_surface_override_material(0) != edit.original or environment.sky != controller.original_sky
			or environment.background_mode != controller.original_background or controller.is_processing()):
		failures.append("Disabling the landscape did not restore the original water and sky.")
	controller.set_enabled(true)
	controller.set_process(false)
	if mesh.get_active_material(0) != water or water.get_shader_parameter("flow_time") != 0.0:
		failures.append("Restoring the landscape changed its frozen water material.")
	return {"backdrop": backdrop, "shoreline_sha256": FileAccess.get_sha256(uri),
		"triangles": int(mesh.mesh.surface_get_array_index_len(0)/3), "flow_clock_verified": true}


func inspect_approved_override(world: Node3D, index: int, result: Dictionary) -> void:
	var entry: Dictionary = world.city_manifest.visual_overrides[index]
	var model: Node3D = world.replacements[index]
	var key: String = entry.building_id
	var meshes_in_model := model.find_children("*", "MeshInstance3D", true, false)
	if (not model.is_visible_in_tree() or model.position != world.vec(entry.translation)
			or meshes_in_model.size() != 1 or not meshes_in_model[0].is_visible_in_tree()
			or not result.buildings.has(key)):
		failures.append("Lost approved visual or its original collision body: "+key)
		return
	for label: String in entry.original_visual_names:
		var original := world.imported.find_child(label, true, false) as MeshInstance3D
		if original == null or original.is_visible_in_tree():
			failures.append("Missing or exposed original building surface: "+label)
	var mesh: Mesh = meshes_in_model[0].mesh
	var triangles := 0
	for surface in range(mesh.get_surface_count()):
		triangles += int(mesh.surface_get_array_index_len(surface)/3)
	if not result.has("approved_overrides"):
		result.approved_overrides = {}
	result.approved_overrides[key] = {"triangles": triangles, "hidden_meshes": entry.original_visual_names.size(),
		"collision_shapes": result.buildings[key][3].size()}


func inspect_world(world: Node3D) -> Dictionary:
	texture_cache.clear()
	var result := {"render": {}, "buildings": {}, "reviewed_instances": 0}
	var sun: DirectionalLight3D = world.find_children("*", "DirectionalLight3D", true, false)[0]
	var environment: WorldEnvironment = world.find_children("*", "WorldEnvironment", true, false)[0]
	result.lighting = [sun.light_energy, sun.light_color, sun.shadow_enabled,
		environment.environment.ambient_light_energy, environment.environment.ambient_light_color]
	result.shadow_distance = sun.directional_shadow_max_distance
	if world.presentation_data.has("landscape"):
		result.landscape = inspect_landscape(world)
	meshes(world.imported, "base", result.render)
	for index in range(world.replacements.size()):
		meshes(world.replacements[index], "override/"+str(index), result.render)
	for index in range(world.detail_layers.size()):
		meshes(world.detail_layers[index], "layer/"+str(index), result.render)
	result.reviewed_instances = world.replacements.size()+world.detail_layers.size()
	result.glazing_surfaces = {}
	for index in range(world.replacements.size()):
		var entry: Dictionary = world.city_manifest.visual_overrides[index]
		var count := 0
		for mesh: MeshInstance3D in world.replacements[index].find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				var material := mesh.get_active_material(surface)
				var original := mesh.mesh.surface_get_material(surface)
				var active: bool = material is ShaderMaterial and material.shader == GLAZING_SHADER
				var expected: bool = original != null and original.resource_name in entry.get("glazing_materials", [])
				if active != expected:
					failures.append("Inherited glazing shader ownership changed: "+str(entry.get("building_id", "")))
				if active:
					count += 1
		if count > 0:
			result.glazing_surfaces[entry.get("building_id", "")] = count
	for model: Node3D in world.replacements+world.detail_layers:
		if not model.find_children("*", "CollisionObject3D", true, false).is_empty():
			failures.append("Inherited visual asset introduced collision.")
	if world.city_manifest.has("facade_relief"):
		result.facade_relief = inspect_detail_layers(world, "facade_relief", "placements", ["trim"])
	if world.city_manifest.has("window_shades"):
		result.window_shades = inspect_detail_layers(world, "window_shades", "buildings", ["shade", "shade_cool", "metal"])
	if world.city_manifest.has("urban_surfaces"):
		result.urban_surfaces = inspect_detail_layers(world, "urban_surfaces", "placements", ["Urban_concrete"])
	if world.city_manifest.has("bridge_finish"):
		result.bridge_finish = {}
		for index in range(world.detail_layers.size()):
			var scene: String = world.city_manifest.visual_layers[index].scene
			if scene.begins_with("bridge_finish/"):
				var model: Node3D = world.detail_layers[index]
				var coping := model.find_child("Bridge_coping", true, false) as MeshInstance3D
				result.bridge_finish[scene] = {
					"triangles": styled_triangles(model).get("Bridge_coping", 0),
					"selection": detail_selection(coping)}
	if world.city_manifest.has("ground_finish"):
		var ground := inspect_ground_finish(world)
		if not ground.is_empty():
			result.ground_finish = ground
	if world.city_manifest.has("typography"):
		result.typography = inspect_lettering(world)
	if world.city_manifest.has("frontage"):
		result.frontage = inspect_frontage(world)
	if world.city_manifest.has("street_life"):
		result.street_life = inspect_street_life(world)
	if world.city_manifest.has("occupancy"):
		result.occupancy = inspect_occupancy(world)
	if world.city_manifest.has("scenery"):
		result.scenery = inspect_scenery_ground(world)
	if world.city_manifest.has("vegetation"):
		result.vegetation = inspect_vegetation(world)
	if world.city_manifest.has("natural_planting"):
		result.natural_planting = inspect_planting(world)
	if world.city_manifest.has("lamp_props"):
		result.lamp_props = inspect_lamps(world)
	if world.city_manifest.has("furniture_extension"):
		result.furniture_extension = inspect_bicycle_racks(world)
	if world.city_manifest.has("intersections"):
		result.intersections = inspect_intersections(world)
	for row: Dictionary in world.map_data.buildings:
		var body: StaticBody3D = world.get_node_or_null(str(row.id).replace("/", "_"))
		if body == null or not body.is_in_group("buildings") or body.collision_layer == 0 or \
				body.get_meta("source_feature_id", null) != row.source_feature_id:
			failures.append("Missing or misidentified building collision body: "+str(row.id))
			continue
		var shapes := []
		for child in body.get_children():
			if child is CollisionShape3D:
				if child.disabled or not child.shape is ConvexPolygonShape3D or child.shape.points.size() != 6:
					failures.append("Disabled or unsupported building collider: "+str(row.id))
					continue
				shapes.append([child.transform, child.disabled, child.shape.points])
		var triangles: Array = row.get("passage_ground_triangles", row.collision_triangles)
		if shapes.is_empty() or shapes.size() != triangles.size():
			failures.append("Incomplete building collision: "+str(row.id))
		result.buildings[row.id] = [body.transform, body.collision_layer, body.collision_mask, shapes]
	for index in range(world.replacements.size()):
		if world.city_manifest.visual_overrides[index].has("front_edge_world"):
			inspect_approved_override(world, index, result)
	var repairs: Dictionary = world.city_manifest.get("rendering_repairs", {})
	var repair: String = repairs.get("terrain_surface", repairs.get("terrain_normals", ""))
	if repairs.has("paving_uv"):
		result.paving_uv = inspect_paving(world, repairs.paving_uv)
		result.paving_asphalt = inspect_asphalt(world, str(repairs.paving_uv).get_base_dir().path_join("streets.gltf"))
	if not repair.is_empty():
		var report_path: String = world.CityPackage.asset_path(world.city_manifest_path, repair)
		var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(report_path))
		var expected := {}
		for row: Dictionary in report.meshes:
			expected[row.mesh] = expected.get(row.mesh, 0)+1
		result.repaired_normals = {}
		for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
			if not expected.has(str(mesh.name)):
				continue
			var count := 0
			for surface in range(mesh.mesh.get_surface_count()):
				var normals: Variant = mesh.mesh.surface_get_arrays(surface)[Mesh.ARRAY_NORMAL]
				if normals is PackedVector3Array and not normals.is_empty():
					count += 1
			if result.repaired_normals.has(str(mesh.name)) or not mesh.visible:
				failures.append("Ambiguous or hidden repaired ground: "+str(mesh.name))
			result.repaired_normals[str(mesh.name)] = count
		if result.repaired_normals != expected:
			failures.append("Missing native repaired-normal surfaces.")
	if not repair.is_empty() or repairs.has("paving_uv"):
		result.repaired_collision = {}
		for body_name: String in ["RoadCollision", "MappedRoadDecks"]:
			var body: StaticBody3D = world.get_node_or_null(body_name)
			if body == null or body.get_child_count() != 1:
				failures.append("Missing terrain or road collision body: "+body_name)
				continue
			var collider := body.get_child(0) as CollisionShape3D
			if collider == null or not collider.shape is ConcavePolygonShape3D or collider.disabled:
				failures.append("Missing active triangle collision: "+body_name)
				continue
			result.repaired_collision[body_name] = {
				"faces": collider.shape.get_faces(),
				"state": [body.global_transform, body.collision_layer, body.collision_mask,
					collider.transform, collider.shape.backface_collision]}
	return result


func detail_selection(mesh: MeshInstance3D) -> Dictionary:
	if mesh == null or not mesh.is_visible_in_tree() or mesh.mesh.get_surface_count() != 1:
		return {}
	var shader := mesh.get_active_material(0) as ShaderMaterial
	if shader == null:
		return {}
	var texture := shader.get_shader_parameter("detail_map") as Texture2D
	var strength: Variant = shader.get_shader_parameter("strength")
	if texture == null or not strength is float:
		return {}
	var name := texture.resource_path.get_file().get_basename()
	if texture.resource_path != "res://assets/materials/surfaces/%s.png" % name:
		return {}
	# The renderer stores this uniform in single precision.
	return {"material": name, "strength": snappedf(strength, 0.000001)}


func inspect_ground_finish(world: Node3D) -> Dictionary:
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, world.city_manifest.ground_finish)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var selections := {}
	if report.get("paving") != null:
		return selections
	for change: Dictionary in report.get("changed_surfaces", []):
		if change.scope != "base":
			continue
		var mesh := world.imported.find_child(change.mesh, true, false) as MeshInstance3D
		selections[change.mesh] = detail_selection(mesh)
	return selections


func inspect_detail_layers(world: Node3D, field: String, placements: String, roles: Array) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, city[field])
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var mounted := {}
	for placement: Dictionary in report[placements]:
		var support_visible := field == "urban_surfaces"
		if not support_visible:
			for i in range(world.replacements.size()):
				if city.visual_overrides[i].get("building_id") == placement.building_id:
					support_visible = world.replacements[i].is_visible_in_tree()
		var surfaces := {}
		for i in range(world.detail_layers.size()):
			if city.visual_layers[i].scene != placement.scene:
				continue
			for role: String in roles:
				var mesh := world.detail_layers[i].find_child(role, true, false) as MeshInstance3D
				if mesh == null or not mesh.is_visible_in_tree() or mesh.mesh.get_surface_count() != 1:
					continue
				var arrays: Array = mesh.mesh.surface_get_arrays(0)
				if mesh.get_active_material(0) is ShaderMaterial:
					surfaces[role] = arrays[Mesh.ARRAY_INDEX].size()/3
		if not support_visible or surfaces.is_empty():
			failures.append("Missing active inherited detail layer " + field + ": " + placement.building_id)
		mounted[placement.building_id] = surfaces
		if roles.size() == 1:
			mounted[placement.building_id] = surfaces.get(roles[0], 0)
			if mounted[placement.building_id] != placement.triangles:
				failures.append("Inherited " + field + " triangle count changed: " + placement.building_id)
	return mounted


func inspect_lettering(world: Node3D) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, city.typography)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var mounted := {}
	for job: Dictionary in report.jobs:
		var found := false
		for i in range(world.detail_layers.size()):
			var entry: Dictionary = city.visual_layers[i]
			if entry.attribution != "typography/ATTRIBUTION.md" or city.files[entry.scene] != city.files[job.target]:
				continue
			var mesh := world.detail_layers[i].find_child(job.role, true, false) as MeshInstance3D
			if mesh == null or not mesh.is_visible_in_tree() or mesh.mesh.get_surface_count() != 1:
				continue
			var arrays: Array = mesh.mesh.surface_get_arrays(0)
			var count: int = arrays[Mesh.ARRAY_INDEX].size()/3
			if mesh.get_active_material(0) is StandardMaterial3D and count == job.new_triangles:
				mounted[entry.scene] = count
				found = true
		if not found:
			failures.append("Missing inherited lettering mesh or clean material: " + job.target)
	return mounted


func inspect_frontage(world: Node3D) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, city.frontage)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var hosts := {}
	for i in range(world.replacements.size()):
		if world.replacements[i].is_visible_in_tree():
			hosts[city.visual_overrides[i].get("building_id", "")] = true
	for row: Dictionary in report.buildings:
		if not hosts.has(row.building_id):
			failures.append("Missing inherited frontage shell: " + row.building_id)
	var mounted := {}
	for i in range(world.detail_layers.size()):
		var entry: Dictionary = city.visual_layers[i]
		if entry.attribution != "frontage/ATTRIBUTION.md":
			continue
		mounted[entry.scene] = styled_triangles(world.detail_layers[i])
	return mounted


func styled_triangles(model: Node3D) -> Dictionary:
	var surfaces := {}
	for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
		if mesh.is_visible_in_tree() and mesh.mesh.get_surface_count() == 1 and mesh.get_active_material(0) is ShaderMaterial:
			var arrays: Array = mesh.mesh.surface_get_arrays(0)
			surfaces[str(mesh.name)] = arrays[Mesh.ARRAY_INDEX].size()/3
	return surfaces


func inspect_vegetation(world: Node3D) -> Dictionary:
	var installed := {}
	var owners := {}
	for i in range(world.detail_layers.size()):
		var entry: Dictionary = world.city_manifest.visual_layers[i]
		if not entry.has("foliage_wind"):
			continue
		var model: Node3D = world.detail_layers[i]
		var controllers: Array = world.foliage_controllers.filter(func(c: Node) -> bool: return c.get_parent() == model)
		if controllers.size() != 1 or controllers[0].get_script() != Wind or installed.has(entry.scene):
			failures.append("Missing or duplicate foliage wind owner: " + entry.scene)
			continue
		var controller: Node = controllers[0]
		var settings: Dictionary = entry.foliage_wind
		var sprays: bool = entry.get("leaf_sprays", false)
		var roles: Array[String] = []
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			var role := str(mesh.name)
			var material := mesh.get_active_material(0) as ShaderMaterial
			if material == null or not mesh.is_visible_in_tree() or mesh.mesh.get_surface_count() != 1:
				failures.append("Missing styled vegetation surface: " + role)
				continue
			if role not in Wind.ROLES:
				if material in controller.materials or not material.get_shader_parameter("detail_map") is Texture2D:
					failures.append("Trunk or planter lost its static finish: " + role)
				continue
			var low := role in ["Vegetation_ground_leaf", "Vegetation_flower", "Vegetation_flower_center"]
			var shader_ok := material.shader == Wind.WindShader
			if sprays and not low:
				shader_ok = material.shader.code.contains("render_mode cull_disabled;") and \
					material.shader.code.contains("if (!FRONT_FACING) { NORMAL = -NORMAL; }")
			if not shader_ok or material not in controller.materials or owners.has(material) or \
					not material.get_shader_parameter("finish_map") is Texture2D or \
					not material.get_shader_parameter("finish_enabled") or \
					mesh.extra_cull_margin + .00001 < settings.amplitude_m + .01:
				failures.append("Inherited wind shader, texture or culling changed: " + role)
			owners[material] = entry.scene
			var expected := {"amplitude_m": settings.amplitude_m * (.3 if low else 1.0),
				"wind_speed": settings.speed, "phase": settings.phase, "wind_time": 0.0,
				"anchor_y_m": .56 if low else 2.2, "bend_height_m": .3 if low else 2.4}
			for key: String in expected:
				var value: Variant = material.get_shader_parameter(key)
				if value == null or not is_equal_approx(value, expected[key]):
					failures.append("Inherited foliage parameter changed: " + role + "/" + key)
			roles.append(role)
		if roles.is_empty() or roles.size() != controller.materials.size():
			failures.append("Foliage material count changed: " + entry.scene)
		# Exercise the actual controller, then restore the capture clock.
		controller.update_time(1.25)
		for material: ShaderMaterial in controller.materials:
			if material.get_shader_parameter("wind_time") != 1.25:
				failures.append("Inactive foliage clock: " + entry.scene)
		controller.update_time(0)
		roles.sort()
		installed[entry.scene] = {"surfaces": styled_triangles(model), "wind_roles": roles, "leaf_sprays": sprays}
	if installed.size() != world.foliage_controllers.size():
		failures.append("Unaccounted foliage wind controller.")
	return installed


func check_ground_contact(world: Node3D, point: Vector3, height: float) -> void:
	var query := PhysicsRayQueryParameters3D.create(point + Vector3.UP * .5, point - Vector3.UP * .5)
	query.exclude = [world.car.get_rid()]
	var hit := world.get_world_3d().direct_space_state.intersect_ray(query)
	if hit.is_empty() or absf(hit.position.y - height) >= .06:
		failures.append("Missing native planting support at " + str(point))


func inspect_planting(world: Node3D) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var planting: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		world.CityPackage.asset_path(world.city_manifest_path, city.natural_planting)))
	var anatomy: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		world.CityPackage.asset_path(world.city_manifest_path, city.natural_tree_anatomy)))
	var roots := {}
	for item: Dictionary in anatomy.objects:
		if not item.street:
			roots[item.identity] = item.roots
	var installed := {}
	for i in range(world.detail_layers.size()):
		var entry: Dictionary = city.visual_layers[i]
		if entry.scene not in planting.scenes.values() or entry.has("foliage_wind"):
			continue
		var model: Node3D = world.detail_layers[i]
		var bank: bool = entry.attribution == "riverfront/ATTRIBUTION.md"
		if installed.has(entry.scene) or not model.find_children("*", "CollisionObject3D", true, false).is_empty():
			failures.append("Duplicated or colliding static planting layer: " + entry.scene)
		var surfaces := {}
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			var role := str(mesh.name)
			if bank and role == "Riverfront_meadow":
				continue
			if not bank and role != "Scenery_bark" and not role.begins_with("Scenery_leaf"):
				continue
			var material := mesh.get_active_material(0) as ShaderMaterial
			if not mesh.is_visible_in_tree() or mesh.mesh.get_surface_count() != 1 or material == null or \
					not material.get_shader_parameter("detail_map") is Texture2D or material.shader == Wind.WindShader or \
					(role.begins_with("Scenery_leaf") and not material.shader.code.contains("cull_disabled")):
				failures.append("Missing static planting surface or texture: " + role)
				continue
			surfaces[role] = mesh.mesh.surface_get_arrays(0)[Mesh.ARRAY_INDEX].size()/3
		var anchors := 0
		var contacts := 0
		var placements: Array = planting.clusters if bank else planting.trees
		for item: Dictionary in placements:
			if not bank and (item.source_id == null or planting.scenes[item.source_scene] != entry.scene):
				continue
			check_ground_contact(world, world.vec(item.position), item.support_y_m)
			anchors += 1
			if not bank:
				for branch: Dictionary in roots[item.identity]:
					var end: Vector3 = world.vec(branch.end)
					check_ground_contact(world, end, end.y + .006)
					contacts += 1
		installed[entry.scene] = {"surfaces": surfaces, "anchors": anchors, "roots": contacts}
	return installed


func inspect_street_life(world: Node3D) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, city.street_life)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var hosts := {}
	for i in range(world.replacements.size()):
		if world.replacements[i].is_visible_in_tree():
			hosts[city.visual_overrides[i].get("building_id", "")] = true
	for row: Dictionary in report.displays:
		if not hosts.has(row.building_id):
			failures.append("Missing inherited storefront shell: " + row.building_id)
	var installed := {}
	for i in range(world.detail_layers.size()):
		var entry: Dictionary = city.visual_layers[i]
		if str(entry.attribution).begins_with("street_life/"):
			installed[entry.scene] = styled_triangles(world.detail_layers[i])
	return installed


func inspect_occupancy(world: Node3D) -> Dictionary:
	var installed := {}
	for i in range(world.detail_layers.size()):
		var entry: Dictionary = world.city_manifest.visual_layers[i]
		if entry.attribution != "occupancy/ATTRIBUTION.md":
			continue
		var model: Node3D = world.detail_layers[i]
		if model.name != "ParkedCars" and model.find_child("ParkedCars", true, false) == null:
			continue
		if not model.find_children("*", "CollisionObject3D", true, false).is_empty():
			failures.append("Inherited parked cars must remain visual-only.")
		installed[entry.scene] = styled_triangles(model)
	return installed


func inspect_scenery_ground(world: Node3D) -> Dictionary:
	var installed := {}
	var roles := ["Scenery_parking", "Scenery_marking", "Scenery_park", "Scenery_grass", "Scenery_woodland", "Scenery_plaza"]
	for i in range(world.detail_layers.size()):
		var entry: Dictionary = world.city_manifest.visual_layers[i]
		if entry.attribution not in ["scenery/ATTRIBUTION.md", "occupancy/ATTRIBUTION.md"]:
			continue
		var counts := styled_triangles(world.detail_layers[i])
		var ground := {}
		for role: String in roles:
			if counts.has(role):
				ground[role] = counts[role]
		if not ground.is_empty():
			installed[entry.scene] = ground
	return installed


func inspect_lamps(world: Node3D) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, city.lamp_props)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var mounted := {}
	for item: Dictionary in report.placements:
		if item.kit == "building_life":
			var visible := false
			for i in range(world.replacements.size()):
				if city.visual_overrides[i].get("building_id") == item.building_id:
					visible = world.replacements[i].is_visible_in_tree()
			if not visible:
				failures.append("Missing visible lamp host: " + item.anchor_id)
		for i in range(world.detail_layers.size()):
			if city.visual_layers[i].scene == item.scene:
				mounted[item.scene] = styled_triangles(world.detail_layers[i])
	return mounted


func inspect_bicycle_racks(world: Node3D) -> Dictionary:
	var mounted := {}
	for i in range(world.detail_layers.size()):
		var entry: Dictionary = world.city_manifest.visual_layers[i]
		if entry.attribution == "furniture_extension/ATTRIBUTION.md":
			mounted[entry.scene] = styled_triangles(world.detail_layers[i]).get("Furniture_metal", 0)
	return mounted


func inspect_intersections(world: Node3D) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, city.intersections)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var mounted := {}
	for junction: Dictionary in report.junctions:
		for item: Dictionary in junction.fixtures:
			var found := false
			for i in range(world.detail_layers.size()):
				var entry: Dictionary = city.visual_layers[i]
				if city.files[entry.scene] != city.files[item.scene]:
					continue
				var model: Node3D = world.detail_layers[i]
				if not model.is_visible_in_tree() or not model.find_children("*", "Light3D", true, false).is_empty():
					continue
				var controllers := model.get_children().filter(func(child: Node) -> bool:
					return child.get_script() != null and child.get_script().resource_path == "res://game/traffic_signal.gd")
				if item.kind == "signal":
					if controllers.size() != 1:
						continue
					var controller: Node = controllers[0]
					var phases := []
					for time: float in [0.0, 14.0, 17.0, 19.0, 33.0, 36.0]:
						controller.update_lenses(time)
						var luminous := []
						for role: String in ["red", "amber", "green"]:
							var lens := model.find_child("Traffic_"+role, true, false) as MeshInstance3D
							if lens != null and lens.is_visible_in_tree():
								var material := lens.get_active_material(0) as StandardMaterial3D
								if material != null and controller.lenses.get(role) == material and material.emission_enabled:
									luminous.append(role)
						phases.append(luminous[0] if luminous.size() == 1 else "")
					controller.update_lenses(0)
					mounted[entry.scene] = {"axis": controller.axis, "phases": phases}
				elif controllers.is_empty():
					mounted[entry.scene] = {"axis": -1, "phases": []}
				found = mounted.has(entry.scene)
				break
			if not found:
				failures.append("Missing inherited intersection control or signal controller: " + item.scene)
	return mounted


func inspect_paving(world: Node3D, path: String) -> Dictionary:
	var report_path: String = world.CityPackage.asset_path(world.city_manifest_path, path)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(report_path))
	var found := {"surfaces": 0, "matched_witnesses": 0}
	var base := world.imported.find_child("mapped_roads", true, false) as MeshInstance3D
	if base == null or base.is_visible_in_tree():
		failures.append("Inherited road replacement did not hide the original road mesh.")
	for edit: Dictionary in world.material_edits:
		var mesh: MeshInstance3D = edit.mesh
		if mesh.name != "sidewalk" or not mesh.is_visible_in_tree() or mesh.get_active_material(edit.surface) != edit.styled:
			continue
		if not edit.styled.get_shader_parameter("use_paving_uv"):
			continue
		found.surfaces += 1
		var arrays: Array = mesh.mesh.surface_get_arrays(edit.surface)
		var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
		var uv: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
		for witness: Dictionary in report.uv_witnesses:
			var point: Vector3 = world.vec(witness.position)
			var expected := Vector2(witness.uv[0], witness.uv[1])
			for i in range(vertices.size()):
				if vertices[i].distance_to(point) < .01 and uv[i].distance_to(expected) < .01:
					found.matched_witnesses += 1
					break
	if found.surfaces != 1 or found.matched_witnesses != report.uv_witnesses.size():
		failures.append("Active paving shader or imported road-local UV witnesses changed.")
	return found


func inspect_asphalt(world: Node3D, street: String) -> Array[String]:
	var original: ShaderMaterial
	for index in range(world.replacements.size()):
		if world.city_manifest.visual_overrides[index].scene != street:
			continue
		var mesh := world.replacements[index].find_child("asphalt", true, false) as MeshInstance3D
		if mesh != null:
			original = mesh.get_active_material(0) as ShaderMaterial
			break
	var names: Array[String] = []
	if original == null:
		failures.append("Paving lost the active inherited asphalt material.")
		return names
	for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
		var label := str(mesh.name)
		if label.begins_with("expansion_") and label.ends_with("_mapped_roads") and mesh.is_visible_in_tree() and \
				mesh.get_active_material(0) == original:
			names.append(label)
	names.sort()
	return names


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() not in [3, 4] or (args.size() == 4 and args[3] not in ["additive_fixtures", "additive_surfaces"]):
		quit(1)
		return
	var snapshots: Array = []
	for uri: String in [args[0], args[1]]:
		var world: Node3D = load("res://game/main.tscn").instantiate()
		world.city_manifest_path = uri
		root.add_child(world)
		await physics_frame
		await physics_frame
		if world.car == null or not world.integration_ready:
			quit(1)
			return
		world.car.automated = true
		freeze(world)
		snapshots.append(inspect_world(world))
		world.queue_free()
		await process_frame
		await physics_frame
	for group: String in ["render", "buildings"]:
		for key: String in snapshots[0][group]:
			if not snapshots[1][group].has(key) or snapshots[0][group][key] != snapshots[1][group][key]:
				failures.append("Inherited "+group+" changed: "+key)
	var added: int = snapshots[1].reviewed_instances-snapshots[0].reviewed_instances
	if (args.size() == 3 and added != 0) or (args.size() == 4 and added <= 0):
		failures.append("Reviewed instance count changed.")
	var lighting_preserved: bool = (snapshots[0].lighting == snapshots[1].lighting and
		float(snapshots[1].shadow_distance)+.001 >= float(snapshots[0].shadow_distance))
	if not lighting_preserved:
		failures.append("Inherited lighting changed or fitted shadow coverage shrank.")
	if snapshots[0].glazing_surfaces != snapshots[1].glazing_surfaces:
		failures.append("Inherited glazing surface inventory changed.")
	for field: String in DETAIL_FIELDS:
		if snapshots[0].has(field) and snapshots[0][field] != snapshots[1].get(field):
			failures.append("Inherited " + field + " inventory changed.")
	var collision_counts := {}
	if snapshots[0].has("repaired_normals"):
		if snapshots[0].repaired_normals != snapshots[1].get("repaired_normals"):
			failures.append("Inherited repaired normals are no longer active.")
	if snapshots[0].has("paving_uv") and snapshots[0].paving_uv != snapshots[1].get("paving_uv"):
		failures.append("Inherited road-local paving is no longer active.")
	if snapshots[0].has("repaired_collision"):
		for body_name: String in snapshots[0].repaired_collision:
			var prior: Dictionary = snapshots[0].repaired_collision[body_name]
			var current: Dictionary = snapshots[1].get("repaired_collision", {}).get(body_name, {})
			var faces: PackedVector3Array = prior.faces
			var candidate_faces: PackedVector3Array = current.get("faces", PackedVector3Array())
			if faces.is_empty() or faces != candidate_faces.slice(0, faces.size()) or prior.state != current.get("state"):
				failures.append("Inherited native terrain or road collision changed: "+body_name)
			collision_counts[body_name] = faces.size()/3
	var report := {"kind": "MAP_GENERATOR_INHERITED_VISUALS", "passed": failures.is_empty(),
		"failures": failures, "inherited_meshes": snapshots[0].render.size(),
		"inherited_building_colliders": snapshots[0].buildings.size(),
		"reviewed_instances": snapshots[0].reviewed_instances, "lighting_preserved": lighting_preserved}
	if args.size() == 4:
		report.added_reviewed_instances = added
	if not snapshots[0].glazing_surfaces.is_empty():
		report.glazing_surfaces = snapshots[0].glazing_surfaces
	for field: String in DETAIL_FIELDS:
		if snapshots[0].has(field):
			report[field] = snapshots[0][field]
	if snapshots[0].has("repaired_normals"):
		report.repaired_normals = snapshots[0].repaired_normals
	if snapshots[0].has("paving_uv"):
		report.paving_uv = snapshots[0].paving_uv
		report.new_asphalt_finish = []
		for label: String in snapshots[1].paving_asphalt:
			if label not in snapshots[0].paving_asphalt:
				report.new_asphalt_finish.append(label)
	if snapshots[0].has("repaired_collision"):
		report.repaired_collision_faces = collision_counts
	var output := FileAccess.open(args[2], FileAccess.WRITE)
	if output == null:
		quit(1)
		return
	output.store_string(JSON.stringify(report, "  ")+"\n")
	print("GENERATOR_PRESERVATION: ", JSON.stringify(report))
	quit(0 if failures.is_empty() else 1)
