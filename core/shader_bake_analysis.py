"""选中 Shader 输出的保守 UV 依赖检查；不写入节点或场景。"""
import bpy


class BakeInputError(ValueError):
    pass


# 未知节点不猜测其空间语义；按实际输出路径检查组内部。
_PURE = {
    'ShaderNodeRGB', 'ShaderNodeValue', 'ShaderNodeMapping', 'ShaderNodeVectorMath',
    'ShaderNodeMath', 'ShaderNodeMapRange', 'ShaderNodeClamp', 'ShaderNodeFloatCurve',
    'ShaderNodeRGBCurve', 'ShaderNodeVectorCurve', 'ShaderNodeHueSaturation',
    'ShaderNodeInvert', 'ShaderNodeGamma', 'ShaderNodeBrightContrast', 'ShaderNodeRGBToBW',
    'ShaderNodeValToRGB', 'ShaderNodeSeparateColor', 'ShaderNodeCombineColor',
    'ShaderNodeSeparateXYZ', 'ShaderNodeCombineXYZ', 'ShaderNodeSeparateRGB',
    'ShaderNodeCombineRGB', 'ShaderNodeSeparateHSV', 'ShaderNodeCombineHSV',
    'ShaderNodeMix', 'ShaderNodeMixRGB', 'ShaderNodeVectorRotate',
}
_PROCEDURAL = {
    'ShaderNodeTexGradient', 'ShaderNodeTexChecker', 'ShaderNodeTexNoise',
    'ShaderNodeTexVoronoi', 'ShaderNodeTexWave', 'ShaderNodeTexMagic',
    'ShaderNodeTexBrick', 'ShaderNodeTexGabor',
}


def usable_outputs(node):
    return [(i, s) for i, s in enumerate(node.outputs)
            if s.type in {'RGBA', 'VALUE'} and s.enabled
            and not getattr(s, 'is_unavailable', False) and not s.hide]


def analyze_output(tree, output, obj=None):
    """返回唯一 UV 名（None 表示活动渲染 UV）；不改变原图与选择。"""
    if output.type not in {'RGBA', 'VALUE'}:
        raise BakeInputError('首版仅支持颜色和灰度输出')
    layers = getattr(getattr(obj, 'data', None), 'uv_layers', None)
    active = next((layer.name for layer in layers if layer.active_render), None) if layers else None
    uvs, visited, visiting = set(), set(), set()

    def reject(node, detail):
        raise BakeInputError(f'「{node.name}」{detail}；请改用物体烘焙流程')

    def uv(name):
        if name and layers is not None and name not in layers:
            raise BakeInputError(f'物体没有名为「{name}」的 UV；请改用物体烘焙流程')
        if not name and layers is not None and active is None:
            raise BakeInputError('当前物体没有活动渲染 UV；请改用物体烘焙流程')
        uvs.add(name or active)
        if len(uvs) > 1:
            names = '、'.join(sorted(name or '活动渲染 UV（未确定）' for name in uvs))
            raise BakeInputError(f'混用了不同 UV：{names}；请改用物体烘焙流程')

    def input_socket(socket, stack):
        for link in socket.links:
            if link.is_valid:
                walk(link.from_socket, stack)

    def walk(socket, stack):
        node = socket.node
        key = (socket.as_pointer(), tuple(instance.as_pointer() for instance in stack))
        if key in visiting:
            reject(node, '包含循环依赖')
        if key in visited:
            return
        visiting.add(key)
        # 驱动/动画可能引用原场景或在副本上改变求值，不静默近似。
        if node.id_data.animation_data:
            reject(node, '所在节点树带有动画或驱动，首版不在 UV 平面上近似求值')
        if node.mute:
            internal = next((link for link in node.internal_links if link.to_socket == socket), None)
            if internal is None:
                reject(node, '已静音且没有可追踪的旁路')
            input_socket(internal.from_socket, stack)
        elif node.bl_idname == 'NodeReroute':
            input_socket(node.inputs[0], stack)
        elif node.bl_idname == 'ShaderNodeGroup':
            group = node.node_tree
            if group is None or len(stack) >= 32:
                reject(node, '节点组缺失或嵌套过深')
            end = next((n for n in group.nodes if n.type == 'GROUP_OUTPUT' and n.is_active_output), None)
            target = next((s for s in end.inputs if s.identifier == socket.identifier), None) if end else None
            if target is None:
                reject(node, '无法确定组输出')
            input_socket(target, stack + (node,))
        elif node.bl_idname == 'NodeGroupInput':
            if not stack:
                reject(node, '入口不在可解析的材质节点组内')
            target = next((s for s in stack[-1].inputs if s.identifier == socket.identifier), None)
            if target is None:
                reject(node, '无法确定组输入')
            input_socket(target, stack[:-1])
        elif node.bl_idname == 'ShaderNodeUVMap':
            if node.from_instancer:
                reject(node, '使用实例来源 UV')
            uv(node.uv_map)
        elif node.bl_idname == 'ShaderNodeTexCoord':
            if socket.identifier != 'UV' or node.from_instancer:
                reject(node, '使用非 UV 或实例来源坐标')
            uv(None)
        elif node.bl_idname == 'ShaderNodeTexImage':
            if node.image is None:
                reject(node, '未指定图片')
            if not all(node.image.size):
                reject(node, '图片没有可读取的像素，请先修复缺失贴图')
            if node.image.source not in {'FILE', 'GENERATED'}:
                reject(node, '使用序列、视频或 UDIM，首版只支持单张图片')
            if node.projection != 'FLAT':
                reject(node, '使用依赖物体的非平面投影')
            vector = node.inputs['Vector']
            if vector.is_linked:
                input_socket(vector, stack)
            else:
                uv(None)
        elif node.bl_idname in _PROCEDURAL:
            vector = node.inputs.get('Vector')
            if vector is not None and not vector.is_linked:
                reject(node, '未连接 Vector，默认 Generated 坐标依赖物体')
            for s in node.inputs:
                if s.enabled and not getattr(s, 'is_unavailable', False):
                    input_socket(s, stack)
        elif node.bl_idname in _PURE:
            for s in node.inputs:
                if s.enabled and not getattr(s, 'is_unavailable', False):
                    input_socket(s, stack)
        else:
            reject(node, f'使用首版不支持的节点 {node.bl_idname}（可能依赖物体、法线或灯光）')
        visiting.remove(key)
        visited.add(key)

    walk(output, ())
    return next(iter(uvs), None)
