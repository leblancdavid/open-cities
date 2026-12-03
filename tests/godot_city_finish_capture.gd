extends "res://tests/godot_city_design_capture.gd"


func _initialize() -> void:
	capture_directory = "res://work/city_finish_capture"
	active_project = true
	DirAccess.make_dir_recursive_absolute(capture_directory)
	call_deferred("run")


func finish_visible(world: Node3D, enabled: bool) -> void:
	world.finish_enabled = enabled
	world.set_replacement_enabled(true)


func capture_extra_views(world: Node3D) -> void:
	await super.capture_extra_views(world)
	world.set_replacement_enabled(true)
	world.chase_camera.make_current()
	finish_visible(world, false)
	await save_frame("driven_previous_pass")
	finish_visible(world, true)
	await save_frame("driven_finished")
	var camera := Camera3D.new()
	world.add_child(camera)
	camera.far = 600
	for view: Dictionary in world.city_manifest.get("design_views", []):
		camera.position = world.vec(view.position)
		camera.fov = float(view.get("fov", 65))
		camera.look_at(world.vec(view.target))
		camera.make_current()
		var name := str(view.name).validate_filename()
		finish_visible(world, false)
		await save_frame(name + "_previous_pass")
		finish_visible(world, true)
		await save_frame(name + "_finished")
