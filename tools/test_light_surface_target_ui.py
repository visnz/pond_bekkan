"""独立 GUI：复用区域灯、真实操作器 Undo/Redo 与持续朝向表面目标。"""
import json
import os
from pathlib import Path
import sys
import traceback

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_light_surface_target import addon, helper, fixture

OUT = ROOT / 'temp' / ('light-surface-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
(OUT / 'result.json').write_text('{"ok":false,"status":"running"}', encoding='utf-8')
addon.ui.bekkan.light_compose_panel.BEKKAN_PT_light_compose.bl_options = set()
addon.register()
entry = bpy.context.preferences.addons.new()
entry.module = addon.__name__
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash = False
scene, light, child, front = fixture()
state = {'step': 0, 'light': light.name, 'child': child.name, 'uid': light.session_uid}
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.spaces.active.show_region_ui = True
properties = next(a for a in bpy.context.screen.areas if a.type == 'PROPERTIES')
properties.spaces.active.context = 'CONSTRAINT'


def snapshot():
    obj = bpy.data.objects[state['light']]
    return (obj.session_uid, obj.parent.name if obj.parent else None,
            tuple(tuple(row) for row in obj.matrix_world), helper._p2e_transform_state(obj),
            obj.data.name, obj.data.energy, obj.data.size, obj.data.size_y,
            tuple((c.type, c.target.name if c.target else None) for c in obj.constraints),
            tuple(sorted(o.name for o in bpy.context.scene.objects)))


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({'ok': ok, 'version': bpy.app.version_string,
        'step': state['step'], 'error': error}), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            step = state['step']
            obj = bpy.data.objects[state['light']]
            if step == 0:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆'
                bpy.ops.view3d.view_all(center=False)
                state['before'] = snapshot()
                bpy.ops.ed.undo_push(message='Before surface center light')
                assert bpy.ops.object.add_light_with_constraint('EXEC_DEFAULT', True) == {'FINISHED'}
                assert obj.session_uid == state['uid'] and obj.parent
                assert (obj.parent.matrix_world.translation - Vector((1, 2, 0))).length < 1e-5
                state['after'] = snapshot()
            elif step == 1:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'surface_center_light.png'))
                bpy.ops.ed.undo()
            elif step == 2:
                assert snapshot() == state['before']
                bpy.ops.ed.redo()
            elif step == 3:
                assert snapshot() == state['after']
                obj.location.x += 1.5
                bpy.context.view_layer.update()
                axis = obj.matrix_world.to_3x3() @ Vector((0, 0, -1))
                desired = obj.parent.matrix_world.translation - obj.matrix_world.translation
                assert axis.normalized().dot(desired.normalized()) > .99999
                assert obj.data.energy == 725 and obj.data.type == 'AREA'
                assert bpy.data.objects[state['child']].parent == obj
                finish(True)
        state['step'] += 1
        return .8
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
