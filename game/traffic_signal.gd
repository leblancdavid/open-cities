extends Node
## Two-phase visual control, shared by all city packages. Never controls physics.

var axis := 0
var lenses: Dictionary = {}
var last_state := ""
const DARK := {"red": Color("#511511"), "amber": Color("#594115"), "green": Color("#123c2a")}
const BRIGHT := {"red": Color("#ff4932"), "amber": Color("#ffc04a"), "green": Color("#51e096")}
const GREEN_SECONDS := 14.0
const AMBER_SECONDS := 3.0
const CLEARANCE_SECONDS := 2.0
const PHASE_SECONDS := GREEN_SECONDS+AMBER_SECONDS+CLEARANCE_SECONDS
const CYCLE_SECONDS := PHASE_SECONDS*2.0


static func state_at(seconds: float, direction_axis: int) -> String:
	var time := fposmod(seconds-direction_axis*PHASE_SECONDS, CYCLE_SECONDS)
	if time < GREEN_SECONDS:
		return "green"
	if time < GREEN_SECONDS+AMBER_SECONDS:
		return "amber"
	return "red"


func configure(model: Node3D, direction_axis: int) -> void:
	axis = direction_axis
	for mesh: MeshInstance3D in model.find_children("*", "MeshInstance3D", true, false):
		for role: String in DARK:
			if str(mesh.name) == "Traffic_"+role:
				var mat := mesh.get_active_material(0) as StandardMaterial3D
				if mat != null:
					mat = mat.duplicate()
					mesh.material_override = mat
					lenses[role] = mat
	# Newly loaded heads must join the current phase, not flash startup green.
	update_lenses(Time.get_ticks_msec()/1000.0)


func update_lenses(seconds: float) -> void:
	var state := state_at(seconds, axis)
	if state == last_state:
		return
	last_state = state
	for role: String in lenses:
		var mat: StandardMaterial3D = lenses[role]
		mat.albedo_color = BRIGHT[role] if role == state else DARK[role]
		mat.emission_enabled = role == state
		mat.emission = BRIGHT[role] if role == state else Color.BLACK
		mat.emission_energy_multiplier = 0.6


func _process(_delta: float) -> void:
	# One shared monotonic clock prevents frame timing drift between approaches.
	update_lenses(Time.get_ticks_msec()/1000.0)
