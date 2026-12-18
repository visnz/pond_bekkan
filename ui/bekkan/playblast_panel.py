"""Playblast 1.3.0 界面接入；来源及 GPL-3.0-or-later 见 core/playblast_assets。"""
import bpy

from ...core.playblast import get_settings, legacy_preferences

_keymaps = []


def draw_controls(layout, context):
    settings = get_settings(context)
    column = layout.column(align=True)
    column.operator('render.playblast_visn', icon='FILE_MOVIE')
    row = column.row(align=True)
    row.operator('render.replay_playblast_visn', icon='PLAY')
    row.operator('wm.open_playblast_folder_visn', icon='FILE_FOLDER')
    column.prop(settings, 'enable_overrides', text='快速覆盖')
    if settings.enable_overrides:
        row = column.row(align=True)
        row.prop(settings, 'enable_version', text='版本')
        if settings.enable_version:
            row.prop(settings, 'version_number', text='v')
            row.operator('render.playblast_version_visn', text='−').delta = -1
            row.operator('render.playblast_version_visn', text='+').delta = 1
        row = column.row(align=True)
        row.prop(settings, 'enable_resolution', text='分辨率')
        if settings.enable_resolution:
            row.prop(settings, 'override_resize_method', text='')
            if settings.override_resize_method == 'PERCENTAGE':
                column.prop(settings, 'override_resolution_percentage', text='百分比')
            elif settings.override_resize_method == 'MAX_HEIGHT':
                column.prop(settings, 'override_resolution_max_height', text='最大高度')
        row = column.row(align=True)
        row.prop(settings, 'enable_overlays', text='隐藏叠加')
        if settings.enable_overlays:
            row.prop(settings, 'hide_overlays', text='')
        row = column.row(align=True)
        row.prop(settings, 'enable_folder', text='指定文件夹')
        if settings.enable_folder:
            column.prop(settings, 'custom_folder', text='')
    column.operator('object.playblast_turnaround_visn', icon='CAMERA_DATA')
    column.prop(settings, 'settings_expanded', text='输出设置', toggle=True, icon='PREFERENCES')
    if not settings.settings_expanded:
        return
    column.prop(settings, 'pb_output_options', text='输出目录')
    if settings.pb_output_options == 'SYSTEM_FOLDER':
        column.prop(settings, 'pb_system_folder', text='文件夹')
    row = column.row(align=True)
    row.prop(settings, 'pb_subfolder', text='子文件夹')
    if settings.pb_subfolder:
        row.prop(settings, 'pb_subfolder_name', text='')
    column.prop(settings, 'pb_playblast_name', text='文件命名')
    if settings.pb_playblast_name == 'CUSTOM_NAME':
        column.prop(settings, 'pb_custom_name', text='名称')
    column.prop(settings, 'pb_separator', text='分隔符')
    column.prop(settings, 'pb_framerange', text='文件名包含帧范围')
    column.separator()
    column.prop(settings, 'pb_container', text='视频容器')
    column.prop(settings, 'pb_video_codec', text='视频编码')
    column.prop(settings, 'pb_audio', text='音频')
    column.prop(settings, 'pb_gop', text='关键帧间隔')
    column.prop(settings, 'pb_resize_method', text='缩放方式')
    if settings.pb_resize_method == 'PERCENTAGE':
        column.prop(settings, 'pb_resize_percentage', text='百分比')
    elif settings.pb_resize_method == 'MAX_HEIGHT':
        column.prop(settings, 'pb_resize_max_height', text='最大高度')
    column.prop(settings, 'pb_stamp', text='显示渲染信息')
    if settings.pb_stamp:
        column.prop(settings, 'pb_stamp_font_size', text='字号')
    column.prop(settings, 'pb_show_environment', text='显示环境')
    column.prop(settings, 'pb_overlays', text='隐藏叠加')
    column.prop(settings, 'pb_autoplay', text='完成后自动播放')
    column.prop(settings, 'pb_enable_3dview_menu', text='显示顶部快捷入口')
    column.prop(settings, 'pb_enable_context_menu', text='显示右键入口')
    if legacy_preferences(context) is not None:
        column.operator('render.import_playblast_settings_visn')


class _PlayblastUI:
    def draw(self, context):
        draw_controls(self.layout, context)


class BEKKAN_PT_playblast(_PlayblastUI, bpy.types.Panel):
    bl_idname = 'BEKKAN_PT_playblast'
    bl_label = 'Playblast'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = '别馆'
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 60

    @classmethod
    def poll(cls, context):
        return not get_settings(context).pb_enable_3dview_menu


class BEKKAN_PT_playblast_popover(_PlayblastUI, bpy.types.Panel):
    bl_idname = 'BEKKAN_PT_playblast_popover'
    bl_label = 'Playblast'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_ui_units_x = 18


def draw_header(menu, context):
    if get_settings(context).pb_enable_3dview_menu:
        menu.layout.popover(panel='BEKKAN_PT_playblast_popover', text='', icon='FILE_MOVIE')


def draw_context(menu, context):
    if get_settings(context).pb_enable_context_menu:
        menu.layout.popover(panel='BEKKAN_PT_playblast_popover', text='Playblast', icon='FILE_MOVIE')


def register():
    bpy.utils.register_class(BEKKAN_PT_playblast)
    bpy.utils.register_class(BEKKAN_PT_playblast_popover)
    bpy.types.VIEW3D_MT_editor_menus.append(draw_header)
    bpy.types.VIEW3D_MT_object_context_menu.prepend(draw_context)
    # 原插件启用时由其管理快捷键，避免两个版本抢同一组合键。
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig and legacy_preferences(bpy.context) is None:
        keymap = keyconfig.keymaps.new(name='Screen', space_type='EMPTY')
        for identifier, key in (('render.replay_playblast_visn', 'F11'), ('render.playblast_visn', 'F12')):
            item = keymap.keymap_items.new(identifier, type=key, value='PRESS', ctrl=True, shift=True)
            _keymaps.append((keymap, item))


def unregister():
    for keymap, item in _keymaps:
        keymap.keymap_items.remove(item)
    _keymaps.clear()
    bpy.types.VIEW3D_MT_editor_menus.remove(draw_header)
    bpy.types.VIEW3D_MT_object_context_menu.remove(draw_context)
    bpy.utils.unregister_class(BEKKAN_PT_playblast_popover)
    bpy.utils.unregister_class(BEKKAN_PT_playblast)
