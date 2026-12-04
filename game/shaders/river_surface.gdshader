shader_type spatial;
render_mode cull_disabled;

uniform sampler2D shoreline : filter_linear, repeat_disable;
uniform vec4 water_bounds;
uniform float flow_time = 0.0;
varying vec2 world_xz;

void vertex() {
	world_xz = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xz;
}

void fragment() {
	vec2 uv = (world_xz - water_bounds.xy) / water_bounds.zw;
	float bank = texture(shoreline, uv).r;
	vec2 p = world_xz;
	float bend = sin(p.x * 0.17 + p.y * 0.11) * 1.6;
	float wave = sin(p.x * 0.85 + p.y * 1.7 + bend - flow_time * 0.7);
	float cross_wave = sin(p.x * 1.6 - p.y * 0.5 + bend * 0.7 - flow_time * 0.45);
	float distant_fade = 1.0 - smoothstep(35.0, 160.0, length(VERTEX));
	vec3 deep = vec3(0.115, 0.235, 0.255);
	vec3 shallow = vec3(0.25, 0.31, 0.255);
	ALBEDO = mix(shallow, deep, smoothstep(0.0, 0.55, bank));
	ALBEDO += (wave + cross_wave) * 0.006 * distant_fade;
	// Opaque, small shading ripples: no displaced shoreline or sparkling fine noise.
	vec3 ripple_normal = normalize(vec3(wave * 0.014 * distant_fade, 1.0,
		cross_wave * 0.014 * distant_fade));
	NORMAL = normalize((VIEW_MATRIX * vec4(ripple_normal, 0.0)).xyz);
	ROUGHNESS = 0.34;
	METALLIC = 0.12;
	SPECULAR = 0.45;
}
