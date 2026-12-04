// Shared visual-only mineral variation. Metric world coordinates, no geometry,
// animated seed, site/access inference or dependence on mesh triangulation.
float mineral_hash(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float mineral_noise(vec2 p) {
	vec2 cell = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	float value = mix(mix(mineral_hash(cell), mineral_hash(cell + vec2(1.0, 0.0)), f.x),
		mix(mineral_hash(cell + vec2(0.0, 1.0)), mineral_hash(cell + vec2(1.0)), f.x), f.y);
	float footprint = max(length(dFdx(p)), length(dFdy(p)));
	return (value * 2.0 - 1.0) * (1.0 - smoothstep(0.25, 0.9, footprint));
}

// 1 earth, 2 asphalt, 3 paving concrete, 4 gravel; zero leaves materials alone.
// Return relative color variation plus a smaller roughness variation.
vec2 mineral_detail(vec2 p, int kind) {
	mat2 rotation = mat2(vec2(0.8, 0.6), vec2(-0.6, 0.8));
	vec2 warp = vec2(mineral_noise(p * 0.19), mineral_noise(p * 0.19 + vec2(31.0, 17.0)));
	float patch = mineral_noise(rotation * p * 0.34 + warp * 0.4);
	float speckle = mineral_noise(p * 2.3 + warp * 0.3);
	float fine = mineral_noise(rotation * p * 9.0 + vec2(11.0, 7.0));
	if (kind == 1) {
		return vec2(patch * 0.065 + speckle * 0.045 + fine * 0.025, patch * 0.012);
	}
	if (kind == 2) {
		return vec2(patch * 0.025 + speckle * 0.018 + fine * 0.025, patch * 0.009);
	}
	if (kind == 3) {
		return vec2(patch * 0.018 + speckle * 0.014 + fine * 0.012, patch * 0.008);
	}
	if (kind == 4) {
		return vec2(patch * 0.045 + speckle * 0.065 + fine * 0.045, patch * 0.014);
	}
	return vec2(0.0);
}
