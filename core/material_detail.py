"""材质根层的中性贴图细化；节点由交接运行库创建，注册/上下文/依赖保护由此适配。"""
import json
from pathlib import Path
import uuid

import bpy

from .material_detail_lib import color, channels
from . import material_detail_normal_asset as normal_asset
from . import material_detail_registered as registered
from . import material_detail_layout as detail_layout
from .material_detail_normal_input import decoder as normal_decoder
from .shader_tools import current_material_tree
from .material_detail_assets import catalog as asset_catalog, IMAGE_EXTENSIONS

CHANNELS = (
    ('COLOR', 'Base Color 颜色', ''), ('ROUGHNESS', 'Roughness 粗糙度', ''), ('METALLIC', 'Metallic 金属度', ''),
    ('SPECULAR', 'Specular 高光', ''), ('NORMAL', 'Normal 法线', ''),
)
_SOCKETS = {'COLOR': 'Base Color', 'ROUGHNESS': 'Roughness', 'METALLIC': 'Metallic',
            'SPECULAR': 'Specular IOR Level'}
LIBRARIES = {'COLOR': color, 'DATA': channels}


class MaterialDetailImageVisn(bpy.types.PropertyGroup):
    image: bpy.props.PointerProperty(type=bpy.types.Image)


class MaterialDetailAssetVisn(bpy.types.PropertyGroup):
    path: bpy.props.StringProperty()
    registered_info: bpy.props.StringProperty()
    detail_asset_json: bpy.props.StringProperty(
        description='供 Agent 读取的逐图 JSON；旧版资产为空',
        get=lambda entry: json.loads(entry.registered_info)['record'] if entry.registered_info else '')
    preview_path: bpy.props.StringProperty()


def browser_library(context):
    """读取当前屏幕中的 Asset Browser；同屏多个浏览器时使用面积最大的一个。"""
    screen = getattr(context, 'screen', None)
    browsers = [area for area in screen.areas if area.type == 'FILE_BROWSER'
                and area.ui_type == 'ASSETS' and area.spaces.active.params] if screen else []
    if not browsers:
        return 'ALL'
    area = max(browsers, key=lambda area: area.width * area.height)
    return area.spaces.active.params.asset_library_reference


def scan_assets(settings, context=None, library_reference=None):
    context = context or bpy.context
    reference = library_reference if library_reference is not None else browser_library(context)
    settings.asset_files.clear()
    settings.asset_json_files = '[]'
    settings.library_error = ''
    settings.asset_scan_done = True
    settings.scanned_library = reference
    if settings.asset_library_mode == 'FOLLOW':
        errors = []
        seen = set()
        libraries = context.preferences.filepaths.asset_libraries
        selected = libraries if reference == 'ALL' else (libraries.get(reference),)
        for lib in selected:
            if not lib or not getattr(lib, 'enabled', True) or not lib.path:
                continue
            try:
                for info in registered.entries(lib, image_prefix(settings)):
                    # 远程与本地可能存有同一张图，组名、路径和缩略图都可能不同。
                    identity = info.get('digest', '').casefold() or info['path']
                    if identity in seen:
                        continue
                    thumb = registered.preview(info, lib)
                    seen.add(identity)
                    entry = settings.asset_files.add()
                    entry.name, entry.path = info['label'], info['path']
                    entry.registered_info = json.dumps(info, ensure_ascii=False)
                    entry.preview_path = thumb
            except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
                errors.append(f'{lib.name}: {error}')
        settings.library_error = '；'.join(errors)
        if settings.asset_path not in {entry.path for entry in settings.asset_files}:
            settings.asset_path = ''
        return
    if not settings.library_root:
        settings.asset_path = ''
        return
    try:
        result = asset_catalog(bpy.path.abspath(settings.library_root), image_prefix(settings))
        for item in result['images']:
            entry = settings.asset_files.add()
            entry.name, entry.path = item['relative_path'], item['path']
        settings.asset_json_files = json.dumps(result['json_files'], ensure_ascii=False)
        if settings.asset_path not in {item.path for item in settings.asset_files}:
            settings.asset_path = ''
    except (ValueError, OSError) as error:
        settings.library_error = str(error)


def _library_changed(settings, context):
    # 继续兼容给 library_root 赋值的脚本。磁盘里已有目录不会激活手动模式。
    mode = 'DIRECTORY' if settings.library_root else 'FOLLOW'
    if settings.asset_library_mode != mode:
        settings.asset_library_mode = mode
    else:
        scan_assets(settings, context)


def _library_mode_changed(settings, context):
    scan_assets(settings, context)


def image_prefix(settings):
    return settings.image_prefix if settings.use_image_prefix else ''


def image_visible(settings, name):
    return name.casefold().startswith(image_prefix(settings).casefold())


def current_candidate(settings):
    candidate = settings.image_a
    return candidate if candidate and not settings.borrow_a and image_visible(settings, candidate.name) else None


def _filter_changed(settings, context):
    scan_assets(settings, context)
    if settings.image_a and not image_visible(settings, settings.image_a.name):
        settings.image_a, settings.borrow_a = None, True
    if getattr(context, 'area', None):
        context.area.tag_redraw()


def _source_changed(settings, context):
    if settings.image_source == 'ASSET':
        scan_assets(settings, context)


class MaterialDetailSettingsVisn(bpy.types.PropertyGroup):
    channel: bpy.props.EnumProperty(name='通道', items=CHANNELS, default='COLOR',
        description='新增层接入此通道；每次一层，强度和模式在节点中调节')
    # 保留旧文件字段以便读取；当前操作只按实际单选 BSDF 和原信号解析，不再使用这些覆盖项。
    target_node: bpy.props.StringProperty(options={'HIDDEN'})
    target_uuid: bpy.props.StringProperty(options={'HIDDEN'})
    remembered_target: bpy.props.StringProperty(options={'HIDDEN'})
    normal_node: bpy.props.StringProperty(options={'HIDDEN'})
    count: bpy.props.IntProperty(default=1, min=1, max=2, options={'HIDDEN'})
    image_a: bpy.props.PointerProperty(name='图片 1', type=bpy.types.Image)
    image_b: bpy.props.PointerProperty(name='图片 2', type=bpy.types.Image)
    borrow_a: bpy.props.BoolProperty(name='借用原通道图占位', default=True)
    borrow_b: bpy.props.BoolProperty(name='借用原通道图占位', default=True)
    uv_a: bpy.props.StringProperty(options={'HIDDEN'})
    uv_b: bpy.props.StringProperty(options={'HIDDEN'})
    allow_shared: bpy.props.BoolProperty(default=True, options={'HIDDEN'})
    gallery: bpy.props.CollectionProperty(type=MaterialDetailImageVisn)
    gallery_active: bpy.props.IntProperty(default=0, min=0)
    image_source: bpy.props.EnumProperty(name='来源', items=[
        ('CURRENT', '当前文件', '浏览当前文件图片；默认借原图，无原图时保留原值并创建空图片槽'),
        ('ASSET', '资产库', '浏览资产目录，添加时才载入选中的图片；JSON分析由Shader Agent负责')], update=_source_changed)
    asset_library_mode: bpy.props.EnumProperty(name='读取来源', items=[
        ('FOLLOW', '跟随资产浏览器', '使用同屏 Asset Browser 当前选中的已注册库'),
        ('DIRECTORY', '自选图片目录', '读取指定文件夹里的独立图片和 JSON')],
        default='FOLLOW', update=_library_mode_changed)
    scanned_library: bpy.props.StringProperty(options={'SKIP_SAVE', 'HIDDEN'})
    library_root: bpy.props.StringProperty(name='资产目录', subtype='DIR_PATH',
        options={'PATH_SUPPORTS_BLEND_RELATIVE'}, update=_library_changed,
        description='包含图片和JSON的目录。只建立文件索引，不导入图片或修改JSON')
    asset_scan_done: bpy.props.BoolProperty(options={'SKIP_SAVE', 'HIDDEN'})
    asset_files: bpy.props.CollectionProperty(type=MaterialDetailAssetVisn, options={'HIDDEN'})
    asset_path: bpy.props.StringProperty(options={'HIDDEN'})
    asset_json_files: bpy.props.StringProperty(default='[]', options={'HIDDEN'})
    library_error: bpy.props.StringProperty(options={'HIDDEN'})
    normal_asset_file: bpy.props.StringProperty(name='法线节点库', subtype='FILE_PATH',
        options={'PATH_SUPPORTS_BLEND_RELATIVE'},
        description='可留空：优先复用当前文件的法线叠加组，再从已注册资产库追加；也可指定资产库blend文件')
    normal_decode: bpy.props.EnumProperty(name='法线图类型', default='AUTO', items=[
        ('AUTO','自动识别','灰度图使用Bump，典型紫色切线法线图使用Normal Map'),
        ('BUMP','高度图 · Bump','将图片颜色接入Bump Height'),
        ('NORMAL_MAP','法线图 · Normal Map','将图片颜色接入切线Normal Map')])
    use_image_prefix: bpy.props.BoolProperty(name='按名称前缀筛选', default=True, update=_filter_changed,
        description='只浏览匹配前缀的图片，先筛选再读取缩略图；不改已添加的节点，原图占位仍可使用')
    image_prefix: bpy.props.StringProperty(name='前缀', default='00_detail_', update=_filter_changed,
        description='当前文件按图片名称筛选，资产库按文件名筛选，不区分大小写；清空可显示全部')


def root_material(context):
    tree = current_material_tree(context)
    material = getattr(context.space_data, 'id', None)
    return material if tree and material.node_tree == tree else None


def material_users(material):
    return [obj for obj in bpy.data.objects if any(slot.material == material for slot in obj.material_slots)]


def shared(material, objects=None):
    objects = material_users(material) if objects is None else objects
    return material.users - int(material.use_fake_user) > 1 or len(objects) > 1


def _upstream(socket):
    pending = [link.from_node for link in socket.links]
    visited = set()
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        if node.type != 'GROUP':
            pending.extend(link.from_node for inp in node.inputs for link in inp.links)
    return visited


def _original_nodes(socket):
    """跳过已有细化Mix的候选B，沿A追溯真正的原通道图。"""
    pending = [link.from_node for link in socket.links]
    visited = set()
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        yield node
        if node.type == 'GROUP':
            if node.inputs.get('法线 A') and node.inputs.get('法线 B'):
                pending.extend(link.from_node for link in node.inputs['法线 A'].links)
            continue
        inputs = [node.inputs[1]] if node.type == 'MIX_RGB' and any(
            node.get(library.OWNER) for library in LIBRARIES.values()) else node.inputs
        pending.extend(link.from_node for inp in inputs for link in inp.links)


def original_images(socket):
    images = []
    for node in _original_nodes(socket):
        if node.type == 'TEX_IMAGE' and node.image and node.image not in images:
            images.append(node.image)
    return images


def shader_target(material, settings=None):
    tree = material.node_tree
    settings = material.material_detail_visn
    shaders = [node for node in tree.nodes if node.type.startswith('BSDF_') and not node.mute]
    if not shaders:
        raise ValueError('当前没有未 Mute 的 BSDF，请先启用一个 BSDF')
    if len(shaders) == 1:
        return shaders[0]
    # 只数选中的未Mute BSDF；其他节点或静音BSDF一起选中不会造成目标歧义。
    selected = [node for node in shaders if node.select]
    if len(selected) == 1:
        return selected[0]
    if len(selected) > 1:
        raise ValueError('选中了多个 BSDF，请只选中一个以确定目标')
    remembered = [node for node in shaders if settings.target_uuid
                  and node.get('_visn_detail_target_uuid') == settings.target_uuid]
    if len(remembered) == 1:
        return remembered[0]
    if len(remembered) > 1:
        named = [node for node in remembered if node.name == settings.remembered_target]
        if len(named) == 1:
            return named[0]
    raise ValueError('当前有多个未 Mute 的 BSDF，请先选中一个；添加成功后会记住目标')


def _remember_target(material, node):
    token = node.get('_visn_detail_target_uuid')
    if not isinstance(token, str) or not token or sum(other.get('_visn_detail_target_uuid') == token for other in material.node_tree.nodes) != 1:
        token = uuid.uuid4().hex
        node['_visn_detail_target_uuid'] = token
    settings = material.material_detail_visn
    settings.target_uuid, settings.remembered_target = token, node.name


def endpoint(material, settings):
    shader = shader_target(material, settings)
    if settings.channel != 'NORMAL':
        socket = shader.inputs.get(_SOCKETS[settings.channel])
        if socket is None and settings.channel == 'COLOR':
            socket = shader.inputs.get('Color')
        if socket is None:
            raise ValueError('选中的 BSDF 没有此通道输入')
        return socket
    normal_input = shader.inputs.get('Normal')
    if normal_input is None:
        raise ValueError('目标 BSDF 没有 Normal 输入')
    if not normal_input.is_linked:
        return normal_input
    if (normal_input.links[0].from_socket.type != 'VECTOR'
            or not any(node.type in {'NORMAL_MAP', 'BUMP'} for node in _original_nodes(normal_input))):
        raise ValueError('目标 BSDF 的 Normal 需要先接入 Normal Map 或 Bump')
    return normal_input


def _normal_images(socket):
    # 只借用经过Normal Map解码的原图；Bump的Height图不能当作切线法线图解码。
    images = []
    for node in _original_nodes(socket):
        if node.type == 'NORMAL_MAP':
            for image in original_images(node.inputs['Color']):
                if image not in images:
                    images.append(image)
    return images


def operations(material):
    result = []
    if not material or not material.node_tree:
        return result
    for kind, library in LIBRARIES.items():
        seen = set()
        for node in material.node_tree.nodes:
            owner = node.get(library.OWNER)
            if not isinstance(owner, str) or not owner or owner in seen:
                continue
            seen.add(owner)
            frames = [n for n in material.node_tree.nodes
                      if n.get(library.OWNER) == owner and n.get(library.MANIFEST)]
            try:
                if len(frames) != 1:
                    raise ValueError('操作记录缺失或重复')
                manifest = json.loads(frames[0][library.MANIFEST])
                if not isinstance(manifest, dict):
                    raise ValueError('操作记录格式异常')
                if manifest.get('version') != 1:
                    raise ValueError('不支持此记录版本')
                targets = [manifest['target']] if kind == 'COLOR' else [entry['target'] for entry in manifest['channels']]
                if any(not isinstance(ref, dict) or not isinstance(ref.get('node'), str)
                       or not isinstance(ref.get('socket'), str) for ref in targets):
                    raise ValueError('原输入记录异常')
                label = '颜色' if kind == 'COLOR' else ' / '.join(entry['channel'] for entry in manifest['channels'])
                result.append({'kind': kind, 'id': owner, 'label': label,
                               'manifest': manifest, 'targets': targets, 'error': None})
            except (TypeError, ValueError, KeyError) as error:
                result.append({'kind': kind, 'id': owner, 'label': '记录异常',
                               'targets': [], 'error': str(error)})
    return result


def _existing(material, socket):
    candidates = operations(material)
    # 先认当前实际输入；手调过的旧层记录可能仍指向BSDF，不能抢占新层。
    for operation in candidates:
        library = LIBRARIES[operation['kind']]
        if any(link.from_node.get(library.OWNER) == operation['id'] for link in socket.links):
            if operation['error']:
                raise ValueError(operation['error'])
            return operation
    for operation in candidates:
        if any(ref['node'] == socket.node.name and ref['socket'] == socket.identifier
               for ref in operation['targets']):
            return operation
    return None


def _default_uv(material, socket=None, required=True):
    # 优先继承原通道明确使用的 UV；否则自动使用使用者共有的渲染 UV 名称。
    meshes = [obj.data for obj in material_users(material) if obj.type == 'MESH']
    explicit = {node.uv_map for node in _original_nodes(socket) if node.type == 'UVMAP' and node.uv_map} if socket else set()
    if len(explicit) == 1:
        return explicit.pop()
    if len(explicit) > 1:
        if required:
            raise ValueError('原通道混用了多个 UV，无法自动确定细化 UV')
        return 'UVMap'
    if meshes:
        common = set.intersection(*(set(mesh.uv_layers.keys()) for mesh in meshes))
        if not common:
            if required:
                raise ValueError('法线解码需要材质使用者共有的 UV，请先整理模型 UV')
            return 'UVMap'
        render_uv = next((uv.name for uv in meshes[0].uv_layers if uv.active_render), None)
        return render_uv if render_uv in common else sorted(common)[0]
    return 'UVMap'


def _node_rect(node):
    return detail_layout.rect(node)


def _origin(tree, socket, shader, vector_normal=False):
    return detail_layout.plan(tree, socket, shader, vector_normal)['origin']


def request(material, operation_id=None, image=None, image_path=None, channel=None):
    settings = material.material_detail_visn
    if isinstance(image, str):
        name = image
        image = bpy.data.images.get(name)
        if image is None:
            raise ValueError('图片不存在：' + name)
    channel_name = channel or settings.channel
    if channel_name not in {key for key, label, description in CHANNELS}:
        raise ValueError('不支持此材质通道')
    from types import SimpleNamespace
    socket = endpoint(material, SimpleNamespace(channel=channel_name))
    if operation_id:
        existing = next((op for op in operations(material) if op['id'] == operation_id), None)
        if existing:
            if existing['error']:
                raise ValueError(existing['error'])
            config = existing['manifest']['config']
            targets = [config] if existing['kind'] == 'COLOR' else config['channels']
            legacy_normal = channel_name == 'NORMAL' and any(
                item['target_socket'] == 'Color' and item['target_node'] in {
                    node.name for node in _original_nodes(socket) if node.type == 'NORMAL_MAP'} for item in targets)
            if not legacy_normal and not any(item['target_node'] == socket.node.name and item['target_socket'] == socket.identifier for item in targets):
                raise ValueError('此操作ID属于其他输入')
            return existing['kind'], config, socket
    kind = 'COLOR' if channel_name == 'COLOR' else 'DATA'
    operation_id = operation_id or 'visn-' + kind.lower() + '-' + uuid.uuid4().hex
    # 当前材质就是编辑目标：沿用 Blender 的原生共享数据行为，不另设确认门槛。
    config = {'operation_id': operation_id, 'allow_shared': True}
    channel = {'channel': 'Normal' if channel_name == 'NORMAL' else _SOCKETS[channel_name],
               'label': dict((key, label) for key, label, _ in CHANNELS)[channel_name],
               'target_node': socket.node.name, 'target_socket': socket.identifier,
               'origin': _origin(material.node_tree, socket, shader_target(material), channel_name == 'NORMAL'), 'layers': []}
    images = _normal_images(socket) if channel_name == 'NORMAL' else original_images(socket)
    candidate, path = image, image_path
    if candidate is None and path is None:
        if settings.image_source == 'ASSET':
            path = settings.asset_path
            if not path or not image_visible(settings, Path(path).name):
                raise ValueError(settings.library_error or '请先选择资产图片')
        else:
            candidate = current_candidate(settings)
    borrow = candidate is None and not path
    if borrow:
        if len(images) > 1:
            raise ValueError('原通道没有唯一可借用的图片，请手动选择候选图')
        candidate = images[0] if images else None
    base_normal = channel_name == 'NORMAL' and not socket.is_linked
    if base_normal and candidate is None and not path:
        raise ValueError('请先选择灰度高度图或切线法线图，作为基础 Normal 输入')
    entry = next((e for e in settings.asset_files if e.registered_info and e.path == str(path)), None) if path else None
    if path and not entry:
        path = Path(bpy.path.abspath(str(path))).resolve()
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
            raise ValueError('资产图片不存在或格式不支持')
    elif candidate is not None and not isinstance(candidate, bpy.types.Image):
        raise ValueError('请选择有效图片')
    layer = {'uv_map': _default_uv(material, socket, required=channel_name == 'NORMAL'), 'coordinates':'TEXCOORD_UV',
             'label': channel['label'] + (' · 原图占位' if borrow and candidate else ' · 待调'),
             'scale': [1, 1, 1], 'rotation': [0, 0, 0]}
    if path:
        layer['image_path'] = str(path)
    elif candidate:
        layer['image_name'] = candidate.name
    else:
        # 无原贴图时仍建立完整细化层，图片槽留空，原信号由 Value/RGB 保留。
        layer['empty_image'] = True
    if channel_name == 'NORMAL':
        layer['normal_decoder'] = normal_decoder(candidate, settings.normal_decode)
    if kind == 'COLOR':
        layer.update(blend_type='MIX', factor=0.0)
    channel['layers'].append(layer)
    if kind == 'COLOR':
        config.update({key: channel[key] for key in ('target_node', 'target_socket', 'origin', 'layers')})
    else:
        config.update(channels=[channel], skip_without_image=True, allow_untextured=True)
        if channel_name == 'NORMAL':
            channel['data_type'] = 'VECTOR'
            if base_normal:
                channel['normal_base'] = True
            else:
                asset = normal_asset.resolve(settings)
                channel['normal_group'] = asset['group']
                config['normal_asset'] = asset
    return kind, config, socket


def _action_curves(action):
    if action:
        for layer in getattr(action, 'layers', ()):
            for strip in layer.strips:
                for bag in getattr(strip, 'channelbags', ()):
                    yield from bag.fcurves
        yield from getattr(action, 'fcurves', ())


def _animation_curves(owner):
    animation = getattr(owner, 'animation_data', None)
    if not animation:
        return
    yield from animation.drivers
    yield from _action_curves(animation.action)
    pending = [strip for track in animation.nla_tracks for strip in track.strips]
    while pending:
        strip = pending.pop()
        yield from _action_curves(getattr(strip, 'action', None))
        pending.extend(getattr(strip, 'strips', ()))


def _path_matches(path, prefixes):
    return any(path == prefix or path.startswith(prefix + '.') or path.startswith(prefix + '[')
               for prefix in prefixes)


def _ids_with_trees():
    seen = set()
    for prop in bpy.data.bl_rna.properties:
        if prop.type != 'COLLECTION':
            continue
        for block in getattr(bpy.data, prop.identifier):
            for owner in (block, getattr(block, 'node_tree', None)):
                if isinstance(owner, bpy.types.ID) and owner.as_pointer() not in seen:
                    seen.add(owner.as_pointer())
                    yield owner


def protect_removal(material, kind, operation_id):
    tree = material.node_tree
    library = LIBRARIES[kind]
    paths = [node.path_from_id() for node in tree.nodes if node.get(library.OWNER) == operation_id]
    for owner, prefixes in ((tree, paths), (material, ['node_tree.' + path for path in paths])):
        if any(_path_matches(curve.data_path, prefixes) for curve in _animation_curves(owner)):
            raise ValueError('这些细化节点有动画或驱动依赖，请先人工处理依赖再移除')
    for owner in _ids_with_trees():
        animation = getattr(owner, 'animation_data', None)
        for curve in animation.drivers if animation else ():
            for variable in curve.driver.variables:
                for target in variable.targets:
                    data = getattr(target, 'id', None)
                    prefixes = paths if data == tree else ['node_tree.' + path for path in paths] if data == material else []
                    if _path_matches(getattr(target, 'data_path', ''), prefixes):
                        raise ValueError(f'{owner.name} 的驱动引用这些节点，请先人工处理依赖')


def plan(material, operation_id=None, image=None, image_path=None, channel=None):
    kind, config, socket = request(material, operation_id, image, image_path, channel)
    # 包括 NLA；不把有动画/驱动的未连接输入冻结成当前帧 Value/RGB。
    if not socket.is_linked:
        path = socket.path_from_id('default_value')
        if any(curve.data_path.startswith(path) for curve in _animation_curves(material.node_tree)):
            raise ValueError('原输入常数有动画或驱动，请使用明确的已连接信号作为起点')
    library = LIBRARIES[kind]
    vector_normal = kind == 'DATA' and any(item.get('normal_group') for item in config['channels'])
    needs_group_load = bool(config.get('normal_asset', {}).get('path'))
    layers = config['layers'] if kind == 'COLOR' else [layer for item in config['channels'] for layer in item['layers']]
    needs_image_load = any(layer.get('image_path') for layer in layers)
    needs_colorspace = any(bpy.data.images.get(layer.get('image_name', '')) is not None
        and bpy.data.images[layer['image_name']].colorspace_settings.name != 'Non-Color' for layer in layers)
    # 已有ID重试只检查结构，不重新改写用户后来调整过的图片。
    existing = any(op['id'] == config['operation_id'] for op in operations(material))
    deferred = not existing and (needs_group_load or needs_image_load or needs_colorspace)
    if deferred:
        # 文件像素/色彩解释在真正添加前载入并由运行库再次完整校验；计划阶段不建Image。
        return kind, config, {'status': 'planned', 'material': material.name,
            'requires_image_load': bool(needs_image_load), 'requires_group_load': needs_group_load,
            'requires_colorspace_change': needs_colorspace,
            'operation_id': config['operation_id'], 'new_node_count': 6 + int(vector_normal)
                + int(not socket.is_linked and not any(c.get('normal_base') for c in config.get('channels',[]))),
            'target': color._socket_ref(socket, False)}
    result = library.plan_layers(material, config) if kind == 'COLOR' else library.plan_channel_staging(material, config)
    if result['status'] == 'planned':
        layers = len(config['layers']) if kind == 'COLOR' else sum(entry['layer_count'] for entry in result['channels'])
        result['new_node_count'] += layers  # 每层额外的统一 XYZ 缩放 Value。
        result['new_node_count'] += int(not socket.is_linked and not any(
            c.get('normal_base') for c in config.get('channels',[])))  # 原数值/颜色独立控制。
    return kind, config, result


def _manifest_frame(material, record):
    library = LIBRARIES[record['kind']]
    frames = [node for node in material.node_tree.nodes
              if node.get(library.OWNER) == record['id'] and node.get(library.MANIFEST)]
    if len(frames) != 1:
        raise ValueError('细化层记录缺失或重复')
    return frames[0]


def _write_record(material, record):
    library = LIBRARIES[record['kind']]
    # 常数起点重定向到下一层时，其隐藏默认值也保留原值，便于逐层恢复与核验。
    for entry in _entries(record):
        if entry['source'] is None:
            channels._set_default(color._find_socket(material.node_tree, entry['target'], False), entry['default'])
    record['manifest']['links'] = (library._owned_links(material.node_tree, record['id'])
                                    if record['kind'] == 'COLOR' else library._links(material.node_tree, record['id']))
    _manifest_frame(material, record)[library.MANIFEST] = json.dumps(record['manifest'], ensure_ascii=False, sort_keys=True)


def _entries(record):
    return [record['manifest']] if record['kind'] == 'COLOR' else record['manifest']['channels']


def _load_asset(path, as_data):
    resolved = Path(bpy.path.abspath(str(path))).resolve()
    for image in bpy.data.images:
        if image.source == 'FILE' and image.filepath:
            if Path(bpy.path.abspath(image.filepath, library=image.library)).resolve() == resolved:
                if min(image.size) <= 0:
                    raise ValueError('资产图片没有可读取像素')
                return image, False
    image = bpy.data.images.load(str(resolved), check_existing=False)
    try:
        if image.source != 'FILE':
            raise ValueError('此资产不是普通单张图片')
        if min(image.size) <= 0:
            raise ValueError('资产图片没有可读取像素')
        if as_data:
            image.colorspace_settings.name = 'Non-Color'
        return image, True
    except Exception:
        bpy.data.images.remove(image)
        raise


def _add_scale_controls(material, kind, operation_id):
    library = LIBRARIES[kind]
    tree = material.node_tree
    owned = [node for node in tree.nodes if node.get(library.OWNER) == operation_id]
    frame = next(node for node in owned if node.get(library.MANIFEST))
    previous = frame[library.MANIFEST]
    created = []
    try:
        for mapping in [node for node in owned if node.type == 'MAPPING']:
            scale = mapping.inputs['Scale'].default_value
            if not all(abs(value - scale[0]) < 1e-7 for value in scale):
                raise ValueError('自动创建的 Mapping 需要等比缩放')
            value = tree.nodes.new('ShaderNodeValue')
            created.append(value)
            value[library.OWNER] = operation_id
            value[library.ROLE] = mapping[library.ROLE].removesuffix('_mapping') + '_scale'
            value.name = 'Detail / ' + value[library.ROLE]
            value.label = '统一缩放 XYZ'
            value.parent = mapping.parent
            value.location = (mapping.location.x - 190, mapping.location.y - 360)
            value.width = 160
            value.outputs[0].default_value = scale[0]
            tree.links.new(value.outputs[0], mapping.inputs['Scale'])
        manifest = json.loads(previous)
        entries = [manifest] if kind == 'COLOR' else manifest['channels']
        for index, entry in enumerate(entries):
            if entry['source'] is not None:
                continue
            if kind == 'DATA' and manifest['config']['channels'][entry['index']].get('normal_base'):
                continue
            role = 'layer_0_mix' if kind == 'COLOR' else f'channel_{entry["index"]}_layer_0_mix'
            mix = next(node for node in owned if node.get(library.ROLE) == role)
            default = entry['default']
            node = tree.nodes.new('ShaderNodeValue' if isinstance(default, (int, float)) else 'ShaderNodeRGB')
            created.append(node)
            node[library.OWNER], node[library.ROLE] = operation_id, f'original_{index}'
            node.name, node.label = 'Detail / ' + node[library.ROLE], '原始数值' if node.type == 'VALUE' else '原始颜色'
            node.parent = mix.parent
            node.location, node.width = (mix.location.x - 300, mix.location.y + 100), 190
            node.outputs[0].default_value = default
            tree.links.new(node.outputs[0], mix.inputs[1])
        nodes = [node for node in tree.nodes if node.get(library.OWNER) == operation_id]
        manifest['roles'] = {node[library.ROLE]: node.bl_idname for node in nodes}
        manifest['links'] = (library._owned_links(tree, operation_id) if kind == 'COLOR'
                             else library._links(tree, operation_id))
        frame[library.MANIFEST] = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        result = verify(material, kind, operation_id)
        if not result['valid']:
            raise ValueError('新增缩放控制未通过结构检查')
        return result
    except Exception:
        for node in created:
            tree.nodes.remove(node)
        frame[library.MANIFEST] = previous
        raise


def apply(material, operation_id=None, image=None, image_path=None, channel=None):
    """每次新建一层；Agent传同一operation_id时按幂等重试处理，可显式指定图片或资产路径。"""
    if isinstance(image, str):
        name = image
        image = bpy.data.images.get(name)
        if image is None:
            raise ValueError('图片不存在：' + name)
    shader = shader_target(material, material.material_detail_visn)
    kind, config, result = plan(material, operation_id, image, image_path, channel)
    created_image = None
    created_groups = []
    old_colorspaces = {}
    previous = None
    previous_json = None
    library = LIBRARIES[kind]
    old_positions = {node: tuple(node.location) for node in material.node_tree.nodes}
    if result['status'] not in {'already_applied', 'nothing_to_stage'}:
        from types import SimpleNamespace
        target = endpoint(material, SimpleNamespace(channel=channel or material.material_detail_visn.channel))
        target_ref = color._socket_ref(target, False)
        layout = detail_layout.plan(material.node_tree, target, shader,
            kind == 'DATA' and any(item.get('normal_group') for item in config['channels']))
        previous = _existing(material, target)
        if previous:
            if previous['error']:
                raise ValueError(previous['error'])
            if not verify(material, previous['kind'], previous['id'])['valid']:
                # 新增只插入当前输入，允许旧层里手加Gamma等节点。
                # 不把手改结构重新认领，旧层的自动删除保护继续有效。
                previous = None
        if previous:
            previous_json = _manifest_frame(material, previous)[LIBRARIES[previous['kind']].MANIFEST]
        try:
            if config.get('normal_asset'):
                group, created_groups = normal_asset.load(config['normal_asset'])
                config['channels'][0]['normal_group'] = group.name
            layers = config['layers'] if kind == 'COLOR' else [layer for item in config['channels'] for layer in item['layers']]
            path = next((layer.get('image_path') for layer in layers if layer.get('image_path')), None)
            if path:
                entry = next((e for e in material.material_detail_visn.asset_files
                              if e.path == path and e.registered_info), None)
                if entry:
                    candidate, created = registered.load(json.loads(entry.registered_info))
                else:
                    candidate, created = _load_asset(path, True)
                created_image = candidate if created else None
                kind, config, result = plan(material, config['operation_id'], candidate, channel=channel)
            layers = config['layers'] if kind == 'COLOR' else [layer for item in config['channels'] for layer in item['layers']]
            for layer in layers:
                candidate = bpy.data.images.get(layer.get('image_name', ''))
                if candidate and candidate.colorspace_settings.name != 'Non-Color':
                    old_colorspaces[candidate] = candidate.colorspace_settings.name
                    candidate.colorspace_settings.name = 'Non-Color'
            result = library.apply_layers(material, config) if kind == 'COLOR' else library.apply_channel_staging(material, config)
            if result['status'] == 'applied':
                result['verification'] = _add_scale_controls(material, kind, config['operation_id'])
                new_record = _operation_record(material, kind, config['operation_id'])
                new_record['manifest']['anchor_target'] = target_ref
                _write_record(material, new_record)
                if previous:
                    mix = next(node for node in material.node_tree.nodes if node.get(library.OWNER) == config['operation_id']
                               and str(node.get(library.ROLE, '')).endswith('_mix'))
                    original_input = mix.inputs['法线 A'] if mix.type == 'GROUP' else mix.inputs[1]
                    changed = False
                    for entry in _entries(previous):
                        if entry['target'] == target_ref:
                            entry['target'] = color._socket_ref(original_input, False)
                            changed = True
                    if not changed:
                        raise ValueError('无法确认上一层接入点')
                    _write_record(material, previous)
                    if not verify(material, previous['kind'], previous['id'])['valid']:
                        raise ValueError('上一层的连接记录更新失败')
                detail_layout.apply(layout, [unit['frame'] for unit in layer_units(material)
                    if unit['id'] == config['operation_id']])
        except Exception:
            # 新运行库阶段本身失败时由其回退；扩展/拼接阶段失败时只移除本次新层。
            if any(node.get(library.OWNER) == config['operation_id'] for node in material.node_tree.nodes):
                if kind == 'COLOR':
                    library.remove_layers(material, config['operation_id'])
                else:
                    library.remove_channel_staging(material, config['operation_id'])
            if previous_json is not None:
                _manifest_frame(material, previous)[LIBRARIES[previous['kind']].MANIFEST] = previous_json
            for changed_image, colorspace in old_colorspaces.items():
                changed_image.colorspace_settings.name = colorspace
            if created_image is not None and created_image.users == 0:
                bpy.data.images.remove(created_image)
            normal_asset.discard(created_groups)
            for node, position in old_positions.items():
                node.location = position
            for node in material.node_tree.nodes:
                node.select = node == shader
            material.node_tree.nodes.active = shader
            raise
    if result['status'] != 'nothing_to_stage':
        _remember_target(material, shader)
    # 添加后保持目标BSDF；之后即使选中别的节点，也能沿用记录继续添加。
    for node in material.node_tree.nodes:
        node.select = node == shader
    material.node_tree.nodes.active = shader
    return kind, config['operation_id'], result


def verify(material, kind, operation_id):
    _operation_record(material, kind, operation_id)
    library = LIBRARIES[kind]
    return library.verify_layers(material, operation_id) if kind == 'COLOR' else library.verify_channel_staging(material, operation_id)


def _operation_record(material, kind, operation_id):
    record = next((op for op in operations(material) if op['kind'] == kind and op['id'] == operation_id), None)
    if record is None:
        raise ValueError('此细化结构已不存在，请刷新后重试')
    if record['error']:
        raise ValueError(record['error'])
    return record


def remove(material, kind, operation_id):
    record = _operation_record(material, kind, operation_id)
    protect_removal(material, kind, operation_id)
    library = LIBRARIES[kind]
    if not verify(material, kind, operation_id)['valid']:
        raise ValueError('细化层结构已改变，无法自动移除')
    tree = material.node_tree
    neighbors = {}
    for entry in _entries(record):
        source = color._find_socket(tree, entry['source'], True) if entry['source'] else None
        target = color._find_socket(tree, entry['target'], False)
        neighbor_ids = {(key, socket.node.get(lib.OWNER)) for key, lib in LIBRARIES.items()
                        for socket in (source, target) if socket and socket.node.get(lib.OWNER)}
        for neighbor in operations(material):
            if (neighbor['kind'], neighbor['id']) not in neighbor_ids:
                continue
            if neighbor['id'] == operation_id and neighbor['kind'] == kind:
                continue
            data = neighbors.get((neighbor['kind'], neighbor['id']), neighbor)
            changed = False
            for item in _entries(data) if not data['error'] else ():
                old_target = color._find_socket(tree, item['target'], False)
                old_source = color._find_socket(tree, item['source'], True) if item['source'] else None
                if source and old_target.node.get(library.OWNER) == operation_id and any(
                        link.from_socket == source for link in old_target.links):
                    item['target'] = dict(entry['target'])
                    changed = True
                if old_source and old_source.node.get(library.OWNER) == operation_id and any(
                        link.to_socket == target for link in old_source.links):
                    item['source'] = dict(entry['source']) if entry['source'] else None
                    if entry['source'] is None:
                        item['default'] = entry['default']
                    changed = True
            if changed:
                if not verify(material, neighbor['kind'], neighbor['id'])['valid']:
                    raise ValueError('相邻细化层结构已改变，无法自动移除')
                neighbors[(neighbor['kind'], neighbor['id'])] = data
    result = library.remove_layers(material, operation_id) if kind == 'COLOR' else library.remove_channel_staging(material, operation_id)
    for neighbor in neighbors.values():
        _write_record(material, neighbor)
    return result


def layer_units(material):
    result = []
    for node in material.node_tree.nodes:
        if node.type != 'FRAME':
            continue
        for kind, library in LIBRARIES.items():
            operation_id, role = node.get(library.OWNER), node.get(library.ROLE)
            if isinstance(operation_id, str) and isinstance(role, str) and role.endswith('_frame'):
                result.append({'kind': kind, 'id': operation_id, 'frame': node})
                break
    return result


def _resolve_material(context, uid='', tree_uid=''):
    material = next((mat for mat in bpy.data.materials if str(mat.session_uid) == uid), None) if uid else root_material(context)
    if not material or not material.node_tree:
        raise ValueError('目标材质已不存在，请重新选择')
    if tree_uid and str(material.node_tree.session_uid) != tree_uid:
        raise ValueError('目标节点树已变化，请重新选择')
    if not material.is_editable or not material.node_tree.is_editable:
        raise ValueError('目标材质或节点树不可编辑')
    return material


def _select_layer(material, kind, operation_id):
    library = LIBRARIES[kind]
    owned = [node for node in material.node_tree.nodes if node.get(library.OWNER) == operation_id]
    if not owned:
        raise ValueError('未找到这次创建的细化节点')
    for node in material.node_tree.nodes:
        node.select = node in owned
    material.node_tree.nodes.active = next((node for node in owned if str(node.get(library.ROLE, '')).endswith('_mix')), owned[0])
    return owned


class _DetailOperator:
    material_uid: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    tree_uid: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        material = root_material(context)
        if material is None:
            cls.poll_message_set('请回到 Shader 材质根层；不处理节点组内部或 World')
            return False
        if not material.is_editable or not material.node_tree.is_editable:
            cls.poll_message_set('链接材质或节点树不可编辑，请先制作本地副本')
            return False
        return True

    def capture(self, context):
        material = _resolve_material(context)
        self.material_uid = str(material.session_uid)
        self.tree_uid = str(material.node_tree.session_uid)
        return material


class MATERIAL_OT_detail_visn(_DetailOperator, bpy.types.Operator):
    bl_idname = 'material.detail_visn'
    bl_label = '材质细化'
    bl_description = ('忽略已Mute的BSDF；唯一可用BSDF自动使用，多个时沿用上次目标，选中另一个时切换。'
                      '为当前通道新增一层；无原贴图用Value/RGB保留原值，叠加层初始贡献为0。'
                      'Normal为空时需选择图片，灰度图直接接Bump，紫色法线图直接接Normal Map，'
                      'Value控制XYZ缩放；所有候选图片自动设为Non-Color。共享材质和图片的引用一起变化')
    bl_options = {'REGISTER', 'UNDO'}
    action: bpy.props.EnumProperty(default='ADD', items=[(key, label, '') for key, label in (
        ('PREVIEW', '预览'), ('ADD', '添加'), ('CHECK', '检查'), ('REMOVE', '移除'))])
    kind: bpy.props.EnumProperty(items=[('COLOR', '颜色', ''), ('DATA', '数据', '')])
    operation_id: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        try:
            if not self.material_uid:
                self.capture(context)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if self.action == 'REMOVE':
            return context.window_manager.invoke_confirm(self, event, title='移除此细化结构？',
                message='恢复原输入连线，删除本次新增节点；手调的细化参数也会移除。', confirm_text='移除')
        return self.execute(context)

    def execute(self, context):
        try:
            material = _resolve_material(context, self.material_uid, self.tree_uid)
            if self.action == 'ADD':
                kind, operation_id, result = apply(material)
                if result['status'] != 'nothing_to_stage':
                    _select_layer(material, kind, operation_id)
                if result['status'] == 'nothing_to_stage':
                    self.report({'WARNING'}, '该通道没有可细化的原贴图，未添加')
            elif self.action == 'REMOVE':
                remove(material, self.kind, self.operation_id)
                self.report({'INFO'}, '已移除本次细化节点，恢复原输入')
            else:
                if self.action == 'PREVIEW':
                    kind, config, result = plan(material)
                    result['channel'] = material.material_detail_visn.channel
                else:
                    result = verify(material, self.kind, self.operation_id)
                result['material'] = material.name
                result['objects'] = [obj.name for obj in material_users(material)]
                bpy.ops.wm.material_detail_report_visn('INVOKE_DEFAULT', report_json=json.dumps(result, ensure_ascii=False))
        except (ValueError, RuntimeError, TypeError, KeyError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


class MATERIAL_OT_detail_load_image_visn(_DetailOperator, bpy.types.Operator):
    bl_idname = 'material.detail_load_image_visn'
    bl_label = '批量载入细化贴图'
    bl_description = '可多选图片，载入当前材质的预览图库；数据图使用独立 Non-Color 图片，不添加节点'
    bl_options = {'INTERNAL', 'UNDO'}
    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'PATH_SUPPORTS_BLEND_RELATIVE'})
    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'PATH_SUPPORTS_BLEND_RELATIVE'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    filter_glob: bpy.props.StringProperty(default='*.png;*.jpg;*.jpeg;*.exr;*.tif;*.tiff;*.tga;*.bmp;*.webp', options={'HIDDEN'})
    layer: bpy.props.EnumProperty(items=[('LIBRARY', '仅载入图库', ''), ('a', '第 1 层', ''), ('b', '第 2 层', '')])
    as_data: bpy.props.BoolProperty(name='作为 Non-Color 数据图载入', default=False)

    def invoke(self, context, event):
        try:
            material = self.capture(context)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.as_data = material.material_detail_visn.channel != 'COLOR'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        created = []
        settings = None
        previous = None
        try:
            material = _resolve_material(context, self.material_uid, self.tree_uid)
            settings = material.material_detail_visn
            paths = [str(Path(bpy.path.abspath(self.directory)) / item.name) for item in self.files]
            if not paths:
                paths = [bpy.path.abspath(self.filepath)] if self.filepath else []
            if not paths:
                raise ValueError('请至少选择一张图片')
            loaded = []
            for path in paths:
                resolved = str(Path(path).resolve()).casefold()
                image = next((entry.image for entry in settings.gallery if entry.image
                              and entry.image.source == 'FILE'
                              and str(Path(bpy.path.abspath(entry.image.filepath,
                                  library=entry.image.library)).resolve()).casefold() == resolved
                              and (entry.image.colorspace_settings.name == 'Non-Color') == self.as_data), None)
                if image is None:
                    image = bpy.data.images.load(path, check_existing=False)
                    created.append(image)
                    if image.source != 'FILE':
                        raise ValueError('只支持普通单张图片，不支持 UDIM、序列或影片')
                    if self.as_data:
                        image.colorspace_settings.name = 'Non-Color'
                if image not in loaded:
                    loaded.append(image)
            previous = (len(settings.gallery), settings.gallery_active,
                        settings.image_a, settings.image_b, settings.borrow_a, settings.borrow_b)
            for image in loaded:
                if not any(entry.image == image for entry in settings.gallery):
                    settings.gallery.add().image = image
            settings.gallery_active = next(i for i, entry in enumerate(settings.gallery) if entry.image == loaded[0])
            if self.layer in {'a', 'b'}:
                setattr(settings, 'image_' + self.layer, loaded[0])
                setattr(settings, 'borrow_' + self.layer, False)
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            if previous is not None:
                while len(settings.gallery) > previous[0]:
                    settings.gallery.remove(len(settings.gallery) - 1)
                settings.gallery_active, settings.image_a, settings.image_b, settings.borrow_a, settings.borrow_b = previous[1:]
            for image in created:
                if image.users == 0:
                    bpy.data.images.remove(image)
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f'已载入 {len(loaded)} 张候选图，可先预览再添加；材质连线保持原样')
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


class MATERIAL_OT_detail_sync_visn(_DetailOperator, bpy.types.Operator):
    bl_idname = 'material.detail_sync_visn'
    bl_label = '从另外的材质同步细化层'
    bl_description = ('按框复制来源材质的细化层，保留框内节点与参数，跳过框外调整；'
                      '追加保留现有层，替换仅处理对应通道的细化框。图片和节点组共用')
    bl_options = {'REGISTER','UNDO'}
    source_material: bpy.props.StringProperty(name='来源材质')
    mode: bpy.props.EnumProperty(name='方式',default='APPEND',items=[
        ('APPEND','追加','在当前结果后添加，保留已有细化层'),
        ('REPLACE','替换','替换对应通道的现有细化框，保留框外调整')])

    def invoke(self,context,event):
        try:
            if not self.material_uid:
                self.capture(context)
        except ValueError as error:
            self.report({'ERROR'},str(error))
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self,width=430)

    def draw(self,context):
        self.layout.prop_search(self,'source_material',bpy.data,'materials',text='来源材质')
        self.layout.prop(self,'mode',expand=True)

    def execute(self,context):
        try:
            material = _resolve_material(context,self.material_uid,self.tree_uid)
            from .material_detail_sync import synchronize
            result = synchronize(context,material,bpy.data.materials.get(self.source_material),self.mode)
        except (ValueError,RuntimeError,KeyError,TypeError) as error:
            self.report({'ERROR'},str(error))
            return {'CANCELLED'}
        self.report({'INFO'},f'已同步 {result["layers"]} 个细化框，涉及 {result["channels"]} 个通道')
        context.area.tag_redraw()
        return {'FINISHED'}


class MATERIAL_OT_detail_choose_image_visn(_DetailOperator, bpy.types.Operator):
    bl_idname = 'material.detail_choose_image_visn'
    bl_label = '使用预览贴图'
    bl_description = '将当前预览图分配给候选层；点添加后才接入节点'
    bl_options = {'REGISTER', 'UNDO'}
    image_uid: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    layer: bpy.props.EnumProperty(items=[('a', '第 1 层', ''), ('b', '第 2 层', '')])

    def execute(self, context):
        try:
            material = _resolve_material(context, self.material_uid, self.tree_uid)
            image = next((item for item in bpy.data.images if str(item.session_uid) == self.image_uid), None)
            if image is None:
                raise ValueError('预览图已不存在，请重新选择')
            setattr(material.material_detail_visn, 'image_' + self.layer, image)
            setattr(material.material_detail_visn, 'borrow_' + self.layer, False)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


_classes = (MaterialDetailImageVisn, MaterialDetailAssetVisn, MaterialDetailSettingsVisn,
            MATERIAL_OT_detail_visn,
            MATERIAL_OT_detail_sync_visn,
            MATERIAL_OT_detail_load_image_visn, MATERIAL_OT_detail_choose_image_visn)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Material.material_detail_visn = bpy.props.PointerProperty(type=MaterialDetailSettingsVisn)


def unregister():
    del bpy.types.Material.material_detail_visn
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
