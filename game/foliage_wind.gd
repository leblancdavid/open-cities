extends Node
## Explicit named vegetation surfaces only. Bases, trunks and physics stay still.

const WindShader = preload("res://game/shaders/foliage_wind.gdshader")
const ROLES := ["Vegetation_leaf", "Vegetation_leaf_light", "Vegetation_leaf_dark",
	"Vegetation_ground_leaf", "Vegetation_flower", "Vegetation_flower_center"]
var materials: Array[ShaderMaterial] = []
var elapsed := 0.0
var animated := true
static var _spray_shader: Shader


func configure(model: Node3D, settings: Dictionary, leaf_sprays := false) -> void:
	name = "FoliageWind"
	for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
		if not str(mesh.name) in ROLES:
			continue
		mesh.extra_cull_margin = maxf(mesh.extra_cull_margin, float(settings.amplitude_m)+0.01)
		var low := str(mesh.name) in ["Vegetation_ground_leaf", "Vegetation_flower", "Vegetation_flower_center"]
		for surface in mesh.mesh.get_surface_count():
			var source := mesh.get_active_material(surface) as StandardMaterial3D
			if source == null:
				continue
			var styled := ShaderMaterial.new()
			styled.shader = WindShader
			if leaf_sprays and not low:
				if _spray_shader == null:
					_spray_shader = Shader.new()
					_spray_shader.code = WindShader.code.replace(
						"render_mode cull_back;", "render_mode cull_disabled;").replace(
						"ALBEDO = base_color.rgb;",
						"ALBEDO = base_color.rgb;\n\tif (!FRONT_FACING) { NORMAL = -NORMAL; }")
				styled.shader = _spray_shader
			styled.set_shader_parameter("base_color", source.albedo_color)
			styled.set_shader_parameter("amplitude_m", float(settings.amplitude_m)*(0.3 if low else 1.0))
			styled.set_shader_parameter("wind_speed", float(settings.speed))
			styled.set_shader_parameter("phase", float(settings.phase))
			styled.set_shader_parameter("anchor_y_m", 0.56 if low else 2.2)
			styled.set_shader_parameter("bend_height_m", 0.3 if low else 2.4)
			mesh.set_surface_override_material(surface, styled)
			materials.append(styled)
	update_time(0)


func update_time(seconds: float) -> void:
	elapsed = seconds
	for material: ShaderMaterial in materials:
		material.set_shader_parameter("wind_time", seconds)


func _process(delta: float) -> void:
	if animated:
		update_time(elapsed+delta)
