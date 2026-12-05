extends SceneTree
## Explicit candidate; inferred mineral surfaces add no collision/controllers.

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
	print(("PASS " if ok else "FAIL ") + message)


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 1:
		quit(1)
		return
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	if not world.city_manifest.has("urban_surfaces"):
		check(false, "urban surface report exists")
		quit(1)
		return
	var city_package = load("res://game/city_package.gd")
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		city_package.asset_path(world.city_manifest_path, world.city_manifest.urban_surfaces)))
	check(not report.collision_changed and not report.map_changed and not report.access_verified,
		"visual-only inferred surface policy retained")
	var triangles := 0
	for item: Dictionary in report.placements:
		var layer: Node3D = null
		for i in range(world.city_manifest.visual_layers.size()):
			if world.city_manifest.visual_layers[i].scene == item.scene:
				layer = world.detail_layers[i]
				break
		check(layer != null, "surface loaded: " + item.anchor_id)
		if layer == null:
			continue
		check(layer.find_children("*", "CollisionObject3D", true, false).is_empty(),
			"surface adds no collision: " + item.anchor_id)
		var count := 0
		var low: Vector3 = world.vec(item.bounds_min)
		var high: Vector3 = world.vec(item.bounds_max)
		for mesh: MeshInstance3D in layer.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				check(mesh.get_active_material(surface) != null, "surface has material")
				var arrays: Array = mesh.mesh.surface_get_arrays(surface)
				var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
				var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
				count += indices.size() / 3
				for vertex in vertices:
					var p: Vector3 = mesh.global_transform * vertex
					if p.x < low.x-.025 or p.y < low.y-.025 or p.z < low.z-.025 \
							or p.x > high.x+.025 or p.y > high.y+.025 or p.z > high.z+.025:
						check(false, "surface remains inside recorded envelope")
						break
		check(count == int(item.triangles), "native triangle count matches report")
		triangles += count
	check(triangles > 0, "urban candidate contains visible mineral geometry")
	print("URBAN_SURFACES_SMOKE: ", failures.size(), " failures; triangles=", triangles)
	quit(0 if failures.is_empty() else 1)
