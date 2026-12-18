"""独立 GUI：模式菜单入口、执行报告、保留模式与撤销重做。"""
import json
import os
from pathlib import Path
import sys
import traceback

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_workspace_setup_modes import addon, setup, custom_render_settings, render_snapshot
from test_workspace_setup import new_scene, assert_settings, assert_bootstrap

OUT = ROOT / 'temp' / ('setup-modes-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
state = {'step': 0}
addon.ui.bekkan.panels.VIEW3D_PT_stage_visn.bl_options = set()
addon.ui.bekkan.panels.BEKKAN_PT_stage_setup.bl_options = set()
report_class = addon.ui.bekkan.panels.BEKKAN_OT_workspace_setup_report
original_invoke = report_class.invoke


def capture(self, context, event):
    state['report'] = json.loads(self.report_json) if self.report_json else setup.last_setup_report(context.scene)
    return original_invoke(self, context, event)


report_class.invoke = capture
addon.register()
entry = bpy.context.preferences.addons.new()
entry.module = addon.__name__
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash = False
if setup.scene_setup_mode(bpy.context.scene) != 'DEFAULT':
    new_scene('GUI empty bootstrap')
custom_render_settings(bpy.context.scene)
bpy.context.scene.lock_frame_selection_to_range = False
bpy.data.use_autopack = False
window = bpy.context.window
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
area.spaces.active.show_region_ui = True


def snapshot():
    scene = bpy.context.scene
    return (render_snapshot(scene),
            {o.name: (o.type, tuple(o.location)) for o in scene.objects},
            scene.world.name if scene.world else None,
            scene.camera.name if scene.camera else None,
            scene.lock_frame_selection_to_range)


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({
        'ok': ok, 'version': bpy.app.version_string, 'step': state['step'], 'error': error,
        'checks': ['setup_mode_enum', 'viewport_only_report_draw', 'preserve_report_draw',
                   'preserve_render_settings', 'undo_redo', 'full_mode_switch'],
    }, ensure_ascii=False), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(window=window, area=area, region=region):
            step = state['step']
            if step == 0:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆'
                enum = bpy.ops.view3d.setup_workspace_visn.get_rna_type().properties['setup_mode']
                assert {e.identifier for e in enum.enum_items} == {'FULL', 'PRESERVE_RENDER', 'VIEWPORT_ONLY'}
                assert enum.default == 'FULL'
                state['before'] = snapshot()
                assert bpy.ops.view3d.setup_workspace_visn('EXEC_DEFAULT', True,
                    setup_mode='VIEWPORT_ONLY') == {'FINISHED'}
                assert snapshot() == state['before'] and not bpy.data.use_autopack
                assert state['report']['setup_mode'] == 'VIEWPORT_ONLY'
                bpy.ops.ed.undo_push(message='Before preserve setup')
            elif step == 1:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'viewport_only_report.png'))
                assert bpy.ops.view3d.setup_workspace_visn('EXEC_DEFAULT', True,
                    setup_mode='PRESERVE_RENDER') == {'FINISHED'}
                assert render_snapshot(bpy.context.scene) == state['before'][0]
                assert_bootstrap(bpy.context.scene)
                assert state['report']['setup_mode'] == 'PRESERVE_RENDER'
                assert {e['label'] for e in state['report']['changed']} == {'自动打包资源', '限制到帧范围'}
                state['after'] = snapshot()
            elif step == 2:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'preserve_report.png'))
                bpy.ops.ed.undo()
            elif step == 3:
                assert snapshot() == state['before']
                # 文件级自动打包标记不属于 Blender 的场景撤销栈。
                assert bpy.data.use_autopack
                bpy.ops.ed.redo()
            elif step == 4:
                assert snapshot() == state['after']
                assert bpy.ops.view3d.setup_workspace_visn('EXEC_DEFAULT', True,
                    setup_mode='FULL') == {'FINISHED'}
                assert_settings(bpy.context.scene, 'CYCLES')
                assert state['report']['setup_mode'] == 'FULL'
            else:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'full_report.png'))
                finish(True)
        state['step'] += 1
        return .8
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
