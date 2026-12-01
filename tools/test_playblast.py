"""隔离后台：5.x Media Type、成功/失败恢复、路径、缩放和分段Action。"""
import importlib
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
pb = importlib.import_module(ROOT.name + '.core.playblast')
OUT = ROOT / 'temp' / ('playblast-test-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)


def scalar_settings(owner):
    result = {}
    for prop in owner.bl_rna.properties:
        if prop.type in {'BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'}:
            value = getattr(owner, prop.identifier)
            result[prop.identifier] = tuple(value) if getattr(prop, 'is_array', False) else value
    return result


pb.register()
try:
    scene = bpy.context.scene
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
        space = bpy.context.space_data
        settings = scene.playblast_visn
        settings.pb_autoplay = False
        settings.pb_subfolder = False
        settings.pb_resize_percentage = 50
        settings.pb_overlays = 'ALL_EXCEPT_BACKGROUND_IMAGES'
        scene.frame_start, scene.frame_end = 1, 3
        scene.frame_set(2, subframe=0.25)
        scene.render.filepath = str(OUT / 'original.png')
        scene.render.resolution_x, scene.render.resolution_y = 101, 99
        scene.render.resolution_percentage = 73
        image = scene.render.image_settings
        for media, format, mode, depth in (
                ('IMAGE', 'PNG', 'RGBA', '16'), ('IMAGE', 'JPEG', 'RGB', '8'),
                ('MULTI_LAYER_IMAGE', 'OPEN_EXR_MULTILAYER', 'RGBA', '32'),
                ('VIDEO', 'FFMPEG', 'RGB', '8')):
            image.media_type, image.file_format = media, format
            image.color_mode, image.color_depth = mode, depth
            before = pb.snapshot_settings(scene, space)
            extra_image, extra_video = scalar_settings(image), scalar_settings(scene.render.ffmpeg)
            def fake_render():
                assert image.media_type == 'VIDEO' and image.file_format == 'FFMPEG'
                assert image.color_mode == 'RGB' and image.color_depth == '8'
                assert scene.render.resolution_percentage == 100
                assert scene.render.resolution_x % 2 == scene.render.resolution_y % 2 == 0
                scene.frame_set(3)
                return {'FINISHED'}
            movie, warning = pb.capture_playblast(bpy.context, settings, OUT / 'test.blend', fake_render)
            assert not warning and movie.suffix == '.mp4'
            assert pb.snapshot_settings(scene, space) == before
            assert scalar_settings(image) == extra_image
            actual_video = scalar_settings(scene.render.ffmpeg)
            assert actual_video == extra_video, {key: (value, actual_video[key])
                                                for key, value in extra_video.items() if value != actual_video[key]}
            def failing_render():
                scene.frame_set(3)
                raise RuntimeError('Injected render failure')
            try:
                pb.capture_playblast(bpy.context, settings, OUT / 'test.blend', failing_render)
                raise AssertionError('Expected failure')
            except RuntimeError as error:
                assert 'Injected' in str(error)
            assert pb.snapshot_settings(scene, space) == before
            print('PASS_RESTORE', media, format, mode, depth, movie.name)
        fields = {name: getattr(settings, name) for name in settings.bl_rna.properties.keys()
                  if name != 'rna_type'}
        bad = SimpleNamespace(**fields)
        bad.pb_video_codec = 'INVALID_CODEC'
        before = pb.snapshot_settings(scene, space)
        try:
            with pb.temporary_output(scene, space, bad, OUT / 'invalid.mp4'):
                raise AssertionError('Must fail before rendering')
        except TypeError:
            pass
        assert pb.snapshot_settings(scene, space) == before
        settings.enable_overrides = settings.enable_version = True
        settings.version_number = 7
        settings.pb_framerange = True
        assert pb.output_path(scene, settings, OUT / 'asset.blend').name == 'asset-0001-0003-v007.mp4'
        settings.enable_overrides = False
        settings.pb_output_options = 'PROYECT_RENDER_SETTINGS'
        assert pb.output_path(scene, settings, OUT / 'asset.blend').parent == OUT
        settings.pb_container, settings.pb_video_codec = 'QUICKTIME', 'QTRLE'
        settings.pb_show_environment = False
        before = pb.snapshot_settings(scene, space)
        with pb.temporary_output(scene, space, settings, OUT / 'alpha.mov'):
            assert image.color_mode == 'RGBA'
        assert pb.snapshot_settings(scene, space) == before
        original_objects = set(scene.objects)
        assert bpy.ops.object.playblast_turnaround_visn('EXEC_DEFAULT', start_frame=1, end_frame=9) == {'FINISHED'}
        pivot = bpy.context.active_object
        assert pivot not in original_objects and len(set(scene.objects) - original_objects) == 2
        action = pivot.animation_data.action
        curves = [curve for layer in action.layers for strip in layer.strips
                  for bag in strip.channelbags for curve in bag.fcurves]
        assert len(curves) == 1 and all(p.interpolation == 'LINEAR' for p in curves[0].keyframe_points)
        scene.frame_set(5)
        assert abs(pivot.rotation_euler.z - 3.14159265359) < 1e-5
        print('PASS_TURNAROUND', bpy.app.version_string)
        settings.pb_custom_name = 'Persistent PB'
        settings.pb_resize_percentage = 67
        saved_path = OUT / 'settings_roundtrip.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(saved_path))
        library_path = OUT / 'settings_library.blend'
        shutil.copyfile(saved_path, library_path)
        with bpy.data.libraries.load(str(library_path), link=False) as (source, loaded):
            loaded.scenes = [scene.name]
        assert loaded.scenes[0].playblast_visn.pb_custom_name == 'Persistent PB'
        assert loaded.scenes[0].playblast_visn.pb_resize_percentage == 67
        image.media_type, image.file_format = 'IMAGE', 'PNG'
        image.color_mode, image.color_depth = 'RGBA', '16'
        before = pb.snapshot_settings(scene, space)
        path = pb.output_path(scene, settings, bpy.data.filepath)
        with pb.temporary_output(scene, space, settings, path) as movie:
            movie.parent.mkdir(exist_ok=True, parents=True)
            movie.write_bytes(b'Playback fixture')
        calls = []
        original_player = pb._play_video
        def player():
            calls.append(image.media_type)
            assert image.file_format == 'FFMPEG'
            return {'FINISHED'}
        pb._play_video = player
        try:
            assert bpy.ops.render.replay_playblast_visn('EXEC_DEFAULT') == {'FINISHED'}
            assert calls == ['VIDEO']
            assert pb.snapshot_settings(scene, space) == before
            settings.pb_autoplay = True
            def failing_player():
                raise RuntimeError('Injected player failure')
            pb._play_video = failing_player
            movie, warning = pb.capture_playblast(bpy.context, settings, OUT / 'test.blend',
                                                 lambda: {'FINISHED'})
            assert 'Injected player failure' in warning
            assert pb.snapshot_settings(scene, space) == before
        finally:
            pb._play_video = original_player
            settings.pb_autoplay = False
        print('PASS_SETTINGS_PERSIST_AND_REPLAY')
        # 可选本机来源插件：仅读旧设置，不保存用户偏好，也不在来源目录生成 pyc。
        if (ROOT.parent / 'playblast' / '__init__.py').is_file():
            sys.dont_write_bytecode = True
            legacy = importlib.import_module('playblast')
            legacy.user_prefs.register()
            legacy.pt_popover.register()
            entry = bpy.context.preferences.addons.new()
            entry.module = 'playblast'
            try:
                old = pb.legacy_preferences(bpy.context)
                old.pb_custom_name = 'Legacy capture'
                old.pb_format = 'AVI_RAW'
                old.pb_resize_percentage = 83
                scene.enable_overrides = scene.enable_resolution = scene.enable_version = True
                scene.override_resolution_percentage = 71
                scene.version_number = 12
                old_before = scalar_settings(old)
                assert bpy.ops.render.import_playblast_settings_visn('EXEC_DEFAULT') == {'FINISHED'}
                assert settings.pb_custom_name == 'Legacy capture'
                assert settings.pb_resize_percentage == 83
                assert settings.pb_format == 'FFMPEG'
                assert settings.pb_system_folder == old.pb_system_folder == '//'
                assert settings.custom_folder == scene.custom_folder == '//'
                assert (settings.pb_container, settings.pb_video_codec) == ('AVI', 'FFV1')
                assert settings.enable_overrides and settings.enable_resolution and settings.enable_version
                assert settings.override_resolution_percentage == 71 and settings.version_number == 12
                assert scalar_settings(old) == old_before
                assert scene.override_resolution_percentage == 71 and scene.version_number == 12
                print('PASS_LEGACY_SETTINGS_IMPORT')
            finally:
                bpy.context.preferences.addons.remove(entry)
                legacy.pt_popover.unregister()
                legacy.user_prefs.unregister()
finally:
    pb.unregister()
print('PASS_PLAYBLAST', bpy.app.version_string)
