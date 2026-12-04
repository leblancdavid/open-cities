extends SceneTree

const SignalVisual = preload("res://game/traffic_signal.gd")
var failures: Array[String] = []


func check(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
	print(("PASS " if condition else "FAIL ")+message)


func _initialize() -> void:
	call_deferred("run")


func run() -> void:
	var exclusive := true
	var clearance := true
	for i in range(760):
		var time := float(i)/10
		var a := SignalVisual.state_at(time, 0)
		var b := SignalVisual.state_at(time, 1)
		exclusive = exclusive and (a == "red" or b == "red")
		if fposmod(time, 19) >= 17:
			clearance = clearance and a == "red" and b == "red"
	check(exclusive, "opposing signal axes never green/amber together")
	check(clearance, "two-second all-red clearance between phases")
	check(SignalVisual.state_at(0, 0) == "green" and SignalVisual.state_at(14, 0) == "amber"
		and SignalVisual.state_at(17, 0) == "red" and SignalVisual.state_at(19, 1) == "green",
		"deterministic green/amber/red boundary states")
	var world: Node3D = load("res://game/main.tscn").instantiate()
	root.add_child(world)
	await physics_frame
	await physics_frame
	world.car.automated = true
	world.car.set_physics_process(false)
	var controllers: Array[Node] = []
	for model: Node3D in world.detail_layers:
		for child: Node in model.get_children():
			if child.get_script() == SignalVisual:
				controllers.append(child)
	check(not controllers.is_empty(), "package opt-in creates signal controllers")
	var valid := true
	for controller: Node in controllers:
		controller.set_process(false)
		valid = valid and controller.lenses.size() == 3
		for time in [0.0, 14.0, 17.0, 19.0, 33.0, 36.0]:
			controller.update_lenses(time)
			var enabled := 0
			for role: String in controller.lenses:
				enabled += int(controller.lenses[role].emission_enabled)
			valid = valid and enabled == 1
	check(valid, "each imported signal resolves three lenses with exactly one active")
	world.set_replacement_enabled(false)
	check(world.detail_layers.all(func(model: Node3D) -> bool: return not model.visible),
		"F6 comparison hides signals with other additive layers")
	world.set_replacement_enabled(true)
	check(world.detail_layers.all(func(model: Node3D) -> bool: return model.visible),
		"comparison restores signal visibility")
	print("GODOT_SIGNAL_SMOKE: ", failures.size(), " failures")
	quit(0 if failures.is_empty() else 1)
