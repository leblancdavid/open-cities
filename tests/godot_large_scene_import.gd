extends SceneTree
## Check the actual editor imports, including scenes kept only as history.


func read_meshes(path: String) -> Dictionary:
	var packed := ResourceLoader.load(path, "PackedScene", ResourceLoader.CACHE_MODE_IGNORE) as PackedScene
	if packed == null:
		return {}
	var model := packed.instantiate() as Node3D
	if model == null:
		return {}
	var counts := {}
	var valid := model.transform == Transform3D.IDENTITY and model.visible and model.get_child_count() > 0
	for node in model.get_children():
		var instance := node as MeshInstance3D
		if (instance == null or instance.mesh == null or not instance.visible or
				instance.transform != Transform3D.IDENTITY or instance.get_child_count() != 0 or
				instance.mesh.get_surface_count() != 1 or counts.has(str(instance.name))):
			valid = false
			break
		var material := instance.get_active_material(0) as StandardMaterial3D
		var arrays := instance.mesh.surface_get_arrays(0)
		var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
		if (material == null or material.resource_name != str(instance.name) or
				material.cull_mode != BaseMaterial3D.CULL_DISABLED or indices.is_empty() or indices.size() % 3 != 0):
			valid = false
			break
		counts[str(instance.name)] = int(indices.size() / 3)
	model.free()
	return counts if valid else {}


func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 2:
		quit(1)
		return
	var results := {}
	for path in args.slice(1):
		var meshes := read_meshes(path)
		if meshes.is_empty() or results.has(path):
			print("FAIL invalid large imported scene: ", path)
			quit(1)
			return
		results[path] = {"sha256": FileAccess.get_sha256(path), "meshes": meshes}
	var file := FileAccess.open(args[0], FileAccess.WRITE)
	if file == null:
		quit(1)
		return
	file.store_string(JSON.stringify(results))
	file.close()
	quit(0)
