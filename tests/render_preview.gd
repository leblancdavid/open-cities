extends SceneTree
## Optional non-headless render check for the active scene, real or synthetic.


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	world.get_node("Overview").make_current()
	for frame in range(20):
		await process_frame
	await RenderingServer.frame_post_draw
	var image := root.get_texture().get_image()
	var error := image.save_png("res://.tools/scene_preview.png")
	print("RENDER_PREVIEW: ", error)
	quit(error)
