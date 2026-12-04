shader_type sky;

// A directional, continuous silhouette, not reconstructed local topography.
float ridge(vec2 d, float phase) {
	float a = atan(d.y, d.x);
	return 0.5 + 0.22 * sin(a * 7.0 + phase)
		+ 0.14 * sin(a * 13.0 - phase) + 0.08 * sin(a * 23.0 + 0.7);
}

void sky() {
	vec3 ray = normalize(EYEDIR);
	float elevation = ray.y;
	vec3 horizon = vec3(0.64, 0.72, 0.76);
	vec3 zenith = vec3(0.30, 0.47, 0.64);
	vec3 sky_color = mix(horizon, zenith, smoothstep(0.0, 0.85, elevation));
	// World -X is west: the higher Sierra-facing silhouette.
	float west = smoothstep(-0.45, 0.75, -ray.x);
	float far_height = 0.018 + ridge(ray.xz, 1.3) * mix(0.045, 0.12, west);
	float near_height = 0.008 + ridge(ray.xz, 2.8) * mix(0.025, 0.065, west);
	float aa = 0.0015;
	sky_color = mix(sky_color, vec3(0.49, 0.57, 0.62),
		1.0 - smoothstep(far_height - aa, far_height + aa, elevation));
	sky_color = mix(sky_color, vec3(0.40, 0.48, 0.51),
		1.0 - smoothstep(near_height - aa, near_height + aa, elevation));
	COLOR = sky_color;
}
