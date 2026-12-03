extends "res://tests/godot_city_finish_capture.gd"
## Driven capture, separate from the approved pre-frontage evidence.


func _initialize() -> void:
	capture_directory = "user://frontage_capture"
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			capture_directory = arg.trim_prefix("--capture-output=")
	active_project = true
	DirAccess.make_dir_recursive_absolute(capture_directory)
	call_deferred("run")
