"""隔离 GUI：Image 模式实际导出两帧 H.264、设置恢复、MP4尺寸/帧数及面板。"""
import importlib
import json
import os
from pathlib import Path
import struct
import sys
import traceback

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
pb = importlib.import_module(ROOT.name + '.core.playblast')
OUT = ROOT / 'temp' / ('playblast-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
state = {'step': 0}
assert addon_utils.enable(ROOT.name, default_set=True) is not None
assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_playblast')
state['integration_checked'] = True
bpy.context.preferences.view.show_splash = False
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 2
scene.frame_set(2)
scene.render.filepath = str(OUT / 'original.png')
scene.render.resolution_x = scene.render.resolution_y = 128
scene.render.resolution_percentage = 57
scene.render.image_settings.media_type = 'IMAGE'
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGBA'
scene.render.image_settings.color_depth = '16'
settings = scene.playblast_visn
settings.pb_autoplay = False
settings.pb_resize_percentage = 50
settings.settings_expanded = True
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.spaces.active.show_region_ui = True
properties = next(a for a in bpy.context.screen.areas if a.type == 'PROPERTIES')
properties.spaces.active.context = 'OUTPUT'
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'viewport_test.blend'))


def video_info(path):
    data = path.read_bytes()
    assert data[4:8] == b'ftyp', 'Not an MP4 container'
    dimensions = None
    offset = 0
    while True:
        offset = data.find(b'avc1', offset)
        assert offset != -1, 'Missing H.264 video entry'
        size = struct.unpack('>I', data[offset-4:offset])[0]
        if size >= 86 and offset-4+size <= len(data):
            dimensions = struct.unpack('>HH', data[offset+28:offset+32])
            break
        offset += 4
    offset = data.find(b'stsz')
    assert offset != -1
    frames = struct.unpack('>I', data[offset+12:offset+16])[0]
    return {'bytes': len(data), 'width': dimensions[0], 'height': dimensions[1], 'frames': frames}


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({
        'ok': ok, 'error': error, 'step': state['step'], 'blender': bpy.app.version_string,
        'video': state.get('video'), 'output': state.get('output'),
        'integration_checked': state.get('integration_checked', False),
        'ui_restart_checked': state.get('ui_restart_checked', False),
    }, ensure_ascii=False), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            if state['step'] == 0:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆'
                state['before'] = pb.snapshot_settings(scene, area.spaces.active)
            elif state['step'] == 1:
                assert bpy.ops.render.playblast_visn('EXEC_DEFAULT') == {'FINISHED'}
                assert pb.snapshot_settings(scene, area.spaces.active) == state['before']
                output = Path(settings.last_output)
                assert output.is_file()
                state['output'] = str(output)
                state['video'] = video_info(output)
                assert (state['video']['width'], state['video']['height'], state['video']['frames']) == (64,64,2)
            elif state['step'] == 2:
                value = settings.pb_resize_percentage
                addon.ui.unregister()
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_playblast') is None
                assert bpy.ops.render.playblast_visn.get_rna_type()
                assert scene.playblast_visn.pb_resize_percentage == value
                addon.ui.register()
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_playblast')
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_playblast_popover')
                screen = bpy.context.window_manager.keyconfigs.addon.keymaps['Screen']
                for op in ('render.playblast_visn', 'render.replay_playblast_visn'):
                    assert sum(k.idname == op for k in screen.keymap_items) == 1
                state['ui_restart_checked'] = True
                assert 'CANCELLED' not in bpy.ops.wm.call_panel(
                    name='BEKKAN_PT_playblast_popover', keep_open=True)
            else:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'playblast-image-mode.png'))
                finish(True)
        state['step'] += 1
        return 1
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
