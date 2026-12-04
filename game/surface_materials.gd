extends RefCounted
## Shared, opt-in material detail. Never classify, generate or use the network.

const DetailShader = preload("res://game/shaders/surface_detail.gdshader")
const GroundShader = preload("res://game/shaders/ground_surface.gdshader")
static var _catalog: Dictionary = {}
static var _shaders: Dictionary = {}


static func catalog() -> Dictionary:
	if _catalog.is_empty():
		_catalog = JSON.parse_string(FileAccess.get_file_as_string("res://config/surface_materials.json")).materials
	return _catalog


static func valid_selection(value: Variant) -> bool:
	if not value is Dictionary or value.is_empty() or value.size() > 32:
		return false
	for name: Variant in value:
		if not name is String or name.is_empty() or name.length() > 64:
			return false
		var spec: Variant = value[name]
		if not spec is Dictionary or spec.size() != 2 or not spec.get("material") is String:
			return false
		if not catalog().has(spec.material):
			return false
		var amount: Variant = spec.get("strength")
		if not (amount is int or amount is float) or not is_finite(float(amount)) or not (0 < amount and amount <= 1):
			return false
	return true


static func eligible(source: Material) -> bool:
	return (source is StandardMaterial3D and source.albedo_texture == null
		and source.normal_enabled == false and source.roughness_texture == null
		and source.metallic_texture == null and source.emission_enabled == false
		and not source.ao_enabled and not source.heightmap_enabled and not source.detail_enabled
		and source.transparency == BaseMaterial3D.TRANSPARENCY_DISABLED
		and source.shading_mode == BaseMaterial3D.SHADING_MODE_PER_PIXEL
		and not source.vertex_color_use_as_albedo)


static func create(source: StandardMaterial3D, selection: Dictionary) -> ShaderMaterial:
	var spec: Dictionary = catalog()[selection.material]
	var material := ShaderMaterial.new()
	# Preserve glTF's single/double-sided contract, including reviewed backfaces.
	var shader_key := str(spec.get("shader", "surface")) + ":" + str(source.cull_mode)
	if not _shaders.has(shader_key):
		var shader := Shader.new()
		var mode: String = {BaseMaterial3D.CULL_BACK: "", BaseMaterial3D.CULL_FRONT: ", cull_front",
			BaseMaterial3D.CULL_DISABLED: ", cull_disabled"}[source.cull_mode]
		var template: Shader = GroundShader if spec.get("shader") == "ground" else DetailShader
		shader.code = template.code.replace("specular_schlick_ggx;", "specular_schlick_ggx" + mode + ";")
		_shaders[shader_key] = shader
	material.shader = _shaders[shader_key]
	if spec.get("shader") == "ground":
		material.set_shader_parameter("grass_variation", spec.get("pattern") == "meadow")
	else:
		material.set_shader_parameter("mineral_kind", mineral_kind(selection.material))
	material.set_shader_parameter("detail_map", load("res://assets/materials/surfaces/%s.png" % selection.material))
	material.set_shader_parameter("base_color", source.albedo_color)
	if spec.has("base_color"):
		var color: Array = spec.base_color
		material.set_shader_parameter("base_color", Color(color[0], color[1], color[2]))
	material.set_shader_parameter("source_roughness", source.roughness)
	material.set_shader_parameter("source_metallic", source.metallic)
	material.set_shader_parameter("source_specular", source.metallic_specular)
	material.set_shader_parameter("strength", float(selection.strength))
	for key: String in ["tile_m", "relief_m", "chroma"]:
		material.set_shader_parameter(key, float(spec[key]))
	return material


static func mineral_kind(id: String) -> int:
	# Explicit existing ground recipes, never a color/name guess at arbitrary meshes.
	if id == "soil_dry":
		return 1
	if id in ["asphalt_fine", "asphalt_coarse", "asphalt_dense_v2"]:
		return 2
	if id == "concrete_paving_v2":
		return 3
	if id == "gravel_fine":
		return 4
	return 0


static func configure_special(material: ShaderMaterial, selection: Dictionary) -> void:
	var spec: Dictionary = catalog()[selection.material]
	material.set_shader_parameter("finish_map", load("res://assets/materials/surfaces/%s.png" % selection.material))
	material.set_shader_parameter("finish_enabled", true)
	material.set_shader_parameter("finish_strength", float(selection.strength))
	for key: String in ["tile_m", "relief_m", "chroma"]:
		material.set_shader_parameter("finish_" + key, float(spec[key]))


static func apply_standard_detail(material: StandardMaterial3D, id: String, strength: float, world := false) -> void:
	# Keep the same StandardMaterial3D instance so light/brake controllers retain
	# ownership of its color/emission. These maps are baked, never generated here.
	material.albedo_texture = load("res://assets/materials/surfaces/%s_color.png" % id)
	material.set_meta("scenery_color", material.albedo_texture)
	material.normal_texture = load("res://assets/materials/surfaces/%s_normal.png" % id)
	material.normal_enabled = true
	material.normal_scale = strength
	material.uv1_triplanar = true
	material.uv1_world_triplanar = world
	material.uv1_scale = Vector3.ONE / float(catalog()[id].tile_m)
	material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
