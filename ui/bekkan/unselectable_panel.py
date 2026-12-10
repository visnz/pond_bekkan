# 别馆 · 与灯光台同级的不可选对象列表。
import bpy

from ...core.unselectable import access_status, managed_object
from ...core.unselectable_collections import collection_status, managed_collection, scene_collections


class BEKKAN_UL_unselectable_collections(bpy.types.UIList):
    def draw_filter(self,context,layout):
        layout.prop(self,'filter_name',text='',icon='VIEWZOOM')

    def filter_items(self,context,data,propname):
        self.use_filter_show = True
        collections = getattr(data,propname)
        members = scene_collections(context.scene)
        name = self.filter_name.casefold()
        flags = [self.bitflag_filter_item if c in members and managed_collection(c) and name in c.name.casefold()
                 else 0 for c in collections]
        return flags,bpy.types.UI_UL_list.sort_items_by_name(collections,'name')

    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index=0,flt_flag=0):
        collection = item
        row = layout.row(align=True)
        def button(layout,text,icon,action):
            op = layout.operator('collection.manage_unselectable_visn',text=text,icon=icon)
            op.target_uid,op.action = str(collection.session_uid),action
        button(row,collection.name,'OUTLINER_COLLECTION','EDIT')
        status,_layer = collection_status(context,collection)
        if status:
            warning = row.row(align=True)
            warning.alert = True
            button(warning,status,'VIEWZOOM','LOCATE')
        else:
            button(row,'','VIEWZOOM','LOCATE')
        controls = row.row(align=True)
        controls.enabled = collection.is_editable
        button(controls,'','RESTRICT_SELECT_ON' if collection.hide_select else 'RESTRICT_SELECT_OFF',
               'EDIT' if collection.hide_select else 'LOCK')
        if not collection.hide_select:
            button(controls,'','X','FORGET')


def draw_collections(layout,context):
    members = [c for c in scene_collections(context.scene) if managed_collection(c)]
    layout.separator()
    layout.label(text=f'不可选集合 {sum(c.hide_select for c in members)} · 调整中 {sum(not c.hide_select for c in members)}')
    if members:
        layout.template_list('BEKKAN_UL_unselectable_collections','',bpy.data,'collections',
            context.scene,'bekkan_unselectable_collection_index',rows=4,maxrows=8)
    else:
        layout.label(text='关闭集合可选择性后会自动显示',icon='INFO')


class BEKKAN_UL_unselectable(bpy.types.UIList):
    def draw_filter(self, context, layout):
        layout.prop(self, 'filter_name', text='', icon='VIEWZOOM')

    def filter_items(self, context, data, propname):
        self.use_filter_show = True
        objects = getattr(data, propname)
        name_filter = self.filter_name.casefold()
        flags = [self.bitflag_filter_item if managed_object(obj)
                 and name_filter in obj.name.casefold() else 0 for obj in objects]
        order = bpy.types.UI_UL_list.sort_items_by_name(objects, 'name')
        return flags, order

    def draw_item(self, context, layout, data, item, icon, active_data,
                  active_propname, index=0, flt_flag=0):
        obj = item
        status, _reason = access_status(context, obj)
        row = layout.row(align=True)
        name = row.row(align=True)
        name.operator_context = 'EXEC_DEFAULT'
        op = name.operator('object.manage_unselectable_visn', text=obj.name,
                           icon='OBJECT_DATA', depress=(obj == context.active_object))
        op.target_uid = str(obj.session_uid)
        op.action = 'EDIT'
        if status:
            state = row.row(align=True)
            state.alert = True
            op = state.operator('object.manage_unselectable_visn', text=status, icon='VIEWZOOM')
            op.target_uid = str(obj.session_uid)
            op.action = 'LOCATE'
        if not obj.hide_select:
            row.label(text='调整中')
        controls = row.row(align=True)
        controls.enabled = obj.is_editable
        op = controls.operator('object.manage_unselectable_visn', text='',
                          icon='RESTRICT_SELECT_ON' if obj.hide_select else 'RESTRICT_SELECT_OFF')
        op.target_uid = str(obj.session_uid)
        op.action = 'EDIT' if obj.hide_select else 'LOCK'
        if not obj.hide_select:
            op = controls.operator('object.manage_unselectable_visn', text='', icon='X')
            op.target_uid = str(obj.session_uid)
            op.action = 'FORGET'


class BEKKAN_PT_unselectable(bpy.types.Panel):
    bl_label = '不可选对象'
    bl_idname = 'BEKKAN_PT_unselectable'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '别馆'
    bl_parent_id = ''
    bl_order = 0
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        scene = context.scene
        layout = self.layout
        locked = adjusting = unavailable = 0
        for obj in scene.objects:
            if not managed_object(obj):
                continue
            if obj.hide_select:
                locked += 1
            elif managed_object(obj):
                adjusting += 1
            if access_status(context, obj)[0]:
                unavailable += 1
        layout.label(text=f'禁选 {locked} · 调整中 {adjusting}' +
                     (f' · 待定位 {unavailable}' if unavailable else ''))
        if not locked and not adjusting:
            layout.label(text='关闭对象可选择性后会自动显示', icon='INFO')
            draw_collections(layout,context)
            return
        layout.template_list(
            'BEKKAN_UL_unselectable', '', scene, 'objects',
            scene, 'bekkan_unselectable_index', rows=6, maxrows=10,
        )
        layout.label(text='点对象解锁并激活，调整后点右侧锁回')
        if unavailable:
            layout.label(text='隐藏或受限对象：点击在大纲定位', icon='VIEWZOOM')
        layout.label(text='禁选：Bounds · 激活：Textured')
        draw_collections(layout,context)


_classes = (BEKKAN_UL_unselectable, BEKKAN_UL_unselectable_collections, BEKKAN_PT_unselectable)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
