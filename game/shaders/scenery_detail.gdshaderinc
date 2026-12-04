// Shared opt-in detail for special shaders; disabled for legacy packages.
uniform bool finish_enabled = false;
uniform sampler2D finish_map : filter_linear_mipmap_anisotropic, repeat_enable;
uniform float finish_tile_m = 1.0;
uniform float finish_strength = 0.6;
uniform float finish_relief_m = 0.001;
uniform float finish_chroma = 0.02;

vec4 finish_sample(vec3 p, vec3 n) {
	vec3 weights = pow(abs(normalize(n)), vec3(8.0));
	weights /= max(dot(weights, vec3(1.0)), 0.0001);
	p /= finish_tile_m;
	return texture(finish_map, vec2(p.z, -p.y)) * weights.x
		+ texture(finish_map, p.xz) * weights.y
		+ texture(finish_map, vec2(p.x, -p.y)) * weights.z;
}

vec3 finish_color(vec3 color, vec4 detail) {
	float warm = (detail.g - 0.5) * finish_chroma * finish_strength;
	return clamp(color * (1.0 + (detail.r - 0.5) * 0.4 * finish_strength
		+ vec3(warm, warm * 0.12, -warm * 0.7)), vec3(0.0), vec3(1.0));
}

vec3 finish_normal(vec3 n, vec3 view_position, float h) {
	vec3 dx = dFdx(view_position);
	vec3 dy = dFdy(view_position);
	vec3 r1 = cross(dy, n);
	vec3 r2 = cross(n, dx);
	float determinant = dot(dx, r1);
	vec3 gradient = sign(determinant) * (dFdx(h) * r1 + dFdy(h) * r2);
	if (abs(determinant) < 0.0000000001) {
		return n;
	}
	// Mipmaps filter color/height, but derivative bump can still sparkle. Fade
	// subpixel relief instead of trying to repair it with screen-space AA.
	float footprint = max(length(dx), length(dy)) / finish_tile_m
		* float(textureSize(finish_map, 0).x);
	float relief_visibility = 1.0 - smoothstep(1.5, 6.0, footprint);
	return normalize(abs(determinant) * n - gradient * relief_visibility);
}
