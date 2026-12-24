"""别馆 · 贴花投射盒及投影材质。"""
import bpy

from ...core.addonmanager.common import PANEL_CATEGORY
from ...core.decals import SNAP_STATE, end_edit, focus_decal_material, is_box, material_catalog
from ...core.decal_folders import folders, restore_solos, visibility_hidden


def button(row, action, target, icon, text='', depress=False):
    op = row.operator('object.manage_decal_visn', text=text, icon=icon, depress=depress)
    op.action = action
    op.target = target


def folder_button(layout, action, folder, label, icon, active=False, *, target=''):
    op = layout.operator('object.decal_folder_visn', text=label, icon=icon, depress=active)
    op.action = action
    op.folder = folder.name if folder else ''
    op.target = target
    return op


class BEKKAN_MT_move_decal(bpy.types.Menu):
    bl_label = '移到文件夹'

    def draw(self, context):
        obj = getattr(context, 'decal_move_object', None)
        if obj:
            for col in [None, *folders(context.scene)]:
                op = folder_button(self.layout, 'MOVE', col, col.name if col else 'Decals 根集合', 'FILE_FOLDER')
                op.target = obj.name


class BEKKAN_PG_decal_row(bpy.types.PropertyGroup):
    kind: bpy.props.StringProperty()
    depth: bpy.props.IntProperty()


_pending = {}


def tree_rows(scene):
    root = scene.bekkan_decal_collection
    rows = [('ROOT', root.name if root else 'Decals', 0)]
    if root and root.bekkan_decal_collapsed:
        return rows
    managed = set(root.all_objects) if root else set()

    def visit(col, depth):
        for child in sorted(col.children, key=lambda c: c.name.casefold()):
            rows.append(('FOLDER', child.name, depth))
            if not child.bekkan_decal_collapsed:
                visit(child, depth + 1)
        rows.extend(('BOX', obj.name, depth) for obj in sorted(col.objects, key=lambda o: o.name.casefold()) if is_box(obj))

    if root:
        visit(root, 1)
    rows.extend(('BOX', o.name, 1) for o in scene.objects if o not in managed and is_box(o))
    return rows


def _refresh():
    for scene in bpy.data.scenes:
        rows = _pending.pop(scene.session_uid, None)
        if rows is None:
            continue
        items = scene.bekkan_decal_rows
        items.clear()
        for kind, name, depth in rows:
            item = items.add()
            item.kind, item.name, item.depth = kind, name, depth
    _pending.clear()
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def sync_tree(scene):
    # draw 中不能写 RNA。仅在结构变化时，推迟一次更新列表数据。
    rows = tree_rows(scene)
    if rows != [(r.kind, r.name, r.depth) for r in scene.bekkan_decal_rows]:
        _pending[scene.session_uid] = rows
        if not bpy.app.timers.is_registered(_refresh):
            bpy.app.timers.register(_refresh)


def _focus_selected_decal(scene, context):
    index = scene.bekkan_decal_tree_index
    if not scene.bekkan_decal_managed or not 0 <= index < len(scene.bekkan_decal_rows):
        return
    row = scene.bekkan_decal_rows[index]
    if row.kind != 'BOX':
        return
    obj = scene.objects.get(row.name)
    if obj and is_box(obj):
        focus_decal_material(scene, obj.active_material)


class BEKKAN_UL_decals(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        scene = context.scene
        layer = context.view_layer
        row = layout.row(align=True)
        if item.depth:
            row.separator(factor=min(item.depth, 6) * 0.6)
        if item.kind in {'ROOT', 'FOLDER'}:
            root = item.kind == 'ROOT'
            col = scene.bekkan_decal_collection if root else bpy.data.collections.get(item.name)
            if col:
                row.prop(col, 'bekkan_decal_collapsed', text='', emboss=False,
                         icon='TRIA_RIGHT' if col.bekkan_decal_collapsed else 'TRIA_DOWN')
            folder_button(row, 'FILTER', None if root else col, item.name,
                          'OUTLINER_COLLECTION' if root else 'FILE_FOLDER',
                          scene.bekkan_decal_folder == (None if root else col))
            if col:
                controls = row.row(align=True)
                controls.alignment = 'RIGHT'
                controls.enabled = col.is_editable
                solo = layer.bekkan_decal_solo == col
                hidden = visibility_hidden(layer, col=col)
                folder_button(controls, 'SOLO', col, '', 'SOLO_ON' if solo else 'SOLO_OFF', solo)
                folder_button(controls, 'VISIBLE', col, '', 'HIDE_ON' if hidden else 'HIDE_OFF')
            return
        item = scene.objects.get(item.name)
        if not item:
            return
        editing = scene.bekkan_decal_edit_object == item
        button(row, 'FINISH' if editing else 'SELECT', item.name,
               'CHECKMARK' if editing else 'MESH_CUBE', depress=editing)
        row.prop(item, 'name', text='', emboss=False)
        controls = row.row(align=True)
        controls.alignment = 'RIGHT'
        controls.enabled = item.is_editable
        solo = layer.bekkan_decal_solo_object == item
        hidden = visibility_hidden(layer, obj=item)
        folder_button(controls, 'SOLO', None, '', 'SOLO_ON' if solo else 'SOLO_OFF', solo, target=item.name)
        folder_button(controls, 'VISIBLE', None, '', 'HIDE_ON' if hidden else 'HIDE_OFF', target=item.name)
        controls.context_pointer_set('decal_move_object', item)
        controls.menu('BEKKAN_MT_move_decal', text='', icon='FILE_FOLDER')
        button(controls, 'COPY', item.name, 'DUPLICATE')
        button(controls, 'DELETE', item.name, 'X')


class BEKKAN_UL_decal_materials(bpy.types.UIList):
    USED = 1

    def draw_filter(self, context, layout):
        layout.prop(self, 'filter_name', text='', icon='VIEWZOOM')

    def filter_items(self, context, data, propname):
        available, used = material_catalog()
        items = getattr(data, propname)
        query = self.filter_name.casefold()
        flags = [(self.bitflag_filter_item | (self.USED if mat in used else 0))
                 if mat in available and query in mat.name.casefold() else 0 for mat in items]
        indices = sorted(range(len(items)), key=lambda i: (items[i] not in used, items[i].name.casefold()),
                         reverse=self.use_filter_sort_reverse)
        order = [0] * len(items)
        for rank, index in enumerate(indices):
            order[index] = rank
        return flags, order

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        row = layout.row(align=True)
        button(row,'USERS',item.name,'MATERIAL',item.name)
        sub = row.row(align=True)
        sub.alignment = 'RIGHT'
        obj = context.active_object
        sub.enabled = bool(obj and is_box(obj) and obj.is_editable and obj.material_slots)
        button(sub, 'ASSIGN', item.name, 'IMPORT')
        if not flt_flag & self.USED:
            drop = row.row(align=True)
            drop.alignment = 'RIGHT'
            button(drop, 'MATERIAL_DELETE', item.name, 'X')


class BEKKAN_PT_decal_settings(bpy.types.Panel):
    bl_label = '贴花设置'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'

    def draw(self, context):
        scene = context.scene
        self.layout.prop(scene, 'bekkan_decal_managed')
        options = self.layout.column()
        options.enabled = scene.bekkan_decal_managed
        options.prop(scene, 'bekkan_decal_default_lock')


class BEKKAN_PT_decals(bpy.types.Panel):
    bl_label = '贴花 Decals'
    bl_idname = 'BEKKAN_PT_decals'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = PANEL_CATEGORY
    bl_order = 20
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        header = layout.row(align=True)
        row = header.row(align=True)
        row.enabled = scene.bekkan_decal_managed and context.mode == 'OBJECT'
        row.operator('object.place_decal_visn',text='添加贴花',icon='ADD')
        folder_button(row,'NEW',None,'新建文件夹','NEWFOLDER')
        header.popover(panel='BEKKAN_PT_decal_settings', text='', icon='PREFERENCES')
        if not scene.bekkan_decal_managed:
            return
        layout.prop(scene, 'bekkan_decal_snap', text='面吸附', toggle=True,
                    icon='SNAP_ON' if scene.bekkan_decal_snap else 'SNAP_OFF')
        sync_tree(scene)
        layout.template_list('BEKKAN_UL_decals','',scene,'bekkan_decal_rows',scene,'bekkan_decal_tree_index',rows=7)
        layout.label(text='投影材质')
        layout.operator('material.import_fab_decal_visn', icon='IMPORT')
        layout.template_list('BEKKAN_UL_decal_materials','',bpy.data,'materials',scene,'bekkan_decal_mat_index',rows=3)


_classes = (BEKKAN_PG_decal_row, BEKKAN_MT_move_decal, BEKKAN_UL_decals, BEKKAN_UL_decal_materials, BEKKAN_PT_decal_settings, BEKKAN_PT_decals)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Collection.bekkan_decal_collapsed = bpy.props.BoolProperty(name='折叠文件夹')
    bpy.types.Scene.bekkan_decal_rows = bpy.props.CollectionProperty(type=BEKKAN_PG_decal_row, options={'SKIP_SAVE'})
    bpy.types.Scene.bekkan_decal_tree_index = bpy.props.IntProperty(
        options={'SKIP_SAVE'}, update=_focus_selected_decal)


def unregister():
    for scene in bpy.data.scenes:
        if SNAP_STATE in scene or scene.bekkan_decal_edit_object:
            end_edit(scene)
        restore_solos(scene)
    if bpy.app.timers.is_registered(_refresh):
        bpy.app.timers.unregister(_refresh)
    _pending.clear()
    del bpy.types.Scene.bekkan_decal_tree_index
    del bpy.types.Scene.bekkan_decal_rows
    del bpy.types.Collection.bekkan_decal_collapsed
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
