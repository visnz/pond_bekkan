"""别馆 3D 打印工具面板。"""

import bpy


class BEKKAN_PT_3d_print(bpy.types.Panel):
    bl_label = '3D 打印'
    bl_idname = 'BEKKAN_PT_3d_print'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '别馆'

    def draw(self, _context):
        self.layout.operator('export_mesh.material_stl_visn', icon='EXPORT')
        self.layout.operator('mesh.select_signed_ridge_chain_visn', icon='EDGESEL')
        self.layout.label(text='自动忽略未使用材质槽', icon='INFO')


def register():
    bpy.utils.register_class(BEKKAN_PT_3d_print)


def unregister():
    bpy.utils.unregister_class(BEKKAN_PT_3d_print)
