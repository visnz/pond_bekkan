"""隔离GUI：无原图的Metallic=.591，真实添加/撤销/重做、Value保值及渲染对照。"""
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
OUT = ROOT / 'temp' / ('detail-constant-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
assert addon_utils.enable(ROOT.name, default_set=True) is not None
addon = importlib.import_module(ROOT.name)
addon.ui.apply_mode('BEKKAN')
md = importlib.import_module(ROOT.name + '.core.material_detail')
scene = bpy.context.scene
obj = bpy.context.active_object
mat = bpy.data.materials.new('Constant UI')
mat.use_nodes = True
obj.data.materials.clear()
obj.data.materials.append(mat)
tree = mat.node_tree
shader = tree.nodes.get('Principled BSDF')
shader.inputs['Metallic'].default_value = 0.591
mat.material_detail_visn.channel = 'METALLIC'
for node in tree.nodes:
    node.select = node == shader
tree.nodes.active = shader
area = next(area for area in bpy.context.screen.areas if area.type == 'VIEW_3D')
area.type = 'NODE_EDITOR'
space = area.spaces.active
space.tree_type, space.shader_type = 'ShaderNodeTree', 'OBJECT'
space.path.clear()
space.path.start(tree)
scene.render.engine = 'CYCLES'
scene.cycles.device, scene.cycles.samples = 'CPU', 8
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = 128
scene.render.resolution_percentage = 100
scene.render.image_settings.media_type = 'IMAGE'
scene.render.image_settings.file_format = 'PNG'
scene.render.dither_intensity = 0
bpy.context.preferences.view.show_splash = False
state = {'step': 0}


def current():
    return bpy.data.materials['Constant UI']


def render(name):
    assert bpy.ops.render.render() == {'FINISHED'}
    path = OUT / (name + '.png')
    bpy.data.images['Render Result'].save_render(str(path))
    image = bpy.data.images.load(str(path), check_existing=False)
    pixels = list(image.pixels)
    bpy.data.images.remove(image)
    return pixels


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({**{key: value for key, value in state.items() if key != 'before'},
        'ok': ok, 'error': error, 'version': bpy.app.version_string}, indent=2), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            mat = current()
            if state['step'] == 0:
                assert md.root_material(bpy.context) == mat
                state['before'] = render('before')
                bpy.ops.ed.undo_push(message='Before constant detail')
            elif state['step'] == 1:
                with bpy.context.temp_override(region=next(r for r in area.regions if r.type == 'UI')):
                    assert bpy.ops.material.detail_visn('INVOKE_DEFAULT', True) == {'FINISHED'}
                assert len(mat.node_tree.nodes) == 9
                record, = md.operations(mat)
                state['id'] = record['id']
                original = next(node for node in mat.node_tree.nodes if node.get(md.channels.ROLE) == 'original_0')
                assert abs(original.outputs[0].default_value - 0.591) < 1e-6
                assert md.verify(mat, 'DATA', record['id'])['valid']
            elif state['step'] == 2:
                diff = [abs(a-b) for a,b in zip(render('after'), state['before'])]
                state['render_mae'], state['render_max'] = sum(diff) / len(diff), max(diff)
                assert state['render_mae'] < 0.0002 and state['render_max'] < 0.008
                assert bpy.ops.ed.undo() == {'FINISHED'}
            elif state['step'] == 3:
                assert len(mat.node_tree.nodes) == 2
                target = mat.node_tree.nodes['Principled BSDF'].inputs['Metallic']
                assert not target.is_linked and abs(target.default_value - 0.591) < 1e-6
                assert bpy.ops.ed.redo() == {'FINISHED'}
            elif state['step'] == 4:
                assert md.verify(mat, 'DATA', state['id'])['valid']
                assert len(mat.node_tree.nodes) == 9
                assert bpy.types.Operator.bl_rna_get_subclass_py('MATERIAL_OT_detail_cycle_visn') is None
                state['undo_redo'] = True
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'constant.blend'))
            else:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'interface.png'))
                finish(True)
        state['step'] += 1
        return 1
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
