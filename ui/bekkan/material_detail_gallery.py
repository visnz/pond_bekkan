"""仅 UI 使用的缩略图资源；惰性加载，模式切换/加载工程/重载时释放。"""
import json
from pathlib import Path

import bpy
import bpy.utils.previews
from bpy.app.handlers import persistent

from ...core import material_detail_registered as registered
from ...core.material_detail import (root_material, endpoint, original_images, scan_assets, browser_library,
                                   image_visible, current_candidate, _normal_images)

_state = {'previews': None, 'items': {}, 'failed': set(), 'values': {}, 'keys': {}, 'pending': set(), 'prepared': {}}


def clear(keep_items=False):
    if _state['previews'] is not None:
        bpy.utils.previews.remove(_state['previews'])
    items = _state['items'] if keep_items else {}
    _state.update(previews=None, items=items, failed=set(), prepared={})
    if not keep_items:
        _state.update(values={}, keys={})


@persistent
def _on_load(_dummy):
    clear()


def _collection():
    if _state['previews'] is None:
        _state['previews'] = bpy.utils.previews.new()
    return _state['previews']


def icon(image):
    if image is None:
        return 0
    collection = _collection()
    key = str(image.session_uid)
    if key in collection:
        return collection[key].icon_id
    if key in _state['failed']:
        return 0
    path = bpy.path.abspath(image.filepath, library=image.library) if image.filepath else ''
    if image.source == 'FILE' and path and Path(path).is_file():
        try:
            return collection.load(key, path, 'IMAGE', force_reload=True).icon_id
        except (RuntimeError, OSError):
            pass
    # 打包图/生成图由显式“刷新”生成内存预览，draw 不复制或缩放 Image 数据。
    _state['failed'].add(key)
    return 0


def _entry_icon(entry, prepare=False):
    path = entry.preview_path if entry.registered_info else entry.path
    if not path:
        return 0
    key = 'asset:' + path
    collection = _state['previews']
    if collection is not None and key in collection:
        return collection[key].icon_id
    if not prepare:
        return 0
    file = Path(path)
    blend_entry = file.parent.name == 'NodeTree' and file.parent.parent.is_file()
    if not blend_entry and not file.is_file():
        return 0
    collection = _collection()
    try:
        preview = collection.load(key, path, 'BLEND' if blend_entry else 'IMAGE', force_reload=True)
        # Read pixels on the main thread before the enum callback hands the icon to Blender.
        if min(preview.image_size) > 0:
            return preview.icon_id
    except (OSError, RuntimeError, KeyError):
        pass
    if key in collection:
        del collection[key]
    return 0


def _prepare_assets(settings):
    complete = True
    for entry in settings.asset_files:
        if not image_visible(settings, entry.name):
            continue
        if (not entry.registered_info or entry.preview_path) and not _entry_icon(entry, prepare=True):
            complete = False
    return complete


def _value(key):
    if key not in _state['values']:
        value = len(_state['values']) + 1
        _state['values'][key] = value
        _state['keys'][value] = key
    return _state['values'][key]


def _file_images(settings):
    # 名称筛选只读元数据，必须在 icon()/像素复制之前完成。
    return [image for image in bpy.data.images if image.source in {'FILE', 'GENERATED'}
            and image_visible(settings, image.name)]


def selected_image(material):
    settings = material.material_detail_visn
    if settings.image_source == 'ASSET':
        return None
    candidate = current_candidate(settings)
    if candidate:
        return candidate
    try:
        socket = endpoint(material, settings)
        images = _normal_images(socket) if settings.channel == 'NORMAL' else original_images(socket)
        return images[0] if len(images) == 1 else None
    except ValueError:
        return None


_SYNC_OPTION = [('NONE', '同步资产库', '正在更新候选贴图', 0, 0)]


def _items(material, _context):
    settings = material.material_detail_visn
    if settings.image_source == 'CURRENT':
        original = selected_image(material) if current_candidate(settings) is None else None
        options = [('file_' + str(image.session_uid), image.name, image.filepath, icon(image),
                    _value('file_' + str(image.session_uid))) for image in _file_images(settings)]
        original_icon = icon(original) if original and image_visible(settings, original.name) else 0
        options.insert(0, ('ORIGINAL', '原图', '借用当前通道的原图占位；不读取筛选以外的缩略图', original_icon, 0))
    else:
        if (settings.asset_library_mode == 'FOLLOW' and _context and
                settings.scanned_library != browser_library(_context)):
            return _SYNC_OPTION
        options = [('asset_' + str(i), Path(entry.path).name, entry.path, _entry_icon(entry),
                    _value('asset:' + entry.path)) for i, entry in enumerate(settings.asset_files)
                   if image_visible(settings, Path(entry.path).name)]
        options.insert(0, ('NONE', '选择图片', '从资产目录选择图片，添加时才载入', 0, 0))
    signature = tuple(options)
    # Blender 的动态枚举必须保留字符串引用，避免选择器仍持有已释放的临时字符串。
    key = (material.session_uid, signature)
    if key not in _state['items']:
        _state['items'][key] = options
    return _state['items'][key]


def _get(material):
    settings = material.material_detail_visn
    if settings.image_source == 'CURRENT':
        candidate = current_candidate(settings)
        return _value('file_' + str(candidate.session_uid)) if candidate else 0
    return _value('asset:' + settings.asset_path) if settings.asset_path and image_visible(
        settings, Path(settings.asset_path).name) else 0


def _set(material, value):
    settings = material.material_detail_visn
    if value == 0:
        if settings.image_source == 'CURRENT':
            settings.image_a, settings.borrow_a = None, True
        else:
            settings.asset_path = ''
        return
    key = _state['keys'].get(value, '')
    if key.startswith('file_'):
        image = next((image for image in bpy.data.images if str(image.session_uid) == key[5:]), None)
        if image:
            settings.image_source = 'CURRENT'
            settings.image_a, settings.borrow_a = image, False
    elif key.startswith('asset:'):
        if settings.image_source != 'ASSET':
            settings.image_source = 'ASSET'
        settings.asset_path = key[6:]
        entry = next((e for e in settings.asset_files if e.path == settings.asset_path), None)
        if entry and entry.registered_info and not bpy.app.background:
            try:
                registered.ensure_available(json.loads(entry.registered_info))
                settings.library_error = ''
            except (ValueError, RuntimeError, OSError) as error:
                settings.library_error = str(error)


class WM_OT_detail_refresh_previews_visn(bpy.types.Operator):
    bl_idname = 'wm.detail_refresh_previews_visn'
    bl_label = '刷新缩略图'
    bl_description = '刷新候选图片预览；打包图和生成图通过临时副本缩放，不改变原图'

    @classmethod
    def poll(cls, context):
        return root_material(context) is not None

    def execute(self, context):
        material = root_material(context)
        clear(keep_items=True)
        errors = []
        if material.material_detail_visn.image_source == 'ASSET':
            scan_assets(material.material_detail_visn, context)
            _prepare_assets(material.material_detail_visn)
            if material.material_detail_visn.library_error:
                self.report({'WARNING'}, material.material_detail_visn.library_error)
            context.area.tag_redraw()
            return {'FINISHED'}
        for image in _file_images(material.material_detail_visn):
            key = str(image.session_uid)
            icon(image)
            if key in _collection() and _collection()[key].image_size[0] > 0:
                continue
            temporary = None
            try:
                temporary = image.copy()
                width, height = temporary.size
                if width < 1 or height < 1:
                    raise ValueError('图片没有可读取像素')
                ratio = min(1, 256 / max(width, height))
                temporary.scale(max(1, round(width * ratio)), max(1, round(height * ratio)))
                preview = _collection().new(str(image.session_uid))
                preview.image_size = tuple(temporary.size)
                preview.image_pixels_float = list(temporary.pixels)
                _state['failed'].discard(str(image.session_uid))
            except (ValueError, RuntimeError, TypeError) as error:
                if key in _collection():
                    del _collection()[key]
                errors.append(f'{image.name}: {error}')
            finally:
                if temporary is not None:
                    bpy.data.images.remove(temporary)
        if errors:
            self.report({'WARNING'}, '；'.join(errors[:3]))
        context.area.tag_redraw()
        return {'FINISHED'}


def draw(layout, context, material):
    settings = material.material_detail_visn
    layout.prop(settings, 'image_source', expand=True)
    if settings.image_source == 'ASSET':
        follow = settings.asset_library_mode == 'FOLLOW'
        reference = browser_library(context) if follow else ''
        uid = material.session_uid
        rescan = not settings.asset_scan_done or (follow and settings.scanned_library != reference)
        signature = tuple((entry.path, entry.preview_path) for entry in settings.asset_files)
        if (rescan or _state['prepared'].get(uid) != signature) and uid not in _state['pending']:
            screen = context.screen
            retries = 0
            generation = _state['prepared']
            _state['pending'].add(uid)

            def refresh():
                nonlocal rescan, retries
                try:
                    if generation is not _state['prepared'] or settings.image_source != 'ASSET':
                        _state['pending'].discard(uid)
                        return None
                    if follow and settings.scanned_library != reference and not rescan:
                        _state['pending'].discard(uid)
                        return None
                    if rescan:
                        scan_assets(settings, library_reference=reference)
                        rescan = False
                    ready = _prepare_assets(settings)
                    generation[uid] = tuple((entry.path, entry.preview_path) for entry in settings.asset_files)
                    if screen:
                        for area in screen.areas:
                            if area.type == 'NODE_EDITOR':
                                area.tag_redraw()
                    if not ready and retries < 24:
                        retries += 1
                        return .5
                except ReferenceError:
                    pass
                _state['pending'].discard(uid)
                return None
            bpy.app.timers.register(refresh)
        if follow and reference not in {'ALL', 'LOCAL', 'ESSENTIALS', 'ONLINE_ESSENTIALS'}:
            layout.label(text=reference, icon='ASSET_MANAGER')
        if settings.library_error:
            layout.label(text=settings.library_error, icon='ERROR')
        if settings.asset_scan_done and not settings.asset_files:
            layout.label(text='未找到细节图，可同步资产库后刷新')
        entry = next((e for e in settings.asset_files if e.path == settings.asset_path), None)
        if entry and entry.registered_info:
            info = json.loads(entry.registered_info)
            layout.label(text='JSON 2.0' if info['record'] else '旧版无匹配 JSON')
    row = layout.row(align=True)
    row.template_icon_view(material, 'detail_gallery_visn', show_labels=True, scale=9, scale_popup=6)
    controls = row.column(align=True)
    controls.operator('wm.detail_refresh_previews_visn', text='', icon='FILE_REFRESH')
    controls.popover(panel='BEKKAN_PT_material_detail_settings', text='', icon='PREFERENCES')
    image = selected_image(material)
    path = settings.asset_path if settings.image_source == 'ASSET' else ''
    if image or path:
        layout.label(text=image.name if image else Path(path).name)


class BEKKAN_PT_material_detail_settings(bpy.types.Panel):
    bl_label = '材质细化设置'
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'HEADER'
    bl_ui_units_x = 18

    @classmethod
    def poll(cls, context):
        return root_material(context) is not None

    def draw(self, context):
        settings = root_material(context).material_detail_visn
        self.layout.prop(settings, 'use_image_prefix')
        row = self.layout.row()
        row.enabled = settings.use_image_prefix
        row.prop(settings, 'image_prefix')
        self.layout.prop(settings, 'asset_library_mode')
        if settings.asset_library_mode == 'DIRECTORY':
            self.layout.prop(settings, 'library_root')
        self.layout.prop(settings, 'normal_asset_file')
        self.layout.prop(settings, 'normal_decode')


def register():
    bpy.types.Material.detail_gallery_visn = bpy.props.EnumProperty(
        name='候选贴图', description='点击大图选择贴图；右侧设置可调整图片名称前缀筛选',
        items=_items, get=_get, set=_set)
    bpy.utils.register_class(WM_OT_detail_refresh_previews_visn)
    bpy.utils.register_class(BEKKAN_PT_material_detail_settings)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    bpy.utils.unregister_class(BEKKAN_PT_material_detail_settings)
    bpy.utils.unregister_class(WM_OT_detail_refresh_previews_visn)
    del bpy.types.Material.detail_gallery_visn
    clear()
