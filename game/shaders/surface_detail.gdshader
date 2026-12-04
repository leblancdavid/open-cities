shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;
#include "res://game/shaders/mineral_variation.gdshaderinc"

uniform sampler2D detail_map : filter_linear_mipmap_anisotropic, repeat_enable;
uniform vec4 base_color : source_color = vec4(0.6, 0.6, 0.6, 1.0);
uniform float tile_m = 2.0;
uniform float relief_m = 0.002;
uniform float chroma = 0.025;
uniform float strength = 1.0;
uniform float source_roughness = 0.9;
uniform float source_metallic = 0.0;
uniform float source_specular = 0.5;
uniform int mineral_kind = 0;
uniform bool mineral_variation_enabled = true;
varying vec3 world_position;
varying vec3 world_normal;

void vertex() {
	world_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	world_normal = normalize(MODEL_NORMAL_MATRIX * NORMAL);
}

void fragment() {
	// World-space metric coordinates work on generated meshes without UVs.
	// Blend all three projections, including sloped roofs; no city-origin seed.
	vec3 p = world_position / tile_m;
	vec3 weights = pow(abs(normalize(world_normal)), vec3(8.0));
	weights /= max(dot(weights, vec3(1.0)), 0.0001);
	vec4 detail = texture(detail_map, vec2(p.z, -p.y)) * weights.x
		+ texture(detail_map, vec2(p.x, p.z)) * weights.y
		+ texture(detail_map, vec2(p.x, -p.y)) * weights.z;
	// Large, non-repeating, restrained variation supplements the small tile.
	float broad = sin(world_position.x * 0.19 + sin(world_position.z * 0.11))
		* sin(world_position.y * 0.23 + world_position.z * 0.17);
	float warm = (detail.g - 0.5) * chroma * strength;
	vec3 tint = vec3(warm, warm * 0.12, -warm * 0.7);
	ALBEDO = clamp(base_color.rgb * (1.0 + (detail.r - 0.5) * 0.6 * strength
		+ broad * 0.015 * strength) + tint * base_color.rgb, vec3(0.0), vec3(1.0));
	ROUGHNESS = mix(source_roughness, detail.a, strength);
	if (mineral_kind > 0 && mineral_variation_enabled) {
		// Do not project ground weathering onto vertical structural surfaces.
		float horizontal = smoothstep(0.65, 0.95, abs(normalize(world_normal).y));
		vec2 mineral = mineral_detail(world_position.xz, mineral_kind) * strength * horizontal;
		ALBEDO *= 1.0 + mineral.x;
		ROUGHNESS = clamp(ROUGHNESS + mineral.y, 0.0, 1.0);
	}
	METALLIC = source_metallic;
	SPECULAR = source_specular;
	// Derivative bump mapping uses view-space geometry and metric height.
	// No tangents, extra geometry, parallax, collision or per-frame animation.
	vec3 dx = dFdx(VERTEX);
	vec3 dy = dFdy(VERTEX);
	vec3 r1 = cross(dy, NORMAL);
	vec3 r2 = cross(NORMAL, dx);
	float determinant = dot(dx, r1);
	float height = detail.b * relief_m * strength;
	vec3 gradient = sign(determinant) * (dFdx(height) * r1 + dFdy(height) * r2);
	if (abs(determinant) > 0.0000000001) {
		float footprint = max(length(dx), length(dy)) / tile_m
			* float(textureSize(detail_map, 0).x);
		float relief_visibility = 1.0 - smoothstep(1.5, 6.0, footprint);
		NORMAL = normalize(abs(determinant) * NORMAL - gradient * relief_visibility);
	}
}
