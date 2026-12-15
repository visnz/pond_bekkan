"""框选烘焙：寻找选区末端，归档已被替代且没有其他使用者的节点。"""
import bpy
import uuid

from .shader_bake_analysis import BakeInputError, usable_outputs


def selected_region(tree):
    region = {n for n in tree.nodes if n.select}
    # 只选框时也按框内节点处理；不把非选中的祖先框一并收走。
    changed = True
    while changed:
        children = {n for n in tree.nodes if n.parent in region}
        changed = not children <= region
        region |= children
    return {n for n in region if n.type != 'FRAME' and n.bl_idname != 'NodeComment'}


def selected_outputs(tree):
    region = selected_region(tree)
    if not region:
        raise BakeInputError('请选中要烘焙的节点链')
    if len(region) == 1:
        node = next(iter(region))
        result = [(node, i, socket) for i, socket in usable_outputs(node)]
    else:
        # 选区中仍流向另一个所选节点的输出是中间结果，不能误选成最终结果。
        internal = {link.from_node for link in tree.links
                    if link.is_valid and link.from_node in region and link.to_node in region}
        result = [(node, i, socket) for node in tree.nodes if node in region and node not in internal
                  for i, socket in usable_outputs(node)
                  if any(link.is_valid and link.to_node not in region for link in socket.links)]
    if not result:
        raise BakeInputError('选区末端没有通向外部的颜色/灰度输出，请只框选要坍缩的贴图链')
    return result


def absolute(node):
    point = node.location.copy()
    parent = node.parent
    while parent:
        point += parent.location
        parent = parent.parent
    return point


def exclusive_nodes(tree, source, region):
    """只收走本次结果的所选上游；其他分支仍需要的祖先整条保留。"""
    ancestors, pending = set(), [source]
    while pending:
        node = pending.pop()
        if node in ancestors:
            continue
        ancestors.add(node)
        pending.extend(link.from_node for socket in node.inputs for link in socket.links)
    eligible = ancestors & set(region)
    live = {link.from_node for link in tree.links
            if link.from_node in eligible and link.to_node not in eligible}
    pending = list(live)
    while pending:
        node = pending.pop()
        for socket in node.inputs:
            for link in socket.links:
                if link.from_node in eligible and link.from_node not in live:
                    live.add(link.from_node)
                    pending.append(link.from_node)
    return eligible - live


def make_archive(context, material, members, source, output_index):
    """用已验证的原生展开复制路径保留全部节点属性，不对嵌入树分组。"""
    space = context.space_data
    original_tree = material.node_tree
    if getattr(space, 'type', None) != 'NODE_EDITOR' or space.edit_tree != original_tree:
        raise BakeInputError('归档节点链需要当前 Shader Editor 上下文')
    staging = material.copy()
    group = wrapper = None
    old_selection = [n for n in original_tree.nodes if n.select]
    old_active = original_tree.nodes.active
    depth = len(space.path)
    failed = True
    try:
        tree = staging.node_tree
        tag = '_pond_bake_copy_' + uuid.uuid4().hex
        originals = {n.name: n for n in members}
        incoming = [(link.from_socket, link.to_node.name,
                     list(link.to_node.inputs).index(link.to_socket))
                    for link in original_tree.links
                    if link.to_node in members and link.from_node not in members]
        for n in list(tree.nodes):
            if n.name not in originals:
                tree.nodes.remove(n)
        for n in tree.nodes:
            n[tag] = n.name
            n.parent = None
            n.location = absolute(originals[n.name])
        group = bpy.data.node_groups.new('烘焙备份 · ' + source.name, 'ShaderNodeTree')
        region = next(r for r in context.area.regions if r.type == 'WINDOW')
        with context.temp_override(region=region):
            wrapper = original_tree.nodes.new('ShaderNodeGroup')
            wrapper.node_tree = group
            for n in original_tree.nodes:
                n.select = n == wrapper
            original_tree.nodes.active = wrapper
            if bpy.ops.node.group_edit(exit=False) != {'FINISHED'}:
                raise BakeInputError('无法进入临时备份树')
            try:
                copy_node = group.nodes.new('ShaderNodeGroup')
                copy_node.node_tree = tree
                copy_node.select = True
                group.nodes.active = copy_node
                if bpy.ops.node.group_ungroup() != {'FINISHED'}:
                    raise BakeInputError('无法复制原链备份，未坍缩原节点')
            finally:
                while len(space.path) > depth:
                    if bpy.ops.node.group_edit(exit=True) != {'FINISHED'}:
                        raise BakeInputError('无法退出临时备份树')
        pasted = {n[tag]: n for n in group.nodes if tag in n}
        if set(pasted) != set(originals):
            raise BakeInputError('原链备份不完整')
        for n in pasted.values():
            del n[tag]
        socket_types = {'RGBA': 'NodeSocketColor', 'VALUE': 'NodeSocketFloat',
                        'VECTOR': 'NodeSocketVector', 'INT': 'NodeSocketInt',
                        'BOOLEAN': 'NodeSocketBool'}
        output = group.interface.new_socket(name='原结果', in_out='OUTPUT',
                    socket_type=socket_types[source.outputs[output_index].type])
        end = group.nodes.new('NodeGroupOutput')
        group.links.new(pasted[source.name].outputs[output_index],
                        next(s for s in end.inputs if s.identifier == output.identifier))
        start = group.nodes.new('NodeGroupInput')
        inputs = []
        for external, name, index in incoming:
            target = pasted[name].inputs[index]
            inlet = group.interface.new_socket(name=name + ' · ' + target.name, in_out='INPUT',
                                               socket_type=socket_types[target.type])
            group.links.new(next(s for s in start.outputs if s.identifier == inlet.identifier), target)
            inputs.append((inlet.identifier, external))
        end.location = (max(n.location.x for n in pasted.values()) + 320, 0)
        start.location = (min(n.location.x for n in pasted.values()) - 220, 0)
        failed = False
        return group, output.identifier, inputs
    finally:
        if wrapper is not None:
            original_tree.nodes.remove(wrapper)
        for n in original_tree.nodes:
            n.select = n in old_selection
        original_tree.nodes.active = old_active
        if failed and group is not None and group.users == 0:
            bpy.data.node_groups.remove(group)
        if staging is not None:
            bpy.data.materials.remove(staging)
