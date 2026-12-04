shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;
#include "res://game/shaders/mineral_variation.gdshaderinc"

uniform sampler2D detail_map : filter_linear_mipmap_anisotropic, repeat_enable;
uniform vec4 base_color : source_color = vec4(0.28, 0.36, 0.20, 1.0);
uniform float tile_m = 2.0;
uniform float relief_m = 0.0012;
uniform float chroma = 0.012;
uniform float strength = 0.65;
uniform float source_roughness = 0.96;
uniform float source_metallic = 0.0;
uniform float source_specular = 0.18;
uniform bool grass_variation = false;
uniform bool mineral_variation_enabled = true;
varying vec3 world_position;

float ground_hash(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float ground_noise(vec2 p) {
	vec2 cell = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(ground_hash(cell), ground_hash(cell + vec2(1.0, 0.0)), f.x),
		mix(ground_hash(cell + vec2(0.0, 1.0)), ground_hash(cell + vec2(1.0)), f.x), f.y) * 2.0 - 1.0;
}

float filtered_ground_noise(vec2 p) {
	// Procedural detail needs its own pixel-footprint filter; texture mipmaps
	// cannot filter it. Fade to the mean before individual patches alias.
	float footprint = max(length(dFdx(p)), length(dFdy(p)));
	return ground_noise(p) * (1.0 - smoothstep(0.25, 0.9, footprint));
}

void vertex() {
	world_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	// One continuous metric field across adjacent land-use polygons. Mixing two
	// scales removes the obvious 2 m repeating cloud/checker pattern.
	vec2 p = world_position.xz / tile_m;
	mat2 rotation = mat2(vec2(0.8, 0.6), vec2(-0.6, 0.8));
	vec4 detail = texture(detail_map, p) * 0.65
		+ texture(detail_map, rotation * p * 1.731 + vec2(0.37, 0.19)) * 0.35;
	float warm = (detail.g - 0.5) * chroma * strength;
	float patch = ground_noise(world_position.xz * 0.13) * 0.65
		+ ground_noise(rotation * world_position.xz * 0.037 + vec2(19.0, 31.0)) * 0.35;
	ALBEDO = base_color.rgb * (1.0 + patch * 0.10 + (detail.r - 0.5) * strength
		+ vec3(warm, warm * 0.1, -warm * 0.6));
	if (grass_variation) {
		// Stable world-space clumps, independent of polygon/triangle boundaries.
		// Domain warping avoids a regular grid or conspicuous repeating rows.
		vec2 ground = world_position.xz;
		vec2 warp = vec2(ground_noise(ground * 0.21),
			ground_noise(rotation * ground * 0.21 + vec2(37.0, 11.0)));
		float clumps = filtered_ground_noise(rotation * ground * 0.72 + warp * 0.65);
		float flecks = filtered_ground_noise(ground * 3.7 + warp);
		float fine = filtered_ground_noise(rotation * ground * 11.0);
		float tone = patch * 0.06 + clumps * 0.075 + flecks * 0.055 + fine * 0.025;
		float dry = smoothstep(0.12, 0.7, clumps + patch * 0.35);
		ALBEDO *= vec3(1.0 + tone) + vec3(0.045, 0.012, -0.025) * dry;
	}
	ROUGHNESS = mix(source_roughness, detail.a, 0.25 * strength);
	if (!grass_variation && mineral_variation_enabled) {
		vec2 mineral = mineral_detail(world_position.xz, 1) * strength;
		ALBEDO *= 1.0 + mineral.x;
		ROUGHNESS = clamp(ROUGHNESS + mineral.y, 0.0, 1.0);
	}
	METALLIC = 0.0;
	SPECULAR = 0.12;
	// Texture relief stays tiny; the inherited geometric terrain normal wins.
	vec3 dx = dFdx(VERTEX);
	vec3 dy = dFdy(VERTEX);
	vec3 r1 = cross(dy, NORMAL);
	vec3 r2 = cross(NORMAL, dx);
	float determinant = dot(dx, r1);
	float h = detail.b * relief_m * strength;
	if (abs(determinant) > 0.0000000001) {
		vec3 gradient = sign(determinant) * (dFdx(h) * r1 + dFdy(h) * r2);
		float footprint = max(length(dx), length(dy)) / tile_m
			* float(textureSize(detail_map, 0).x) * 1.731;
		NORMAL = normalize(abs(determinant) * NORMAL - gradient
			* (1.0 - smoothstep(1.5, 6.0, footprint)));
	}
}
