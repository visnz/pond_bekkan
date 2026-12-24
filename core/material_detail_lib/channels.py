"""Editable RGB Mix placeholders for explicitly selected material channels.

Each layer starts in MIX mode at Factor 0: A is the original signal and B is
the candidate image. Roughness/specular keep their existing RGB-to-value
conversion at the final shader input. Normal maps must be staged at the colour
input of the existing Normal Map node, before decoding. No scene change occurs
on import, and no save, render, texture loading or UV edit is implicit.
"""

import hashlib
import json
import math
import os

import bpy


OWNER = "_visn_channel_owner"
ROLE = "_visn_channel_role"
MANIFEST = "_visn_channel_manifest"
VERSION = 1


class StagingError(ValueError):
    """The request cannot safely use this explicit RGB staging route."""


class MutationConflict(StagingError):
    """The graph changed; leave the user's subsequent edits intact."""


def _material(value):
    mat = bpy.data.materials.get(value) if isinstance(value, str) else value
    if not isinstance(mat, bpy.types.Material) or mat.node_tree is None:
        raise StagingError("Material with an existing node tree is required")
    return mat


def _editable(mat):
    for block in (mat, mat.node_tree):
        if (block.library is not None and block.override_library is None
                or not getattr(block, "is_editable", True)):
            raise StagingError("Linked/read-only material or node tree")


def _objects(mat):
    return [obj for obj in bpy.data.objects
            if any(slot.material == mat for slot in obj.material_slots)]


def _triple(value, default, field):
    value = default if value is None else value
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise StagingError(field + " must contain three numbers")
    result = [float(v) for v in value]
    if not all(math.isfinite(v) for v in result):
        raise StagingError(field + " must be finite")
    return result


def _normalize(config):
    if not isinstance(config, dict):
        raise StagingError("config must be a dictionary")
    op = config.get("operation_id")
    if not isinstance(op, str) or not op.strip() or len(op) > 120:
        raise StagingError("A nonempty operation_id up to 120 characters is required")
    channels = config.get("channels")
    if not isinstance(channels, (list, tuple)) or not 1 <= len(channels) <= 16:
        raise StagingError("Provide one to sixteen explicit channels")
    result = {"operation_id": op, "allow_shared": bool(config.get("allow_shared", False)),
              "skip_without_image": bool(config.get("skip_without_image", True)),
              "channels": []}
    # Opt-in keeps existing v1 config hashes and the prototype's strict default.
    if config.get("allow_untextured"):
        result["allow_untextured"] = True
    endpoints = set()
    for index, source in enumerate(channels):
        if not isinstance(source, dict):
            raise StagingError("Each channel must be a dictionary")
        node, socket = source.get("target_node"), source.get("target_socket")
        if not isinstance(node, str) or not node or not isinstance(socket, str) or not socket:
            raise StagingError("Each channel needs target_node and target_socket")
        if (node, socket) in endpoints:
            raise StagingError("Duplicate channel insertion point")
        endpoints.add((node, socket))
        normal_group = source.get("normal_group")
        normal_base = bool(source.get('normal_base'))
        data_type = source.get("data_type", "RGBA")
        if data_type != "RGBA" and not (data_type == "VECTOR" and (normal_base or isinstance(normal_group, str) and normal_group)):
            raise StagingError("Only encoded RGB staging is implemented; VECTOR normals are not supported")
        name = str(source.get("channel", source.get("label", socket)))
        channel = {"channel": name, "label": str(source.get("label", name)),
                   "target_node": node, "target_socket": socket, "data_type": data_type, "layers": []}
        if normal_base:
            if normal_group or data_type != 'VECTOR' or name.casefold() != 'normal':
                raise StagingError('基础法线只能接入Normal向量通道')
            channel['normal_base'] = True
        if normal_group:
            if data_type != "VECTOR":
                raise StagingError("A normal blend group requires a VECTOR channel")
            channel["normal_group"] = normal_group
        if source.get("origin") is not None:
            origin = source["origin"]
            if not isinstance(origin, (list, tuple)) or len(origin) != 2:
                raise StagingError("origin must contain x and y")
            channel["origin"] = [float(v) for v in origin]
            if not all(math.isfinite(v) for v in channel["origin"]):
                raise StagingError("origin must be finite")
        layers = source.get("layers", [])
        if not isinstance(layers, (list, tuple)) or len(layers) > 16:
            raise StagingError("layers must contain at most sixteen candidates")
        for layer_index, layer_source in enumerate(layers):
            if not isinstance(layer_source, dict):
                raise StagingError("Each layer must be a dictionary")
            if "factor" in layer_source or "blend_type" in layer_source:
                raise StagingError("New layers always use MIX at Factor 0; adjust nodes after creation")
            if layer_source.get("normal_map"):
                raise StagingError("Stage encoded normal RGB before the existing Normal Map; do not add another decoder")
            image_name, uv = layer_source.get("image_name"), layer_source.get("uv_map")
            empty_image = bool(layer_source.get("empty_image", False))
            if (empty_image and image_name
                    or not empty_image and (not isinstance(image_name, str) or not image_name)):
                raise StagingError("A candidate image_name is required")
            if not isinstance(uv, str) or not uv:
                raise StagingError("An explicit uv_map is required")
            layer = {"uv_map": uv,
                     "label": str(layer_source.get("label", "Candidate %02d" % (layer_index + 1))),
                     "scale": _triple(layer_source.get("scale"), [1, 1, 1], "scale"),
                     "rotation": _triple(layer_source.get("rotation"), [0, 0, 0], "rotation"),
                     "location": _triple(layer_source.get("location"), [0, 0, 0], "location")}
            layer["empty_image" if empty_image else "image_name"] = True if empty_image else image_name
            if 'normal_decoder' in layer_source:
                if layer_source['normal_decoder'] not in {'NORMAL_MAP','BUMP'}:
                    raise StagingError('Unsupported normal decoder')
                layer['normal_decoder'] = layer_source['normal_decoder']
            if 'coordinates' in layer_source:
                if layer_source['coordinates'] not in {'UV', 'TEXCOORD_UV', 'OBJECT', 'GENERATED'}:
                    raise StagingError('Unsupported coordinate source')
                layer['coordinates'] = layer_source['coordinates']
            if layer["scale"][0] == 0 or layer["scale"][1] == 0:
                raise StagingError("UV scale must not collapse an axis")
            channel["layers"].append(layer)
        result["channels"].append(channel)
    return result


def _hash(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()


def _ref(socket, output):
    sockets = socket.node.outputs if output else socket.node.inputs
    return {"node": socket.node.name, "node_type": socket.node.bl_idname,
            "socket": socket.identifier, "index": list(sockets).index(socket)}


def _resolve(tree, ref, output):
    node = tree.nodes.get(ref["node"])
    if node is None or node.bl_idname != ref["node_type"]:
        raise MutationConflict("Original endpoint was removed, renamed or replaced")
    sockets = node.outputs if output else node.inputs
    matches = [s for s in sockets if s.identifier == ref["socket"]]
    if len(matches) == 1:
        return matches[0]
    index = ref["index"]
    if 0 <= index < len(sockets) and sockets[index].identifier == ref["socket"]:
        return sockets[index]
    raise MutationConflict("Original endpoint socket changed")


def _owned(tree, op):
    return [n for n in tree.nodes if n.get(OWNER) == op]


def _endpoint(socket, output, op):
    if socket.node.get(OWNER) == op:
        sockets = socket.node.outputs if output else socket.node.inputs
        return {"role": socket.node.get(ROLE), "index": list(sockets).index(socket)}
    return _ref(socket, output)


def _links(tree, op):
    links = [[_endpoint(l.from_socket, True, op), _endpoint(l.to_socket, False, op)]
             for l in tree.links if l.from_node.get(OWNER) == op or l.to_node.get(OWNER) == op]
    return sorted(links, key=lambda item: json.dumps(item, sort_keys=True))


def _manifest(tree, op):
    values = [n.get(MANIFEST) for n in _owned(tree, op) if n.get(MANIFEST)]
    if len(values) != 1:
        raise MutationConflict("Operation manifest is missing or duplicated")
    try:
        data = json.loads(values[0])
    except (TypeError, ValueError) as error:
        raise MutationConflict("Invalid operation manifest") from error
    if data.get("version") != VERSION:
        raise MutationConflict("Unsupported operation manifest version")
    return data


def normal_group_sockets(group):
    """Validate the inspected user asset's public vector/strength interface."""
    expected = {('INPUT', '法线 A'): 'NodeSocketVector', ('INPUT', '法线 B'): 'NodeSocketVector',
                ('INPUT', 'A 强度'): 'NodeSocketFloat', ('INPUT', 'B 强度'): 'NodeSocketFloat',
                ('OUTPUT', 'Normal'): 'NodeSocketVector'}
    if group is None or group.bl_idname != 'ShaderNodeTree':
        raise StagingError('法线叠加资产不是可用的 Shader 节点组')
    sockets = {(item.in_out, item.name): item for item in group.interface.items_tree if item.item_type == 'SOCKET'}
    if any(key not in sockets or sockets[key].socket_type != kind for key, kind in expected.items()):
        raise StagingError('法线叠加资产需要法线 A/B、A/B 强度以及 Normal 向量输出')
    return {key: sockets[key].identifier for key in expected}


def _target(tree, channel):
    node = tree.nodes.get(channel["target_node"])
    socket = node.inputs.get(channel["target_socket"]) if node else None
    if socket is None:
        raise StagingError("Explicit target input was not found")
    vector_normal = bool(channel.get("normal_group") or channel.get('normal_base'))
    if socket.type not in ({"VECTOR"} if vector_normal else {"RGBA", "VALUE"}) or getattr(socket, "is_multi_input", False):
        raise StagingError("Only RGB or scalar targets receiving an existing RGB signal are supported")
    if not getattr(socket, "enabled", True):
        raise StagingError("Target input is not enabled")
    if len(socket.links) > 1:
        raise StagingError("Target has multiple incoming links")
    is_normal = channel["channel"].casefold() == "normal" or node.type == "NORMAL_MAP"
    if vector_normal:
        if channel.get('normal_base'):
            if not is_normal or socket.is_linked or len(channel['layers']) != 1:
                raise StagingError('基础法线接入要求未连接的Normal输入及一张候选图')
            return socket, True
        if not is_normal or not socket.is_linked or socket.links[0].from_socket.type != 'VECTOR':
            raise StagingError('法线叠加需要已有 Normal Map 或 Bump 的向量输出')
        normal_group_sockets(bpy.data.node_groups.get(channel['normal_group']))
        return socket, True
    if is_normal and (node.type != "NORMAL_MAP" or socket.identifier != "Color"):
        raise StagingError("Normal staging must target the existing Normal Map Color input before decoding")
    return socket, is_normal


def _has_image_upstream(socket):
    pending = [socket.node]
    visited = set()
    while pending:
        node = pending.pop()
        pointer = node.as_pointer()
        if pointer in visited:
            continue
        visited.add(pointer)
        if node.type == "TEX_IMAGE" and node.image is not None:
            return True
        # Opaque/reusable groups are not traversed or interpreted by this helper.
        if node.type == "GROUP":
            continue
        pending.extend(link.from_node for inp in node.inputs for link in inp.links)
    return False


def _preflight(mat, config):
    _editable(mat)
    objects = _objects(mat)
    if (mat.users - int(mat.use_fake_user) > 1 or len(objects) > 1) and not config["allow_shared"]:
        raise StagingError("Shared material: inspect all users and set allow_shared explicitly")
    staged, skipped = [], []
    for index, channel in enumerate(config["channels"]):
        target, is_normal = _target(mat.node_tree, channel)
        reason = None
        allow_untextured = config.get("allow_untextured", False)
        if not target.is_linked and not allow_untextured:
            reason = "No existing texture-driven input; original constant is retained"
        elif target.is_linked and not _has_image_upstream(target.links[0].from_socket) and not allow_untextured:
            reason = "No inspectable upstream image; groups are not traversed"
        if reason:
            if not config["skip_without_image"]:
                raise StagingError(reason)
            skipped.append({"index": index, "channel": channel["channel"], "reason": reason})
            continue
        source = target.links[0].from_socket if target.is_linked else None
        allowed = {"VECTOR"} if channel.get('normal_group') or channel.get('normal_base') else {"RGBA", "VALUE"} if allow_untextured else {"RGBA"}
        if source is not None and source.type not in allowed:
            raise StagingError("This RGB route requires an original RGBA source; scalar/vector conversions would change the signal")
        if not channel["layers"]:
            raise StagingError("A texture-driven channel needs at least one candidate layer")
        for layer in channel["layers"]:
            if not layer.get("empty_image"):
                image = bpy.data.images.get(layer["image_name"])
                if image is None:
                    raise StagingError("Candidate image was not found: " + layer["image_name"])
                if image.source not in {"FILE", "GENERATED"}:
                    raise StagingError("Only ordinary file and generated images are supported")
                if image.colorspace_settings.name != "Non-Color":
                    raise StagingError("Candidate data/normal images must already be Non-Color; shared image settings are not changed")
                if (image.source == "FILE" and not image.packed_file
                        and not os.path.isfile(bpy.path.abspath(image.filepath, library=image.library))):
                    raise StagingError("Candidate image file is missing")
            for obj in objects:
                if layer.get('coordinates', 'UV') != 'UV' and not is_normal:
                    continue
                if obj.type != "MESH" or obj.data.uv_layers.get(layer["uv_map"]) is None:
                    raise StagingError("A material user has no supported mesh UV map: " + layer["uv_map"])
            if is_normal and (any(abs(v) > 1e-9 for v in layer["rotation"])
                              or any(v <= 0 for v in layer["scale"])
                              or not math.isclose(layer["scale"][0], layer["scale"][1], rel_tol=1e-7)):
                raise StagingError("Normal candidates require positive uniform XY scale and zero rotation; rotations/mirrors need tangent-direction correction")
        staged.append({"index": index, "channel": channel["channel"],
                       "target": _ref(target, False), "source": _ref(source, True) if source else None,
                       "layer_count": len(channel["layers"]), "normal_encoded_rgb": is_normal and not (channel.get('normal_group') or channel.get('normal_base'))})
        if channel.get('normal_group'):
            staged[-1]['normal_vector'] = True
        if channel.get('normal_base'):
            staged[-1]['normal_base'] = True
        if source is None:
            staged[-1]["default"] = (float(target.default_value) if target.type == "VALUE"
                                      else list(target.default_value))
    return staged, skipped


def plan_channel_staging(material, config):
    """Read-only plan; unlinked or non-image channels are explicitly reported."""
    mat = _material(material)
    config = _normalize(config)
    op = config["operation_id"]
    if _owned(mat.node_tree, op):
        manifest = _manifest(mat.node_tree, op)
        if manifest["config_hash"] != _hash(config):
            raise MutationConflict("operation_id belongs to a different configuration")
        verification = verify_channel_staging(mat, op)
        if not verification["valid"]:
            raise MutationConflict("Existing operation changed: " + "; ".join(verification["conflicts"]))
        return {"status": "already_applied", "material": mat.name,
                "operation_id": op, "verification": verification}
    channels, skipped = _preflight(mat, config)
    return {"status": "planned" if channels else "nothing_to_stage", "material": mat.name,
            "operation_id": op, "channels": channels, "skipped": skipped,
            "objects": [o.name for o in _objects(mat)],
            "new_node_count": sum(c["layer_count"] * (6 if c.get('normal_vector') else 5) for c in channels),
            "default": ({"mode": "BASIC_NORMAL", "strength": 1.0}
                        if all(c.get('normal_base') for c in channels) else
                        {"mode": "MIX", "factor": 0.0, "A": "original", "B": "candidate"})}


def _new(tree, kind, op, role):
    node = tree.nodes.new(kind)
    node[OWNER], node[ROLE] = op, role
    node.name = "Channel staging / " + role
    return node


def _build_layer(tree, op, channel_index, layer_index, channel, layer, image, origin):
    """Build one branch; separate function allows meaningful failure injection."""
    prefix = "channel_%d_layer_%d_" % (channel_index, layer_index)
    frame = _new(tree, "NodeFrame", op, prefix + "frame")
    frame.label = "%s %02d | A原/B候选 | MIX 0" % (channel["label"], layer_index + 1)
    frame.location = origin
    frame.use_custom_color = True
    frame.color = (0.18, 0.23, 0.28)
    coordinates = layer.get('coordinates', 'UV')
    uv = _new(tree, 'ShaderNodeUVMap' if coordinates == 'UV' else 'ShaderNodeTexCoord', op, prefix + 'uv')
    mapping = _new(tree, "ShaderNodeMapping", op, prefix + "mapping")
    texture = _new(tree, "ShaderNodeTexImage", op, prefix + "image")
    if channel.get('normal_base'):
        decoder = _new(tree, 'ShaderNodeBump' if layer.get('normal_decoder') == 'BUMP' else 'ShaderNodeNormalMap', op, prefix+'mix')
        for node in (uv,mapping,texture,decoder):
            node.parent = frame
        frame.label = channel['label'] + ' · 基础接入'
        uv.location, mapping.location = (0,-80),(190,-80)
        texture.location, decoder.location = (410,-80),(710,-80)
        texture.width, decoder.width = 250,190
        if coordinates == 'UV':
            uv.uv_map = layer['uv_map']
        coordinate_socket = uv.outputs[{'UV':'UV','TEXCOORD_UV':'UV','OBJECT':'Object','GENERATED':'Generated'}[coordinates]]
        for name,key in (('Scale','scale'),('Rotation','rotation'),('Location','location')):
            mapping.inputs[name].default_value = layer[key]
        texture.image = image
        if decoder.type == 'NORMAL_MAP':
            decoder.space,decoder.uv_map = 'TANGENT',layer['uv_map']
        tree.links.new(coordinate_socket,mapping.inputs['Vector'])
        tree.links.new(mapping.outputs['Vector'],texture.inputs['Vector'])
        tree.links.new(texture.outputs['Color'],decoder.inputs['Height' if decoder.type=='BUMP' else 'Color'])
        return decoder
    vector_normal = bool(channel.get('normal_group'))
    mix = _new(tree, 'ShaderNodeGroup' if vector_normal else 'ShaderNodeMixRGB', op, prefix + 'mix')
    for node in (uv, mapping, texture, mix):
        node.parent = frame
    uv.location, mapping.location = (0, -250), (190, -250)
    texture.location, mix.location = (410, -250), (710, 0)
    uv.width, mapping.width, texture.width, mix.width = 160, 190, 250, 210
    if coordinates == 'UV':
        uv.uv_map = layer['uv_map']
    uv.label = 'UV | ' + layer['uv_map'] if coordinates == 'UV' else 'Texture Coordinate'
    coordinate_socket = uv.outputs[{'UV':'UV', 'TEXCOORD_UV':'UV', 'OBJECT':'Object', 'GENERATED':'Generated'}[coordinates]]
    mapping.label = "候选贴图尺度 / 方向"
    for socket, key in (("Scale", "scale"), ("Rotation", "rotation"), ("Location", "location")):
        mapping.inputs[socket].default_value = layer[key]
    texture.image = image
    texture.extension = "REPEAT"
    texture.label = layer["label"] + " | 候选，默认不贡献"
    if vector_normal:
        mix.node_tree = bpy.data.node_groups[channel['normal_group']]
        mix.label, frame.label = '法线叠加', channel['label'] + ' · 细化层'
        mix.location = (950, 0)
        is_bump = layer.get('normal_decoder') == 'BUMP'
        decode = _new(tree, 'ShaderNodeBump' if is_bump else 'ShaderNodeNormalMap', op, prefix + 'normal_map')
        decode.parent, decode.location, decode.width = frame, (710, -250), 190
        if not is_bump:
            decode.space, decode.uv_map = 'TANGENT', layer['uv_map']
        decode.inputs['Strength'].default_value = 1.0
        mix.inputs['A 强度'].default_value = 1.0
        mix.inputs['B 强度'].default_value = 0.0
        tree.links.new(coordinate_socket, mapping.inputs['Vector'])
        tree.links.new(mapping.outputs['Vector'], texture.inputs['Vector'])
        tree.links.new(texture.outputs['Color'], decode.inputs['Height' if is_bump else 'Color'])
        tree.links.new(decode.outputs['Normal'], mix.inputs['法线 B'])
        return mix
    mix.blend_type = "MIX"
    mix.use_clamp = False
    mix.use_alpha = False
    mix.inputs[0].default_value = 0.0
    mix.label = "%s %02d | 0=原图，调高引入候选" % (channel["label"], layer_index + 1)
    tree.links.new(coordinate_socket, mapping.inputs['Vector'])
    tree.links.new(mapping.outputs["Vector"], texture.inputs["Vector"])
    tree.links.new(texture.outputs["Color"], mix.inputs[2])
    return mix


def _delete_owned(tree, op):
    names = [n.name for n in _owned(tree, op)]
    for name in names:
        node = tree.nodes.get(name)
        if node is not None:
            tree.nodes.remove(node)


def _set_default(socket, value):
    if socket.type == "RGBA" and isinstance(value, (int, float)):
        value = [value, value, value, 1.0]
    socket.default_value = value


def _restore_channel(tree, entry):
    target = _resolve(tree, entry["target"], False)
    if entry["source"] is not None:
        tree.links.new(_resolve(tree, entry["source"], True), target)
    else:
        for link in list(target.links):
            tree.links.remove(link)
        _set_default(target, entry["default"])


def _connect_channel(tree, op, entry, mixes):
    if entry.get('normal_base'):
        tree.links.new(mixes[0].outputs['Normal'],_resolve(tree,entry['target'],False))
        return
    vector_normal = entry.get('normal_vector', False)
    original_input = lambda mix: mix.inputs['法线 A'] if vector_normal else mix.inputs[1]
    if entry["source"] is None:
        _set_default(mixes[0].inputs[1], entry["default"])
    else:
        tree.links.new(_resolve(tree, entry["source"], True), original_input(mixes[0]))
    for previous, following in zip(mixes, mixes[1:]):
        tree.links.new(previous.outputs[0], original_input(following))
    tree.links.new(mixes[-1].outputs[0], _resolve(tree, entry["target"], False))


def apply_channel_staging(material, config):
    """Apply a fully preflighted plan; same ID/config is idempotent.

    All original endpoint references are primitive data. Failure restores every
    original connection and removes only this operation's added nodes.
    """
    mat = _material(material)
    config = _normalize(config)
    plan = plan_channel_staging(mat, config)
    if plan["status"] in {"already_applied", "nothing_to_stage"}:
        return plan
    tree, op = mat.node_tree, config["operation_id"]
    committed = False
    try:
        for entry in plan["channels"]:
            ci = entry["index"]
            channel = config["channels"][ci]
            origin = channel.get("origin", [min((n.location.x for n in tree.nodes), default=0)
                                             - 1040 * len(channel["layers"]), -1200 * ci])
            mixes = []
            for li, layer in enumerate(channel["layers"]):
                mixes.append(_build_layer(tree, op, ci, li, channel, layer,
                                          None if layer.get("empty_image") else bpy.data.images[layer["image_name"]],
                                          (origin[0] + li * 1040, origin[1])))
            _connect_channel(tree, op, entry, mixes)
        manifest = {"version": VERSION, "config_hash": _hash(config), "config": config,
                    "channels": plan["channels"], "skipped": plan["skipped"],
                    "roles": {n.get(ROLE): n.bl_idname for n in _owned(tree, op)},
                    "links": _links(tree, op)}
        frame = next(n for n in _owned(tree, op) if n.type == "FRAME")
        frame[MANIFEST] = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        verification = verify_channel_staging(mat, op, require_neutral=not any(c.get('normal_base') for c in config['channels']))
        if not verification["valid"]:
            raise MutationConflict("New channel structure failed verification")
        committed = True
        return {"status": "applied", "material": mat.name, "operation_id": op,
                "skipped": plan["skipped"], "verification": verification}
    finally:
        if not committed:
            _delete_owned(tree, op)
            for entry in plan["channels"]:
                _restore_channel(tree, entry)


def verify_channel_staging(material, operation_id, require_neutral=False):
    """Verify topology and report default bypass separately from artist edits.

    Mix mode/factor, candidate image and Mapping can be adjusted after creation.
    Set require_neutral=True only when verifying the initial no-effect state.
    """
    mat = _material(material)
    tree = mat.node_tree
    manifest = _manifest(tree, operation_id)
    owned = _owned(tree, operation_id)
    roles = [n.get(ROLE) for n in owned]
    conflicts = []
    if len(set(roles)) != len(roles):
        conflicts.append("Owned roles were duplicated")
    if {n.get(ROLE): n.bl_idname for n in owned} != manifest["roles"]:
        conflicts.append("Owned nodes were removed, replaced or retagged")
    if _links(tree, operation_id) != manifest["links"]:
        conflicts.append("Owned connections or original endpoint names changed")
    if any(n.get(OWNER) != operation_id and n.parent is not None
           and n.parent.get(OWNER) == operation_id for n in tree.nodes):
        conflicts.append("An external user node was parented to an owned Frame")
    empty_roles = {"channel_%d_layer_%d_image" % (ci, li)
                   for ci, channel in enumerate(manifest["config"]["channels"])
                   for li, layer in enumerate(channel["layers"]) if layer.get("empty_image")}
    mixes = []
    for n in owned:
        if n.type == "MIX_RGB":
            factor = float(n.inputs[0].default_value)
            mixes.append({"role": n.get(ROLE), "factor": factor, "mode": n.blend_type,
                          "neutral": factor == 0.0 and not n.use_clamp})
        elif n.type == 'GROUP' and str(n.get(ROLE, '')).endswith('_mix'):
            try:
                ci = int(n[ROLE].split('_')[1])
                expected = manifest['config']['channels'][ci].get('normal_group')
                if not expected or n.node_tree != bpy.data.node_groups.get(expected):
                    raise StagingError('法线叠加节点组引用发生变化')
                normal_group_sockets(n.node_tree)
                strength_a, strength_b = (float(n.inputs[name].default_value) for name in ('A 强度', 'B 强度'))
                mixes.append({'role':n[ROLE], 'factor':strength_b, 'mode':'NORMAL_GROUP',
                              'neutral':strength_a == 1.0 and strength_b == 0.0})
            except (ValueError, KeyError, TypeError) as error:
                conflicts.append(str(error))
        elif n.type == "TEX_IMAGE" and n.image is None and n.get(ROLE) not in empty_roles:
            conflicts.append("A candidate texture has no image")
    neutral = bool(mixes) and all(n["neutral"] for n in mixes)
    if require_neutral and not neutral:
        conflicts.append("Staging is no longer in its initial no-effect state")
    return {"valid": not conflicts, "neutral": neutral, "material": mat.name,
            "operation_id": operation_id, "node_count": len(owned),
            "channel_count": len(manifest["channels"]), "mixes": mixes,
            "skipped": manifest["skipped"], "conflicts": conflicts}


def remove_channel_staging(material, operation_id):
    """Restore original links; refuse later topology/ownership conflicts."""
    mat = _material(material)
    _editable(mat)
    tree = mat.node_tree
    if not _owned(tree, operation_id):
        return {"status": "not_found", "material": mat.name, "operation_id": operation_id}
    manifest = _manifest(tree, operation_id)
    verification = verify_channel_staging(mat, operation_id)
    if not verification["valid"]:
        raise MutationConflict("Removal refused: " + "; ".join(verification["conflicts"]))
    endpoints = [(_resolve(tree, entry["source"], True) if entry["source"] else None,
                  _resolve(tree, entry["target"], False)) for entry in manifest["channels"]]
    for (source, target), entry in zip(endpoints, manifest["channels"]):
        if source is not None:
            tree.links.new(source, target)
        else:
            for link in list(target.links):
                tree.links.remove(link)
            _set_default(target, entry["default"])
    _delete_owned(tree, operation_id)
    return {"status": "removed", "material": mat.name,
            "operation_id": operation_id, "removed_node_count": verification["node_count"]}
