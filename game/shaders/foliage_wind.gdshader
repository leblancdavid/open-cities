shader_type spatial;
render_mode cull_back;
#include "res://game/shaders/scenery_detail.gdshaderinc"
varying vec3 detail_position;
varying vec3 detail_normal;

uniform vec4 base_color : source_color = vec4(0.3, 0.45, 0.25, 1.0);
uniform float amplitude_m = 0.045;
uniform float wind_speed = 0.65;
uniform float phase = 0.0;
uniform float wind_time = 0.0;
uniform float anchor_y_m = 2.2;
uniform float bend_height_m = 2.4;

void vertex() {
	detail_position = VERTEX;
	detail_normal = NORMAL;
	float h = clamp((VERTEX.y - anchor_y_m) / bend_height_m, 0.0, 1.0);
	float weight = h * h * (3.0 - 2.0 * h);
	float derivative = 6.0 * h * (1.0 - h) / bend_height_m;
	float wave = (sin(wind_time * wind_speed + phase)
		+ 0.25 * sin(wind_time * wind_speed * 1.7 + phase * 0.73)) / 1.25;
	vec2 offset = vec2(0.8, 0.6) * amplitude_m * wave;
	VERTEX.xz += offset * weight;
	// Inverse-transpose of x/z displacement as a function of local height.
	NORMAL = normalize(vec3(NORMAL.x,
		NORMAL.y - dot(NORMAL.xz, offset * derivative), NORMAL.z));
}

void fragment() {
	ALBEDO = base_color.rgb;
	ROUGHNESS = 0.92;
	SPECULAR = 0.15;
	if (finish_enabled) {
		vec4 detail = finish_sample(detail_position, detail_normal);
		ALBEDO = finish_color(ALBEDO, detail);
		ROUGHNESS = mix(ROUGHNESS, detail.a, finish_strength * 0.4);
		NORMAL = finish_normal(NORMAL, VERTEX, detail.b * finish_relief_m * finish_strength);
	}
}
