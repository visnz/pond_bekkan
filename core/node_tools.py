"""着色器、几何节点和合成器共用的小工具，只处理当前编辑层。"""
import uuid

import bpy

from .shader_tools import current_material_tree
from .geometry_tools import current_geometry_tree


def current_compositor_tree(context):
    space = context.space_data
    if not space or space.type != 'NODE_EDITOR' or space.tree_type != 'CompositorNodeTree':
        return None
    tree = space.edit_tree
    return tree if tree and tree.bl_idname == 'CompositorNodeTree' else None


def current_tool_tree(context):
    return (current_material_tree(context) or current_geometry_tree(context)
            or current_compositor_tree(context))


def is_annotation_node(node):
    return node.type in {'FRAME', 'COMMENT'} or node.bl_idname in {'NodeFrame', 'NodeComment'}


def labels_to_names(tree):
    if tree is None or tree.bl_idname not in {'ShaderNodeTree', 'GeometryNodeTree', 'CompositorNodeTree'}:
        raise ValueError('请打开材质、几何节点或合成节点树')
    if not tree.is_editable:
        raise ValueError('当前节点树不可编辑，请先制作本地副本')
    nodes = [node for node in tree.nodes if not is_annotation_node(node)]
    skipped = len(tree.nodes) - len(nodes)
    previous = [(node, node.name, node.label, node.show_options) for node in nodes]
    renamed = [(node, name, label) for node, name, label, options in previous if label]
    opened = sum(not options for node, name, label, options in previous)
    unique = 0
    try:
        # 先释放本次要改的名字，交换名字时不会产生不必要的 .001 后缀。
        # 通过原生 name setter 修改，Blender 会同步修正原生动画/驱动路径。
        for node, name, label in renamed:
            node.name = '__visn_' + uuid.uuid4().hex
        for node, name, label in renamed:
            node.name = label
            unique += node.name != label
            node.label = ''
        for node in nodes:
            node.show_options = True
    except Exception:
        for node, name, label in renamed:
            node.name = '__visn_' + uuid.uuid4().hex
        for node, name, label, options in previous:
            node.name, node.label, node.show_options = name, label, options
        raise
    return {'total': len(nodes), 'renamed': len(renamed), 'opened': opened,
            'unique': unique, 'skipped': skipped}


class NODE_OT_labels_to_names_visn(bpy.types.Operator):
    bl_idname = 'node.labels_to_names_visn'
    bl_label = 'Label → Name'
    bl_description = ('将当前层非空 Label 复制到 Name 后清空 Label，并开启显示选项；'
                      '跳过 Frame 和备注节点，不递归节点组内部，重名自动编号，支持撤销')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        tree = current_tool_tree(context)
        if tree is None:
            cls.poll_message_set('请在材质、几何节点或合成编辑器中打开节点树')
            return False
        if not tree.is_editable:
            cls.poll_message_set('当前节点树不可编辑')
            return False
        return True

    def execute(self, context):
        try:
            result = labels_to_names(current_tool_tree(context))
        except (ValueError, RuntimeError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        context.area.tag_redraw()
        detail = f'已转移 {result["renamed"]} 个 Label，开启 {result["opened"]} 个节点的显示选项'
        if result['skipped']:
            detail += f'；跳过 {result["skipped"]} 个框架/备注'
        if result['unique']:
            detail += f'；{result["unique"]} 个名字由 Blender 自动调整'
        self.report({'INFO'}, detail)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(NODE_OT_labels_to_names_visn)


def unregister():
    bpy.utils.unregister_class(NODE_OT_labels_to_names_visn)
