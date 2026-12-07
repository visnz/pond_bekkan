"""Fab 贴花专用导入：复制当前材质，保留共享投影组，重建可编辑外观节点。"""
import bpy
from bpy.props import BoolProperty, StringProperty


def _projection_node(material):
    from . import decals
    if not material or not material.node_tree:
        raise ValueError('请先给当前贴花使用 Decal · 基础或其他贴花投影材质')
    groups = [node for node in material.node_tree.nodes
              if node.type == 'GROUP' and node.node_tree and not node.mute
              and decals.projection_interface(node.node_tree)]
    if len(groups) != 1:
        raise ValueError('当前材质需要有且仅有一个启用的贴花投影组')
    return groups[0]


def current_decal(context):
    from . import decals
    from .shader_tools import current_material_tree
    obj = context.active_object
    if not obj or not decals.is_box(obj):
        raise ValueError('请先在贴花列表中激活要导入材质的贴花')
    if context.mode != 'OBJECT' or not obj.is_editable:
        raise ValueError('请在物体模式下选择可编辑的贴花')
    material = obj.active_material
    _projection_node(material)
    space = context.space_data
    if space and space.type == 'NODE_EDITOR':
        if (getattr(space, 'id', None) != material
                or current_material_tree(context) != material.node_tree):
            raise ValueError('请在当前贴花材质的最外层 Shader 面板中导入')
    return obj, material, obj.active_material_index


def copy_decal_material(source, name, maps):
    """仅修改新副本；共享投影数据及实例参数保留，失败清理本次图片和材质。"""
    from . import decals, fab_material
    projection = _projection_node(source)
    projection_name = projection.name
    image_uids = {image.session_uid for image in bpy.data.images}
    material = None
    try:
        material = source.copy()
        material.name = name
        material.use_fake_user = False
        # Fab 外观副本不能再被当成新建投射盒的默认基础材质。
        material.pop(decals.BASE, None)
        material.pop(decals.CATALOG_HIDDEN, None)
        tree = material.node_tree
        projection = tree.nodes[projection_name]
        projection.parent = None
        for node_name in [node.name for node in tree.nodes if node != projection]:
            tree.nodes.remove(tree.nodes[node_name])
        imported, _ = fab_material.import_material_nodes(material, tree, name, maps)
        shader = next(node for node in imported if node.type == 'BSDF_PRINCIPLED')
        mapping = next(node for node in imported if node.type == 'MAPPING')
        coordinate = next(node for node in imported if node.type == 'TEX_COORD')
        output = next(node for node in imported if node.type == 'OUTPUT_MATERIAL')
        tree.links.new(decals.projection_port(projection.outputs, 'UV'), mapping.inputs['Vector'])
        imported.remove(coordinate)
        tree.nodes.remove(coordinate)
        # Fab 独立透明度优先；无独立贴图时借用 BaseColor Alpha（JPEG 为 1）。
        if 'opacity' in maps:
            texture = tree.nodes.new('ShaderNodeTexImage')
            texture.name, texture.label = 'Fab Opacity', 'Opacity'
            texture.width = 280
            texture.image = fab_material._load_image(maps['opacity']['path'], 'Non-Color', [])
            tree.links.new(mapping.outputs['Vector'], texture.inputs['Vector'])
            original_alpha = texture.outputs['Color']
        else:
            texture = next(node for node in imported if node.type == 'TEX_IMAGE'
                           and node.label == fab_material.LABELS['basecolor'])
            original_alpha = texture.outputs['Alpha']
        mask = tree.nodes.new('ShaderNodeMath')
        mask.name, mask.label = 'Decal Projection Opacity', '贴图透明度 × 投影遮罩'
        mask.operation, mask.use_clamp = 'MULTIPLY', True
        mask.width = 230
        tree.links.new(original_alpha, mask.inputs[0])
        tree.links.new(decals.projection_port(projection.outputs, 'OpacityMultiply'), mask.inputs[1])
        tree.links.new(mask.outputs[0], shader.inputs['Alpha'])
        output.is_active_output = True
        if hasattr(material, 'displacement_method'):
            material.displacement_method = 'BUMP'
        if hasattr(material, 'surface_render_method'):
            material.surface_render_method = 'DITHERED'
        fab_material._arrange_imported_nodes(tree, list(tree.nodes), [])
        for node in tree.nodes:
            node.select = True
        tree.nodes.active = shader
        return material
    except Exception:
        if material is not None:
            bpy.data.materials.remove(material, do_unlink=True)
        for image in list(bpy.data.images):
            if image.session_uid not in image_uids and image.users == 0:
                bpy.data.images.remove(image)
        raise


def import_decal_material(obj, source, slot_index, directory):
    """成功后只替换指定贴花的一格材质；共享网格采用对象级材质覆盖。"""
    from . import fab_material
    if (not obj or not obj.is_editable or obj.type != 'MESH'
            or not 0 <= slot_index < len(obj.material_slots)
            or obj.material_slots[slot_index].material != source):
        raise ValueError('原贴花或材质槽已改变，请重新发起导入')
    _folder, name, resolution, maps = fab_material.discover_textures(directory, include_opacity=True)
    image_uids = {image.session_uid for image in bpy.data.images}
    material = copy_decal_material(source, name, maps)
    slot = obj.material_slots[slot_index]
    previous_link = slot.link
    try:
        if obj.data.users > 1 or not obj.data.is_editable:
            slot.link = 'OBJECT'
        slot.material = material
    except Exception:
        slot.link = previous_link
        slot.material = source
        images = {node.image for node in material.node_tree.nodes if node.type == 'TEX_IMAGE' and node.image}
        bpy.data.materials.remove(material, do_unlink=True)
        for image in images:
            if image.session_uid not in image_uids and image.users == 0:
                bpy.data.images.remove(image)
        raise
    return material, resolution, maps


class MATERIAL_OT_import_fab_decal_visn(bpy.types.Operator):
    bl_idname = 'material.import_fab_decal_visn'
    bl_label = '导入Fab材质（Decals）'
    bl_description = ('复制当前贴花材质的投影设置，以Fab资产名命名并赋给当前贴花；'
                      '贴图透明度乘投影遮罩，UV经Mapping统一缩放，AO导入不接线，位移保持Bump Only')
    bl_options = {'REGISTER', 'UNDO'}

    directory: StringProperty(name='Fab贴图文件夹', subtype='DIR_PATH')
    filter_folder: BoolProperty(default=True, options={'HIDDEN'})
    target_object_uid: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    target_material_uid: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    target_slot: bpy.props.IntProperty(options={'HIDDEN', 'SKIP_SAVE'})
    target_area: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        try:
            current_decal(context)
            return True
        except ValueError as exc:
            cls.poll_message_set(str(exc))
            return False

    def invoke(self, context, event):
        obj, source, index = current_decal(context)
        self.target_object_uid = str(obj.session_uid)
        self.target_material_uid = str(source.session_uid)
        self.target_slot = index
        self.target_area = str(context.area.as_pointer()) if context.area else ''
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        from . import decals
        try:
            if self.target_object_uid:
                obj = next((o for o in bpy.data.objects if str(o.session_uid) == self.target_object_uid), None)
                source = next((m for m in bpy.data.materials if str(m.session_uid) == self.target_material_uid), None)
                index = self.target_slot
                if obj is None or source is None:
                    raise ValueError('原贴花或材质已被移除，请重新发起导入')
                if obj.mode != 'OBJECT':
                    raise ValueError('请先退出原贴花的编辑模式')
            else:
                obj, source, index = current_decal(context)
            if not self.directory.strip():
                raise ValueError('请选择Fab贴图文件夹')
            material, resolution, maps = import_decal_material(
                obj, source, index, bpy.path.abspath(self.directory))
        except (ValueError, RuntimeError, OSError, TypeError, AttributeError, KeyError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        decals.keep_decal_material(context.scene, source)
        decals.keep_decal_material(context.scene, material)
        decals.focus_decal_material(context.scene, material)
        # 仅同步发起导入的 pinned 编辑器，其他窗口保持原查看对象。
        origin_area = self.target_area or (str(context.area.as_pointer()) if context.area else '')
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                space = area.spaces.active
                if (str(area.as_pointer()) == origin_area and area.type == 'NODE_EDITOR'
                        and getattr(space, 'id', None) == source and space.pin):
                    space.pin = False
                area.tag_redraw()
        summary = f'已创建 {material.name}，{len(maps)} 张贴图'
        if resolution:
            summary += f'（{resolution}K）'
        if 'opacity' not in maps:
            summary += '；透明度使用BaseColor的Alpha'
        self.report({'INFO'}, summary)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(MATERIAL_OT_import_fab_decal_visn)


def unregister():
    bpy.utils.unregister_class(MATERIAL_OT_import_fab_decal_visn)
