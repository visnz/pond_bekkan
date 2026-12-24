"""Shader 脚本内的材质细化折叠面板与只读报告。"""
import json

import bpy

from ...core.material_detail import root_material
from ...core.shader_tools import current_material_tree
from . import material_detail_gallery


def _operator(layout, text, material, action, operation=None):
    op = layout.operator('material.detail_visn', text=text)
    op.action = action
    op.material_uid = str(material.session_uid)
    op.tree_uid = str(material.node_tree.session_uid)
    if operation:
        op.operation_id = operation['id']
        op.kind = operation['kind']
    return op


class BEKKAN_PT_material_detail(bpy.types.Panel):
    bl_label = '材质细化'
    bl_idname = 'BEKKAN_PT_material_detail'
    bl_parent_id = 'BEKKAN_PT_shader_scripts'
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = '别馆'
    bl_options = {'DEFAULT_CLOSED'}
    bl_ui_units_x = 24

    @classmethod
    def poll(cls, context):
        return current_material_tree(context) is not None

    def draw(self, context):
        layout = self.layout
        material = root_material(context)
        if material is None:
            return
        settings = material.material_detail_visn
        layout.prop(settings, 'channel')
        material_detail_gallery.draw(layout, context, material)
        row = layout.row(align=True)
        _operator(row, '添加', material, 'ADD')
        op = row.operator('material.detail_sync_visn', text='同步细化层')
        op.material_uid,op.tree_uid = str(material.session_uid),str(material.node_tree.session_uid)
        op.mode = 'APPEND'


class WM_OT_material_detail_report_visn(bpy.types.Operator):
    bl_idname = 'wm.material_detail_report_visn'
    bl_label = '材质细化 · 预览与检查'
    bl_options = {'INTERNAL'}
    report_json: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=650)

    def draw(self, context):
        report = json.loads(self.report_json)
        layout = self.layout
        layout.label(text='材质：' + report.get('material', ''))
        status = {'planned': '计划已通过，尚未修改节点', 'already_applied': '已有结构，将保留手调结果',
                  'nothing_to_stage': '没有可细化的原贴图，保持原状'}.get(report.get('status'))
        if status:
            layout.label(text=status, icon='INFO')
        if 'valid' in report:
            layout.label(text='结构完整' if report['valid'] else '发现结构冲突',
                         icon='CHECKMARK' if report['valid'] else 'ERROR')
        if 'neutral' in report:
            layout.label(text='当前：原样旁路' if report['neutral'] else '当前：已调节细化参数')
        if 'new_node_count' in report:
            layout.label(text=f'计划新增 {report["new_node_count"]} 个节点（含框架）')
        if 'node_count' in report:
            layout.label(text=f'本次结构 {report["node_count"]} 个节点')
        targets = [report['target']] if 'target' in report else [c['target'] for c in report.get('channels', [])]
        for ref in targets:
            layout.label(text=f'入口：{ref["node"]} / {ref["socket"]}')
        for skipped in report.get('skipped', []):
            reason = {'No existing texture-driven input; original constant is retained': '没有原贴图，保留原常数',
                      'No inspectable upstream image; groups are not traversed': '没有可读取的上游图片，不展开原节点组'}.get(skipped['reason'], skipped['reason'])
            layout.label(text=f'跳过 {skipped["channel"]}：{reason}', icon='INFO')
        for conflict in report.get('conflicts', []) + report.get('warnings', []):
            layout.label(text=str(conflict), icon='INFO')
        objects = report.get('objects', [])
        layout.label(text=f'实际使用物体：{len(objects)}')
        for name in objects[:12]:
            layout.label(text=name)
        if len(objects) > 12:
            layout.label(text=f'另有 {len(objects) - 12} 个物体')

    def execute(self, context):
        return {'FINISHED'}


def register():
    material_detail_gallery.register()
    bpy.utils.register_class(WM_OT_material_detail_report_visn)
    bpy.utils.register_class(BEKKAN_PT_material_detail)


def unregister():
    bpy.utils.unregister_class(BEKKAN_PT_material_detail)
    bpy.utils.unregister_class(WM_OT_material_detail_report_visn)
    material_detail_gallery.unregister()
