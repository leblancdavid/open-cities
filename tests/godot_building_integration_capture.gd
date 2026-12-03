extends "res://tests/godot_building_candidate_capture.gd"


func front_edge(world: Node3D) -> Array:
	return world.city_manifest.visual_overrides[0].front_edge_world


func _initialize() -> void:
	capture_directory = "res://work/active_building_capture"
	active_project = true
	DirAccess.make_dir_recursive_absolute(capture_directory)
	super._initialize()
