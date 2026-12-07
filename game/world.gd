extends Node3D
## Only the generated contract is map-specific. Regeneration needs no gameplay edit.

var map_data: Dictionary
var car: CharacterBody3D
var chase_camera: Camera3D
var chase_focus: Vector3
var chase_reset_count := -1
var telemetry: Label
var imported: Node3D
var city_manifest_path := ""
var city_manifest: Dictionary
var map_path: String
var mesh_path: String
var minimum_shadow_distance := 180.0
var shadow_caster_depth := 20.0
var overlays_visible := false
var overlay_layers: Array[CanvasLayer] = []
var route_guides: Array[Dictionary] = []
var previous_window_mode := Window.MODE_MAXIMIZED
var graphics_quality_index := 0
var graphics_notice: Label
var graphics_notice_timer: Timer
const CityPackage = preload("res://game/city_package.gd")
const GRAPHICS_QUALITY := [
	{"name": "high", "shadow_size": 8192, "filter": RenderingServer.SHADOW_QUALITY_SOFT_HIGH,
		"msaa": Viewport.MSAA_4X},
	{"name": "balanced", "shadow_size": 4096, "filter": RenderingServer.SHADOW_QUALITY_SOFT_LOW,
		"msaa": Viewport.MSAA_2X},
	{"name": "low", "shadow_size": 2048, "filter": RenderingServer.SHADOW_QUALITY_SOFT_LOW,
		"msaa": Viewport.MSAA_DISABLED},
]


func _ready() -> void:
	configure_input()
	if city_manifest_path.is_empty():
		city_manifest_path = CityPackage.selected_manifest()
	city_manifest = CityPackage.read_package(city_manifest_path)
	if city_manifest.has("error"):
		push_error(city_manifest.error)
		get_tree().quit(1)
		return
	map_path = CityPackage.asset_path(city_manifest_path, city_manifest.map)
	mesh_path = CityPackage.asset_path(city_manifest_path, city_manifest.scene)
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(map_path))
	if not parsed is Dictionary or not CityPackage.finite_vector(parsed.get("spawn")) or not parsed.get("provenance") is Dictionary:
		push_error("City map requires finite spawn and provenance: " + map_path)
		get_tree().quit(1)
		return
	map_data = parsed
	for argument in OS.get_cmdline_user_args():
		if argument.begins_with("--graphics="):
			var quality := argument.trim_prefix("--graphics=")
			for index in range(GRAPHICS_QUALITY.size()):
				if GRAPHICS_QUALITY[index].name == quality:
					graphics_quality_index = index
					break
	apply_graphics_quality(graphics_quality_index)
	var packed: PackedScene = load(mesh_path)
	if packed == null:
		push_error("Import city assets in Godot before running: " + mesh_path)
		get_tree().quit(1)
		return
	imported = packed.instantiate()
	add_child(imported)
	for marker: MeshInstance3D in imported.find_children("reference_route_markings", "MeshInstance3D", true, false):
		route_guides.append({"node": marker, "original": marker.visible})
	set_overlays_visible(overlays_visible)
	build_collision()
	setup_environment()
	car = load("res://game/car.gd").new()
	car.fall_reset_y = float(map_data.get("fall_reset_y", -10))
	car.position = vec(map_data.spawn)
	car.rotation.y = float(map_data.spawn_yaw)
	add_child(car)
	chase_camera = Camera3D.new()
	chase_camera.fov = 65
	chase_camera.far = maxf(160, float(map_data.get("overview", {}).get("size_m", 0)) * 3)
	# This camera follows an interpolated pose each rendered frame.
	chase_camera.physics_interpolation_mode = Node.PHYSICS_INTERPOLATION_MODE_OFF
	add_child(chase_camera)
	update_chase_camera(0.0)
	build_hud()
	# An overview camera provides an optional fixed inspection angle.
	var overview := Camera3D.new()
	overview.name = "Overview"
	add_child(overview)
	if map_data.has("overview"):
		var center := vec(map_data.overview.center)
		var size: float = map_data.overview.size_m
		overview.projection = Camera3D.PROJECTION_ORTHOGONAL
		overview.size = size
		overview.far = size * 4
		overview.position = center + Vector3.UP * size
		overview.look_at(center, Vector3.FORWARD)
	else:
		overview.position = Vector3(-28, 27, -30)
		overview.look_at(Vector3(3, 1, 3))
	chase_camera.make_current()


func vec(value: Array) -> Vector3:
	return Vector3(value[0], value[1], value[2])


func update_chase_camera(delta: float) -> void:
	var pose := car.get_global_transform_interpolated()
	var desired := pose * Vector3(0, 6, 10)
	var target := pose.origin + Vector3.UP * 0.7
	if chase_reset_count != car.reset_count:
		chase_reset_count = car.reset_count
		chase_camera.global_position = desired
		chase_focus = target
	else:
		chase_camera.global_position = chase_camera.global_position.lerp(desired, 1.0 - exp(-5.0 * delta))
		chase_focus = chase_focus.lerp(target, 1.0 - exp(-14.0 * delta))
	chase_camera.look_at(chase_focus)


func configure_input() -> void:
	var bindings := {"accelerate": KEY_W, "reverse": KEY_S, "steer_left": KEY_A,
		"steer_right": KEY_D, "reset": KEY_R, "overview": KEY_TAB,
		"toggle_overlays": KEY_H, "toggle_fullscreen": KEY_F11, "graphics_quality": KEY_F10}
	for action: String in bindings:
		if not InputMap.has_action(action):
			InputMap.add_action(action)
		var event := InputEventKey.new()
		event.physical_keycode = bindings[action]
		InputMap.action_add_event(action, event)


func apply_graphics_quality(index: int) -> void:
	graphics_quality_index = index
	var quality: Dictionary = GRAPHICS_QUALITY[index]
	RenderingServer.directional_shadow_atlas_set_size(quality.shadow_size, true)
	RenderingServer.directional_soft_shadow_filter_set_quality(quality.filter)
	get_viewport().msaa_3d = quality.msaa


func build_collision() -> void:
	var ground := StaticBody3D.new()
	ground.name = "RoadCollision"
	ground.add_to_group("ground")
	if map_data.has("ground_collision_faces"):
		add_surface_collision(ground, map_data.ground_collision_faces)
		add_child(ground)
		var roads := StaticBody3D.new()
		roads.name = "MappedRoadDecks"
		roads.add_to_group("roads")
		add_surface_collision(roads, map_data.road_collision_faces)
		add_child(roads)
		var rails := StaticBody3D.new()
		rails.name = "InferredBridgeRails"
		rails.add_to_group("barriers")
		for entry: Dictionary in map_data.bridge_rails:
			var hull := ConvexPolygonShape3D.new()
			var vertices := PackedVector3Array()
			for p: Array in entry.vertices:
				vertices.append(vec(p))
			hull.points = vertices
			var rail_shape := CollisionShape3D.new()
			rail_shape.shape = hull
			rails.add_child(rail_shape)
		add_child(rails)
		if map_data.has("water"):
			build_water_reset()
	else:
		build_flat_ground(ground)
	build_building_collision()
	for entry: Dictionary in map_data.get("building_passages", []):
		var span := StaticBody3D.new()
		span.name = str(entry.anchor_id).replace("/", "_")
		span.add_to_group("overhead_structures")
		span.set_meta("source_feature_id", entry.source_feature_id)
		add_surface_collision(span, entry.collision_faces)
		add_child(span)


func add_surface_collision(body: StaticBody3D, faces: Array) -> void:
	var triangles := PackedVector3Array()
	for face: Array in faces:
		for p: Array in face:
			triangles.append(vec(p))
	var shape := ConcavePolygonShape3D.new()
	shape.backface_collision = true
	shape.set_faces(triangles)
	var collision := CollisionShape3D.new()
	collision.shape = shape
	body.add_child(collision)


func build_water_reset() -> void:
	var water := Area3D.new()
	water.name = "RiverResetVolume"
	water.collision_layer = 0
	water.collision_mask = 1
	water.add_to_group("water")
	for face: Array in map_data.water.triangles:
		var points := PackedVector3Array()
		for p: Array in face:
			points.append(Vector3(p[0], float(map_data.water.surface_y)-4, p[2]))
			points.append(Vector3(p[0], float(map_data.water.reset_y), p[2]))
		var hull := ConvexPolygonShape3D.new()
		hull.points = points
		var collision := CollisionShape3D.new()
		collision.shape = hull
		water.add_child(collision)
	water.body_entered.connect(func(body: Node3D) -> void:
		if body == car:
			car.call_deferred("reset_car", "river"))
	add_child(water)


func build_flat_ground(ground: StaticBody3D) -> void:
	var collision := CollisionShape3D.new()
	var box := BoxShape3D.new()
	if map_data.has("ground"):
		box.size = vec(map_data.ground.size)
		collision.position = vec(map_data.ground.center)
	else:
		var size: float = map_data.config.road_size_m
		box.size = Vector3(size, 0.2, size)
		collision.position.y = -0.1
	collision.shape = box
	ground.add_child(collision)
	add_child(ground)


func build_building_collision() -> void:
	if map_data.has("buildings"):
		for entry: Dictionary in map_data.buildings:
			var building := StaticBody3D.new()
			building.name = str(entry.id).replace("/", "_")
			building.add_to_group("buildings")
			building.set_meta("source_feature_id", entry.source_feature_id)
			var foundation_bottom: float = float(entry.get("foundation", {}).get("collision_bottom_y", NAN))
			if entry.has("passage_ground_triangles"):
				for corners: Array in entry.passage_ground_triangles:
					add_building_shape(building, corners, float(entry.height_m), foundation_bottom)
			else:
				for triangle: Array in entry.collision_triangles:
					var corners: Array = []
					for index: int in triangle:
						corners.append(entry.footprint[index])
					add_building_shape(building, corners, float(entry.height_m), foundation_bottom)
			add_child(building)
	else:
		var building := StaticBody3D.new()
		building.name = "InferredBuildingCollision"
		building.add_to_group("buildings")
		add_building_shape(building, map_data.footprint, float(map_data.height_m))
		add_child(building)


func add_building_shape(building: StaticBody3D, footprint: Array, height: float, foundation_bottom: float = NAN) -> void:
	var hull := ConvexPolygonShape3D.new()
	var points := PackedVector3Array()
	for corner: Array in footprint:
		var base := vec(corner)
		if is_finite(foundation_bottom):
			base.y = foundation_bottom
		points.append(base)
		points.append(vec(corner) + Vector3.UP * height)
	hull.points = points
	var building_shape := CollisionShape3D.new()
	building_shape.shape = hull
	building.add_child(building_shape)


func setup_environment() -> void:
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-52, -35, 0)
	sun.light_color = Color("#fff0d6")
	sun.light_energy = 1.2
	sun.shadow_enabled = true
	add_child(sun)
	configure_city_shadows(sun)
	var environment := WorldEnvironment.new()
	var settings := Environment.new()
	settings.background_mode = Environment.BG_COLOR
	settings.background_color = Color("#9db6c3")
	settings.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	settings.ambient_light_color = Color("#b7cad7")
	settings.ambient_light_energy = 0.65
	settings.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	environment.environment = settings
	add_child(environment)


func configure_city_shadows(sun: DirectionalLight3D) -> void:
	# Compatibility renders tall casters incorrectly when the camera-fitted
	# shadow depth clips their roofs. Fit from static city heights, not the car
	# or current observer. Include negative river/bank elevations.
	var low := minf(0, float(map_data.get("water", {}).get("surface_y", 0)))
	var high := maxf(0, float(map_data.get("height_m", 0)))
	if map_data.has("terrain_height_range"):
		low = float(map_data.terrain_height_range[0])
		high = float(map_data.terrain_height_range[1])
	for building: Dictionary in map_data.get("buildings", []):
		var base := float(building.footprint[0][1])
		for point: Array in building.footprint:
			base = maxf(base, float(point[1]))
			low = minf(low, float(point[1]))
		high = maxf(high, base+float(building.height_m))
	shadow_caster_depth = maxf(20, ceilf((high-low)/maxf(sun.global_basis.z.y, 0.2)+8))
	minimum_shadow_distance = maxf(180, shadow_caster_depth*1.5)
	sun.directional_shadow_pancake_size = shadow_caster_depth
	sun.directional_shadow_max_distance = minimum_shadow_distance
	sun.directional_shadow_blend_splits = true


func register_overlay(layer: CanvasLayer) -> void:
	add_child(layer)
	overlay_layers.append(layer)
	layer.visible = overlays_visible


func set_overlays_visible(enabled: bool) -> void:
	overlays_visible = enabled
	for layer: CanvasLayer in overlay_layers:
		layer.visible = enabled
	for guide: Dictionary in route_guides:
		guide.node.visible = enabled and bool(guide.original)


func toggle_fullscreen() -> void:
	var window := get_window()
	if window.mode in [Window.MODE_FULLSCREEN, Window.MODE_EXCLUSIVE_FULLSCREEN]:
		window.mode = previous_window_mode
	else:
		previous_window_mode = window.mode
		window.mode = Window.MODE_FULLSCREEN


func build_hud() -> void:
	var notice_layer := CanvasLayer.new()
	add_child(notice_layer)
	graphics_notice = Label.new()
	graphics_notice.position = Vector2(24, 24)
	graphics_notice.add_theme_font_size_override("font_size", 20)
	graphics_notice.add_theme_constant_override("outline_size", 6)
	graphics_notice.hide()
	notice_layer.add_child(graphics_notice)
	graphics_notice_timer = Timer.new()
	graphics_notice_timer.one_shot = true
	graphics_notice_timer.timeout.connect(graphics_notice.hide)
	notice_layer.add_child(graphics_notice_timer)
	var layer := CanvasLayer.new()
	register_overlay(layer)
	var panel := PanelContainer.new()
	panel.position = Vector2(24, 24)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.045, 0.075, 0.09, 0.94)
	style.content_margin_left = 20
	style.content_margin_right = 24
	style.content_margin_top = 15
	style.content_margin_bottom = 15
	style.border_width_left = 3
	style.border_color = Color("#edb56a")
	panel.add_theme_stylebox_override("panel", style)
	layer.add_child(panel)
	var column := VBoxContainer.new()
	panel.add_child(column)
	var title := Label.new()
	title.text = "OPEN CORNERS   /   01"
	title.add_theme_font_size_override("font_size", 24)
	title.add_theme_font_override("font", preload("res://assets/fonts/BarlowSemiCondensed-SemiBold.ttf"))
	title.add_theme_color_override("font_color", Color("#f2c580"))
	column.add_child(title)
	var provenance := Label.new()
	provenance.text = str(map_data.provenance.kind)
	provenance.add_theme_font_size_override("font_size", 14)
	column.add_child(provenance)
	var controls := Label.new()
	var scale_label := "scale unresolved" if str(map_data.scale_status).begins_with("UNRESOLVED") else "1 unit = 1 meter"
	controls.text = "W S  drive / reverse     A D  steer\nR  reset     TAB  overview\nH  overlays / route guide     F10  graphics     F11  fullscreen\nOffline map · %s · inferred solid collision" % scale_label
	controls.add_theme_font_size_override("font_size", 15)
	column.add_child(controls)
	telemetry = Label.new()
	column.add_child(telemetry)
	if map_data.has("reference_route"):
		var route := Label.new()
		route.text = "Amber arrows: %s\nReference loop: %d m · bridge heights inferred" % [
			map_data.reference_route.name, roundi(map_data.reference_route.length_m)]
		route.add_theme_font_size_override("font_size", 14)
		column.add_child(route)
	var warning := Label.new()
	if str(map_data.provenance.kind).begins_with("SYNTHETIC"):
		warning.text = "Synthetic fixture. Not a reconstruction of a real location."
	else:
		warning.text = str(map_data.scale_status)
	warning.set_anchors_preset(Control.PRESET_BOTTOM_LEFT)
	warning.offset_left = 24
	warning.offset_top = -50
	warning.add_theme_color_override("font_color", Color("#f2c580"))
	warning.add_theme_constant_override("outline_size", 4)
	warning.add_theme_color_override("font_outline_color", Color("#172329"))
	layer.add_child(warning)
	if map_data.has("attribution"):
		var attribution := Label.new()
		attribution.text = "%s · %s\n%s" % [map_data.attribution, map_data.license, map_data.get("license_url", "")]
		attribution.set_anchors_preset(Control.PRESET_BOTTOM_LEFT)
		attribution.offset_left = 24
		attribution.offset_top = -105
		attribution.add_theme_font_size_override("font_size", 13)
		attribution.add_theme_constant_override("outline_size", 4)
		attribution.add_theme_color_override("font_outline_color", Color("#172329"))
		layer.add_child(attribution)


func _process(delta: float) -> void:
	if car == null:
		return
	if Input.is_action_just_pressed("toggle_overlays"):
		set_overlays_visible(not overlays_visible)
	if Input.is_action_just_pressed("toggle_fullscreen"):
		toggle_fullscreen()
	if Input.is_action_just_pressed("graphics_quality"):
		apply_graphics_quality((graphics_quality_index + 1) % GRAPHICS_QUALITY.size())
		graphics_notice.text = "Graphics: " + str(GRAPHICS_QUALITY[graphics_quality_index].name).capitalize()
		graphics_notice.show()
		graphics_notice_timer.start(2.0)
	update_chase_camera(delta)
	if Input.is_action_just_pressed("overview"):
		if chase_camera.current:
			$Overview.make_current()
		else:
			chase_camera.make_current()
	telemetry.text = "%02d km/h   |   %s" % [absi(roundi(car.speed * 3.6)),
		"building contact" if car.hit_building else (
			"bridge barrier contact" if car.hit_barrier else (
				"reset after river entry" if car.last_reset_reason == "river" else "ready"))]
