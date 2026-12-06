extends SceneTree
## Verify imported mapped-width visual overlays against actual inherited ground.

var failures: Array[String] = []
var buckets: Dictionary = {}


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
		print("FAIL ", message)


func _initialize() -> void:
	call_deferred("run")


func index_ground(world: Node3D) -> void:
	var references := 0
	var expansion := RegEx.new()
	expansion.compile("^expansion_[0-9a-f]{16}_")
	for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
		var name := str(mesh.name)
		name = expansion.sub(name, "")
		if not (name == "elevation_ground" or name.begins_with("elevation_ground_") or name == "inferred_flat_ground" or name == "inferred_land" or name.begins_with("inferred_land_")):
			continue
		for surface in range(mesh.mesh.get_surface_count()):
			var arrays := mesh.mesh.surface_get_arrays(surface)
			var points: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
			var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
			if indices.is_empty():
				for index in range(points.size()):
					indices.append(index)
			for index in range(0, indices.size(), 3):
				var a: Vector3 = mesh.global_transform*points[indices[index]]
				var b: Vector3 = mesh.global_transform*points[indices[index+1]]
				var c: Vector3 = mesh.global_transform*points[indices[index+2]]
				var low := Vector2i(floori(minf(a.x, minf(b.x, c.x))/16), floori(minf(a.z, minf(b.z, c.z))/16))
				var high := Vector2i(floori(maxf(a.x, maxf(b.x, c.x))/16), floori(maxf(a.z, maxf(b.z, c.z))/16))
				if (high.x-low.x+1)*(high.y-low.y+1) > 4096:
					check(false, "native ground indexing cell budget")
					return
				for x in range(low.x, high.x+1):
					for z in range(low.y, high.y+1):
						var key := Vector2i(x, z)
						if not buckets.has(key):
							buckets[key] = []
						buckets[key].append([a, b, c])
						references += 1
						if references > 262144:
							check(false, "native ground indexing reference budget")
							return


func height_error(point: Vector3, offset: float) -> float:
	var error := INF
	var key := Vector2i(floori(point.x/16), floori(point.z/16))
	for triangle: Array in buckets.get(key, []):
		var a: Vector3 = triangle[0]
		var u: Vector3 = triangle[1]-a
		var v: Vector3 = triangle[2]-a
		var det := u.x*v.z-v.x*u.z
		if absf(det) < 1e-9:
			continue
		var s := ((point.x-a.x)*v.z-(point.z-a.z)*v.x)/det
		var t := (u.x*(point.z-a.z)-u.z*(point.x-a.x))/det
		if s >= -.00001 and t >= -.00001 and s+t <= 1.00001:
			error = minf(error, absf(point.y-(a.y+s*u.y+t*v.y+offset)))
	return error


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
	check(world.integration_ready, "mapped sidewalk city initialized")
	world.process_mode = Node.PROCESS_MODE_DISABLED
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		args[0].get_base_dir()+"/"+str(world.city_manifest.terrain_sidewalks)))
	index_ground(world)
	var checked := 0
	var checked_vertices := 0
	for item: Dictionary in report.placements:
		var model: Node3D = null
		for index in range(world.city_manifest.visual_layers.size()):
			if world.city_manifest.visual_layers[index].scene == item.scene:
				model = world.detail_layers[index]
				break
		check(model != null, "mapped sidewalk tile loaded")
		if model == null:
			continue
		check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "no sidewalk collision")
		check(model.find_children("*", "Light3D", true, false).is_empty(), "no sidewalk active light")
		var low := Vector3(INF, INF, INF)
		var high := Vector3(-INF, -INF, -INF)
		var triangle_count := 0
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				var material := mesh.mesh.surface_get_material(surface)
				check(material != null and material.resource_name == "sidewalk", "shared sidewalk material ownership")
				var arrays := mesh.mesh.surface_get_arrays(surface)
				var points: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
				var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
				triangle_count += int((indices.size() if not indices.is_empty() else points.size())/3)
				for local: Vector3 in points:
					var point := mesh.global_transform*local
					low = low.min(point)
					high = high.max(point)
					check(height_error(point, float(item.support.offset_m)) < .0003, "tile follows imported ground, not flat/guessed support")
					checked_vertices += 1
		check(low.distance_to(world.vec(item.bounds_min)) < .0003 and high.distance_to(world.vec(item.bounds_max)) < .0003,
			"imported sidewalk bounds retained")
		check(triangle_count == int(item.triangles), "complete bounded sidewalk tile triangles")
		checked += 1
	print("TERRAIN_SIDEWALKS: ", JSON.stringify({"kind": "NATIVE_TERRAIN_SIDEWALKS",
		"passed": failures.is_empty(), "tiles": checked, "vertices": checked_vertices, "failures": failures}))
	quit(0 if failures.is_empty() else 1)
