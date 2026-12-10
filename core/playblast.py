# Playblast 1.3.0 by carlosmu, adapted for PondBekkan and Blender 5.2+.
# Source attribution and GPL-3.0-or-later: core/playblast_assets/ORIGIN.md.
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTIBILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

import bpy
from contextlib import contextmanager
import math
from pathlib import Path
from .empty_cleanup import mark_control_empty

class PlayblastSettingsVisn(bpy.types.PropertyGroup):

    # Define properties
    pb_output_options: bpy.props.EnumProperty(
        name="Output Path Folder",
        description="Select your preferred folder output",
        items=[
            ('PROYECT_FOLDER', 'Project folder', ''),
            ('SYSTEM_FOLDER', 'System folder', ''),
            ('PROYECT_RENDER_SETTINGS', "Don't overwrite file output", '')],
        default="PROYECT_FOLDER",
    )
    pb_system_folder: bpy.props.StringProperty(
        name="System folder",
        description="System output path for playblast files",
        default="//",
        subtype='DIR_PATH',
        options={'PATH_SUPPORTS_BLEND_RELATIVE'},
    )
    pb_subfolder: bpy.props.BoolProperty(
        name="Subfolder",
        description="User defined subfolder",
        default=True,
    )
    pb_subfolder_name: bpy.props.StringProperty(
        name="Subfolder Custom Name",
        description="Set a subfolder Name",
        default="Playblast",
    )
    pb_playblast_name: bpy.props.EnumProperty(
        name="Playblast Name",
        description="Set a name for generated video file, based on project or custom name",
        items=[
            ('FILENAME', 'Same as filename', ''),
            ('CUSTOM_NAME', 'Custom name', '')],
        default="FILENAME",
    )
    pb_custom_name: bpy.props.StringProperty(
        name="Custom Name",
        description="Set a custom name for video file",
        default="Playblast",
    )
    pb_separator: bpy.props.EnumProperty(
        name="Separator",
        description="Set a custom separator (between name, version, framerange, etc.)",
        items=[
            ('UNDERSCORE', '_ (Underscore)', ''),
            ('DASH', '- (Dash)', ''),
            ('DOT', '. (Dot)', ''),
            ('SPACE', ' (Space)', '')],
        default='DASH',
    )
    pb_framerange: bpy.props.BoolProperty(
        name="Framerange",
        description="Print Framerange in Playblast Name",
        default=False,
    )
    pb_format: bpy.props.EnumProperty(
        name="File Format",
        description="File format to save the playblast",
        items=[
            ('FFMPEG', 'FFmpeg Video', '')],
        default="FFMPEG",
    )
    pb_container: bpy.props.EnumProperty(
        name="Container",
        description="Playblast file container",
        items=[
            ('MPEG4', 'MPEG-4', ''),
            ('AVI', 'AVI', ''),
            ('QUICKTIME', 'Quicktime', ''),
            ('MKV', 'Matroska', '')],
        default="MPEG4",
    )
    pb_video_codec: bpy.props.EnumProperty(
        name="Video Codec",
        description="Video codec",
        items=[
            ('H264', 'H264', ''),
            ('QTRLE', 'QT rle / QT Animation', ''),
            ('FFV1', 'FFV1 lossless', '')],
        default="H264",
    )
    pb_gop: bpy.props.IntProperty(
        name="Keyframe Interval",
        description="Distance between keyframes, also known as GOP size; influences file size and seekability",
        default=18,
    )
    pb_audio: bpy.props.EnumProperty(
        name="Audio Codec",
        description="Audio codec",
        items=[
            ('NONE', 'No Audio', ''),
            ('AAC', 'AAC', ''),
            ('MP3', 'MP3', '')],
        default="NONE",
    )
    pb_resize_method: bpy.props.EnumProperty(
        name="Resize Method",
        description="Method for resize the current file resolution",
        items=[
            ('PERCENTAGE', 'Resolution Percentage', ''),
            ('MAX_HEIGHT', 'Resolution Y (Max height)', ''),
            ('NONE', 'Keep project resolution', '')],
        default='PERCENTAGE',
    )
    pb_resize_percentage: bpy.props.IntProperty(
        name="Resolution Percentage",
        description="H.264 codec requires both the height and width to be divisible by 2",
        default=50,
        min=1, soft_min=10, soft_max=100, max=200,
        subtype='PERCENTAGE',
    )
    pb_resize_max_height: bpy.props.IntProperty(
        name="Resolution Y (Max height) in pixels",
        description="Max value for Resolution-Y in pixels. Resolution-X will be adjusted automatically ",
        min=128, max=2048,
        default=540,
    )
    pb_stamp: bpy.props.BoolProperty(
        name="Stamp Metadata",
        description="Render the stamp info text in the rendered video",
        default=False,
    )
    pb_stamp_font_size: bpy.props.IntProperty(
        name="Stamp Font Size",
        description="Size of the font used when rendering stamp text",
        default=12,
    )
    pb_overlays: bpy.props.EnumProperty(
        name="Overlays",
        description="Hide overlays",
        items=[
            ('ALL', 'Hide all overlays', ''),
            ('BONES', 'Hide only bones', ''),
            ('ALL_EXCEPT_BACKGROUND_IMAGES', 'Hide all, except camera background images', ''),
            ('NONE', "Don't overwrite scene settings", '')],
        default="ALL",
    )
    pb_show_environment: bpy.props.BoolProperty(
        name="Show Environment",
        description="Disable the film transparent render setting",
        default=True,
    )
    pb_autoplay: bpy.props.BoolProperty(
        name="Autoplay",
        description="Autoplay the video when processing is finished",
        default=True,
    )
    # Context Menu options
    pb_enable_context_menu: bpy.props.BoolProperty(
        name="Context Menu Popover",
        description="Enable Popover on Right Click (or W) Object Context Menu",
        default=False,
    )
    # Main Menu Popover
    pb_enable_3dview_menu: bpy.props.BoolProperty(
        name="Main Menu Popover",
        description="Enable Popover for appear on 3d View Main Menu",
        default=True,
    )


    enable_overrides: bpy.props.BoolProperty(
        name="Quick Settings",
        description="Enable overrides for preferences",
        default=False,
    )

    enable_resolution: bpy.props.BoolProperty(
        name="Resolution Scale",
        description="Enable resolution scale override",
        default=False,
    )

    override_resize_method: bpy.props.EnumProperty(
        name="Resize Method",
        description="Method for resize the current file resolution",
        items=[
            ('PERCENTAGE', 'Percentage',
             'Scale resolution based on Percentage multiplier'),
            ('MAX_HEIGHT', 'Max height',
             'Scale resolution based on Max Height (Y Resolution)'),
            ('NONE', 'Keep project resolution', "Don't scale resolution, mantain project settings")],
        default='PERCENTAGE',
    )

    override_resolution_percentage: bpy.props.IntProperty(
        name="Resolution Percentage",
        description="H.264 codec requires both the height and width to be divisible by 2",
        default=50,
        min=1, soft_min=10, soft_max=100, max=200,
        subtype='PERCENTAGE',
    )

    override_resolution_max_height: bpy.props.IntProperty(
        name="Resolution Y (Max height) in pixels",
        description="Max value for Resolution-Y in pixels. Resolution-X will be adjusted automatically ",
        min=128, max=2048,
        default=540,
    )

    enable_overlays: bpy.props.BoolProperty(
        name="Overlays",
        description="Enable overlays override",
        default=False,
    )

    hide_overlays: bpy.props.EnumProperty(
        name="Overlays",
        description="Hide overlays",
        items=[
            ('ALL', 'Hide all overlays', ''),
            ('BONES', 'Hide only bones', ''),
            ('ALL_EXCEPT_BACKGROUND_IMAGES',
             'Hide all, except camera background images', ''),
            ('NONE', "Don't overwrite scene settings", '')],
        default="ALL",
    )

    enable_folder: bpy.props.BoolProperty(
        name="Folder Output",
        description="Enable custom folder output override",
        default=False,
    )

    custom_folder: bpy.props.StringProperty(
        name="Custom folder",
        description="Folder output path for playblast files",
        default="//",
        subtype='DIR_PATH',
        options={'PATH_SUPPORTS_BLEND_RELATIVE'},
    )

    enable_version: bpy.props.BoolProperty(
        name="Enable Version",
        description="Enable custom version",
        default=False,
    )

    version_number: bpy.props.IntProperty(
        name="Custom Version",
        description="Version for playblast files",
        default=1,
        min=0
    )

    settings_expanded: bpy.props.BoolProperty(name='输出设置', default=False)
    last_output: bpy.props.StringProperty(name='Last playblast', default='')


_RENDER_FIELDS = ('filepath', 'use_file_extension', 'resolution_x', 'resolution_y',
                  'resolution_percentage', 'use_stamp', 'stamp_font_size', 'film_transparent')
_IMAGE_FIELDS = ('media_type', 'file_format', 'color_mode', 'color_depth')
_VIDEO_FIELDS = ('format', 'codec', 'gopsize', 'audio_codec', 'video_bitrate',
                 'maxrate', 'muxrate', 'buffersize', 'packetsize')
_OVERLAY_FIELDS = ('show_overlays', 'show_bones', 'show_extras', 'show_floor',
                   'show_axis_x', 'show_axis_y', 'show_axis_z', 'show_text', 'show_stats',
                   'show_cursor', 'show_annotation', 'show_relationship_lines',
                   'show_outline_selected', 'show_motion_paths', 'show_object_origins',
                   'show_wireframes', 'show_face_orientation')
_EXTENSIONS = {'MPEG4': '.mp4', 'AVI': '.avi', 'QUICKTIME': '.mov', 'MKV': '.mkv'}


def _capture(owner, fields):
    return {field: getattr(owner, field) for field in fields if hasattr(owner, field)}


def get_settings(context):
    return context.scene.playblast_visn


def output_path(scene, settings, blend_path):
    if not blend_path:
        raise ValueError('请先保存 Blender 工程，再生成或回放 Playblast')
    blend_path = Path(blend_path)
    if settings.enable_overrides and settings.enable_folder:
        folder = Path(bpy.path.abspath(settings.custom_folder))
    elif settings.pb_output_options == 'PROYECT_FOLDER':
        folder = blend_path.parent
    elif settings.pb_output_options == 'SYSTEM_FOLDER':
        folder = Path(bpy.path.abspath(settings.pb_system_folder))
    else:
        folder = Path(bpy.path.abspath(scene.render.filepath))
        # Output 可能是 //output/output.png，不能把文件名误当作目录。
        if not folder.is_dir() and folder.suffix.lower() in {
                '.png', '.jpg', '.jpeg', '.exr', '.webp', '.tif', '.tiff', '.mp4', '.mov', '.avi', '.mkv'}:
            folder = folder.parent
    if not (settings.enable_overrides and settings.enable_folder) and settings.pb_subfolder:
        folder /= settings.pb_subfolder_name
    name = blend_path.stem if settings.pb_playblast_name == 'FILENAME' else settings.pb_custom_name
    if not name or Path(name).name != name or any(c in name for c in '/\\'):
        raise ValueError('Playblast 名称不能为空或包含目录分隔符')
    separator = {'UNDERSCORE': '_', 'DASH': '-', 'DOT': '.', 'SPACE': ' '}[settings.pb_separator]
    if settings.pb_framerange:
        name += f'{separator}{scene.frame_start:04d}{separator}{scene.frame_end:04d}'
    if settings.enable_overrides and settings.enable_version:
        name += f'{separator}v{settings.version_number:03d}'
    return folder / (name + _EXTENSIONS[settings.pb_container])


def output_resolution(render, settings):
    override = settings.enable_overrides and settings.enable_resolution
    method = settings.override_resize_method if override else settings.pb_resize_method
    if method == 'PERCENTAGE':
        percentage = settings.override_resolution_percentage if override else settings.pb_resize_percentage
        if percentage <= 0:
            raise ValueError('缩放百分比必须大于 0')
        divisor = 100 / percentage
    elif method == 'MAX_HEIGHT':
        height = settings.override_resolution_max_height if override else settings.pb_resize_max_height
        divisor = render.resolution_y / height
    else:
        divisor = 1
    # 保留原插件的偶数尺寸处理，兼容 H.264。
    dimensions = [max(2, int(value // divisor)) for value in (render.resolution_x, render.resolution_y)]
    return tuple(value + value % 2 for value in dimensions)


def snapshot_settings(scene, space):
    return {'render': _capture(scene.render, _RENDER_FIELDS),
            'image': _capture(scene.render.image_settings, _IMAGE_FIELDS),
            'video': _capture(scene.render.ffmpeg, _VIDEO_FIELDS),
            'overlay': _capture(space.overlay, _OVERLAY_FIELDS),
            'space': _capture(space, ('show_reconstruction',)),
            'frame': (scene.frame_current, scene.frame_subframe)}


@contextmanager
def temporary_output(scene, space, settings, path):
    saved = snapshot_settings(scene, space)
    render = scene.render
    image = render.image_settings
    resolution = output_resolution(render, settings)
    try:
        # 5.0+ 的 file_format 枚举受 media_type 约束，必须先切 VIDEO。
        if hasattr(image, 'media_type'):
            image.media_type = 'VIDEO'
        image.file_format = 'FFMPEG'
        render.ffmpeg.format = settings.pb_container
        render.ffmpeg.codec = settings.pb_video_codec
        render.ffmpeg.gopsize = settings.pb_gop
        render.ffmpeg.audio_codec = settings.pb_audio
        image.color_mode = 'RGBA' if settings.pb_video_codec == 'QTRLE' and not settings.pb_show_environment else 'RGB'
        image.color_depth = '8'
        render.filepath = str(path)
        render.use_file_extension = False
        render.resolution_x, render.resolution_y = resolution
        render.resolution_percentage = 100
        render.use_stamp = settings.pb_stamp
        if settings.pb_stamp:
            render.stamp_font_size = settings.pb_stamp_font_size
        if settings.pb_show_environment:
            render.film_transparent = False
        overlays = settings.hide_overlays if settings.enable_overrides and settings.enable_overlays else settings.pb_overlays
        if overlays == 'ALL':
            space.overlay.show_overlays = False
        elif overlays == 'BONES':
            space.overlay.show_bones = False
        elif overlays == 'ALL_EXCEPT_BACKGROUND_IMAGES':
            for field in saved['overlay']:
                if field != 'show_overlays':
                    setattr(space.overlay, field, False)
            if hasattr(space, 'show_reconstruction'):
                space.show_reconstruction = False
        yield Path(render.frame_path())
    finally:
        errors = []
        # 视频设置在 VIDEO 状态恢复，再恢复原 Media Type/格式/颜色，顺序不能反。
        for owner, values in ((render.ffmpeg, saved['video']), (image, saved['image']),
                              (render, saved['render']), (space.overlay, saved['overlay']),
                              (space, saved['space'])):
            for field, value in values.items():
                try:
                    setattr(owner, field, value)
                except Exception as error:
                    errors.append(f'{field}: {error}')
        scene.frame_set(saved['frame'][0], subframe=saved['frame'][1])
        if errors:
            raise RuntimeError('恢复 Playblast 临时设置失败：' + '; '.join(errors))


def capture_playblast(context, settings=None, blend_path=None, render_call=None):
    settings = settings or get_settings(context)
    scene, space = context.scene, context.space_data
    path = output_path(scene, settings, bpy.data.filepath if blend_path is None else blend_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with temporary_output(scene, space, settings, path) as movie:
        if render_call is None:
            region = next(r for r in context.area.regions if r.type == 'WINDOW')
            with context.temp_override(region=region):
                result = bpy.ops.render.opengl('EXEC_DEFAULT', animation=True, view_context=True)
        else:
            result = render_call()
        if 'FINISHED' not in result:
            raise RuntimeError('Playblast 未完成，已恢复原设置')
        if render_call is None and not movie.is_file():
            raise RuntimeError('没有找到生成的视频，请检查编码设置；已恢复原输出设置')
        settings.last_output = str(movie)
        player_warning = None
        if settings.pb_autoplay:
            try:
                _play_video()
            except RuntimeError as error:
                player_warning = str(error)
    return movie, player_warning


def _play_video():
    return bpy.ops.render.play_rendered_anim()


class _View3DOperator:
    @classmethod
    def poll(cls, context):
        return (getattr(context.area, 'type', None) == 'VIEW_3D'
                and context.scene is not None and context.scene.is_editable)


class RENDER_OT_playblast_visn(_View3DOperator, bpy.types.Operator):
    bl_idname = 'render.playblast_visn'
    bl_label = 'Playblast'
    bl_description = '用独立 Playblast 设置录制当前视图动画；完成或失败后恢复原输出设置'

    def execute(self, context):
        try:
            movie, warning = capture_playblast(context)
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'WARNING'} if warning else {'INFO'},
                    f'已生成 {movie}' + ('；播放器打开失败，请检查播放器偏好' if warning else ''))
        return {'FINISHED'}


class RENDER_OT_replay_playblast_visn(_View3DOperator, bpy.types.Operator):
    bl_idname = 'render.replay_playblast_visn'
    bl_label = '回放'
    bl_description = '回放当前 Playblast 路径、版本和帧范围对应的视频；保留原输出设置'

    def execute(self, context):
        settings = get_settings(context)
        try:
            path = output_path(context.scene, settings, bpy.data.filepath)
            with temporary_output(context.scene, context.space_data, settings, path) as movie:
                if not movie.is_file():
                    raise ValueError('当前设置对应的视频尚未生成，请先录制 Playblast')
                _play_video()
        except (ValueError, RuntimeError, OSError, TypeError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class WM_OT_open_playblast_folder_visn(_View3DOperator, bpy.types.Operator):
    bl_idname = 'wm.open_playblast_folder_visn'
    bl_label = '打开文件夹'

    def execute(self, context):
        try:
            folder = output_path(context.scene, get_settings(context), bpy.data.filepath).parent
            if not folder.is_dir():
                raise ValueError('Playblast 文件夹尚不存在，请先生成视频')
            bpy.ops.wm.path_open(filepath=str(folder))
        except (ValueError, RuntimeError, OSError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class RENDER_OT_playblast_version_visn(_View3DOperator, bpy.types.Operator):
    bl_idname = 'render.playblast_version_visn'
    bl_label = '调整 Playblast 版本'
    bl_options = {'REGISTER', 'UNDO'}
    delta: bpy.props.IntProperty(default=1, min=-1, max=1)

    def execute(self, context):
        settings = get_settings(context)
        settings.version_number = max(0, settings.version_number + self.delta) if self.delta else 1
        return {'FINISHED'}


def legacy_preferences(context):
    # 第三方旧插件标识，不是当前包名；当前包可为 pond_bekkan/Pond/bekkan_visn。
    entry = context.preferences.addons.get('playblast')
    return entry.preferences if entry and hasattr(entry.preferences, 'pb_format') else None


class RENDER_OT_import_playblast_settings_visn(_View3DOperator, bpy.types.Operator):
    bl_idname = 'render.import_playblast_settings_visn'
    bl_label = '导入原 Playblast 设置'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        old = legacy_preferences(context)
        if old is None:
            self.report({'WARNING'}, '请先启用原 Playblast 插件以读取旧设置')
            return {'CANCELLED'}
        settings = get_settings(context)
        for field in settings.bl_rna.properties.keys():
            if field.startswith('pb_') and field != 'pb_format' and hasattr(old, field):
                setattr(settings, field, getattr(old, field))
            elif field.startswith(('enable_', 'override_')) or field in {'hide_overlays', 'custom_folder', 'version_number'}:
                if hasattr(context.scene, field):
                    setattr(settings, field, getattr(context.scene, field))
        if old.pb_format in {'AVI_RAW', 'AVI_JPEG'}:
            settings.pb_container = 'AVI'
            settings.pb_video_codec = 'FFV1' if old.pb_format == 'AVI_RAW' else 'H264'
        self.report({'INFO'}, '已导入原 Playblast 设置；新设置跟随当前工程保存')
        return {'FINISHED'}


class OBJECT_OT_playblast_turnaround_visn(_View3DOperator, bpy.types.Operator):
    bl_idname = 'object.playblast_turnaround_visn'
    bl_label = '创建旋转相机'
    bl_description = '在世界原点创建独立的360度旋转相机组，不覆盖已有对象'
    bl_options = {'REGISTER', 'UNDO'}
    start_frame: bpy.props.IntProperty(name='起始帧', default=1)
    end_frame: bpy.props.IntProperty(name='结束帧', default=200)
    camera_distance: bpy.props.FloatProperty(name='相机距离', default=10, min=0.01)
    active_camera: bpy.props.BoolProperty(name='设为活跃相机', default=True)
    invert_direction: bpy.props.BoolProperty(name='反向旋转', default=False)
    interpolation_type: bpy.props.EnumProperty(name='插值', default='LINEAR', items=[
        ('LINEAR', 'Linear', ''), ('BEZIER', 'Bezier', ''), ('BACK', 'Back', '')])

    def invoke(self, context, event):
        self.start_frame, self.end_frame = context.scene.frame_start, context.scene.frame_end
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        if self.end_frame <= self.start_frame:
            self.report({'WARNING'}, '结束帧必须大于起始帧')
            return {'CANCELLED'}
        scene = context.scene
        collection = bpy.data.collections.new('Playblast Turnaround')
        scene.collection.children.link(collection)
        data = bpy.data.cameras.new('Playblast Turnaround Camera')
        camera = bpy.data.objects.new('Playblast Turnaround Camera', data)
        pivot = bpy.data.objects.new('Playblast Turnaround Pivot', None)
        mark_control_empty(pivot, 'playblast_turnaround')
        collection.objects.link(camera)
        collection.objects.link(pivot)
        camera.parent = pivot
        camera.location = (0, -self.camera_distance, 0)
        camera.rotation_euler = (math.pi / 2, 0, 0)
        pivot.empty_display_type = 'PLAIN_AXES'
        pivot.empty_display_size = 2
        pivot.rotation_euler.z = 0
        pivot.keyframe_insert('rotation_euler', index=2, frame=self.start_frame)
        pivot.rotation_euler.z = -math.tau if self.invert_direction else math.tau
        pivot.keyframe_insert('rotation_euler', index=2, frame=self.end_frame)
        action = pivot.animation_data.action
        curves = [curve for layer in getattr(action, 'layers', ()) for strip in layer.strips
                  for bag in getattr(strip, 'channelbags', ()) for curve in bag.fcurves]
        curves.extend(getattr(action, 'fcurves', ()))
        for curve in curves:
            for point in curve.keyframe_points:
                point.interpolation = self.interpolation_type
        scene.frame_start, scene.frame_end = self.start_frame, self.end_frame
        if self.active_camera:
            scene.camera = camera
        for obj in context.selected_objects:
            obj.select_set(False)
        pivot.select_set(True)
        context.view_layer.objects.active = pivot
        scene.frame_set(scene.frame_current)
        return {'FINISHED'}


_classes = (PlayblastSettingsVisn, RENDER_OT_playblast_visn, RENDER_OT_replay_playblast_visn,
            WM_OT_open_playblast_folder_visn, RENDER_OT_playblast_version_visn,
            RENDER_OT_import_playblast_settings_visn, OBJECT_OT_playblast_turnaround_visn)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.playblast_visn = bpy.props.PointerProperty(type=PlayblastSettingsVisn)


def unregister():
    del bpy.types.Scene.playblast_visn
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
