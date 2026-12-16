extends SceneTree
## Offline exporter only. Reuses the exact driving-car kit, then batches static meshes.

const CarVisual = preload("res://game/car_visual.gd")
var plan_path := ""
var output_path := ""
var portable_materials := false


func _initialize() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--plan="):
			plan_path = arg.trim_prefix("--plan=")
		if arg.begins_with("--output="):
			output_path = arg.trim_prefix("--output=")
		if arg == "--portable-materials":
			portable_materials = true
	call_deferred("run")


func run() -> void:
	var plan: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(plan_path))
	var groups := {}
	var total_triangles := 0
	for spec: Dictionary in plan.vehicles:
		var car := Node3D.new()
		car.set_script(CarVisual)
		root.add_child(car)
		car.position = Vector3(spec.position[0], spec.position[1], spec.position[2])
		car.rotation.y = deg_to_rad(float(spec.yaw_deg))
		# Preserve wheel-ground contact when varying dimensions.
		car.scale = Vector3(float(spec.scale), 1, float(spec.scale))
		car.materials.paint.albedo_color = Color(spec.paint)
		car.materials.roof.albedo_color = Color(spec.paint).lightened(.16)
		for instance: MeshInstance3D in car.find_children("*", "MeshInstance3D", true, false):
			var material := instance.get_active_material(0) as StandardMaterial3D
			var key := material.resource_name + ":" + material.albedo_color.to_html() + ":" + str(material.roughness)
			if not groups.has(key):
				if portable_materials:
					# Keep the geometry and palette while letting the shared
					# scenery material coverage own the portable finish.
					material = material.duplicate() as StandardMaterial3D
					material.albedo_texture = null
					material.normal_enabled = false
					material.normal_texture = null
					material.uv1_scale = Vector3.ONE
				groups[key] = {"material": material, "vertices": PackedVector3Array(),
					"normals": PackedVector3Array()}
			var group: Dictionary = groups[key]
			for surface in range(instance.mesh.get_surface_count()):
				var arrays: Array = instance.mesh.surface_get_arrays(surface)
				var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
				var normals: PackedVector3Array = arrays[Mesh.ARRAY_NORMAL]
				var indices := PackedInt32Array()
				if arrays[Mesh.ARRAY_INDEX] is PackedInt32Array:
					indices = arrays[Mesh.ARRAY_INDEX]
				var transform := instance.global_transform
				var normal_basis := transform.basis.inverse().transposed()
				var count := indices.size() if not indices.is_empty() else vertices.size()
				for i in range(count):
					var index := indices[i] if not indices.is_empty() else i
					group.vertices.append(transform * vertices[index])
					group.normals.append((normal_basis * normals[index]).normalized())
				total_triangles += count / 3
		car.free()
	if total_triangles > 65000 or plan.vehicles.is_empty():
		push_error("Empty or over-budget parked-car export.")
		quit(1)
		return
	var model := Node3D.new()
	model.name = "ParkedCars"
	root.add_child(model)
	var batch := 0
	for group: Dictionary in groups.values():
		var arrays: Array = []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = group.vertices
		arrays[Mesh.ARRAY_NORMAL] = group.normals
		var mesh := ArrayMesh.new()
		mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
		mesh.surface_set_material(0, group.material)
		var instance := MeshInstance3D.new()
		instance.name = "ParkedCars_%02d" % batch
		instance.mesh = mesh
		model.add_child(instance)
		instance.owner = model
		batch += 1
	var document := GLTFDocument.new()
	if portable_materials:
		document.root_node_mode = GLTFDocument.ROOT_NODE_MODE_KEEP_ROOT
	var state := GLTFState.new()
	var error := document.append_from_scene(model, state)
	if error == OK:
		error = document.write_to_filesystem(state, output_path)
	if error != OK:
		push_error("Parked-car glTF export failed: " + str(error))
		quit(1)
		return
	print("PARKED_CARS_EXPORTED: %d vehicles / %d triangles / %d material batches" % [
		plan.vehicles.size(), total_triangles, groups.size()])
	quit(0)
