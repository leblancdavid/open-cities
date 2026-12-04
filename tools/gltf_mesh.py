"""Shared embedded-glTF mesh replacement; unrelated accessors stay untouched."""
import base64

import numpy as np


def set_mesh(gltf, name, positions, normals, indices, uvs=None, material=None):
    nodes = [n for n in gltf["nodes"] if n.get("name") == name]
    if len(nodes) > 1:
        raise ValueError("Ambiguous mesh role: "+name)
    if nodes:
        mesh = gltf["meshes"][nodes[0]["mesh"]]
        if len(mesh["primitives"]) != 1:
            raise ValueError("Expected a single-material mesh role: "+name)
        material = mesh["primitives"][0]["material"]
    elif material is None:
        raise ValueError("A new mesh role requires a material.")
    else:
        mesh = dict(name=name)
        gltf["scenes"][gltf.get("scene", 0)]["nodes"].append(len(gltf["nodes"]))
        gltf["nodes"].append(dict(name=name, mesh=len(gltf["meshes"])))
        gltf["meshes"].append(mesh)
    positions = np.asarray(positions, dtype="<f4")
    normals = np.asarray(normals, dtype="<f4")
    indices = np.asarray(indices, dtype="<u4").reshape(-1)
    if positions.shape != normals.shape or positions.ndim != 2 or positions.shape[1] != 3:
        raise ValueError("Invalid mesh attributes.")
    if not len(indices) or len(indices) % 3 or indices.max() >= len(positions):
        raise ValueError("Invalid mesh indices.")
    if not np.isfinite(positions).all() or not np.isfinite(normals).all():
        raise ValueError("Non-finite mesh attributes.")
    binary = bytearray()
    buffer_index = len(gltf["buffers"])

    def accessor(array, kind, component, target):
        array = np.ascontiguousarray(array)
        binary.extend(b"\0"*((-len(binary)) % 4))
        offset = len(binary)
        binary.extend(array.tobytes())
        gltf["bufferViews"].append(dict(buffer=buffer_index, byteOffset=offset, byteLength=array.nbytes, target=target))
        spec = dict(bufferView=len(gltf["bufferViews"])-1, componentType=component, count=len(array), type=kind)
        if kind in ("VEC2", "VEC3"):
            spec.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
        gltf["accessors"].append(spec)
        return len(gltf["accessors"])-1

    attributes = dict(POSITION=accessor(positions, "VEC3", 5126, 34962),
                      NORMAL=accessor(normals, "VEC3", 5126, 34962))
    if uvs is not None:
        uvs = np.asarray(uvs, dtype="<f4")
        if uvs.shape != (len(positions), 2) or not np.isfinite(uvs).all():
            raise ValueError("Invalid mesh UVs.")
        attributes["TEXCOORD_0"] = accessor(uvs, "VEC2", 5126, 34962)
    idx = accessor(indices, "SCALAR", 5125, 34963)
    mesh["primitives"] = [dict(attributes=attributes, indices=idx, material=material)]
    gltf["buffers"].append(dict(byteLength=len(binary), uri="data:application/octet-stream;base64,"+
                              base64.b64encode(binary).decode()))


def set_mesh_faces(gltf, name, faces, material=None):
    positions, normals = [], []
    for face in faces:
        face = np.asarray(face, dtype="<f4")
        normal = np.cross(face[1]-face[0], face[2]-face[0])
        length = np.linalg.norm(normal)
        if length < 1e-8:
            continue
        positions.extend(face)
        normals.extend([normal/length]*3)
    set_mesh(gltf, name, positions, normals, np.arange(len(positions)), material=material)
