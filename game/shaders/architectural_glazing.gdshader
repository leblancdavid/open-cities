shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;
#include "res://game/shaders/scenery_detail.gdshaderinc"

uniform vec4 base_color : source_color = vec4(0.2, 0.3, 0.32, 1.0);
uniform vec4 sky_color : source_color = vec4(0.46, 0.61, 0.68, 1.0);
uniform vec4 horizon_color : source_color = vec4(0.65, 0.69, 0.67, 1.0);
uniform vec4 ground_color : source_color = vec4(0.25, 0.29, 0.28, 1.0);
uniform float reflection_strength = 0.32;
uniform float glass_roughness = 0.32;
uniform float glass_specular = 0.42;
uniform float interior_band_strength = 0.0;
uniform float band_spacing_m = 0.4;
varying vec3 world_position;
varying vec3 world_normal;

void vertex() {
	world_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	world_normal = normalize(MODEL_NORMAL_MATRIX * NORMAL);
}

void fragment() {
	vec3 normal = normalize(world_normal);
	vec3 view_direction = normalize(CAMERA_POSITION_WORLD - world_position);
	vec3 reflected = reflect(-view_direction, normal);
	float sky_mix = smoothstep(-0.2, 0.65, reflected.y);
	vec3 environment_tint = mix(ground_color.rgb, sky_color.rgb, sky_mix);
	float horizon = 1.0 - smoothstep(0.02, 0.26, abs(reflected.y));
	environment_tint = mix(environment_tint, horizon_color.rgb, horizon * 0.55);
	float fresnel = pow(1.0 - clamp(dot(normal, view_direction), 0.0, 1.0), 5.0);
	float reflection = reflection_strength * (0.45 + 0.55 * fresnel);
	// Subtle fixed-height backing bands, filtered away at distance. They are
	// world-anchored, not camera-space noise or a claim of modelled interiors.
	float phase = fract(world_position.y / band_spacing_m);
	float aa = max(fwidth(world_position.y / band_spacing_m), 0.001);
	float band = 1.0 - smoothstep(0.04, 0.04 + aa, abs(phase - 0.5));
	band *= 1.0 - smoothstep(0.1, 0.5, aa);
	ALBEDO = mix(base_color.rgb, environment_tint, reflection) * (1.0 - interior_band_strength * band);
	EMISSION = environment_tint * reflection * 0.35;
	ROUGHNESS = glass_roughness;
	SPECULAR = glass_specular;
	if (finish_enabled) {
		vec4 detail = finish_sample(world_position, world_normal);
		ALBEDO = finish_color(ALBEDO, detail);
		ROUGHNESS = clamp(ROUGHNESS + (detail.a - 0.32) * finish_strength * 0.08, 0.18, 0.65);
	}
}
