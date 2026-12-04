extends Node
## Package-opt-in, visual-only river and horizon. No collision or camera changes.

const RiverSurface = preload("res://game/shaders/river_surface.gdshader")
const BasinSky = preload("res://game/shaders/basin_sky.gdshader")
const CityPackage = preload("res://game/city_package.gd")

var environment: Environment
var original_sky: Sky
var original_background: int
var styled_sky: Sky
var water_material: ShaderMaterial
var edits: Array[Dictionary] = []
var animated := true
var elapsed := 0.0
var use_backdrop := true


func configure(world: Node3D, spec: Dictionary) -> void:
	environment = world.presentation_environment
	original_sky = environment.sky
	original_background = environment.background_mode
	use_backdrop = spec.get("backdrop", "basin") == "basin"
	styled_sky = Sky.new()
	var sky_material := ShaderMaterial.new()
	sky_material.shader = BasinSky
	styled_sky.sky_material = sky_material
	water_material = ShaderMaterial.new()
	water_material.shader = RiverSurface
	water_material.set_shader_parameter("shoreline", load(CityPackage.asset_path(
		world.city_manifest_path, spec.shoreline)))
	var bounds: Array = spec.water_bounds
	water_material.set_shader_parameter("water_bounds", Vector4(bounds[0], bounds[1], bounds[2], bounds[3]))
	for mesh: MeshInstance3D in world.imported.find_children("*", "MeshInstance3D", true, false):
		if str(mesh.name) != "mapped_water":
			continue
		for surface in range(mesh.mesh.get_surface_count()):
			edits.append({"mesh": mesh, "surface": surface,
				"original": mesh.get_surface_override_material(surface)})


func set_enabled(enabled: bool) -> void:
	environment.sky = styled_sky if enabled and use_backdrop else original_sky
	environment.background_mode = Environment.BG_SKY if enabled and use_backdrop else original_background
	for edit: Dictionary in edits:
		edit.mesh.set_surface_override_material(edit.surface, water_material if enabled else edit.original)
	set_process(enabled)


func update_time(seconds: float) -> void:
	elapsed = seconds
	water_material.set_shader_parameter("flow_time", seconds)


func _process(delta: float) -> void:
	if animated:
		update_time(elapsed + delta)
