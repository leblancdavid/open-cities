extends SceneTree
## Shared clean-view controls; also checks native fullscreen and resize when rendered.

var failures: Array[String] = []


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ") + message)


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	check(world.integration_ready, "city initialized")
	world.car.automated = true
	world.car.set_physics_process(false)
	check(not world.overlays_visible and world.overlay_layers.size() == 2, "shared HUD defaults to clean view")
	check(world.overlay_layers.all(func(layer: CanvasLayer) -> bool: return not layer.visible), "all HUD/credit overlays hidden")
	check(world.route_guides.all(func(guide: Dictionary) -> bool: return not guide.node.visible), "debug route arrows hidden")
	if world.map_data.has("reference_route"):
		check(not world.route_guides.is_empty(), "actual generated route overlay registered")
	Input.action_press("toggle_overlays")
	await process_frame
	await process_frame
	Input.action_release("toggle_overlays")
	await process_frame
	check(world.overlays_visible and world.overlay_layers.all(func(layer: CanvasLayer) -> bool: return layer.visible),
		"H restores controls, telemetry, city details and attribution")
	check(world.route_guides.all(func(guide: Dictionary) -> bool: return guide.node.visible == guide.original),
		"H restores only original route-guide visibility")
	Input.action_press("toggle_overlays")
	await process_frame
	await process_frame
	Input.action_release("toggle_overlays")
	await process_frame
	check(not world.overlays_visible and world.overlay_layers.all(func(layer: CanvasLayer) -> bool: return not layer.visible),
		"H returns to clean view")
	check(ProjectSettings.get_setting("display/window/stretch/aspect") == "expand", "viewport expands to window aspect ratio")
	check(ProjectSettings.get_setting("display/window/size/mode") == Window.MODE_MAXIMIZED, "standalone game starts maximized")
	check(ProjectSettings.get_setting("display/window/size/resizable"), "window remains resizable")
	if DisplayServer.get_name() != "headless":
		root.mode = Window.MODE_WINDOWED
		await process_frame
		Input.action_press("toggle_fullscreen")
		await process_frame
		await process_frame
		Input.action_release("toggle_fullscreen")
		await process_frame
		check(root.mode == Window.MODE_FULLSCREEN, "F11 enters native fullscreen")
		Input.action_press("toggle_fullscreen")
		await process_frame
		await process_frame
		Input.action_release("toggle_fullscreen")
		await process_frame
		check(root.mode == Window.MODE_WINDOWED, "F11 restores previous window mode")
		for size: Vector2i in [Vector2i(1600, 800), Vector2i(960, 800)]:
			root.size = size
			for i in range(8):
				await process_frame
			await RenderingServer.frame_post_draw
			var image := root.get_texture().get_image()
			check(image.get_width() == root.size.x and image.get_height() == root.size.y,
				"3D render fills resized window: " + str(root.size))
			var clear_edges := true
			for pixel: Vector2i in [Vector2i(1, 1), Vector2i(image.get_width()-2, 1),
					Vector2i(1, image.get_height()-2), Vector2i(image.get_width()-2, image.get_height()-2)]:
				var color := image.get_pixelv(pixel)
				clear_edges = clear_edges and maxf(color.r, maxf(color.g, color.b)) > 0.005
			check(clear_edges, "no black letterbox/pillarbox borders")
		var folder := "res://work/display_smoke"
		DirAccess.make_dir_recursive_absolute(folder)
		check(root.get_texture().get_image().save_png(folder+"/clean_view.png") == OK, "clean-view screenshot saved")
	print("GODOT_DISPLAY_SMOKE: ", failures.size(), " failures")
	quit(0 if failures.is_empty() else 1)
