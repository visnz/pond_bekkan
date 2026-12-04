"""Decals 子集合的浏览、归类与当前视图层独显。"""
import bpy
from .decals import collection, is_box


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


class BEKKAN_PG_decal_visibility(bpy.types.PropertyGroup):
    obj: bpy.props.PointerProperty(type=bpy.types.Object)
    col: bpy.props.PointerProperty(type=bpy.types.Collection)
    hidden: bpy.props.BoolProperty()


def restore(layer):
    for entry in layer.bekkan_decal_visibility:
        if entry.obj and entry.obj.name in layer.objects:
            entry.obj.hide_set(entry.hidden, view_layer=layer)
        elif entry.col:
            branch = layer_for(layer, entry.col)
            if branch:
                branch.hide_viewport = entry.hidden
    layer.bekkan_decal_visibility.clear()
    layer.bekkan_decal_solo = None


def solo(scene, layer, col):
    old = layer.bekkan_decal_solo
    restore(layer)
    if old == col:
        return
    root = scene.bekkan_decal_collection
    target = layer_for(layer, col)
    if not target or target.exclude:
        return
    included = set(col.all_objects)
    # 子树之间用原生眼睛隔离，分组外直接挂在祖先集合的盒子单独处理。
    path = {root, col}
    for group in folders(scene):
        if col in tuple(group.children_recursive):
            path.add(group)
    for group in path:
        branch = layer_for(layer, group)
        if branch and branch.hide_viewport:
            record = layer.bekkan_decal_visibility.add()
            record.col, record.hidden = group, True
            branch.hide_viewport = False
        if group == col:
            continue
        for child in group.children:
            other = layer_for(layer, child)
            if child not in path and other and not other.hide_viewport:
                record = layer.bekkan_decal_visibility.add()
                record.col = child
                other.hide_viewport = True
        for obj in group.objects:
            if (is_box(obj) and obj not in included and obj.name in layer.objects
                    and not obj.hide_get(view_layer=layer)):
                record = layer.bekkan_decal_visibility.add()
                record.obj = obj
                obj.hide_set(True, view_layer=layer)
    layer.bekkan_decal_solo = col


class BEKKAN_OT_decal_folder(bpy.types.Operator):
    bl_idname = 'object.decal_folder_visn'
    bl_label = '贴花文件夹'
    bl_options = {'UNDO'}
    action: bpy.props.EnumProperty(items=[(key, name, '') for key, name in (
        ('NEW','新建文件夹'), ('FILTER','查看文件夹'), ('MOVE','移动贴花'),
        ('VISIBLE','视图显隐'), ('SOLO','独显'))])
    folder: bpy.props.StringProperty()
    name_input: bpy.props.StringProperty(name='文件夹名', default='新文件夹')
    target: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, properties):
        return {
            'NEW': '在当前选中的文件夹中新建子文件夹',
            'FILTER': '设为当前文件夹，新增贴花或文件夹将放在这里',
            'MOVE': f'将此贴花移入「{properties.folder or "Decals"}」，保留父子关系',
            'VISIBLE': '显示或隐藏此文件夹',
            'SOLO': '仅显示此组贴花，再点一次恢复先前的可见性',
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
        if self.folder and col not in groups:
            return {'CANCELLED'}
        if self.action == 'FILTER':
            scene.bekkan_decal_folder = col if self.folder else None
        elif self.action == 'MOVE':
            obj = scene.objects.get(self.target)
            if not obj or not is_box(obj) or not obj.is_editable or not col or not col.is_editable:
                return {'CANCELLED'}
            current = [c for c in obj.users_collection if c == root or c in groups]
            if any(not c.is_editable for c in current):
                return {'CANCELLED'}
            if layer.bekkan_decal_solo:
                restore(layer)
            if obj.name not in col.objects:
                col.objects.link(obj)
            for c in current:
                if c != col:
                    c.objects.unlink(obj)
        elif self.action == 'VISIBLE':
            if layer.bekkan_decal_solo:
                restore(layer)
            branch = layer_for(layer,col)
            if not branch:
                return {'CANCELLED'}
            branch.hide_viewport = not branch.hide_viewport
        elif self.action == 'SOLO':
            solo(scene, layer, col)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(BEKKAN_PG_decal_visibility)
    bpy.utils.register_class(BEKKAN_OT_decal_folder)
    bpy.types.Scene.bekkan_decal_folder = bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.ViewLayer.bekkan_decal_solo = bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.ViewLayer.bekkan_decal_visibility = bpy.props.CollectionProperty(type=BEKKAN_PG_decal_visibility)


def unregister():
    for scene in getattr(bpy.data, 'scenes', ()):
        for layer in scene.view_layers:
            if layer.bekkan_decal_solo or len(layer.bekkan_decal_visibility):
                restore(layer)
    del bpy.types.ViewLayer.bekkan_decal_visibility
    del bpy.types.ViewLayer.bekkan_decal_solo
    del bpy.types.Scene.bekkan_decal_folder
    bpy.utils.unregister_class(BEKKAN_OT_decal_folder)
    bpy.utils.unregister_class(BEKKAN_PG_decal_visibility)
