"""绑定动画与Graph共用的连续性检查报告UI。"""
import json
import textwrap

import bpy

from ...core.curve_sync import channel_label
from ...core import keyframe_audit as audit
from ...core import keyframe_audit_navigation as navigation
from .prefs import module_enabled


def draw_controls(layout,context):
    box=layout.column(align=True)
    row = box.row(align=True)
    row.operator('anim.keyframe_audit_visn', text='检查所选关键帧').scope='SELECTED'
    row.operator('anim.keyframe_audit_visn', text='扫描全文件 Action').scope='FILE'
    if audit.last_report():
        box.operator('wm.keyframe_audit_report_visn',text='查看候选报告',icon='VIEWZOOM')
    else:
        summary=context.window_manager.keyframe_audit_visn.summary
        if summary.startswith('已修复'):
            for line in textwrap.wrap(summary,24):box.label(text=line)
    if navigation.active():
        box.operator('anim.keyframe_audit_exit_focus_visn',icon='HIDE_OFF')
        for line in textwrap.wrap(context.window_manager.keyframe_audit_visn.navigation_summary,30):box.label(text=line)


class BEKKAN_UL_keyframe_audit(bpy.types.UIList):
    def filter_items(self,context,data,propname):
        flags=[self.bitflag_filter_item if (context.window_manager.keyframe_audit_visn.show_skipped or not r.skipped)
               and self.filter_name.casefold() in r.title.casefold() else 0 for r in getattr(data,propname)]
        return flags,[]

    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index=0,flt_flag=0):
        choose=layout.row(align=True)
        choose.enabled=item.ready
        choose.prop(item,'chosen',text='')
        layout.label(text=item.title,icon='INFO' if item.skipped else 'ERROR' if not item.ready else 'KEY_HLT')
        layout.operator('anim.keyframe_audit_focus_visn',text='',icon='VIEWZOOM').index=index


class WM_OT_keyframe_audit_report_visn(bpy.types.Operator):
    bl_idname='wm.keyframe_audit_report_visn'
    bl_label='动作连续性候选报告'
    bl_description='仅报告Action通道候选，逐项复核后勾选；不代表角色约束/IK或NLA最终姿态检查'

    def invoke(self,context,event):
        if not audit.last_report():
            self.report({'INFO'},'请先检查动作连续性')
            return {'CANCELLED'}
        return context.window_manager.invoke_popup(self,width=1060)

    def draw(self,context):
        report=audit.last_report()
        if not report:
            self.layout.label(text=context.window_manager.keyframe_audit_visn.summary)
            return
        state=context.window_manager.keyframe_audit_visn
        self.layout.label(text=state.summary)
        self.layout.label(text='Action帧号；NLA时移/缩放/重复未换算。只检查原始通道，不求值驱动、IK/约束或混合姿态。')
        self.layout.prop(state,'show_skipped')
        self.layout.template_list('BEKKAN_UL_keyframe_audit','',state,'rows',state,'index',rows=7,maxrows=10)
        if report['items'] and 0<=state.index<len(report['items']):
            item=report['items'][state.index]
            group=report['groups'][item['group']]
            box=self.layout.box()
            box.label(text=f'Action：{group["ref"]["action"]} · Slot：{group["slot"]}')
            box.label(text=f'层 {group["ref"]["layer"]}：{group["layer"]} · Strip {group["ref"]["strip"]}')
            for line in textwrap.wrap('属性/骨骼：'+group['ref']['path'],100):box.label(text=line)
            components=sorted({group['components'][e['component']] for e in item['edits']}) or group['components']
            box.label(text=f'分量：{components} · Action帧：{item["start"]:g}–{item["end"]:g} · 分数：{item["score"]:.3g}')
            box.label(text=f'Action引用：{group["users"]} · 使用者：'+(', '.join(group['user_names']) or '未使用/未能解析'))
            for line in textwrap.wrap(item['detail'],85):box.label(text=line)
            if item['reason']:
                for line in textwrap.wrap(item['reason'],85):box.label(text=line,icon='ERROR')
        row=self.layout.row(align=True)
        row.operator('anim.keyframe_audit_focus_visn',text='跳转到问题曲线',icon='VIEWZOOM')
        row.operator('anim.keyframe_audit_fix_visn',icon='CHECKMARK')
        row.operator('wm.keyframe_audit_copy_visn',text='复制报告',icon='COPYDOWN')

    def execute(self,context):return {'FINISHED'}


class BEKKAN_PT_keyframe_audit_rig(bpy.types.Panel):
    bl_label='动作连续性'
    bl_idname='BEKKAN_PT_keyframe_audit_rig'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='别馆'
    bl_parent_id='VIEW3D_PT_rig_animation_visn'
    bl_options={'DEFAULT_CLOSED'}
    bl_order=20

    @classmethod
    def poll(cls,context):return module_enabled('show_rig_animation')

    def draw(self,context):draw_controls(self.layout,context)


class WM_OT_keyframe_audit_copy_visn(bpy.types.Operator):
    bl_idname='wm.keyframe_audit_copy_visn'
    bl_label='复制连续性检查报告'

    def execute(self,context):
        report=audit.last_report()
        if report is None:return {'CANCELLED'}
        context.window_manager.clipboard=json.dumps(report,ensure_ascii=False,indent=2)
        return {'FINISHED'}


class BEKKAN_PT_keyframe_audit_graph(bpy.types.Panel):
    bl_label='动作连续性'
    bl_space_type='GRAPH_EDITOR'
    bl_region_type='UI'
    bl_category='别馆'
    bl_options={'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls,context):
        return module_enabled('show_rig_animation') and context.space_data.mode=='FCURVES'

    def draw(self,context):
        _draw_curve_sync(self.layout, context.scene.curve_sync_visn)
        self.layout.separator()
        draw_controls(self.layout,context)


class BEKKAN_UL_curve_sync_groups(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        ref = item.mother
        name = ref.owner.name if ref.owner else '已删除对象'
        layout.label(text=f'{name} · {channel_label(ref.path, ref.index)}')


def _draw_curve_sync(layout, state):
    row = layout.row(align=True)
    row.operator('anim.curve_sync_visn', text='设为母线').operation = 'MOTHER'
    sync = row.row(align=True)
    group = state.current
    sync.enabled = group is not None
    sync.operator('anim.curve_sync_visn', text='同步子线').operation = 'SYNC'
    if group is None:
        return
    if len(state.groups) > 1:
        layout.template_list('BEKKAN_UL_curve_sync_groups', '', state, 'groups', state, 'index', rows=2)
    mother = group.mother
    layout.label(text=mother.owner.name if mother.owner else '母线对象已删除', icon='FCURVE')
    layout.label(text=channel_label(mother.path, mother.index))
    row = layout.row(align=True)
    count = len(group.children)
    row.operator('anim.curve_sync_visn', text=f'记录子线（{count}）').operation = 'RECORD'
    row.operator('anim.curve_sync_visn', text='', icon='X').operation = 'REMOVE'


_classes=(BEKKAN_UL_keyframe_audit,WM_OT_keyframe_audit_report_visn,
          WM_OT_keyframe_audit_copy_visn,BEKKAN_UL_curve_sync_groups,
          BEKKAN_PT_keyframe_audit_graph,BEKKAN_PT_keyframe_audit_rig)


def register():
    for cls in _classes:bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_classes):bpy.utils.unregister_class(cls)
