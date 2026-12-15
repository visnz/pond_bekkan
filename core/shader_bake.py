"""UV 平面 Emission 烘焙；确认 PNG 写入/读回后才替换所选输出。"""
import json
import os
from pathlib import Path
import shutil
import struct
import uuid

import bpy

from .shader_bake_analysis import BakeInputError, analyze_output, usable_outputs
from . import shader_bake_selection as selection

_BACKUP = 'pond_bake_backup'
_IDENTITY = 'pond_bake_node_id'
_ENUMS = {}


def _connect(tree, output, socket, muted=False):
    link = tree.links.new(output, socket)
    if muted and not link.is_property_readonly('is_muted'):
        link.is_muted = True
    return link


def _material_tree(context):
    space = context.space_data
    material = getattr(space, 'id', None)
    tree = getattr(space, 'edit_tree', None)
    if (getattr(space, 'type', None) != 'NODE_EDITOR'
            or getattr(space, 'shader_type', None) != 'OBJECT'
            or not isinstance(material, bpy.types.Material) or tree is None):
        raise BakeInputError('请在 Shader Editor 中打开材质')
    if tree != material.node_tree:
        raise BakeInputError('首版请返回材质顶层，选中结果节点或节点组的输出')
    if not material.is_editable or not tree.is_editable:
        raise BakeInputError('当前材质不可编辑')
    return material, tree


def _selected(context):
    material, tree = _material_tree(context)
    node = tree.nodes.active
    if node is None or not node.select:
        raise BakeInputError('请选中并激活最终结果节点')
    if not usable_outputs(node):
        raise BakeInputError('该节点没有有效的颜色或灰度输出')
    return material, tree, node


def _candidate_entries(context):
    material, tree = _material_tree(context)
    candidates = selection.selected_outputs(tree)
    multiple_nodes = len({n for n, _, _ in candidates}) > 1
    entries = [(f'{n.as_pointer()}:{i}' if multiple_nodes else str(i), n, i, s)
               for n, i, s in candidates]
    return material, tree, entries


def _png_header(path, size):
    with open(path, 'rb') as stream:
        data = stream.read(29)
    if (len(data) != 29 or data[:8] != b'\x89PNG\r\n\x1a\n'
            or data[12:16] != b'IHDR'
            or struct.unpack('>II', data[16:24]) != (size, size) or data[24] != 16):
        raise RuntimeError('写出文件不是指定尺寸的 16 位 PNG，未替换节点')


def _save_png(image, scene, filepath, size, kind):
    """独占创建目标，不覆盖已有文件；只有读回成功才返回 Image。"""
    path = Path(bpy.path.abspath(filepath)).resolve()
    if path.suffix.lower() != '.png':
        raise BakeInputError('输出文件必须使用 .png 扩展名')
    if path.exists():
        raise BakeInputError('输出文件已存在，请另选文件名，避免覆盖已有贴图')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / ('.pond-bake-' + uuid.uuid4().hex + '.png')
    loaded, created = None, False
    try:
        settings = scene.render.image_settings
        if hasattr(settings, 'media_type'):
            settings.media_type = 'IMAGE'
        settings.file_format, settings.color_depth, settings.color_mode = 'PNG', '16', 'RGB'
        settings.color_management = 'FOLLOW_SCENE'
        scene.display_settings.display_device = 'sRGB'
        scene.view_settings.view_transform = 'Standard' if kind == 'COLOR' else 'Raw'
        scene.view_settings.look = 'None'
        scene.view_settings.exposure, scene.view_settings.gamma = 0, 1
        scene.view_settings.use_curve_mapping = False
        if hasattr(scene.view_settings, 'use_white_balance'):
            scene.view_settings.use_white_balance = False
        image.save_render(str(temporary), scene=scene)
        _png_header(temporary, size)
        with open(temporary, 'rb') as source, open(path, 'xb') as target:
            created = True
            shutil.copyfileobj(source, target)
            target.flush()
            os.fsync(target.fileno())
        _png_header(path, size)
        loaded = bpy.data.images.load(str(path), check_existing=False)
        loaded.colorspace_settings.name = 'sRGB' if kind == 'COLOR' else 'Non-Color'
        # 触发真实解码，不仅检查路径字符串或文件长度。
        if tuple(loaded.size) != (size, size) or len(loaded.pixels) != size * size * 4:
            raise RuntimeError('PNG 读回失败，未替换节点')
        return loaded, path
    except Exception:
        if loaded is not None:
            bpy.data.images.remove(loaded)
        if created:
            path.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)


def bake_uv_image(context, material, node, output_index, uv_name, size, kind, filepath):
    """只在临时 Scene 和材质副本中烘焙，不写原接线/引擎/对象/选择。"""
    scene = mesh = obj = copy = target_image = None
    try:
        scene = bpy.data.scenes.new('Pond UV Bake')
        scene.render.engine = 'CYCLES'
        scene.cycles.device, scene.cycles.samples = 'CPU', 1
        scene.cycles.use_denoising = False
        scene.frame_set(context.scene.frame_current, subframe=context.scene.frame_subframe)
        mesh = bpy.data.meshes.new('Pond UV Bake')
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
        uv = mesh.uv_layers.new(name=uv_name or 'UVMap')
        uv.active_render = True
        for item, value in zip(uv.data, ((0, 0), (1, 0), (1, 1), (0, 1))):
            item.uv = value
        obj = bpy.data.objects.new('Pond UV Bake', mesh)
        scene.collection.objects.link(obj)
        copy = material.copy()
        mesh.materials.append(copy)
        tree = copy.node_tree
        selected = tree.nodes[node.name].outputs[output_index]
        for n in list(tree.nodes):
            if n.type == 'OUTPUT_MATERIAL':
                tree.nodes.remove(n)
        emission = tree.nodes.new('ShaderNodeEmission')
        if kind == 'MASK' and selected.type == 'RGBA':
            gray = tree.nodes.new('ShaderNodeRGBToBW')
            tree.links.new(selected, gray.inputs[0])
            selected = gray.outputs[0]
        tree.links.new(selected, emission.inputs['Color'])
        output = tree.nodes.new('ShaderNodeOutputMaterial')
        tree.links.new(emission.outputs[0], output.inputs['Surface'])
        target_image = bpy.data.images.new('Pond UV Bake', width=size, height=size,
                                           alpha=False, float_buffer=True, is_data=kind == 'MASK')
        target_image.colorspace_settings.name = 'Non-Color' if kind == 'MASK' else 'scene_linear'
        target = tree.nodes.new('ShaderNodeTexImage')
        target.image = target_image
        for n in tree.nodes:
            n.select = n == target
        tree.nodes.active = target
        layer = scene.view_layers[0]
        layer.objects.active = obj
        obj.select_set(True, view_layer=layer)
        with context.temp_override(scene=scene, view_layer=layer, object=obj, active_object=obj,
                                   selected_objects=[obj], selected_editable_objects=[obj]):
            result = bpy.ops.object.bake('EXEC_DEFAULT', type='EMIT', margin=0,
                                         use_clear=True, use_selected_to_active=False)
        if result != {'FINISHED'}:
            raise RuntimeError('Cycles Emission 烘焙未完成，原接线保留')
        return _save_png(target_image, scene, filepath, size, kind)
    finally:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None:
            bpy.data.meshes.remove(mesh)
        if copy is not None:
            bpy.data.materials.remove(copy)
        if scene is not None:
            bpy.data.scenes.remove(scene)
        if target_image is not None:
            bpy.data.images.remove(target_image)


def bake_and_replace(context, material, node, output_index, size, kind, filepath, collapse_nodes=None):
    tree = material.node_tree
    if node.id_data != tree or not material.is_editable or not tree.is_editable:
        raise BakeInputError('请选择可编辑材质顶层的结果节点')
    outputs = dict(usable_outputs(node))
    if output_index not in outputs:
        raise BakeInputError('所选输出已不可用')
    source = outputs[output_index]
    uv_name = analyze_output(tree, source, context.object)
    downstream = [(link.to_socket, getattr(link, 'is_muted', False)) for link in source.links]
    if not downstream:
        raise BakeInputError('所选输出没有下游连线，无需替换')
    if kind not in {'COLOR', 'MASK'} or size < 64 or size > 16384:
        raise BakeInputError('无效的贴图类型或尺寸（64–16384）')
    # 在昂贵烘焙前检查目的路径；写盘时再以 xb 防止竞争覆盖。
    destination = Path(bpy.path.abspath(filepath))
    if destination.suffix.lower() != '.png' or destination.exists():
        raise BakeInputError('请选择尚不存在的 .png 输出文件')
    image = path = texture = coordinates = archive = archive_tree = None
    selected, active = [n for n in tree.nodes if n.select], tree.nodes.active
    identities = {}

    def identity(n):
        if n not in identities:
            identities[n] = n.get(_IDENTITY)
        if not n.get(_IDENTITY):
            n[_IDENTITY] = uuid.uuid4().hex
        return n[_IDENTITY]

    try:
        image, path = bake_uv_image(context, material, node, output_index, uv_name, size, kind, filepath)
        texture = tree.nodes.new('ShaderNodeTexImage')
        texture.image = image
        texture.name = '烘焙 · ' + node.name
        texture.parent = node.parent
        # 框选时替代末端本身；单选保持原链可见时放在末端右侧。
        x = node.location.x if collapse_nodes else node.location.x + node.width + 50
        if collapse_nodes:
            origin = selection.absolute(node) - node.location
            consumer_x = min(selection.absolute(socket.node).x for socket, _ in downstream)
            x = min(x, consumer_x - origin.x - 290)
        texture.location = (x, node.location.y)
        coordinates = tree.nodes.new('ShaderNodeUVMap' if uv_name else 'ShaderNodeTexCoord')
        if uv_name:
            coordinates.uv_map = uv_name
        coordinates.parent = node.parent
        coordinates.location = (texture.location.x - 190, texture.location.y - 280)
        tree.links.new(coordinates.outputs['UV'], texture.inputs['Vector'])
        backup = {'version': 1, 'source': identity(node), 'output': source.identifier,
                  'output_index': output_index, 'targets': [
                      [identity(socket.node), socket.identifier] for socket, _ in downstream]}
        texture[_BACKUP] = json.dumps(backup, ensure_ascii=False)
        for socket, muted in downstream:
            _connect(tree, texture.outputs['Color'], socket, muted)
        members = selection.exclusive_nodes(tree, node, collapse_nodes) if collapse_nodes else set()
        if members:
            archive_tree, archive_output, archive_inputs = selection.make_archive(
                context, material, members, node, output_index)
            archive = tree.nodes.new('ShaderNodeGroup')
            archive.node_tree = archive_tree
            archive.name = '烘焙备份 · ' + node.name
            archive.label = archive.name
            archive.hide = True
            archive.parent = node.parent
            archive.location = (texture.location.x, texture.location.y - 500)
            for identifier, external in archive_inputs:
                target = next(s for s in archive.inputs if s.identifier == identifier)
                tree.links.new(external, target)
            backup['version'] = 2
            backup['source'] = identity(archive)
            backup['output'] = archive_output
            backup['archive'] = True
            backup['archived_count'] = len(members)
            texture[_BACKUP] = json.dumps(backup, ensure_ascii=False)
        for n in tree.nodes:
            n.select = n == texture
        tree.nodes.active = texture
        # 最后提交移除：完整备份及其外部输入已建立，前面的失败均无需删原节点。
        for n in members:
            tree.nodes.remove(n)
        return texture, len(downstream)
    except Exception:
        # 删除新增节点后重连所有原消费者；从未删除/重排原上游。
        if texture is not None:
            tree.nodes.remove(texture)
        if coordinates is not None:
            tree.nodes.remove(coordinates)
        if archive is not None:
            identities.pop(archive, None)
            tree.nodes.remove(archive)
        if archive_tree is not None and archive_tree.users == 0:
            bpy.data.node_groups.remove(archive_tree)
        for socket, muted in downstream:
            if not any(link.from_socket == source for link in socket.links):
                _connect(tree, source, socket, muted)
        for n, old in identities.items():
            if old is None:
                n.pop(_IDENTITY, None)
            else:
                n[_IDENTITY] = old
        for n in tree.nodes:
            n.select = n in selected
        tree.nodes.active = active
        if image is not None:
            bpy.data.images.remove(image)
        if path is not None:
            path.unlink(missing_ok=True)
        raise


def restore_baked_output(tree, texture):
    if not tree.is_editable:
        raise BakeInputError('当前节点树不可编辑')
    backup = json.loads(texture[_BACKUP])
    source_nodes = [n for n in tree.nodes if n.get(_IDENTITY) == backup['source']]
    if len(source_nodes) != 1:
        raise BakeInputError('原结果节点已删除或备份身份不唯一，无法恢复')
    source = next((s for s in source_nodes[0].outputs if s.identifier == backup['output']), None)
    if source is None:
        raise BakeInputError('原输出接口已改变，无法恢复')
    pending = []
    for node_id, identifier in backup['targets']:
        nodes = [n for n in tree.nodes if n.get(_IDENTITY) == node_id]
        if len(nodes) != 1:
            continue
        socket = next((s for s in nodes[0].inputs if s.identifier == identifier), None)
        # 只恢复仍由本次烘焙图驱动的输入，不覆盖用户后来改过的接线。
        if socket and any(link.from_node == texture for link in socket.links):
            pending.append(socket)
    try:
        for socket in pending:
            _connect(tree, source, socket)
    except Exception:
        for socket in pending:
            _connect(tree, texture.outputs['Color'], socket)
        raise
    return len(pending)


def _output_items(self, context):
    try:
        _, _, entries = _candidate_entries(context)
        region_count = len(selection.selected_region(context.space_data.edit_tree))
        items = tuple((key, f'{n.name} · {s.name}' if region_count > 1 else s.name,
                       f'{n.name} · {s.identifier}') for key, n, i, s in entries)
        return _ENUMS.setdefault(items, items)
    except BakeInputError:
        return ()


class NODE_OT_bake_replace_output_visn(bpy.types.Operator):
    bl_idname = 'node.bake_replace_output_visn'
    bl_label = '烘焙并替换'
    bl_description = ('单选烘焙该节点；框选时自动找整条链的最终输出，再替换所有下游并坍缩为一张图。'
                      '原链收进折叠备份组，共享分支保留。'
                      '颜色 sRGB，遮罩 Non-Color；撤销恢复节点接线，已写出的文件保留')
    bl_options = {'REGISTER', 'UNDO'}

    output: bpy.props.EnumProperty(name='输出', items=_output_items)
    kind: bpy.props.EnumProperty(name='类型', items=(
        ('COLOR', '颜色 · sRGB', '按 sRGB 保存和读取颜色'),
        ('MASK', '灰度遮罩 · Non-Color', '按原始数值保存，Non-Color 读取')))
    resolution: bpy.props.IntProperty(name='尺寸', default=4096, min=64, max=16384)
    filepath: bpy.props.StringProperty(name='输出路径', subtype='FILE_PATH')
    target_material: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    target_selection: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        try:
            _candidate_entries(context)
            return True
        except BakeInputError as error:
            cls.poll_message_set(str(error))
            return False

    def invoke(self, context, event):
        material, tree, entries = _candidate_entries(context)
        key, node, _, socket = entries[0]
        self.target_material = str(material.session_uid)
        self.target_selection = ','.join(sorted(str(n.as_pointer()) for n in selection.selected_region(tree)))
        self.output = key
        self.kind = 'MASK' if socket.type == 'VALUE' else 'COLOR'
        filename = bpy.path.clean_name(material.name + '_' + node.name)[:100] + '_' + uuid.uuid4().hex[:8] + '.png'
        self.filepath = ('//textures/' + filename if bpy.data.filepath else
                         os.path.join(os.path.expanduser('~'), 'Pictures', 'PondBekkan_Bakes', filename))
        return context.window_manager.invoke_props_dialog(self, width=510)

    def draw(self, context):
        layout = self.layout
        try:
            _, _, entries = _candidate_entries(context)
            selected = next((e for e in entries if e[0] == self.output), entries[0])
            layout.label(text='最终结果：' + selected[1].name)
        except BakeInputError:
            pass
        if len(_output_items(self, context)) > 1:
            layout.prop(self, 'output')
        layout.prop(self, 'kind')
        layout.prop(self, 'resolution', text='尺寸（正方形）')
        layout.label(text='PNG · 16 位')
        layout.prop(self, 'filepath')

    def execute(self, context):
        try:
            material, tree, entries = _candidate_entries(context)
            region = selection.selected_region(tree)
            if self.target_material and (str(material.session_uid) != self.target_material
                    or ','.join(sorted(str(n.as_pointer()) for n in region)) != self.target_selection):
                raise BakeInputError('当前材质或选区已改变，请重新点击烘焙')
            chosen = next((e for e in entries if e[0] == self.output), None)
            if chosen is None:
                raise BakeInputError('所选最终输出已改变，请重新打开烘焙')
            _, node, index, _ = chosen
            texture, count = bake_and_replace(context, material, node, index,
                self.resolution, self.kind, self.filepath,
                collapse_nodes=region if len(region) > 1 else None)
        except Exception as error:
            self.report({'ERROR'}, f'未替换：{error}')
            return {'CANCELLED'}
        if context.area:
            context.area.tag_redraw()
        self.report({'INFO'}, f'已写出 16 位 PNG，替换 {count} 条下游：{texture.image.filepath}')
        return {'FINISHED'}


class NODE_OT_restore_baked_output_visn(bpy.types.Operator):
    bl_idname = 'node.restore_baked_output_visn'
    bl_label = '恢复烘焙前接线'
    bl_description = '恢复所选烘焙节点仍在使用的原下游；保留 PNG 和节点，不覆盖后来手动改过的接线'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        try:
            _, _, node = _selected(context)
            return bool(node.get(_BACKUP))
        except BakeInputError:
            return False

    def execute(self, context):
        try:
            _, tree, node = _selected(context)
            count = restore_baked_output(tree, node)
        except Exception as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f'已恢复 {count} 条原接线')
        return {'FINISHED'}


_CLASSES = (NODE_OT_bake_replace_output_visn, NODE_OT_restore_baked_output_visn)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    _ENUMS.clear()
