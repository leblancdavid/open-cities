extends Node3D
## Original low-poly compact. Visual-only: no city data or physics bodies.

const TIRE_RADIUS := 0.35
var wheels: Array[Node3D] = []
var front_axles: Array[Node3D] = []
var brake_material: StandardMaterial3D
var wheel_angle := 0.0
var braking := false
var materials: Dictionary = {}


func _ready() -> void:
	name = "CarVisual"
	var finish_roles: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(
		"res://config/scenery_materials.json")).vehicle_roles
	for entry: Array in [
			["paint", "#cb6744", 0.48], ["roof", "#e4c99b", 0.65],
			["glass", "#263e4a", 0.24], ["trim", "#243039", 0.8],
			["tire", "#20262a", 0.95], ["alloy", "#a4adb0", 0.42],
			["headlamp", "#f2e5b6", 0.3], ["tail", "#8e302d", 0.4]]:
		var mat := StandardMaterial3D.new()
		mat.albedo_color = Color(entry[1])
		mat.roughness = entry[2]
		mat.resource_name = "Car_" + str(entry[0])
		preload("res://game/surface_materials.gd").apply_standard_detail(mat, finish_roles[entry[0]], 0.45)
		materials[entry[0]] = mat
	brake_material = materials.tail
	build_body()
	build_cabin()
	build_details()
	for x: float in [-0.84, 0.84]:
		for z: float in [-1.05, 1.05]:
			build_wheel(x, z)


func face(vertices: Array, outward: Vector3, surface: SurfaceTool) -> void:
	var points := vertices.duplicate()
	var normal: Vector3 = (points[1]-points[0]).cross(points[2]-points[0]).normalized()
	if normal.dot(outward) < 0:
		points.reverse()
		normal = -normal
	for i in range(1, points.size()-1):
		# Godot front faces are clockwise; normals still point outwards.
		for index: int in [0, i+1, i]:
			surface.set_normal(normal)
			surface.add_vertex(points[index])


func mesh_part(part_name: String, faces: Array, role: String) -> MeshInstance3D:
	var surface := SurfaceTool.new()
	surface.begin(Mesh.PRIMITIVE_TRIANGLES)
	for item: Array in faces:
		face(item[0], item[1], surface)
	var instance := MeshInstance3D.new()
	instance.name = part_name
	instance.mesh = surface.commit()
	instance.material_override = materials[role]
	add_child(instance)
	return instance


func box(part_name: String, size: Vector3, at: Vector3, role: String) -> MeshInstance3D:
	var instance := MeshInstance3D.new()
	instance.name = part_name
	var mesh := BoxMesh.new()
	mesh.size = size
	instance.mesh = mesh
	instance.position = at
	instance.material_override = materials[role]
	add_child(instance)
	return instance


func build_body() -> void:
	# Side profile has real open wheel arches, not dark rectangles on a box.
	var profile := PackedVector2Array([Vector2(-1.64, -0.20), Vector2(-1.46, -0.20)])
	for axle: float in [-1.05, 1.05]:
		for i in range(13):
			var angle := PI-float(i)*PI/12
			profile.append(Vector2(axle+cos(angle)*0.395, -0.09+sin(angle)*0.395))
		if axle < 0:
			profile.append(Vector2(-0.655, -0.20))
			profile.append(Vector2(0.655, -0.20))
	profile.append_array(PackedVector2Array([
		Vector2(1.46, -0.20), Vector2(1.64, -0.16), Vector2(1.64, 0.24),
		Vector2(1.47, 0.36), Vector2(-1.35, 0.36), Vector2(-1.64, 0.24)]))
	var indices := Geometry2D.triangulate_polygon(profile)
	assert(not indices.is_empty())
	var faces: Array = []
	for side: float in [-1, 1]:
		for i in range(0, indices.size(), 3):
			var triangle: Array = []
			for j in range(3):
				var p := profile[indices[i+j]]
				triangle.append(Vector3(side*0.8, p.y, p.x))
			faces.append([triangle, Vector3(side, 0, 0)])
	for i in profile.size():
		var a := profile[i]
		var b := profile[(i+1)%profile.size()]
		var edge := b-a
		faces.append([[Vector3(-0.8, a.y, a.x), Vector3(0.8, a.y, a.x),
			Vector3(0.8, b.y, b.x), Vector3(-0.8, b.y, b.x)],
			Vector3(0, -edge.x, edge.y)])
	mesh_part("ArchedBody", faces, "paint")


func build_cabin() -> void:
	var a := Vector3(-0.73, 0.37, -0.68)
	var b := Vector3(0.73, 0.37, -0.68)
	var c := Vector3(-0.64, 0.89, -0.28)
	var d := Vector3(0.64, 0.89, -0.28)
	var e := Vector3(-0.73, 0.37, 1.18)
	var f := Vector3(0.73, 0.37, 1.18)
	var g := Vector3(-0.64, 0.89, 0.68)
	var h := Vector3(0.64, 0.89, 0.68)
	mesh_part("CabinFrame", [[[a, b, d, c], Vector3.FORWARD],
		[[e, g, h, f], Vector3.BACK], [[a, c, g, e], Vector3.LEFT],
		[[b, f, h, d], Vector3.RIGHT]], "paint")
	mesh_part("Roof", [[[c, d, h, g], Vector3.UP]], "roof")
	# Insets are coplanar with their frame plus a small normal offset.
	var wind_normal := Vector3(0, 0.4, -0.52).normalized()*0.006
	mesh_part("Windshield", [[[Vector3(-0.65, 0.42, -0.6415)+wind_normal,
		Vector3(0.65, 0.42, -0.6415)+wind_normal,
		Vector3(0.58, 0.83, -0.3262)+wind_normal,
		Vector3(-0.58, 0.83, -0.3262)+wind_normal], Vector3.FORWARD]], "glass")
	var rear_normal := Vector3(0, 0.5, 0.52).normalized()*0.006
	mesh_part("RearWindow", [[[Vector3(-0.65, 0.42, 1.1319)+rear_normal,
		Vector3(-0.58, 0.83, 0.7377)+rear_normal,
		Vector3(0.58, 0.83, 0.7377)+rear_normal,
		Vector3(0.65, 0.42, 1.1319)+rear_normal], Vector3.BACK]], "glass")
	for side: float in [-1, 1]:
		var windows: Array = []
		for outline: Array in [
				[Vector2(-0.57, 0.43), Vector2(-0.27, 0.83), Vector2(0.13, 0.83), Vector2(0.13, 0.43)],
				[Vector2(0.23, 0.43), Vector2(0.23, 0.83), Vector2(0.65, 0.83), Vector2(1.04, 0.43)]]:
			var points: Array = []
			for p: Vector2 in outline:
				var x := 0.73-(p.y-0.37)*0.09/0.52+0.006
				points.append(Vector3(side*x, p.y, p.x))
			windows.append([points, Vector3(side, 0, 0)])
		mesh_part("SideWindowsLeft" if side < 0 else "SideWindowsRight", windows, "glass")


func build_details() -> void:
	box("FrontBumper", Vector3(1.57, 0.105, 0.10), Vector3(0, -0.10, -1.65), "trim")
	box("RearBumper", Vector3(1.57, 0.105, 0.10), Vector3(0, -0.10, 1.65), "trim")
	box("Grille", Vector3(0.66, 0.12, 0.025), Vector3(0, 0.10, -1.655), "trim")
	box("RearPlate", Vector3(0.32, 0.13, 0.025), Vector3(0, 0.10, 1.655), "roof")
	for side: float in [-1, 1]:
		box("Headlamp", Vector3(0.34, 0.15, 0.028), Vector3(side*0.57, 0.13, -1.66), "headlamp")
		box("TailLamp", Vector3(0.25, 0.16, 0.028), Vector3(side*0.64, 0.13, 1.66), "tail")
		box("Sill", Vector3(0.035, 0.07, 1.25), Vector3(side*0.813, -0.13, 0), "trim")
		box("DoorHandle", Vector3(0.025, 0.035, 0.16), Vector3(side*0.818, 0.30, 0.03), "trim")
		box("MirrorArm", Vector3(0.16, 0.035, 0.035), Vector3(side*0.78, 0.43, -0.50), "trim")
		box("Mirror", Vector3(0.13, 0.11, 0.18), Vector3(side*0.87, 0.46, -0.50), "paint")


func build_wheel(x: float, z: float) -> void:
	var axle := Node3D.new()
	axle.name = ("Front" if z < 0 else "Rear")+("Left" if x < 0 else "Right")
	axle.position = Vector3(x, -0.09, z)
	add_child(axle)
	if z < 0:
		front_axles.append(axle)
	var spin := Node3D.new()
	spin.name = "Spin"
	axle.add_child(spin)
	wheels.append(spin)
	for role: String in ["tire", "alloy"]:
		var instance := MeshInstance3D.new()
		var cylinder := CylinderMesh.new()
		cylinder.top_radius = TIRE_RADIUS if role == "tire" else 0.20
		cylinder.bottom_radius = cylinder.top_radius
		cylinder.height = 0.20 if role == "tire" else 0.012
		cylinder.radial_segments = 16
		instance.mesh = cylinder
		instance.rotation.z = PI/2
		if role == "alloy":
			instance.position.x = signf(x)*0.108
		instance.material_override = materials[role]
		spin.add_child(instance)
	# A dark hub stripe makes rotation readable without a detailed wheel mesh.
	var spoke := MeshInstance3D.new()
	var spoke_mesh := BoxMesh.new()
	spoke_mesh.size = Vector3(0.014, 0.07, 0.32)
	spoke.mesh = spoke_mesh
	spoke.position.x = signf(x)*0.117
	spoke.material_override = materials.trim
	spin.add_child(spoke)


func update_motion(speed: float, steering: float, throttle: float, delta: float) -> void:
	wheel_angle = fposmod(wheel_angle+speed*delta/TIRE_RADIUS, TAU)
	for wheel: Node3D in wheels:
		wheel.rotation.x = wheel_angle
	for axle: Node3D in front_axles:
		axle.rotation.y = -steering*0.52
	braking = absf(speed) > 0.2 and (absf(throttle) < 0.01 or throttle*speed < 0)
	brake_material.albedo_color = Color("#ed5544") if braking else Color("#8e302d")


func reset_motion() -> void:
	wheel_angle = 0
	update_motion(0, 0, 0, 0)
