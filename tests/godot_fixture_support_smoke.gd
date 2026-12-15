extends SceneTree
## Native imported geometry/support probes, not automatic foundation/access approval.

var failures: Array[String] = []


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
		print("FAIL ", message)


func _initialize() -> void:
	call_deferred("run")


func paving_triangles(world: Node3D) -> Array:
	var result: Array = []
	var models: Array = world.replacements.duplicate()
	for index in range(world.city_manifest.get("visual_layers", []).size()):
		var entry: Dictionary = world.city_manifest.visual_layers[index]
		if ((entry.get("kind", "") == "authored_sidewalk_support" and entry.get("reviewed", false) == true) or
				(entry.get("kind", "") == "terrain_sidewalk_support" and entry.get("road_fixture_support", true) == true)):
			models.append(world.detail_layers[index])
	for model: Node3D in models:
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				var material := mesh.mesh.surface_get_material(surface)
				if material == null or material.resource_name != "sidewalk":
					continue
				var arrays := mesh.mesh.surface_get_arrays(surface)
				var points: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
				var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
				if indices.is_empty():
					for index in range(points.size()):
						indices.append(index)
				for index in range(0, indices.size(), 3):
					result.append([mesh.global_transform * points[indices[index]],
						mesh.global_transform * points[indices[index+1]],
						mesh.global_transform * points[indices[index+2]]])
	return result


func heights_at(triangles: Array, x: float, z: float) -> Array[float]:
	var result: Array[float] = []
	for triangle: Array in triangles:
		var a: Vector3 = triangle[0]
		var u: Vector3 = triangle[1]-a
		var v: Vector3 = triangle[2]-a
		var det := u.x*v.z-v.x*u.z
		if absf(det) < 1e-9:
			continue
		var s := ((x-a.x)*v.z-(z-a.z)*v.x)/det
		var t := (u.x*(z-a.z)-u.z*(x-a.x))/det
		if s >= -.00001 and t >= -.00001 and s+t <= 1.00001:
			result.append(a.y+s*u.y+t*v.y)
	return result


func rack_feet(world: Node3D, triangles: Array) -> Dictionary:
	var city: Dictionary = world.city_manifest
	var path: String = world.CityPackage.asset_path(world.city_manifest_path, city.expansion)
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var proof: Dictionary = report.reviewed_preservation.finish_contracts.furniture_extension
	var checked := {}
	for rack: Dictionary in proof.bindings:
		var model: Node3D = null
		for i in range(world.detail_layers.size()):
			if city.visual_layers[i].scene == rack.scene:
				model = world.detail_layers[i]
				break
		check(model != null and model.is_visible_in_tree(), "bicycle rack loaded")
		if model == null:
			continue
		check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "visual-only bicycle rack")
		check(model.find_children("*", "Light3D", true, false).is_empty(), "unlit bicycle rack")
		var vertices: Array[Vector3] = []
		var lowest := INF
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				for point: Vector3 in mesh.mesh.surface_get_arrays(surface)[Mesh.ARRAY_VERTEX]:
					var vertex := mesh.global_transform * point
					lowest = minf(lowest, vertex.y)
					vertices.append(vertex)
		checked[rack.scene] = 0
		for foot: Dictionary in rack.feet:
			check(absf(lowest-float(foot.elevation_m)) <= .0002, "imported bicycle rack foot elevation")
			var center := Vector2.ZERO
			var probes: Array = foot.footprint.slice(0, -1)
			for point: Array in probes:
				var xy := Vector2(point[0], point[1])
				center += xy
				var found := false
				for vertex: Vector3 in vertices:
					if absf(vertex.y-lowest) <= .0002 and Vector2(vertex.x, vertex.z).distance_to(xy) <= .0002:
						found = true
						break
				check(found, "imported bicycle rack foot corner")
			center /= float(probes.size())
			probes.append([center.x, center.y])
			for point: Array in probes:
				var heights := heights_at(triangles, float(point[0]), float(point[1]))
				check(not heights.is_empty(), "native sidewalk supports bicycle rack foot probe")
				for height in heights:
					check(absf(height-lowest) <= .0002, "bicycle rack foot meets exported sidewalk")
			checked[rack.scene] += 1
	return checked


func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() not in [1, 2] or (args.size() == 2 and args[1] not in [
			"graded_furniture", "graded_wayfinding", "preserve_lamps", "preserve_racks"]):
		quit(1)
		return
	var world: Node3D = load("res://game/main.tscn").instantiate()
	world.city_manifest_path = args[0]
	root.add_child(world)
	await physics_frame
	await physics_frame
	check(world.integration_ready, "city initialization")
	world.process_mode = Node.PROCESS_MODE_DISABLED
	var triangles := paving_triangles(world)
	if args.size() == 2 and args[1] == "preserve_racks":
		var feet := rack_feet(world, triangles)
		print("BICYCLE_RACK_SUPPORT: ", JSON.stringify({"kind": "EXPORTED_BICYCLE_RACK_SUPPORT",
			"passed": failures.is_empty(), "feet": feet, "failures": failures}))
		quit(0 if failures.is_empty() else 1)
		return
	var preserve_lamps := args.size() == 2 and args[1] == "preserve_lamps"
	var report_key := args[1] if args.size() == 2 and not preserve_lamps else "lamp_props"
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		args[0].get_base_dir()+"/"+str(world.city_manifest[report_key])))
	var checked := 0
	var legacy_checked := 0
	for item: Dictionary in report.placements:
		var model: Node3D = null
		for index in range(world.city_manifest.get("visual_layers", []).size()):
			if world.city_manifest.visual_layers[index].scene == item.scene:
				model = world.detail_layers[index]
				break
		check(model != null, "fixture loaded: "+str(item.anchor_id))
		if model == null:
			continue
		check(model.find_children("*", "Light3D", true, false).is_empty(), "unlit fixture")
		check(model.find_children("*", "CollisionObject3D", true, false).is_empty(), "visual-only fixture")
		var support: Dictionary = item.support
		var legacy: bool = preserve_lamps and item.kit == "street_furniture" and not support.has("method")
		if legacy:
			legacy_checked += 1
		elif support.get("method", "") == "whole_base_clipped_exported_triangles":
			checked += 1
			check(str(support.get("support_sha256", "")).length() == 64, "local support fingerprint")
		else:
			continue
		var lowest := INF
		for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
			for surface in range(mesh.mesh.get_surface_count()):
				for point: Vector3 in mesh.mesh.surface_get_arrays(surface)[Mesh.ARRAY_VERTEX]:
					lowest = minf(lowest, (mesh.global_transform*point).y)
		check(absf(lowest-float(item.position[1])) < .0002, "imported rigid base elevation")
		var probes: Array = []
		var maximum := float(support.elevation_m) + float(support.relief_m)
		if legacy:
			for x: float in [-.16, .16]:
				for z: float in [-.16, .16]:
					probes.append([item.position[0]+x*item.tangent[0]+z*item.outward[0],
						item.position[2]+x*item.tangent[1]+z*item.outward[1]])
		else:
			probes = support.footprint.duplicate()
			maximum = float(support.maximum_elevation_m)
		probes.append([item.position[0], item.position[2]])
		for point: Array in probes:
			var heights := heights_at(triangles, float(point[0]), float(point[1]))
			check(not heights.is_empty(), "native exported paving supports base probe")
			for height in heights:
				check(height+.0002 >= lowest and height <= maximum+.0002,
					"native support agrees with qualified base relief")
	print("FIXTURE_SUPPORT: ", JSON.stringify({"kind": "EXPORTED_FIXTURE_SUPPORT", "passed": failures.is_empty(),
		"qualified_street_bases": checked, "legacy_street_bases": legacy_checked, "failures": failures}))
	quit(0 if failures.is_empty() else 1)
