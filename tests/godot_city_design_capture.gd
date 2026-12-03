extends "res://tests/godot_building_integration_capture.gd"


func _initialize() -> void:
	capture_directory = "res://work/city_design_capture"
	active_project = true
	DirAccess.make_dir_recursive_absolute(capture_directory)
	call_deferred("run")


func capture_extra_views(world: Node3D) -> void:
	var camera := Camera3D.new()
	world.add_child(camera)
	camera.far = 600
	for view: Dictionary in world.city_manifest.get("design_views", []):
		camera.position = world.vec(view.position)
		camera.fov = float(view.get("fov", 65))
		camera.look_at(world.vec(view.target))
		camera.make_current()
		var name := str(view.name).validate_filename()
		world.set_replacement_enabled(true)
		await save_frame(name + "_detailed")
		world.set_replacement_enabled(false)
		await save_frame(name + "_original")
	world.set_replacement_enabled(true)
