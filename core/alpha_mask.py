"""Cycles 的 Alpha Mask 编码、解码与节点组入口。"""
import bpy

from .node_tools import current_compositor_tree
from .shader_tools import current_material_tree

ENCODE_NAME = 'Alpha Mask · 材质编码'
DECODE_NAME = 'Alpha Mask · 按 ID 提取'
ALPHA_STEP = 0.0005
DECODE_SCALE = 1.0 / ALPHA_STEP
EPSILON = 0.495
# Alpha=0 留给纯透明背景，避免把它识别成一个有效 ID。
MAX_ID = int(DECODE_SCALE) - 1
_GROUP_KEY = 'pond_alpha_mask_group'


def _input(group, name, socket_type, default=None):
    socket = group.interface.new_socket(name=name, in_out='INPUT', socket_type=socket_type)
    if default is not None:
        socket.default_value = default
    return socket


def _mask_id(group, default):
    socket = _input(group, 'Mask ID', 'NodeSocketInt', default)
    socket.min_value = 0
    socket.max_value = MAX_ID


def _node(group, node_type, x, y):
    node = group.nodes.new(node_type)
    node.location = (x, y)
    return node


def _encode(group):
    _input(group, 'Shader', 'NodeSocketShader')
    _mask_id(group, 0)
    group.interface.new_socket(name='Shader', in_out='OUTPUT', socket_type='NodeSocketShader')
    source = _node(group, 'NodeGroupInput', -420, 90)
    amount = _node(group, 'ShaderNodeMath', -200, 90)
    amount.operation = 'MULTIPLY'
    amount.inputs[1].default_value = ALPHA_STEP
    holdout = _node(group, 'ShaderNodeHoldout', -200, -100)
    mix = _node(group, 'ShaderNodeMixShader', 20, 90)
    output = _node(group, 'NodeGroupOutput', 240, 90)
    link = group.links.new
    link(source.outputs['Mask ID'], amount.inputs[0])
    link(amount.outputs[0], mix.inputs[0])
    link(source.outputs['Shader'], mix.inputs[1])
    link(holdout.outputs[0], mix.inputs[2])
    link(mix.outputs[0], output.inputs['Shader'])


def _decode(group):
    _input(group, 'Alpha', 'NodeSocketFloat', 1.0)
    _mask_id(group, 1)
    group.interface.new_socket(name='Mask', in_out='OUTPUT', socket_type='NodeSocketFloat')
    source = _node(group, 'NodeGroupInput', -420, 90)
    decode = _node(group, 'ShaderNodeMath', -200, 90)
    decode.operation = 'MULTIPLY_ADD'
    decode.inputs[1].default_value = -DECODE_SCALE
    decode.inputs[2].default_value = DECODE_SCALE
    match = _node(group, 'ShaderNodeMath', 20, 90)
    match.operation = 'COMPARE'
    match.inputs[2].default_value = EPSILON
    output = _node(group, 'NodeGroupOutput', 240, 90)
    link = group.links.new
    link(source.outputs['Alpha'], decode.inputs[0])
    link(decode.outputs[0], match.inputs[0])
    link(source.outputs['Mask ID'], match.inputs[1])
    link(match.outputs[0], output.inputs['Mask'])


def ensure_group(tree_type):
    if tree_type == 'ShaderNodeTree':
        name, build, tag = ENCODE_NAME, _encode, 'encode_v1'
    elif tree_type == 'CompositorNodeTree':
        name, build, tag = DECODE_NAME, _decode, 'decode_v1'
    else:
        raise ValueError('仅支持材质和合成节点树')

    # 同名的用户节点组保持原样，只复用此功能自己创建的组。
    candidates = (tree for tree in bpy.data.node_groups if tree.library is None
                  and tree.bl_idname == tree_type and tree.get(_GROUP_KEY) == tag)
    existing = min(candidates, key=lambda tree: (tree.name != name, tree.name), default=None)
    if existing is not None:
        existing.use_fake_user = True
        return existing

    group = bpy.data.node_groups.new(name, tree_type)
    try:
        build(group)
        group[_GROUP_KEY] = tag
        group.use_fake_user = True
    except Exception:
        bpy.data.node_groups.remove(group)
        raise
    return group


def _editor_tree(context):
    space = context.space_data
    tree = current_material_tree(context) or current_compositor_tree(context)
    # 材质的 Surface 和场景的 Render Layers 都在各自的顶层节点树。
    return tree if tree and tree.is_editable and tree == space.node_tree else None


class RENDER_OT_create_alpha_mask_groups_visn(bpy.types.Operator):
    bl_idname = 'render.create_alpha_mask_groups_visn'
    bl_label = '创建 Alpha Mask 节点组'
    bl_description = '在当前文件准备材质编码和合成提取两个节点组，保留已有连线和渲染设置'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            encode = ensure_group('ShaderNodeTree')
            decode = ensure_group('CompositorNodeTree')
        except RuntimeError as error:
            self.report({'ERROR'}, f'创建 Alpha Mask 节点组失败：{error}')
            return {'CANCELLED'}
        self.report({'INFO'}, f'已准备 {encode.name} 和 {decode.name}，可在对应编辑器添加')
        return {'FINISHED'}


class NODE_OT_add_alpha_mask_visn(bpy.types.Operator):
    bl_idname = 'node.add_alpha_mask_visn'
    bl_label = '添加 Alpha Mask 节点'
    bl_description = '在当前材质或合成树添加对应节点，保留已有连线'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if _editor_tree(context) is not None:
            return True
        cls.poll_message_set('请打开可编辑的材质或合成顶层节点树')
        return False

    def execute(self, context):
        tree = _editor_tree(context)
        shader = tree.bl_idname == 'ShaderNodeTree'
        node = None
        try:
            group = ensure_group(tree.bl_idname)
            node = tree.nodes.new('ShaderNodeGroup' if shader else 'CompositorNodeGroup')
            node.node_tree = group
        except (RuntimeError, TypeError) as error:
            if node is not None:
                tree.nodes.remove(node)
            self.report({'ERROR'}, f'添加 Alpha Mask 节点失败：{error}')
            return {'CANCELLED'}
        node.location = tree.view_center
        node.width = 220
        for other in tree.nodes:
            other.select = other == node
        tree.nodes.active = node
        return {'FINISHED'}


_CLASSES = (RENDER_OT_create_alpha_mask_groups_visn, NODE_OT_add_alpha_mask_visn)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
