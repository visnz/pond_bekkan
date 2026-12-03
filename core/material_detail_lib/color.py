"""Editable, texture-based colour layers for Blender 5.2/5.3.

Import in Blender, inspect/plan first, then call apply_layers explicitly. Importing
does not change the scene. This prototype only inserts colour layers at one
specified input; it does not save, render, tune a look, or rearrange existing nodes.
The functions return JSON-compatible reports and raise LookdevError on refusal.
"""

import hashlib
import json
import math
import os

import bpy


OWNER = "_visn_detail_owner"
ROLE = "_visn_detail_role"
MANIFEST = "_visn_detail_manifest"
VERSION = 1


class LookdevError(ValueError):
    """An invalid request, missing dependency, or unsupported material."""


class MutationConflict(LookdevError):
    """The graph has changed; leave it intact for the user to resolve."""


def _material(value):
    mat = bpy.data.materials.get(value) if isinstance(value, str) else value
    if not isinstance(mat, bpy.types.Material):
        raise LookdevError("Material was not found")
    if not mat.use_nodes or mat.node_tree is None:
        raise LookdevError("Material must already use nodes")
    return mat


def _editable(mat):
    for block in (mat, mat.node_tree):
        if (block.library is not None and block.override_library is None
                or not getattr(block, "is_editable", True)):
            raise LookdevError("Linked/read-only material or node tree")


def _objects(mat):
    return [obj for obj in bpy.data.objects
            if any(slot.material == mat for slot in obj.material_slots)]


def _plain(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return list(value)


def _socket_ref(socket, output):
    sockets = socket.node.outputs if output else socket.node.inputs
    return {"node": socket.node.name, "node_type": socket.node.bl_idname,
            "socket": socket.identifier, "index": list(sockets).index(socket)}


def _find_socket(tree, ref, output):
    node = tree.nodes.get(ref["node"])
    if node is None or node.bl_idname != ref["node_type"]:
        raise MutationConflict("Original endpoint was removed or renamed")
    sockets = node.outputs if output else node.inputs
    matches = [s for s in sockets if s.identifier == ref["socket"]]
    if len(matches) == 1:
        return matches[0]
    index = ref["index"]
    if 0 <= index < len(sockets) and sockets[index].identifier == ref["socket"]:
        return sockets[index]
    raise MutationConflict("Original socket changed")


def _endpoint(socket, output, operation_id):
    node = socket.node
    sockets = node.outputs if output else node.inputs
    if node.get(OWNER) == operation_id:
        return {"role": node.get(ROLE), "index": list(sockets).index(socket)}
    return _socket_ref(socket, output)


def _owned_links(tree, operation_id):
    result = []
    for link in tree.links:
        if (link.from_node.get(OWNER) == operation_id
                or link.to_node.get(OWNER) == operation_id):
            result.append([_endpoint(link.from_socket, True, operation_id),
                           _endpoint(link.to_socket, False, operation_id)])
    return sorted(result, key=lambda item: json.dumps(item, sort_keys=True))


def _owned_nodes(tree, operation_id):
    return [node for node in tree.nodes if node.get(OWNER) == operation_id]


def _manifest(tree, operation_id):
    manifests = [node.get(MANIFEST) for node in _owned_nodes(tree, operation_id)
                 if node.get(MANIFEST)]
    if len(manifests) != 1:
        raise MutationConflict("Operation manifest is missing or duplicated")
    try:
        value = json.loads(manifests[0])
    except (TypeError, ValueError) as error:
        raise MutationConflict("Operation manifest is invalid") from error
    if value.get("version") != VERSION:
        raise MutationConflict("Unsupported operation manifest version")
    return value


def _triple(value, field, default):
    value = default if value is None else value
    if isinstance(value, (float, int)):
        value = [value] * 3
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise LookdevError(field + " must have three numbers")
    result = [float(v) for v in value]
    if not all(math.isfinite(v) for v in result):
        raise LookdevError(field + " must be finite")
    return result


def _normalize(config):
    if not isinstance(config, dict):
        raise LookdevError("config must be a dictionary")
    operation_id = config.get("operation_id")
    if not isinstance(operation_id, str) or not operation_id.strip():
        raise LookdevError("A nonempty operation_id is required")
    if len(operation_id) > 120:
        raise LookdevError("operation_id is too long")
    layers = config.get("layers")
    if not isinstance(layers, (list, tuple)) or not 1 <= len(layers) <= 16:
        raise LookdevError("Provide between one and sixteen colour layers")
    normalized = {"operation_id": operation_id,
                  "target_node": config.get("target_node"),
                  "target_socket": config.get("target_socket", "Base Color"),
                  "allow_shared": bool(config.get("allow_shared", False)),
                  "layers": []}
    if config.get("origin") is not None:
        origin = config["origin"]
        if not isinstance(origin, (list, tuple)) or len(origin) != 2:
            raise LookdevError("origin must be [x, y]")
        normalized["origin"] = [float(v) for v in origin]
        if not all(math.isfinite(v) for v in normalized["origin"]):
            raise LookdevError("origin must be finite")
    for index, source in enumerate(layers):
        if not isinstance(source, dict):
            raise LookdevError("Each layer must be a dictionary")
        image_name, image_path = source.get("image_name"), source.get("image_path")
        empty_image = bool(source.get("empty_image", False))
        if (empty_image and (image_name or image_path)
                or not empty_image and bool(image_name) == bool(image_path)):
            raise LookdevError("Each layer requires image_name OR image_path")
        uv_map = source.get("uv_map")
        if not isinstance(uv_map, str) or not uv_map:
            raise LookdevError("An explicit uv_map name is required per layer")
        blend_type = source.get("blend_type", "MIX")
        # This RNA enum is shared by ShaderNodeMixRGB and requires no new node.
        enum = bpy.types.ShaderNodeMixRGB.bl_rna.properties["blend_type"].enum_items
        if blend_type not in {item.identifier for item in enum}:
            raise LookdevError("Unsupported blend_type: " + str(blend_type))
        factor = float(source.get("factor", 0.0))
        if not math.isfinite(factor) or not 0 <= factor <= 1:
            raise LookdevError("factor must be between zero and one")
        layer = {"label": str(source.get("label", "Detail %02d" % (index + 1))),
                 "uv_map": uv_map, "blend_type": blend_type, "factor": factor,
                 "scale": _triple(source.get("scale"), "scale", [1, 1, 1]),
                 "location": _triple(source.get("location"), "location", [0, 0, 0]),
                 "rotation": _triple(source.get("rotation"), "rotation", [0, 0, 0])}
        if 'coordinates' in source:
            if source['coordinates'] not in {'UV', 'TEXCOORD_UV', 'OBJECT', 'GENERATED'}:
                raise LookdevError('Unsupported coordinate source')
            layer['coordinates'] = source['coordinates']
        if empty_image:
            layer["empty_image"] = True
        elif image_name:
            layer["image_name"] = str(image_name)
        else:
            layer["image_path"] = os.path.normpath(bpy.path.abspath(str(image_path)))
        normalized["layers"].append(layer)
    return normalized


def _hash(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()


def _target(mat, config):
    tree = mat.node_tree
    name = config["target_node"]
    if name is not None:
        node = tree.nodes.get(name)
        if node is None:
            raise LookdevError("Target node was not found")
    else:
        candidates = [n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"]
        if len(candidates) != 1:
            raise LookdevError("Specify target_node when Principled selection is ambiguous")
        node = candidates[0]
    selector = config["target_socket"]
    socket = node.inputs.get(selector) if isinstance(selector, str) else None
    if socket is None:
        raise LookdevError("Target input was not found")
    if socket.type != "RGBA" or getattr(socket, "is_multi_input", False):
        raise LookdevError("This prototype requires a single colour (RGBA) input")
    if not getattr(socket, "enabled", True) or getattr(socket, "hide", False):
        raise LookdevError("Target colour input is not enabled")
    if len(socket.links) > 1:
        raise LookdevError("Target input has multiple links")
    return socket


def inspect_material(material):
    """Read only: report graph, users, UV maps, images and existing operations."""
    mat = _material(material)
    tree = mat.node_tree
    objects = _objects(mat)
    return {"material": mat.name, "datablock_users": mat.users,
            "linked": mat.library is not None,
            "objects": [{"name": obj.name, "type": obj.type,
                         "uv_maps": [uv.name for uv in obj.data.uv_layers]
                         if obj.type == "MESH" else []} for obj in objects],
            "nodes": [{"name": n.name, "label": n.label, "type": n.bl_idname,
                       "group": n.node_tree.name if n.type == "GROUP" and n.node_tree else None,
                       "image": n.image.name if n.type == "TEX_IMAGE" and n.image else None,
                       "owner": n.get(OWNER), "role": n.get(ROLE)} for n in tree.nodes],
            "links": [[_socket_ref(l.from_socket, True), _socket_ref(l.to_socket, False)]
                      for l in tree.links],
            "operations": sorted({n.get(OWNER) for n in tree.nodes if n.get(OWNER)})}


def _preflight(mat, config):
    _editable(mat)
    objects = _objects(mat)
    if (mat.users - int(mat.use_fake_user) > 1 or len(objects) > 1) and not config["allow_shared"]:
        raise LookdevError("Shared material: inspect its users and set allow_shared explicitly")
    socket = _target(mat, config)
    animation = mat.node_tree.animation_data
    if not socket.is_linked and animation:
        path = socket.path_from_id("default_value")
        driven = any(curve.data_path == path for curve in animation.drivers)
        if driven or animation.action is not None:
            raise LookdevError("Unlinked target has a driver or node-tree animation; use an explicit linked anchor")
    for layer in config["layers"]:
        for obj in objects:
            if layer.get('coordinates', 'UV') != 'UV':
                continue
            if obj.type != "MESH":
                raise LookdevError("UV validation currently supports mesh users only")
            if obj.data.uv_layers.get(layer["uv_map"]) is None:
                raise LookdevError("UV map %r is missing on a material user" % layer["uv_map"])
        if layer.get("empty_image"):
            continue
        if "image_name" in layer:
            image = bpy.data.images.get(layer["image_name"])
            if image is None:
                raise LookdevError("Image datablock was not found: " + layer["image_name"])
            if image.source not in {"FILE", "GENERATED"}:
                raise LookdevError("This prototype supports file and generated images only")
            if (image.source == "FILE" and not image.packed_file
                    and not os.path.isfile(bpy.path.abspath(image.filepath, library=image.library))):
                raise LookdevError("Image source file is missing: " + image.name)
        elif not os.path.isfile(layer["image_path"]):
            raise LookdevError("Image path does not exist")
    return socket


def plan_layers(material, config):
    """Read only: validate a request and describe its insertion point/dependencies."""
    mat = _material(material)
    config = _normalize(config)
    operation_id = config["operation_id"]
    if _owned_nodes(mat.node_tree, operation_id):
        manifest = _manifest(mat.node_tree, operation_id)
        if manifest["config_hash"] != _hash(config):
            raise MutationConflict("operation_id already belongs to a different configuration")
        report = verify_layers(mat, operation_id)
        if not report["valid"]:
            raise MutationConflict("Existing operation graph changed: " + "; ".join(report["conflicts"]))
        return {"status": "already_applied", "material": mat.name,
                "operation_id": operation_id, "verification": report}
    socket = _preflight(mat, config)
    return {"status": "planned", "material": mat.name, "operation_id": operation_id,
            "target": _socket_ref(socket, False),
            "source": _socket_ref(socket.links[0].from_socket, True) if socket.is_linked else None,
            "default": _plain(socket.default_value), "layers": config["layers"],
            "objects": [obj.name for obj in _objects(mat)],
            "new_node_count": len(config["layers"]) * 5,
            "warnings": ([] if _objects(mat) else ["No object users: UV names cannot yet be checked"])}


def _new_node(tree, kind, operation_id, role):
    node = tree.nodes.new(kind)
    node[OWNER] = operation_id
    node[ROLE] = role
    node.name = "Detail / " + role
    return node


def _build_layer(tree, operation_id, index, layer, image, origin):
    """Create one editable branch. Kept separate for transaction failure testing."""
    prefix = "layer_%d_" % index
    frame = _new_node(tree, "NodeFrame", operation_id, prefix + "frame")
    coordinates = layer.get('coordinates', 'UV')
    frame.label = "%02d | %s | %s / scale / mix" % (index + 1, layer["label"],
        {'UV':'UV', 'TEXCOORD_UV':'UV', 'OBJECT':'Object', 'GENERATED':'Generated'}[coordinates])
    frame.use_custom_color = True
    frame.color = (0.17, 0.22, 0.27)
    frame.location = origin
    uv = _new_node(tree, 'ShaderNodeUVMap' if coordinates == 'UV' else 'ShaderNodeTexCoord', operation_id, prefix + 'uv')
    mapping = _new_node(tree, "ShaderNodeMapping", operation_id, prefix + "mapping")
    texture = _new_node(tree, "ShaderNodeTexImage", operation_id, prefix + "image")
    mix = _new_node(tree, "ShaderNodeMixRGB", operation_id, prefix + "mix")
    for node in (uv, mapping, texture, mix):
        node.parent = frame
    # Colour runs left to right across the Mix nodes, UV branches sit below it.
    uv.location = (0, -250)
    mapping.location = (190, -250)
    texture.location = (410, -250)
    mix.location = (710, 0)
    uv.width, mapping.width, texture.width, mix.width = 160, 190, 250, 190
    if coordinates == 'UV':
        uv.uv_map = layer['uv_map']
    uv.label = 'UV | ' + layer['uv_map'] if coordinates == 'UV' else 'Texture Coordinate'
    mapping.label = "Texture scale / orientation"
    mapping.inputs["Scale"].default_value = layer["scale"]
    mapping.inputs["Location"].default_value = layer["location"]
    mapping.inputs["Rotation"].default_value = layer["rotation"]
    texture.image = image
    texture.extension = "REPEAT"
    texture.label = layer["label"]
    mix.blend_type = layer["blend_type"]
    mix.use_clamp = False
    mix.inputs[0].default_value = layer["factor"]
    mix.label = "%02d | %s | strength" % (index + 1, layer["label"])
    tree.links.new(uv.outputs[{'UV':'UV', 'TEXCOORD_UV':'UV', 'OBJECT':'Object', 'GENERATED':'Generated'}[coordinates]], mapping.inputs['Vector'])
    tree.links.new(mapping.outputs["Vector"], texture.inputs["Vector"])
    tree.links.new(texture.outputs["Color"], mix.inputs[2])
    return mix


def _delete_owned(tree, operation_id):
    # Resolve each node again by name. Never inspect a cached RNA after removal.
    names = [n.name for n in tree.nodes if n.get(OWNER) == operation_id]
    for name in names:
        node = tree.nodes.get(name)
        if node is not None:
            tree.nodes.remove(node)


def apply_layers(material, config):
    """Insert an explicit colour chain. Same ID/config is safe to call repeatedly.

    New image_path datablocks loaded by a failed attempt are removed if unused.
    Existing images are never recoloured or renamed. No undo or save is implicit.
    """
    mat = _material(material)
    config = _normalize(config)
    plan = plan_layers(mat, config)
    if plan["status"] == "already_applied":
        return plan
    tree = mat.node_tree
    operation_id = config["operation_id"]
    socket = _target(mat, config)
    original_default = _plain(socket.default_value)
    original_source = plan["source"]
    original_target = plan["target"]
    images_before = {image.as_pointer() for image in bpy.data.images}
    created_images = []
    committed = False
    try:
        # Dependency loading happens before any graph connection changes.
        images = []
        for layer in config["layers"]:
            if layer.get("empty_image"):
                image = None
            elif "image_name" in layer:
                image = bpy.data.images[layer["image_name"]]
            else:
                image = bpy.data.images.load(layer["image_path"], check_existing=True)
            if image is not None and image.as_pointer() not in images_before and image.name not in created_images:
                created_images.append(image.name)
            images.append(image)
        origin = config.get("origin")
        if origin is None:
            # Reserve space left of all existing nodes. Existing nodes stay put.
            origin = [min((n.location.x for n in tree.nodes), default=0)
                      - 1040 * len(config["layers"]), socket.node.location.y]
        mixes = []
        for index, layer in enumerate(config["layers"]):
            mix = _build_layer(tree, operation_id, index, layer, images[index],
                               (origin[0] + index * 1040, origin[1]))
            mixes.append(mix)
        if original_source is None:
            mixes[0].inputs[1].default_value = original_default
        else:
            tree.links.new(_find_socket(tree, original_source, True), mixes[0].inputs[1])
        for previous, following in zip(mixes, mixes[1:]):
            tree.links.new(previous.outputs[0], following.inputs[1])
        tree.links.new(mixes[-1].outputs[0], socket)
        manifest = {"version": VERSION, "operation_id": operation_id,
                    "config_hash": _hash(config), "config": config,
                    "target": original_target, "source": original_source,
                    "default": original_default,
                    "roles": {n.get(ROLE): n.bl_idname for n in _owned_nodes(tree, operation_id)},
                    "links": _owned_links(tree, operation_id),
                    "loaded_images": created_images}
        frame = next(n for n in _owned_nodes(tree, operation_id)
                     if n.get(ROLE) == "layer_0_frame")
        frame[MANIFEST] = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        verification = verify_layers(mat, operation_id)
        if not verification["valid"]:
            raise MutationConflict("New graph did not pass verification")
        committed = True
        return {"status": "applied", "material": mat.name,
                "operation_id": operation_id, "verification": verification,
                "loaded_images": list(created_images)}
    finally:
        if not committed:
            _delete_owned(tree, operation_id)
            target = _find_socket(tree, original_target, False)
            if original_source is not None:
                tree.links.new(_find_socket(tree, original_source, True), target)
            else:
                for link in list(target.links):
                    tree.links.remove(link)
                target.default_value = original_default
            for name in created_images:
                image = bpy.data.images.get(name)
                if image is not None and image.users == 0:
                    bpy.data.images.remove(image)


def verify_layers(material, operation_id):
    """Check ownership and topology; artist edits to values/layout are allowed.

    This is structural verification, not a visual quality judgement. Renaming an
    original endpoint is conservatively reported as a conflict. Renaming owned
    nodes is supported because their identity comes from private role tags.
    """
    mat = _material(material)
    tree = mat.node_tree
    manifest = _manifest(tree, operation_id)
    owned = _owned_nodes(tree, operation_id)
    roles = [node.get(ROLE) for node in owned]
    conflicts = []
    if len(set(roles)) != len(roles):
        conflicts.append("Owned roles were duplicated")
    if {n.get(ROLE): n.bl_idname for n in owned} != manifest["roles"]:
        conflicts.append("Owned nodes were removed, replaced, or retagged")
    if _owned_links(tree, operation_id) != manifest["links"]:
        conflicts.append("Owned connections or external endpoint names changed")
    if any(n.get(OWNER) != operation_id and n.parent is not None
           and n.parent.get(OWNER) == operation_id for n in tree.nodes):
        conflicts.append("An external user node was parented to an owned Frame")
    if manifest["source"] is None:
        try:
            target = _find_socket(tree, manifest["target"], False)
            if _plain(target.default_value) != manifest["default"]:
                conflicts.append("Original unlinked input default was edited")
        except MutationConflict:
            conflicts.append("Original target endpoint changed")
    empty_roles = {"layer_%d_image" % i for i, layer in enumerate(manifest["config"]["layers"])
                   if layer.get("empty_image")}
    for role, kind in manifest["roles"].items():
        if kind == "ShaderNodeTexImage":
            node = next((n for n in owned if n.get(ROLE) == role), None)
            if node is not None and node.image is None and role not in empty_roles:
                conflicts.append("An owned image texture has no image")
    return {"valid": not conflicts, "material": mat.name,
            "operation_id": operation_id, "node_count": len(owned),
            "layer_count": len(manifest["config"]["layers"]), "conflicts": conflicts}


def remove_layers(material, operation_id):
    """Restore the previous input, removing only this operation's added nodes.

    Refuses when topology changed or an owned node gained an external connection.
    Factor/Mapping/image/layout edits alone do not block intentional removal.
    Loaded images are kept as user resources; no asset/image cleanup is implicit.
    """
    mat = _material(material)
    _editable(mat)
    tree = mat.node_tree
    if not _owned_nodes(tree, operation_id):
        return {"status": "not_found", "material": mat.name, "operation_id": operation_id}
    manifest = _manifest(tree, operation_id)
    verification = verify_layers(mat, operation_id)
    if not verification["valid"]:
        raise MutationConflict("Removal refused: " + "; ".join(verification["conflicts"]))
    target = _find_socket(tree, manifest["target"], False)
    source = _find_socket(tree, manifest["source"], True) if manifest["source"] else None
    # Resolve all endpoints before deletion. Verification protects edited defaults.
    if source is not None:
        tree.links.new(source, target)
    else:
        for link in list(target.links):
            tree.links.remove(link)
        target.default_value = manifest["default"]
    _delete_owned(tree, operation_id)
    return {"status": "removed", "material": mat.name, "operation_id": operation_id,
            "removed_node_count": verification["node_count"]}
