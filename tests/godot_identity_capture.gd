extends "res://tests/godot_city_finish_capture.gd"
## Drive toward the newest designed building before capturing, without teleporting.


func _initialize() -> void:
	capture_directory = "user://identity_capture"
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			capture_directory = arg.trim_prefix("--capture-output=")
	active_project = true
	DirAccess.make_dir_recursive_absolute(capture_directory)
	call_deferred("run")


func front_edge(world: Node3D) -> Array:
	var entries: Array = world.city_manifest.visual_overrides.filter(
		func(entry: Dictionary) -> bool: return entry.has("building_id") and entry.scene.begins_with("design/buildings/"))
	assert(not entries.is_empty(), "Identity capture needs a reusable designed building.")
	var entry: Dictionary = entries[-1]
	var report_path: String = world.CityPackage.asset_path(world.city_manifest_path, entry.scene.get_base_dir()+"/design.json")
	var report: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(report_path))
	for building: Dictionary in world.map_data.buildings:
		if building.id == entry.building_id:
			var ring: Array = building.footprint
			return [ring[report.front_edge], ring[(int(report.front_edge)+1) % ring.size()]]
	assert(false, "Designed building is absent from source map.")
	return []
