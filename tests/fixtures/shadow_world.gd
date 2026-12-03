extends "res://game/world.gd"
## Invented tall-caster regression. No local city data, downloads or photographs.


func _ready() -> void:
	map_data = {"height_m": 72, "ground": {"center": [0, -0.1, 0], "size": [160, 0.2, 160]},
		"buildings": [{"id": "fixture/tower", "source_feature_id": "fixture/tower", "height_m": 72,
			"footprint": [[-12, 0, -10], [12, 0, -10], [12, 0, 10], [-12, 0, 10]],
			"collision_triangles": [[0, 1, 2], [0, 2, 3]]}]}
	build_collision()
	setup_environment()
	var sun: DirectionalLight3D = find_children("*", "DirectionalLight3D", true, false)[0]
	sun.light_energy = 0.9
	var environment_node: WorldEnvironment = find_children("*", "WorldEnvironment", true, false)[0]
	environment_node.environment.ambient_light_energy = 0.38
	var material := StandardMaterial3D.new()
	material.albedo_color = Color(0.65, 0.65, 0.65)
	material.roughness = 1
	var floor_mesh := PlaneMesh.new()
	floor_mesh.size = Vector2(160, 160)
	var floor_instance := MeshInstance3D.new()
	floor_instance.mesh = floor_mesh
	floor_instance.material_override = material
	floor_instance.position.y = 0.001
	add_child(floor_instance)
	var tower := BoxMesh.new()
	tower.size = Vector3(24, 72, 20)
	var tower_instance := MeshInstance3D.new()
	tower_instance.mesh = tower
	tower_instance.material_override = material
	tower_instance.position.y = 36
	add_child(tower_instance)
	car = CharacterBody3D.new()
	car.position = Vector3(-70, 1, -70)
	add_child(car)


func _process(_delta: float) -> void:
	pass
