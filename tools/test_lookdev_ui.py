"""隔离GUI：真实入口、渲染、撤销/重做、Outliner上下文、模式切换与持久化。"""
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
ld = importlib.import_module(ROOT.name + '.core.lookdev')
OUT = ROOT / 'temp' / ('lookdev-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
entry = bpy.context.preferences.addons.new()
entry.module = ROOT.name
addon.register()
entry.preferences.mode = 'BEKKAN'
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash = False
bpy.context.preferences.edit.use_global_undo = True
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
outliner = next(a for a in bpy.context.screen.areas if a.type == 'OUTLINER')
source = bpy.context.scene
source.name = 'Main Render'
source.render.engine = 'CYCLES'
source.cycles.device = 'CPU'
source.cycles.samples = 24
source.render.resolution_x, source.render.resolution_y = 768, 512
source.render.resolution_percentage = 100
source.render.filepath = str(OUT / 'preview.png')
source.render.image_settings.media_type = 'IMAGE'
source.render.image_settings.file_format = 'PNG'
source.render.film_transparent = False
source.world.use_nodes = True
source.world.node_tree.nodes.get('Background').inputs['Strength'].default_value = 0.15
asset = bpy.data.collections.new('Lookdev Test Asset')
source.collection.children.link(asset)


def material(name, color, metal, rough):
    data = bpy.data.materials.new(name)
    data.use_nodes = True
    node = data.node_tree.nodes.get('Principled BSDF')
    node.inputs['Base Color'].default_value = (*color, 1)
    node.inputs['Metallic'].default_value = metal
    node.inputs['Roughness'].default_value = rough
    return data


for mode in range(3):
    if mode == 0:
        bpy.ops.mesh.primitive_monkey_add(location=(0, 0.5, 1.1))
        obj = bpy.context.object
        subdivision = obj.modifiers.new('Subdivision', 'SUBSURF')
        subdivision.levels = subdivision.render_levels = 2
        data = material('Copper', (0.6, 0.23, 0.08), 0.8, 0.22)
    elif mode == 1:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.6,
                                           location=(-1.6, -0.3, 0.6))
        obj = bpy.context.object
        data = material('Blue matte', (0.035, 0.15, 0.25), 0, 0.4)
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.5,
                                           location=(1.5, -0.7, 0.5))
        obj = bpy.context.object
        data = material('Chrome', (0.7, 0.7, 0.7), 1, 0.12)
    for collection in list(obj.users_collection):
        collection.objects.unlink(obj)
    asset.objects.link(obj)
    obj.data.materials.append(data)
    for polygon in obj.data.polygons:
        polygon.use_smooth = True
bpy.context.view_layer.active_layer_collection = next(
    layer for layer in bpy.context.view_layer.layer_collection.children if layer.collection == asset)
state = {'step': 0, 'original_objects': sorted(obj.name for obj in source.objects)}


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({**state, 'ok': ok, 'error': error,
        'version': bpy.app.version_string}, ensure_ascii=False, indent=2), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            step = state['step']
            if step == 0:
                bpy.ops.ed.undo_push(message='Before Lookdev')
                assert bpy.ops.scene.collection_lookdev_visn('INVOKE_DEFAULT', True) == {'FINISHED'}
                state['lookdev'] = bpy.context.scene.name
                assert bpy.context.scene.world == bpy.data.scenes['Main Render'].world
                assert bpy.context.scene.collection.children.get('Lookdev Test Asset') == bpy.data.collections['Lookdev Test Asset']
            elif step == 1:
                assert bpy.ops.render.render('EXEC_DEFAULT', write_still=True) == {'FINISHED'}
                assert (OUT / 'preview.png').is_file()
                state['rendered'] = True
            elif step == 2:
                assert bpy.ops.ed.undo() == {'FINISHED'}
            elif step == 3:
                assert bpy.data.scenes.get(state['lookdev']) is None
                assert bpy.context.scene.name == 'Main Render'
                assert bpy.ops.ed.redo() == {'FINISHED'}
            elif step == 4:
                look = bpy.data.scenes[state['lookdev']]
                assert bpy.context.scene == look
                assert look.world == bpy.data.scenes['Main Render'].world
                assert look.collection.children['Lookdev Test Asset'] == bpy.data.collections['Lookdev Test Asset']
                state['undo_redo'] = True
                source = bpy.data.scenes['Main Render']
                assert sorted(obj.name for obj in source.objects) == state['original_objects']
                bpy.context.window.scene = source
                with bpy.context.temp_override(area=outliner, selected_ids=[bpy.data.collections['Lookdev Test Asset']]):
                    assert ld.selected_collections(bpy.context) == [bpy.data.collections['Lookdev Test Asset']]
                    assert bpy.ops.scene.collection_lookdev_visn('INVOKE_DEFAULT', True) == {'FINISHED'}
                assert bpy.context.scene != look
                state['outliner_context'] = True
                addon.ui.apply_mode('POND')
                assert ld.SCENE_OT_collection_lookdev_visn.is_registered
                assert bpy.types.Panel.bl_rna_get_subclass_py('VIEW3D_PT_stage_visn') is None
                addon.ui.apply_mode('BEKKAN')
                assert bpy.types.Panel.bl_rna_get_subclass_py('VIEW3D_PT_stage_visn')
                state['mode_switch'] = True
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'lookdev.blend'))
                # 展开已有搭建面板，确保新增按钮经过真实 draw 路径。
                assert 'CANCELLED' not in bpy.ops.wm.call_panel(name='BEKKAN_PT_stage_setup', keep_open=True)
            else:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'interface.png'))
                finish(True)
        state['step'] += 1
        return 1
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
