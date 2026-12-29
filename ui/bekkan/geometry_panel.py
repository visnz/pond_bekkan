# 几何节点和合成编辑器各自的别馆脚本面板。
import bpy

from ...core.geometry_tools import current_geometry_tree
from ...core.shader_tools import current_compositor_tree


class BEKKAN_PT_geometry_scripts(bpy.types.Panel):
    bl_label = '几何节点脚本'
    bl_idname = 'BEKKAN_PT_geometry_scripts'
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = '别馆'

    @classmethod
    def poll(cls, context):
        return current_geometry_tree(context) is not None

    def draw(self, context):
        row = self.layout.row(align=True)
        row.operator('node.arrange_material_visn', text='整理', icon='NODETREE')
        row.operator('node.labels_to_names_visn')
        self.layout.operator('node.expose_group_inputs_visn', text='封装节点入口', icon='NODETREE')


class BEKKAN_PT_compositor_scripts(bpy.types.Panel):
    bl_label = '合成节点脚本'
    bl_idname = 'BEKKAN_PT_compositor_scripts'
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = '别馆'

    @classmethod
    def poll(cls, context):
        return current_compositor_tree(context) is not None

    def draw(self, context):
        row = self.layout.row(align=True)
        row.operator('node.arrange_material_visn', text='整理', icon='NODETREE')
        row.operator('node.labels_to_names_visn')
        self.layout.operator('node.add_alpha_mask_visn', text='Alpha Mask · 按 ID 提取', icon='NODETREE')


def register():
    bpy.utils.register_class(BEKKAN_PT_geometry_scripts)
    bpy.utils.register_class(BEKKAN_PT_compositor_scripts)


def unregister():
    bpy.utils.unregister_class(BEKKAN_PT_compositor_scripts)
    bpy.utils.unregister_class(BEKKAN_PT_geometry_scripts)
