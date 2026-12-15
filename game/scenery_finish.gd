extends RefCounted
## Execute only the offline, hashed material plan. No runtime role inference.

const Surfaces = preload("res://game/surface_materials.gd")


static func valid_report(report: Variant, city: Dictionary) -> bool:
	if not report is Dictionary or report.get("schema_version") != 1 or report.get("kind") != "SCENERY_MATERIAL_COVERAGE":
		return false
	if not report.get("assignments") is Array or report.assignments.size() > 100000:
		return false
	var scopes := {"base": [city.scene], "override": [], "layer": []}
	for entry: Dictionary in city.visual_overrides:
		scopes.override.append(entry.scene)
	for entry: Dictionary in city.get("visual_layers", []):
		scopes.layer.append(entry.scene)
	var seen := {}
	for row: Variant in report.assignments:
		if not row is Dictionary or not scopes.has(row.get("scope")):
			return false
		if not row.get("scene") in scopes[row.scope] or not row.get("mesh") is String or row.mesh.is_empty():
			return false
		if not row.get("surface") is int and not row.get("surface") is float:
			return false
		if row.surface != int(row.surface) or row.surface < 0 or row.surface > 255:
			return false
		if not row.get("material_name") is String or row.get("mode") not in ["detail", "special", "standard"]:
			return false
		if not Surfaces.valid_selection({"surface": row.get("selection")}):
			return false
		if row.has("paving_asphalt_source") and (row.scope != "base" or row.surface != 0 or row.mode != "special" or
				not row.mesh.begins_with("expansion_") or not row.mesh.ends_with("_mapped_roads") or
				not row.paving_asphalt_source in scopes.override or not city.get("rendering_repairs", {}).has("paving_uv")):
			return false
		var key := JSON.stringify([row.scope, row.scene, row.mesh, row.surface])
		if seen.has(key):
			return false
		seen[key] = true
	return true


static func prepare(world: Node3D) -> bool:
	if not world.city_manifest.has("scenery_finish"):
		return true
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(world.CityPackage.asset_path(
		world.city_manifest_path, world.city_manifest.scenery_finish)))
	var models := {"base": {world.city_manifest.scene: [world.imported]}, "override": {}, "layer": {}}
	for scope: String in ["override", "layer"]:
		var entries: Array = world.city_manifest.visual_overrides if scope == "override" else world.city_manifest.get("visual_layers", [])
		var nodes: Array = world.replacements if scope == "override" else world.detail_layers
		for i in range(entries.size()):
			var scene: String = entries[i].scene
			if not models[scope].has(scene):
				models[scope][scene] = []
			models[scope][scene].append(nodes[i])
	var cached := {}
	var special_seen := {}
	for row: Dictionary in report.assignments:
		var matches := 0
		for model: Node3D in models[row.scope][row.scene]:
			var meshes: Array = model.find_children("*", "MeshInstance3D", true, false)
			if model is MeshInstance3D:
				meshes.append(model)
			for mesh: MeshInstance3D in meshes:
				if str(mesh.name) != row.mesh:
					continue
				var index := int(row.surface)
				if index >= mesh.mesh.get_surface_count():
					push_error("Scenery finish surface disappeared: " + row.mesh)
					return false
				var source: Material = mesh.mesh.surface_get_material(index)
				if source == null or (not row.material_name.is_empty() and source.resource_name != row.material_name):
					push_error("Scenery finish source material changed: " + row.mesh)
					return false
				var active: Material = mesh.get_active_material(index)
				for edit: Dictionary in world.material_edits:
					if edit.mesh == mesh and edit.surface == index:
						active = edit.styled
				if row.has("paving_asphalt_source"):
					active = inherited_asphalt(world, models.override[row.paving_asphalt_source], report.assignments, row)
					if active == null:
						push_error("Added road lost its inherited asphalt material: " + row.mesh)
						return false
					world.material_edits.append({"mesh": mesh, "surface": index,
						"original": mesh.get_surface_override_material(index), "styled": active, "category": "surface"})
				if row.mode == "special":
					if not active is ShaderMaterial:
						push_error("Scenery finish expected an existing special shader: " + row.mesh)
						return false
					if not special_seen.has(active):
						Surfaces.configure_special(active, row.selection)
						world.scenery_shader_edits.append(active)
						special_seen[active] = true
				elif row.mode == "standard":
					if not active is StandardMaterial3D:
						push_error("Scenery finish must retain its standard controller material.")
						return false
					Surfaces.apply_standard_detail(active, row.selection.material, float(row.selection.strength), true)
					world.scenery_standard_edits.append(active)
				else:
					if not Surfaces.eligible(active):
						push_error("Scenery finish refused to replace a custom material: " + row.mesh)
						return false
					# Share by actual visual properties, not per-face resource ID.
					var key := JSON.stringify([row.selection, active.albedo_color.to_html(),
						active.roughness, active.metallic, active.metallic_specular, active.cull_mode])
					if not cached.has(key):
						cached[key] = Surfaces.create(active, row.selection)
					world.material_edits.append({"mesh": mesh, "surface": index,
						"original": mesh.get_surface_override_material(index),
						"styled": cached[key], "category": "scenery_detail"})
				matches += 1
		if matches == 0:
			push_error("Scenery finish target missing after import: " + row.mesh)
			return false
		world.scenery_finish_targets += matches
	return true


static func inherited_asphalt(world: Node3D, models: Array, assignments: Array, row: Dictionary) -> ShaderMaterial:
	if models.size() != 1 or not assignments.any(func(source: Dictionary) -> bool:
		return source.scope == "override" and source.scene == row.paving_asphalt_source and source.mesh == "asphalt" and \
			source.surface == 0 and source.mode == "special" and source.selection == row.selection):
		return null
	var mesh := models[0].find_child("asphalt", true, false) as MeshInstance3D
	for edit: Dictionary in world.material_edits:
		if mesh != null and edit.mesh == mesh and edit.surface == 0 and edit.get("category") == "surface":
			var material := edit.styled as ShaderMaterial
			if material != null and material.shader == world.UrbanSurface and material.get_shader_parameter("surface_kind") == 0:
				return material
	return null
