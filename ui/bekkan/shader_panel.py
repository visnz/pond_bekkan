# Shader Editor 专用脚本面板；后续材质脚本继续在此追加入口。
import bpy

from ...core.shader_tools import current_material_tree
from ...core.fotosketcher import status_for
from . import material_detail_panel


class BEKKAN_PT_shader_scripts(bpy.types.Panel):
    bl_label = 'Shader 脚本'
    bl_idname = 'BEKKAN_PT_shader_scripts'
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = '别馆'

    @classmethod
    def poll(cls, context):
        if current_material_tree(context) is not None:
            return True
        space = context.space_data
        tree = getattr(space, 'edit_tree', None)
        return (getattr(space, 'type', None) == 'NODE_EDITOR'
                and getattr(space, 'tree_type', None) == 'ShaderNodeTree'
                and getattr(space, 'shader_type', None) == 'WORLD'
                and isinstance(getattr(space, 'id', None), bpy.types.World)
                and tree is not None and tree.bl_idname == 'ShaderNodeTree')

    def draw(self, context):
        layout = self.layout.column(align=True)
        material_mode = current_material_tree(context) is not None
        if material_mode:
            row = layout.row(align=True)
            row.operator('material.import_fab_visn', text='导入 Fab 材质', icon='IMPORT')
            row.operator('material.import_fab_decal_visn', text='导入 Fab 贴花', icon='IMPORT')
            row = layout.row(align=True)
            row.operator('node.arrange_material_visn', text='整理', icon='NODETREE')
            row.operator('node.bake_replace_output_visn', icon='RENDER_STILL')
            tree = current_material_tree(context)
            if tree.nodes.active and tree.nodes.active.get('pond_bake_backup'):
                layout.operator('node.restore_baked_output_visn', icon='LOOP_BACK')
            row = layout.row(align=True)
            row.operator('node.selected_images_non_color_visn', text='选图 Non-Color', icon='IMAGE_DATA')
            row.operator('analyzer.fix_normal_colorspace_visn', text='修复全局法线', icon='NODE_MATERIAL')
            row = layout.row(align=True)
            row.operator('node.mark_texture_resolution_visn', text='标记贴图尺寸', icon='IMAGE_DATA')
            row.operator('node.downscale_selected_images_visn', text='选图转 JPG', icon='IMAGE_DATA').operation = 'JPEG'
            sizes = layout.row(align=True)
            op = sizes.operator('node.downscale_selected_images_visn', text='贴图压缩 2K', icon='IMAGE_DATA')
            op.size, op.operation = '2048', 'SCALE'
            op = sizes.operator('node.downscale_selected_images_visn', text='1K', icon='IMAGE_DATA')
            op.size, op.operation = '1024', 'SCALE'
            row = layout.row(align=True)
            row.operator('node.select_unrelated_shader_nodes_visn', text='选中无关节点', icon='RESTRICT_SELECT_OFF')
            row.operator('node.labels_to_names_visn')
            layout.operator('node.add_alpha_mask_visn', text='Alpha Mask · 材质编码', icon='NODETREE')
        row = layout.row(align=True)
        row.operator('material.cycles_clay_visn', text='Cy 白膜适配', icon='NODE_MATERIAL')
        row.operator('material.cancel_cycles_clay_visn', text='取消白膜适配', icon='NODE_MATERIAL')
        if not material_mode:
            layout.separator()
            layout.operator('node.mark_texture_resolution_visn', icon='IMAGE_DATA')
            row = layout.row(align=True)
            row.operator('wm.sky_angles_to_sun_coords_visn', text='Sky → Sun')
            row.operator('wm.sun_coords_to_sky_angles_visn', text='Sun → Sky')
            return
        layout.separator()
        status = status_for(context)
        if status and status[0] == 'RUNNING':
            layout.label(text=status[1], icon='TIME')
        prepare = layout.row()
        prepare.enabled = not (status and status[0] == 'RUNNING')
        prepare.operator('node.fotosketcher_prepare_1k_visn',
                         text='选中贴图生成 1K 副本', icon='IMAGE_DATA')
        buttons = layout.column(align=True)
        buttons.enabled = not (status and status[0] == 'RUNNING')
        for pair in (
            (('PAINT4', 'Foto 大块'), ('PAINT7', 'Foto 细条')),
            (('WATERCOLOR9', 'Foto 点画'), ('PAINT10', 'Foto 毛躁')),
            (('PAINT11', 'Foto 混合'),),
        ):
            row = buttons.row(align=True)
            for preset, label in pair:
                row.operator('node.fotosketcher_paint11_visn', text=label, icon='IMAGE_DATA').preset = preset
        layout.label(text='多选图片，最后选备注可复用参数', icon='INFO')
        if status and status[0] != 'RUNNING':
            layout.label(text=status[1], icon='CHECKMARK' if status[0] == 'DONE' else 'ERROR')


def register():
    bpy.utils.register_class(BEKKAN_PT_shader_scripts)
    material_detail_panel.register()


def unregister():
    material_detail_panel.unregister()
    bpy.utils.unregister_class(BEKKAN_PT_shader_scripts)
