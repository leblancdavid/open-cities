shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx, cull_disabled;
#include "res://game/shaders/scenery_detail.gdshaderinc"
#include "res://game/shaders/mineral_variation.gdshaderinc"

uniform vec4 base_color : source_color = vec4(0.3, 0.3, 0.3, 1.0);
uniform int surface_kind = 0; // 0 asphalt, 1 concrete slabs, 2 curb
uniform float variation = 0.04;
uniform float joint_spacing = 1.6;
uniform float joint_width = 0.012;
uniform vec2 paving_axis = vec2(1.0, 0.0);
uniform bool use_paving_uv = false;
uniform bool mineral_variation_enabled = true;
varying vec3 world_position;

float hash21(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float noise2(vec2 p) {
	vec2 cell = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(hash21(cell), hash21(cell + vec2(1.0, 0.0)), f.x),
		mix(hash21(cell + vec2(0.0, 1.0)), hash21(cell + vec2(1.0)), f.x), f.y);
}

void vertex() {
	world_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 xz = world_position.xz;
	float broad = noise2(xz * 0.55) * 2.0 - 1.0;
	float fine_filter = 1.0 - smoothstep(0.3, 1.0, length(fwidth(xz * 20.0)));
	float grain = (noise2(xz * 20.0) * 2.0 - 1.0) * fine_filter;
	vec3 color = base_color.rgb * (1.0 + broad * variation + grain * 0.008);
	float slab_variation = 0.0;
	if (surface_kind == 1) {
		vec2 p = vec2(dot(xz, paving_axis), dot(xz, vec2(-paving_axis.y, paving_axis.x)));
		if (use_paving_uv) {
			p = UV;
		}
		vec2 cell_edge = abs(mod(p + joint_spacing * 0.5, joint_spacing) - joint_spacing * 0.5);
		float edge = min(cell_edge.x, cell_edge.y);
		float aa = max(length(fwidth(p)), 0.001);
		float joint = 1.0 - smoothstep(max(0.0, joint_width * 0.5 - aa * 0.5),
			joint_width * 0.5 + aa * 0.5, edge);
		joint *= min(1.0, joint_width / aa);
		// Fade subpixel joints rather than drawing a noisy distant grid.
		joint *= 1.0 - smoothstep(0.08, 0.4, aa);
		color *= 1.0 - joint * 0.22;
		// Whole-slab tone follows the SAME coordinates as the existing joints.
		slab_variation = (mineral_hash(floor(p / joint_spacing)) * 2.0 - 1.0)
			* 0.018 * (1.0 - smoothstep(0.08, 0.4, aa));
	}
	ALBEDO = color;
	ROUGHNESS = surface_kind == 0 ? 0.96 : 0.9;
	SPECULAR = 0.18;
	if (finish_enabled) {
		vec3 detail_position = world_position;
		if (surface_kind == 1 && use_paving_uv) {
			detail_position = vec3(UV.x, 0.0, UV.y);
		}
		vec4 detail = finish_sample(detail_position, vec3(0.0, 1.0, 0.0));
		ALBEDO = finish_color(ALBEDO, detail);
		ROUGHNESS = mix(ROUGHNESS, detail.a, finish_strength * 0.5);
		if (mineral_variation_enabled) {
			vec2 mineral = mineral_detail(xz, surface_kind == 0 ? 2 : 3) * finish_strength;
			float amount = surface_kind == 2 ? 0.5 : 1.0;
			ALBEDO *= 1.0 + (mineral.x + slab_variation * finish_strength) * amount;
			ROUGHNESS = clamp(ROUGHNESS + mineral.y * amount, 0.0, 1.0);
		}
		NORMAL = finish_normal(NORMAL, VERTEX, detail.b * finish_relief_m * finish_strength);
	}
}
