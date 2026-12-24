"""隔离 GUI：真实调用 P2E、一次撤销/重做，检查原父逆矩阵与集合。"""
import importlib
import json
import math
import os
from pathlib import Path
import sys
import traceback

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
OUT = ROOT / 'temp' / ('parent-to-empty-local-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
state = {'step': 0}

addon.register()
entry = bpy.context.preferences.addons.new()
entry.module = addon.__name__
addon.ui.apply_mode('BEKKAN')
if hasattr(bpy.context.preferences.view, 'show_splash'):
    bpy.context.preferences.view.show_splash = False
scene = bpy.data.scenes.new('P2E regression')
bpy.context.window.scene = scene
parent = bpy.data.objects.new('Original parent', None)
scene.collection.objects.link(parent)
parent.location = (15, 2, 0)
parent.rotation_euler.z = math.radians(30)
parent.scale = (2, 1.5, 1)
bpy.context.view_layer.update()
children = []
for i in range(3):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(4*i, 0, 0))
    child = bpy.context.object
    child.name = 'Child ' + str(i)
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_world.inverted()
    children.append(child)
extra = bpy.data.collections.new('Original extra collection')
scene.collection.children.link(extra)
extra.objects.link(children[0])
for selected in bpy.context.selected_objects:
    selected.select_set(False)
for child in children:
    child.select_set(True)
bpy.context.view_layer.objects.active = children[-1]
bpy.context.view_layer.update()
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.spaces.active.show_region_ui = True
area.spaces.active.region_3d.view_location = (4, 0, 0)
area.spaces.active.region_3d.view_distance = 20


def snapshot():
    bpy.context.view_layer.update()
    return {
        'objects': {obj.name: {
            'parent': obj.parent.name if obj.parent else None,
            'parent_type': obj.parent_type, 'bone': obj.parent_bone,
            'basis': tuple(x for row in obj.matrix_basis for x in row),
            'inverse': tuple(x for row in obj.matrix_parent_inverse for x in row),
            'world': tuple(x for row in obj.matrix_world for x in row),
            'channels': {field: tuple(getattr(obj, field))
                         for field in addon.core.hierarchy._P2E_TRANSFORM_FIELDS},
            'collections': tuple(sorted(col.name for col in obj.users_collection)),
        } for obj in bpy.context.scene.objects},
        'selected': tuple(sorted(obj.name for obj in bpy.context.selected_objects)),
        'active': bpy.context.active_object.name if bpy.context.active_object else None,
    }


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({
        'ok': ok, 'error': error, 'blender': bpy.app.version_string,
        'step': state['step'], 'before': state.get('before'),
        'after': state.get('after'), 'before_single': state.get('before_single'),
        'after_single': state.get('after_single'),
    }), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(area=area, region=region):
            if state['step'] == 0:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆'
                state['before'] = snapshot()
                bpy.ops.ed.undo_push(message='Before P2E')
            elif state['step'] == 1:
                assert bpy.ops.object.parent_to_empty_visn('INVOKE_DEFAULT', True) == {'FINISHED'}
                state['after'] = snapshot()
                empty = bpy.context.active_object
                assert empty.name not in state['before']['objects']
                assert empty.parent.name == 'Original parent'
                assert (empty.matrix_world.translation - Vector((4, 0, 0))).length < 1e-4
                for name, previous in state['before']['objects'].items():
                    current = state['after']['objects'][name]
                    assert all(abs(a-b) <= max(1e-5, abs(b)*1e-5)
                               for a, b in zip(current['world'], previous['world'])), name
                    if name.startswith('Child '):
                        assert current['parent'] == empty.name, name
                        assert abs(current['channels']['location'][0] - (4*int(name[-1])-4)) < 1e-4
                        assert addon.core.hierarchy._p2e_matrix_close(
                            bpy.data.objects[name].matrix_parent_inverse, Matrix.Identity(4))
                    else:
                        assert current['basis'] == previous['basis'], name
                assert state['after']['selected'] == (empty.name,)
            elif state['step'] == 2:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'grouped.png'))
                bpy.ops.ed.undo()
            elif state['step'] == 3:
                assert snapshot() == state['before'], (snapshot(), state['before'])
                bpy.ops.ed.redo()
            elif state['step'] == 4:
                assert snapshot() == state['after'], (snapshot(), state['after'])
                child = bpy.data.objects['Child 1']
                for selected in bpy.context.selected_objects:
                    selected.select_set(False)
                child.select_set(True)
                bpy.context.view_layer.objects.active = child
                child.location = (1, 2, 3)
                child.rotation_euler = (0.2, 0.3, 0.4)
                child.scale = (2, 1.5, 0.5)
                child.delta_location = (0.1, 0.2, 0.3)
                state['before_single'] = snapshot()
                bpy.ops.ed.undo_push(message='Before single P2E')
            elif state['step'] == 5:
                assert bpy.ops.object.parent_to_empty_visn('INVOKE_DEFAULT', True) == {'FINISHED'}
                state['after_single'] = snapshot()
                empty = bpy.context.active_object
                child = bpy.data.objects['Child 1']
                assert child.parent == empty and empty.parent.name == 'Empty'
                assert child.matrix_basis == child.matrix_parent_inverse == Matrix.Identity(4)
                assert tuple(child.location) == tuple(child.rotation_euler) == (0, 0, 0)
                assert tuple(child.scale) == (1, 1, 1)
                for name, previous in state['before_single']['objects'].items():
                    current = state['after_single']['objects'][name]
                    assert all(abs(a-b) <= max(1e-5, abs(b)*1e-5)
                               for a, b in zip(current['world'], previous['world'])), name
            elif state['step'] == 6:
                empty = bpy.context.active_object
                child = bpy.data.objects['Child 1']
                empty.select_set(False)
                child.select_set(True)
                bpy.context.view_layer.objects.active = child
                # 下一帧再拍图，避免属性编辑器仍显示刚才活跃的父级。
            elif state['step'] == 7:
                child = bpy.data.objects['Child 1']
                empty = child.parent
                bpy.ops.screen.screenshot(filepath=str(OUT / 'single-zero.png'))
                child.select_set(False)
                empty.select_set(True)
                bpy.context.view_layer.objects.active = empty
                bpy.ops.ed.undo()
            elif state['step'] == 8:
                assert snapshot() == state['before_single'], (snapshot(), state['before_single'])
                bpy.ops.ed.redo()
            else:
                assert snapshot() == state['after_single'], (snapshot(), state['after_single'])
                finish(True)
        state['step'] += 1
        return 1
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
