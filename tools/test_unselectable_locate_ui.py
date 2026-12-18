"""隔离GUI：不可选列表状态、大纲定位、局部视图/集合排除及显隐状态保留。"""
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
core = importlib.import_module(ROOT.name + '.core.unselectable')
ui = importlib.import_module(ROOT.name + '.ui.bekkan.unselectable_panel')
OUT = ROOT / 'temp' / ('unselectable-locate-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
core.register()
bpy.context.preferences.view.show_splash = False
ui.BEKKAN_PT_unselectable.bl_options = set()
ui.register()
window = bpy.context.window
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
area.spaces.active.show_region_ui = True
scene = window.scene
for obj in list(scene.objects):
    bpy.data.objects.remove(obj, do_unlink=True)


def new(name, collection=None):
    obj = bpy.data.objects.new(name, None)
    (collection or scene.collection).objects.link(obj)
    obj.hide_select = True
    return obj


normal = new('01_Normal 正常')
hidden = new('02_Hidden 隐藏')
hidden.hide_set(True)
outside = new('03_Local 局部外')
excluded_collection = bpy.data.collections.new('Excluded 排除集合')
scene.collection.children.link(excluded_collection)
excluded = new('04_Excluded 层外', excluded_collection)
locked_collection = bpy.data.collections.new('Locked 禁选集合')
scene.collection.children.link(locked_collection)
locked_collection.hide_select = True
locked = new('05_Collection 集合禁选', locked_collection)
bpy.context.view_layer.update()
excluded_layer = bpy.context.view_layer.layer_collection.children[excluded_collection.name]
excluded_layer.exclude = True
bpy.context.view_layer.update()
normal.hide_select = False
normal.select_set(True)
bpy.context.view_layer.objects.active = normal
state = {'phase': 0, 'results': [], 'ticks': 0}


def snapshot():
    return {'objects': [(o.name, o.hide_select, o.hide_viewport, o.hide_get(), o.bekkan_selection_adjusting,
                         o.local_view_get(area.spaces.active)) for o in (normal, hidden, outside, locked)],
            'excluded': excluded_layer.exclude, 'collection_lock': locked_collection.hide_select,
            'local_view': bool(area.spaces.active.local_view)}


def shot(name):
    with bpy.context.temp_override(window=window):
        bpy.ops.screen.screenshot(filepath=str(OUT / (name + '.png')))


def advance():
    try:
        state['ticks'] += 1
        assert state['ticks'] < 60
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(window=window, area=area, region=region):
            if state['phase'] == 0:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆管理'
                assert bpy.ops.view3d.localview(frame_selected=False) == {'FINISHED'}
                normal.hide_select = True
                area.tag_redraw()
                state['phase'] = 1
            elif state['phase'] == 1:
                state['statuses'] = {o.name: core.access_status(bpy.context, o)[0]
                                     for o in (normal, hidden, outside, excluded, locked)}
                assert state['statuses'][hidden.name] == '隐藏'
                assert state['statuses'][outside.name] == '局部视图外'
                assert state['statuses'][excluded.name] == '视图层外'
                shot('panel_states')
                state['before'] = snapshot()
                state['phase'] = 2
            elif state['phase'] in (2, 3, 4):
                obj = (hidden, outside, excluded)[state['phase'] - 2]
                assert bpy.ops.object.manage_unselectable_visn(target_uid=str(obj.session_uid), action='EDIT') == {'FINISHED'}
                assert snapshot() == state['before']
                state['results'].append(obj.name)
                state['phase'] += 1
            elif state['phase'] == 5:
                shot('excluded_located')
                outline = next(a for a in window.screen.areas if a.type == 'OUTLINER')
                assert outline.spaces.active.display_mode == 'SCENES'
                assert outline.spaces.active.filter_text == excluded.name
                # 回到普通视图后，原本正常的对象仍按既有逻辑解锁、激活及切换显示。
                assert bpy.ops.view3d.localview(frame_selected=False) == {'FINISHED'}
                assert bpy.ops.object.manage_unselectable_visn(target_uid=str(normal.session_uid), action='EDIT') == {'FINISHED'}
                assert bpy.context.active_object == normal and normal.select_get()
                assert not normal.hide_select and normal.bekkan_selection_adjusting
                assert normal.display_type == 'TEXTURED'
                state['phase'] = 6
            else:
                shot('normal_activated')
                (OUT / 'result.json').write_text(json.dumps({**state, 'ok': True, 'version': bpy.app.version_string},
                                                           ensure_ascii=False, indent=2), encoding='utf-8')
                os._exit(0)
        return .6
    except Exception:
        (OUT / 'result.json').write_text(json.dumps({**state, 'ok': False, 'error': traceback.format_exc()},
                                                   ensure_ascii=False, indent=2), encoding='utf-8')
        os._exit(1)


bpy.app.timers.register(advance, first_interval=1)
