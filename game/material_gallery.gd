extends Node3D
## Synthetic, city-independent material review. Space: detail; L: lighting.

const Surfaces = preload("res://game/surface_materials.gd")
var samples: Array[MeshInstance3D] = []
var originals: Array[StandardMaterial3D] = []
var detailed: Array[ShaderMaterial] = []
var textured := true
var light_index := 0
var sun: DirectionalLight3D
var environment: Environment
var camera: Camera3D
var status: Label


func _ready() -> void:
	var world_environment := WorldEnvironment.new()
	environment = Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color("#a9bcc7")
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color("#b8c7d4")
	world_environment.environment = environment
	add_child(world_environment)
	sun = DirectionalLight3D.new()
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 100
	add_child(sun)
	var colors := {"plaster": Color("#c4b9a7"), "concrete": Color("#a7aaa5"),
		"masonry": Color("#a76e55"), "wood": Color("#8c7052"),
		"metal": Color("#879da0"), "roof": Color("#646b6e"), "ground": Color("#6f7064"),
		"foliage": Color("#657c48"), "fabric": Color("#b4a48a"), "paper": Color("#d7d1bf"),
		"rubber": Color("#35393c"), "plastic": Color("#6a7a80"), "glass": Color("#7d9ba6"),
		"ceramic": Color("#a09c8b")}
	var index := 0
	for id: String in Surfaces.catalog():
		var spec: Dictionary = Surfaces.catalog()[id]
		var source := StandardMaterial3D.new()
		source.albedo_color = colors[spec.family]
		if id.begins_with("asphalt"):
			source.albedo_color = Color("#565c60")
		if id == "grass_short":
			source.albedo_color = Color("#657c48")
		source.roughness = 0.9
		var sample := MeshInstance3D.new()
		var box := BoxMesh.new()
		box.size = Vector3(2.8, 2.4, 1.8)
		sample.mesh = box
		sample.position = Vector3((index % 7) * 3.8, 1.2, floori(index / 7.0) * 4.6)
		sample.rotation.y = 0.12
		add_child(sample)
		samples.append(sample)
		originals.append(source)
		detailed.append(Surfaces.create(source, {"material": id, "strength": 0.85}))
		var label := Label3D.new()
		label.text = id.replace("_", " ")
		label.font_size = 34
		label.pixel_size = 0.005
		label.position = sample.position + Vector3(0, 1.55, 0)
		label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
		add_child(label)
		index += 1
	var floor_mesh := MeshInstance3D.new()
	var floor_box := BoxMesh.new()
	var rows := ceili(samples.size() / 7.0)
	floor_box.size = Vector3(29, 0.2, rows * 4.6 + 4)
	floor_mesh.mesh = floor_box
	floor_mesh.position = Vector3(11, -0.15, (rows - 1) * 2.3)
	var floor_material := StandardMaterial3D.new()
	floor_material.albedo_color = Color("#7e8585")
	floor_material.roughness = 0.95
	floor_mesh.material_override = floor_material
	add_child(floor_mesh)
	camera = Camera3D.new()
	camera.position = Vector3(12, 30, 42)
	camera.fov = 53
	add_child(camera)
	camera.look_at(Vector3(11, 0, 11))
	camera.make_current()
	var overlay := CanvasLayer.new()
	add_child(overlay)
	status = Label.new()
	status.position = Vector2(20, 16)
	status.add_theme_font_size_override("font_size", 20)
	status.add_theme_constant_override("outline_size", 6)
	overlay.add_child(status)
	get_viewport().msaa_3d = Viewport.MSAA_4X
	set_lighting(0)
	set_detail(true)


func set_detail(enabled: bool) -> void:
	textured = enabled
	for i in range(samples.size()):
		samples[i].material_override = detailed[i] if enabled else originals[i]
	update_status()


func set_lighting(index: int) -> void:
	light_index = index % 3
	sun.rotation_degrees = [Vector3(-48, -30, 0), Vector3(-12, -65, 0), Vector3(-65, 20, 0)][light_index]
	sun.light_color = [Color("#fff5e6"), Color("#ffd5a0"), Color("#d4e1ed")][light_index]
	sun.light_energy = [1.0, 1.15, 0.35][light_index]
	environment.ambient_light_energy = [0.42, 0.32, 0.7][light_index]
	update_status()


func update_status() -> void:
	if status:
		status.text = "%s shared materials — %s / %s\nSpace: flat / textured   L: lighting   Wheel: zoom" % [
			samples.size(), "TEXTURED" if textured else "FLAT", ["daylight", "low sun", "overcast approximation"][light_index]]


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_SPACE:
			set_detail(not textured)
		if event.keycode == KEY_L:
			set_lighting(light_index + 1)
	if event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_WHEEL_UP:
			camera.position += -camera.global_basis.z * 1.5
		if event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			camera.position += camera.global_basis.z * 1.5
