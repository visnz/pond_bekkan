"""Decals 子集合的浏览、归类与当前视图层独显。"""
import bpy
from .decals import collection, end_edit, is_box


def folders(scene):
    root = scene.bekkan_decal_collection
    return list(root.children_recursive) if root else []


def layer_for(view_layer, col):
    stack = [view_layer.layer_collection]
    while stack:
        layer = stack.pop()
        if layer.collection == col:
            return layer
        stack.extend(layer.children)
    return None


def visibility_hidden(layer, *, obj=None, col=None):
    if obj is not None:
        return obj.hide_viewport or obj.hide_render or obj.hide_get(view_layer=layer)
    branch = layer_for(layer, col)
    return col.hide_viewport or col.hide_render or bool(branch and branch.hide_viewport)


def _toggle_visibility(layer, obj, col):
    hidden = not visibility_hidden(layer, obj=obj, col=col)
    if obj is not None:
        if not hidden:
            obj.hide_viewport = obj.hide_render = False
            layer.update()
        if obj.name in layer.objects:
            obj.hide_set(hidden, view_layer=layer)
        obj.hide_viewport = obj.hide_render = hidden
    else:
        branch = layer_for(layer, col)
        if branch:
            branch.hide_viewport = hidden
        col.hide_viewport = col.hide_render = hidden


def _visible_paths(layer, collections):
    pending = [(layer.layer_collection, ())]
    while pending:
        branch, parents = pending.pop()
        if branch.exclude:
            continue
        path = (*parents, branch)
        if branch.collection in collections:
            yield path
        pending.extend((child, path) for child in branch.children)


class BEKKAN_PG_decal_visibility(bpy.types.PropertyGroup):
    obj: bpy.props.PointerProperty(type=bpy.types.Object)
    col: bpy.props.PointerProperty(type=bpy.types.Collection)
    hidden: bpy.props.BoolProperty()
    restore_monitor: bpy.props.BoolProperty()
    monitor_hidden: bpy.props.BoolProperty()


def restore(layer):
    for entry in layer.bekkan_decal_visibility:
        if entry.obj and entry.obj.name in layer.objects:
            entry.obj.hide_set(entry.hidden, view_layer=layer)
        elif entry.col:
            branch = layer_for(layer, entry.col)
            if branch:
                branch.hide_viewport = entry.hidden
    for entry in layer.bekkan_decal_visibility:
        target = entry.obj or entry.col
        if entry.restore_monitor and target and target.is_editable:
            target.hide_viewport = entry.monitor_hidden
    layer.bekkan_decal_visibility.clear()
    layer.bekkan_decal_solo = None
    layer.bekkan_decal_solo_object = None


def restore_solos(scene):
    for layer in scene.view_layers:
        if layer.bekkan_decal_solo or layer.bekkan_decal_solo_object or layer.bekkan_decal_visibility:
            restore(layer)


def solo(scene, layer, *, obj=None, col=None):
    was_solo = (layer.bekkan_decal_solo_object == obj if obj is not None
                else layer.bekkan_decal_solo == col)
    restore_solos(scene)
    if was_solo:
        return True
    targets = set(obj.users_collection) if obj is not None else {col}
    paths = [path for path in _visible_paths(layer, targets)
             if all(not branch.collection.hide_viewport or branch.collection.is_editable for branch in path)]
    if not paths:
        return False
    path = min(paths, key=lambda items: sum(b.hide_viewport or b.collection.hide_viewport for b in items))
    # 独显只临时改变视口。被眼睛关闭过的目标还需要临时打开监视器开关。
    for branch in path:
        group = branch.collection
        if not branch.hide_viewport and not group.hide_viewport:
            continue
        entry = layer.bekkan_decal_visibility.add()
        entry.col, entry.hidden = group, branch.hide_viewport
        entry.restore_monitor = entry.monitor_hidden = group.hide_viewport
        branch.hide_viewport = False
        if group.hide_viewport:
            group.hide_viewport = False
    if obj is not None:
        entry = layer.bekkan_decal_visibility.add()
        entry.obj, entry.hidden = obj, obj.hide_get(view_layer=layer)
        entry.restore_monitor = entry.monitor_hidden = obj.hide_viewport
        if obj.hide_viewport:
            obj.hide_viewport = False
    layer.update()
    if obj is not None and obj.name in layer.objects:
        obj.hide_set(False, view_layer=layer)

    included = {obj} if obj is not None else set(col.all_objects)
    for other in tuple(layer.objects):
        if other in included or not is_box(other) or other.hide_get(view_layer=layer):
            continue
        entry = layer.bekkan_decal_visibility.add()
        entry.obj = other
        other.hide_set(True, view_layer=layer)
    layer.bekkan_decal_solo = col
    layer.bekkan_decal_solo_object = obj
    return True


class BEKKAN_OT_decal_folder(bpy.types.Operator):
    bl_idname = 'object.decal_folder_visn'
    bl_label = '贴花文件夹'
    bl_options = {'UNDO'}
    action: bpy.props.EnumProperty(items=[(key, name, '') for key, name in (
        ('NEW','新建文件夹'), ('FILTER','查看文件夹'), ('MOVE','移动贴花'),
        ('VISIBLE','视图与渲染显隐'), ('SOLO','独显'))])
    folder: bpy.props.StringProperty()
    name_input: bpy.props.StringProperty(name='文件夹名', default='新文件夹')
    target: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, properties):
        return {
            'NEW': '在当前选中的文件夹中新建子文件夹',
            'FILTER': '设为当前文件夹，新增贴花或文件夹将放在这里',
            'MOVE': f'将此贴花移入「{properties.folder or "Decals"}」，保留父子关系',
            'VISIBLE': '同时切换眼睛、监视器和相机',
            'SOLO': '在视口仅显示目标贴花，再点一次恢复',
        }.get(properties.action, '管理贴花文件夹')

    def invoke(self, context, event):
        if self.action == 'NEW':
            return context.window_manager.invoke_props_dialog(self)
        return self.execute(context)

    def draw(self, context):
        self.layout.prop(self,'name_input')

    def execute(self, context):
        scene = context.scene
        if not scene.bekkan_decal_managed:
            return {'CANCELLED'}
        layer = context.view_layer
        if self.action == 'NEW':
            name = self.name_input.strip()
            if not name:
                return {'CANCELLED'}
            root = collection(scene)
            col = bpy.data.collections.new(name)
            parent = scene.bekkan_decal_folder
            if parent not in tuple(root.children_recursive):
                parent = root
            parent.children.link(col)
            if hasattr(parent, "bekkan_decal_collapsed"):
                parent.bekkan_decal_collapsed = False
            scene.bekkan_decal_folder = col
            return {'FINISHED'}
        root = scene.bekkan_decal_collection
        groups = folders(scene)
        col = bpy.data.collections.get(self.folder) if self.folder else root
        if self.folder and (not col or (col not in groups and col != root)):
            return {'CANCELLED'}
        if self.action == 'FILTER':
            scene.bekkan_decal_folder = col if col != root else None
        elif self.action == 'MOVE':
            obj = scene.objects.get(self.target)
            if not obj or not is_box(obj) or not obj.is_editable or not col or not col.is_editable:
                return {'CANCELLED'}
            current = [c for c in obj.users_collection if c == root or c in groups]
            if any(not c.is_editable for c in current):
                return {'CANCELLED'}
            restore_solos(scene)
            if obj.name not in col.objects:
                col.objects.link(obj)
            for c in current:
                if c != col:
                    c.objects.unlink(obj)
        elif self.action in {'VISIBLE', 'SOLO'}:
            obj = scene.objects.get(self.target) if self.target else None
            if self.target and (not obj or not is_box(obj) or not obj.is_editable):
                return {'CANCELLED'}
            if not obj and (not col or not col.is_editable):
                return {'CANCELLED'}
            folder = None if obj else col
            if self.action == 'VISIBLE':
                restore_solos(scene)
                _toggle_visibility(layer, obj, folder)
            elif not solo(scene, layer, obj=obj, col=folder):
                self.report({'WARNING'}, '目标所在集合已从视图层排除')
                return {'CANCELLED'}
            layer.update()
            editing = scene.bekkan_decal_edit_object
            if editing and not editing.visible_get(view_layer=layer):
                end_edit(scene)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(BEKKAN_PG_decal_visibility)
    bpy.utils.register_class(BEKKAN_OT_decal_folder)
    bpy.types.Scene.bekkan_decal_folder = bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.ViewLayer.bekkan_decal_solo = bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.ViewLayer.bekkan_decal_solo_object = bpy.props.PointerProperty(type=bpy.types.Object)
    bpy.types.ViewLayer.bekkan_decal_visibility = bpy.props.CollectionProperty(type=BEKKAN_PG_decal_visibility)


def unregister():
    for scene in getattr(bpy.data, 'scenes', ()):
        restore_solos(scene)
    del bpy.types.ViewLayer.bekkan_decal_visibility
    del bpy.types.ViewLayer.bekkan_decal_solo
    del bpy.types.ViewLayer.bekkan_decal_solo_object
    del bpy.types.Scene.bekkan_decal_folder
    bpy.utils.unregister_class(BEKKAN_OT_decal_folder)
    bpy.utils.unregister_class(BEKKAN_PG_decal_visibility)
