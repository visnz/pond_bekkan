"""不可选集合：只修改集合本身的禁选开关，不批量改写成员对象的限制。"""
import bpy


def _redraw(_self=None, _context=None):
    from .unselectable import _tag_redraw
    _tag_redraw()


def scene_collections(scene):
    return set(scene.collection.children_recursive)


def managed_collection(collection):
    return collection.hide_select or getattr(collection,'bekkan_selection_adjusting',False)


def collection_paths(context, collection):
    found, pending = [], [(context.view_layer.layer_collection,())]
    while pending:
        layer, parents = pending.pop()
        path = (*parents,layer)
        if layer.collection == collection:
            found.append(path)
        pending.extend((child,path) for child in layer.children)
    return found


def collection_status(context, collection):
    paths = collection_paths(context,collection)
    included = [p for p in paths if not any(layer.exclude for layer in p)]
    if not included:
        return '视图层外', None
    visible = [p for p in included if not any(layer.hide_viewport or layer.collection.hide_viewport for layer in p)]
    if not visible:
        return '隐藏', None
    selectable = [p for p in visible if not any(layer.collection.hide_select for layer in p[:-1])]
    if not selectable:
        return '上级禁选', None
    if not collection.is_editable:
        return '链接数据', None
    return '',selectable[0][-1]


def locate_collection(context, collection):
    for area in context.screen.areas if context.screen else ():
        if area.type != 'OUTLINER':
            continue
        status,_layer = collection_status(context,collection)
        space = area.spaces.active
        space.display_mode = 'SCENES' if status == '视图层外' else 'VIEW_LAYER'
        # 集合没有Object active；使用原生搜索展开并突出匹配集合，不更改集合显隐。
        space.filter_text = collection.name
        area.tag_redraw()
        return True
    return False


def _activate_index(scene, context):
    if (context.scene != scene or context.mode != 'OBJECT' or not context.space_data
            or context.space_data.type != 'VIEW_3D' or not context.region or context.region.type != 'UI'):
        return
    index = scene.bekkan_unselectable_collection_index
    if 0 <= index < len(bpy.data.collections):
        collection = bpy.data.collections[index]
        if collection in scene_collections(scene) and managed_collection(collection):
            bpy.ops.collection.manage_unselectable_visn(target_uid=str(collection.session_uid),action='EDIT')


class COLLECTION_OT_manage_unselectable_visn(bpy.types.Operator):
    bl_idname = 'collection.manage_unselectable_visn'
    bl_label = '管理不可选集合'
    bl_options = {'REGISTER','UNDO'}
    target_uid: bpy.props.StringProperty(options={'HIDDEN'})
    action: bpy.props.EnumProperty(items=[('EDIT','解锁并激活',''),('LOCK','重新锁定',''),
        ('FORGET','保持可选',''),('LOCATE','在大纲定位','')],options={'HIDDEN'})

    @classmethod
    def poll(cls,context):
        return context.scene is not None and context.mode == 'OBJECT'

    @classmethod
    def description(cls,context,properties):
        tip = {'EDIT':'解锁此集合并设为活跃集合；成员对象自身的禁选/显隐状态不变。隐藏或受限时只在大纲定位',
                'LOCK':'重新禁止选择此集合，结束临时调整；不修改成员对象自身的开关',
                'FORGET':'保持集合可选并移出调整列表，不删除集合或对象',
                'LOCATE':'在大纲展开并突出此集合，保留集合及对象的显隐、禁选状态'}.get(properties.action,cls.bl_label)
        if properties.action == 'EDIT' and context.scene:
            members = [c for c in scene_collections(context.scene) if managed_collection(c)]
            locked = sum(c.hide_select for c in members)
            tip += f'\n集合列表 · 禁选 {locked} · 调整中 {len(members) - locked}'
        return tip

    def execute(self,context):
        collection = next((c for c in scene_collections(context.scene) if str(c.session_uid)==self.target_uid),None)
        if collection is None:
            self.report({'WARNING'},'集合已删除或已移出当前场景')
            return {'CANCELLED'}
        status,layer = collection_status(context,collection)
        if self.action == 'LOCATE' or self.action == 'EDIT' and status:
            if not locate_collection(context,collection):
                self.report({'WARNING'},'当前工作区没有可用的大纲视图')
                return {'CANCELLED'}
            self.report({'INFO'},f'已定位集合：{collection.name}' + (f'（{status}）' if status else ''))
        elif not collection.is_editable:
            self.report({'WARNING'},'链接集合不可编辑，可使用定位按钮')
            return {'CANCELLED'}
        elif self.action == 'EDIT':
            collection.hide_select = False
            collection.bekkan_selection_adjusting = True
            context.view_layer.active_layer_collection = layer
            locate_collection(context,collection)
        elif self.action == 'LOCK':
            collection.hide_select = True
            collection.bekkan_selection_adjusting = False
        else:
            if collection.hide_select:
                self.report({'WARNING'},'请先解锁集合')
                return {'CANCELLED'}
            collection.bekkan_selection_adjusting = False
        _redraw()
        return {'FINISHED'}


def register():
    bpy.types.Collection.bekkan_selection_adjusting = bpy.props.BoolProperty(
        name='集合临时解锁调整中',default=False,update=_redraw)
    bpy.types.Scene.bekkan_unselectable_collection_index = bpy.props.IntProperty(default=0,min=0,update=_activate_index)
    bpy.utils.register_class(COLLECTION_OT_manage_unselectable_visn)


def unregister():
    bpy.utils.unregister_class(COLLECTION_OT_manage_unselectable_visn)
    del bpy.types.Scene.bekkan_unselectable_collection_index
    del bpy.types.Collection.bekkan_selection_adjusting
