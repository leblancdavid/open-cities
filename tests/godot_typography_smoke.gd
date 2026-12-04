extends SceneTree
## Bundled UI fonts actually resolve; optionally render the HUD with --capture-output=...

var failures: Array[String] = []
var output := ""


func _initialize() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--capture-output="):
			output = arg.trim_prefix("--capture-output=")
	call_deferred("run")


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	world.car.set_physics_process(false)
	check(world.integration_ready, "city initialized")
	check(ProjectSettings.get_setting("gui/theme/custom") == "res://game/ui_theme.tres",
		"shared UI theme selected")
	var count := 0
	for label: Label in world.find_children("*", "Label", true, false):
		var font := label.get_theme_font("font")
		check(font.get_font_name().contains("Barlow"), "label uses bundled Barlow: " + label.text.left(40))
		check(font.has_char("é".unicode_at(0)) and font.has_char("—".unicode_at(0)),
			"font supports accented credits and typographic punctuation")
		count += 1
	check(count >= 5, "HUD, attribution and city wording checked")
	if not output.is_empty() and DisplayServer.get_name() != "headless":
		DirAccess.make_dir_recursive_absolute(output)
		Input.action_press("toggle_overlays")
		await process_frame
		await process_frame
		Input.action_release("toggle_overlays")
		for i in range(12):
			await process_frame
		await RenderingServer.frame_post_draw
		check(root.get_texture().get_image().save_png(output.path_join("hud.png")) == OK,
			"HUD typography capture saved")
	print("GODOT_TYPOGRAPHY_SMOKE: ", failures.size(), " failures")
	quit(0 if failures.is_empty() else 1)
