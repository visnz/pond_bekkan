"""Shader所选图片处理：确认引用范围后，生成2K/1K或JPG副本并切换引用。"""
from array import array
import json
import re
from pathlib import Path
import tempfile

import bpy
from bpy.props import EnumProperty, StringProperty


def _editor(context):
    from .shader_tools import current_material_tree
    tree = current_material_tree(context)
    material = getattr(context.space_data, 'id', None)
    if tree is None or not material.is_editable:
        raise ValueError('请在可编辑材质的Shader面板中选择图片贴图节点')
    return material, tree


def _group_path(space, material, tree):
    if tree == material.node_tree:
        return []
    trees = [item.node_tree for item in space.path]
    if not trees or trees[0] != material.node_tree or trees[-1] != tree:
        raise ValueError('无法确认当前节点组路径，请退出该组后重新进入')
    path = []
    for parent, child in zip(trees, trees[1:]):
        candidates = [n for n in parent.nodes if n.type == 'GROUP' and n.node_tree == child]
        node = parent.nodes.active if parent.nodes.active in candidates else candidates[0] if len(candidates) == 1 else None
        if node is None:
            raise ValueError('无法确认当前节点组实例，请退出该组后重新进入')
        path.append(node.name)
    return path


def capture(context):
    material, tree = _editor(context)
    nodes = [n for n in tree.nodes if n.select and n.type == 'TEX_IMAGE' and n.image]
    if not nodes:
        raise ValueError('请先选中带有图片的Image Texture节点')
    return {'material': material.session_uid, 'tree': tree.session_uid,
            'path': _group_path(context.space_data, material, tree),
            'nodes': [(n.name, n.image.session_uid) for n in nodes]}


def resolve(target):
    material = next((m for m in bpy.data.materials if m.session_uid == target['material']), None)
    if material is None or not material.is_editable:
        raise ValueError('原材质已移除或不可编辑，请重新发起压缩')
    tree = material.node_tree
    chain = []
    for name in target['path']:
        node = tree.nodes.get(name)
        if node is None or node.type != 'GROUP' or node.node_tree is None:
            raise ValueError('节点组路径已改变，请重新发起压缩')
        chain.append(node)
        tree = node.node_tree
    if tree.session_uid != target['tree']:
        raise ValueError('当前节点组已改变，请重新发起压缩')
    nodes = []
    for name, uid in target['nodes']:
        node = tree.nodes.get(name)
        if node is None or node.type != 'TEX_IMAGE' or node.image is None or node.image.session_uid != uid:
            raise ValueError('所选节点或图片已改变，请重新发起压缩')
        nodes.append(node)
    return material, tree, chain, nodes


def material_references(images):
    """只读节点引用关系；不加载任何未选图片的像素或尺寸。"""
    images = set(images)
    references = {image: set() for image in images}
    cache = {}

    def used(tree, visiting):
        if tree in cache:
            return cache[tree]
        if tree in visiting:
            return set()
        found = set()
        for node in tree.nodes:
            if node.type in {'TEX_IMAGE', 'TEX_ENVIRONMENT'} and node.image in images:
                found.add(node.image)
            elif node.type == 'GROUP' and node.node_tree:
                found.update(used(node.node_tree, visiting | {tree}))
        cache[tree] = found
        return found

    for material in bpy.data.materials:
        if material.node_tree:
            for image in used(material.node_tree, set()):
                references[image].add(material)
    return references


def reference_report(target):
    _material, _tree, _chain, nodes = resolve(target)
    refs = material_references({n.image for n in nodes})
    return [{'uid': image.session_uid, 'name': image.name,
             'materials': [m.name for m in sorted(materials, key=lambda m: (m.name, m.session_uid))],
             'material_uids': sorted(m.session_uid for m in materials)}
            for image, materials in sorted(refs.items(), key=lambda pair: pair[0].name.casefold())]


def _compressed_copy(image, max_size):
    if image.source not in {'FILE', 'GENERATED'} or getattr(image, 'is_multiview', False):
        raise ValueError('仅支持普通、打包或生成的单张图片')
    width, height = map(int, image.size)
    if width <= 0 or height <= 0:
        raise ValueError('无法读取图片尺寸')
    if max(width, height) <= max_size:
        return None
    ratio = max_size / max(width, height)
    size = (max(1, round(width * ratio)), max(1, round(height * ratio)))
    result = image.copy()
    try:
        result.use_fake_user = False
        result.name = f'{image.name} · {max_size // 1024}K'
        if image.source == 'FILE' and image.filepath:
            result.filepath_raw = bpy.path.abspath(image.filepath, library=image.library)
        # Image.copy不会复制未保存的像素；绘制中/生成图必须显式传递缓冲。
        if image.is_dirty or image.source == 'GENERATED':
            pixels = array('f', [0]) * len(image.pixels)
            image.pixels.foreach_get(pixels)
            result.pixels.foreach_set(pixels)
            del pixels
        result.scale(*size)
        result.update()
        result.file_format = 'OPEN_EXR' if image.is_float else 'PNG'
        suffix = '.exr' if image.is_float else '.png'
        filename = re.sub(r'[\\/:*?"<>|]', '_', result.name)
        result.filepath_raw = '//贴图压缩/' + filename + suffix
        result.pack()
        if tuple(result.size) != size or result.packed_file is None:
            raise RuntimeError('缩小后的图片未能成功打包')
        return result
    except Exception:
        bpy.data.images.remove(result)
        raise


def _replace_images(target, scope, make_copy):
    """先完成全部副本，再一次性切换引用；失败恢复引用与复制的节点组。"""
    if scope not in {'SELECTED', 'ALL'}:
        raise ValueError('请选择有效的处理范围')
    material, tree, chain, nodes = resolve(target)
    copies, skipped, group_changes, assigned, remapped = {}, [], [], [], []
    try:
        for image in dict.fromkeys(n.image for n in nodes):
            if scope == 'ALL' and not image.is_editable:
                raise ValueError('链接图片无法修改全部引用，请选择复制后处理：' + image.name)
            if image.source not in {'FILE', 'GENERATED'} or getattr(image, 'is_multiview', False):
                skipped.append(image.name)
                continue
            try:
                result = make_copy(image)
            except Exception as exc:
                raise ValueError(f'{image.name}：{exc}') from exc
            if result is not None:
                copies[image] = result
        if scope == 'ALL':
            # ID重映射保留原像素数据，使Undo可恢复；仅本次选中图片的引用被切换。
            for original, reduced in copies.items():
                original.user_remap(reduced)
                remapped.append((original, reduced))
        elif copies:
            # 共享的内部节点也需隔离当前组实例，单独复制图片本身还不够。
            parent = material.node_tree
            copying = False
            for source_node in chain:
                node = parent.nodes[source_node.name]
                old = node.node_tree
                copying = copying or old.users - int(old.use_fake_user) > 1 or not old.is_editable
                if copying:
                    new = old.copy()
                    new.use_fake_user = False
                    group_changes.append((node, old, new))
                    node.node_tree = new
                parent = node.node_tree
            tree = parent
            for name, _uid in target['nodes']:
                node = tree.nodes[name]
                if node.image in copies:
                    assigned.append((node, node.image))
                    node.image = copies[node.image]
        return {'images': len(copies), 'nodes': len(assigned), 'skipped': skipped,
                'material': material, 'tree': tree, 'localized': bool(group_changes)}
    except Exception:
        for original, reduced in reversed(remapped):
            reduced.user_remap(original)
        for node, original in reversed(assigned):
            node.image = original
        for node, old, new in reversed(group_changes):
            node.node_tree = old
            bpy.data.node_groups.remove(new)
        for image in copies.values():
            bpy.data.images.remove(image)
        raise


def compress(target, max_size, scope):
    if max_size not in {1024, 2048}:
        raise ValueError('请选择2K/1K')
    return _replace_images(target, scope, lambda image: _compressed_copy(image, max_size))


def _jpeg_copy(image):
    if min(image.size) <= 0:
        raise ValueError('无法读取图片尺寸')
    if image.file_format == 'JPEG':
        return None
    working, result = image.copy(), None
    try:
        if image.source == 'FILE' and image.filepath:
            working.filepath_raw = bpy.path.abspath(image.filepath, library=image.library)
        working.alpha_mode = 'NONE'
        pixels = array('f', [0]) * len(image.pixels)
        image.pixels.foreach_get(pixels)
        components = len(pixels) // (image.size[0] * image.size[1])
        if components == 4:
            pixels[3::4] = array('f', [1]) * (len(pixels) // 4)
        working.pixels.foreach_set(pixels)
        del pixels
        # 先取得缓冲再指定格式，否则尚未分配缓冲的生成图可能仍以PNG编码。
        _ = working.pixels[0]
        working.file_format = 'JPEG'
        filename = re.sub(r'[\\/:*?"<>|]', '_', image.name + ' · JPG') + '.jpg'
        with tempfile.TemporaryDirectory(prefix='bekkan-jpeg-', dir=bpy.app.tempdir or None) as directory:
            path = Path(directory) / filename
            working.save(filepath=str(path), quality=95)
            with path.open('rb') as stream:
                if stream.read(3) != b'\xff\xd8\xff':
                    raise RuntimeError('Blender未能编码JPEG图片')
            # 重新读取真实JPEG，立即去除原RGBA/浮点缓冲；不仅修改文件格式标签。
            result = bpy.data.images.load(str(path), check_existing=False)
            result.name = image.name + ' · JPG'
            result.colorspace_settings.name = image.colorspace_settings.name
            result.alpha_mode = 'NONE'
            result.use_fake_user = False
            result.pack()
            result.filepath_raw = '//贴图转换/' + filename
        return result
    except Exception:
        if result:
            bpy.data.images.remove(result)
        raise
    finally:
        bpy.data.images.remove(working)


def convert_to_jpeg(target, scope):
    return _replace_images(target, scope, _jpeg_copy)


class NODE_OT_downscale_selected_images_visn(bpy.types.Operator):
    bl_idname = 'node.downscale_selected_images_visn'
    bl_label = '贴图强制压缩'
    bl_description = ('等比缩小当前选中的图片贴图节点，先确认材质引用数量与处理范围；'
                      '缩小的图片打包进工程，不覆盖磁盘原图，小图不放大')
    bl_options = {'REGISTER', 'UNDO'}

    size: EnumProperty(name='长边上限', items=[('2048', '2K', '2048像素'), ('1024', '1K', '1024像素')], default='2048')
    operation: EnumProperty(items=[('SCALE', '缩小尺寸', ''), ('JPEG', '转JPG', '')],
                            default='SCALE', options={'HIDDEN', 'SKIP_SAVE'})
    scope: EnumProperty(name='处理范围', items=[
        ('ALL', '处理这些图片的全部引用', '所有使用本次所选图片的引用一起使用处理后的图片，其他图片不变'),
        ('SELECTED', '只处理所选节点（复制一份）', '共享节点组也会隔离当前实例，其他材质继续使用原图')], default='ALL')
    targets: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    references: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.operation == 'JPEG':
            return ('将所选图片转换为质量95的8位JPG并打包，不改分辨率、不覆盖磁盘原图；'
                    'JPEG不支持透明且有损，法线/遮罩等数据图慎用；先确认引用范围')
        return cls.bl_description

    @classmethod
    def poll(cls, context):
        try:
            _material, tree = _editor(context)
            if any(n.select and n.type == 'TEX_IMAGE' and n.image for n in tree.nodes):
                return True
        except ValueError:
            pass
        cls.poll_message_set('请在Shader面板选中带图片的Image Texture节点')
        return False

    def invoke(self, context, event):
        try:
            target = capture(context)
            self.targets = json.dumps(target)
            self.references = json.dumps(reference_report(target), ensure_ascii=False)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.scope = 'ALL'
        return context.window_manager.invoke_props_dialog(self, width=510,
            title='选中图片转JPG' if self.operation == 'JPEG' else '贴图强制压缩')

    def draw(self, context):
        data = json.loads(self.references or '[]')
        layout = self.layout
        materials = {uid for item in data for uid in item['material_uids']}
        heading = '转为JPG' if self.operation == 'JPEG' else f'压缩至{int(self.size) // 1024}K'
        layout.label(text=f'{heading}：{len(data)}张图片，共被{len(materials)}个材质引用', icon='ERROR')
        if self.operation == 'JPEG':
            layout.label(text='JPG为8位有损格式，会丢失透明通道；法线/遮罩等数据图慎用', icon='ERROR')
            layout.label(text='保持原尺寸，质量95；结果打包进工程，不覆盖磁盘原图')
        for item in data[:10]:
            row = layout.row()
            row.label(text=item['name'], icon='IMAGE_DATA')
            count = row.row()
            count.alignment = 'RIGHT'
            count.label(text=f'被 {len(item["materials"])} 个材质引用')
        if len(data) > 10:
            layout.label(text=f'另有 {len(data) - 10} 张图片')
        layout.prop(self, 'scope', expand=True)

    def execute(self, context):
        try:
            target = json.loads(self.targets) if self.targets else capture(context)
            if self.references:
                references = json.dumps(reference_report(target), ensure_ascii=False)
                if references != self.references:
                    self.references = references
                    self.report({'WARNING'}, '引用关系已变化，请重新确认')
                    return context.window_manager.invoke_props_dialog(self, width=510,
                        title='选中图片转JPG' if self.operation == 'JPEG' else '贴图强制压缩')
            result = (convert_to_jpeg(target, self.scope) if self.operation == 'JPEG'
                      else compress(target, int(self.size), self.scope))
        except (ValueError, RuntimeError, ReferenceError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        if result['localized']:
            space = context.space_data
            space.path.clear()
            space.path.start(result['material'].node_tree)
            parent = result['material'].node_tree
            for name in target['path']:
                node = parent.nodes[name]
                space.path.append(node.node_tree, node=node)
                parent = node.node_tree
        from .texture_resolution import annotate_all
        marking_error = ''
        try:
            annotate_all()
        except (RuntimeError, ValueError, ReferenceError) as exc:
            marking_error = f'；图片处理已完成，尺寸标色未完成：{exc}'
        context.area.tag_redraw()
        size = f'{int(self.size) // 1024}K'
        tail = f'；跳过 {len(result["skipped"])} 张不支持的图片' if result['skipped'] else ''
        message = (f'已转换 {result["images"]} 张图片为JPG' if self.operation == 'JPEG' else
                   f'已压缩 {result["images"]} 张图片到 {size}' if result['images'] else f'所选图片无需缩小到 {size}')
        self.report({'WARNING'} if result['skipped'] or marking_error else {'INFO'},
                    message + tail + marking_error)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(NODE_OT_downscale_selected_images_visn)


def unregister():
    bpy.utils.unregister_class(NODE_OT_downscale_selected_images_visn)
