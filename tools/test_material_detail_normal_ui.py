"""隔离GUI：真实法线资产、三BSDF记忆、渲染旁路/贡献、撤销/重做和保存。"""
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
OUT = ROOT / 'temp' / ('normal-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
assert addon_utils.enable(ROOT.name, default_set=True) is not None
addon = importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode = 'BEKKAN'
addon.ui.apply_mode('BEKKAN')
md = importlib.import_module(ROOT.name + '.core.material_detail')
mat = bpy.data.materials.new('Normal UI material')
mat.use_nodes = True
obj = bpy.context.active_object
obj.data.materials.clear()
obj.data.materials.append(mat)
tree = mat.node_tree
a = tree.nodes.get('Principled BSDF')
a.name = 'A'
b, c = tree.nodes.new('ShaderNodeBsdfDiffuse'), tree.nodes.new('ShaderNodeBsdfPrincipled')
b.name, c.name = 'B', 'C'
a.location, b.location, c.location = (0, 100), (0, -800), (450, -800)
tree.nodes.get('Material Output').location = (400, 100)
noise, bump = tree.nodes.new('ShaderNodeTexNoise'), tree.nodes.new('ShaderNodeBump')
noise.location, bump.location = (-1100, 200), (-750, 200)
bump.inputs['Strength'].default_value, bump.inputs['Distance'].default_value = .35, .05
tree.links.new(noise.outputs['Fac'], bump.inputs['Height'])
tree.links.new(bump.outputs['Normal'], a.inputs['Normal'])
tree.links.new(bump.outputs['Normal'], b.inputs['Normal'])
image = bpy.data.images.new('00_detail_normal_fixture', width=8, height=8)
image.generated_color = (.7, .4, 1, 1)
image.colorspace_settings.name = 'Non-Color'
settings = mat.material_detail_visn
settings.channel, settings.borrow_a, settings.image_a = 'NORMAL', False, image
settings.normal_asset_file = os.environ['VISN_TEST_NORMAL_ASSET']
for node in tree.nodes:
    node.select = node == a
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.type = 'NODE_EDITOR'
space = area.spaces.active
space.tree_type, space.shader_type = 'ShaderNodeTree', 'OBJECT'
space.path.clear()
space.path.start(tree)
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device, scene.cycles.samples = 'CPU', 8
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = 128
scene.render.resolution_percentage = 100
scene.render.image_settings.media_type, scene.render.image_settings.file_format = 'IMAGE', 'PNG'
scene.render.dither_intensity = 0
bpy.context.preferences.view.show_splash = False
state = {'step': 0, 'original_nodes':len(tree.nodes)}


def current():
    return bpy.data.materials['Normal UI material']


def select(mat, name=None):
    for node in mat.node_tree.nodes:
        node.select = node.name == name


def render(name):
    assert bpy.ops.render.render() == {'FINISHED'}
    path = OUT / (name + '.png')
    bpy.data.images['Render Result'].save_render(str(path))
    image = bpy.data.images.load(str(path), check_existing=False)
    pixels = list(image.pixels)
    bpy.data.images.remove(image)
    return pixels


def add():
    with bpy.context.temp_override(region=next(r for r in area.regions if r.type == 'UI')):
        assert bpy.ops.material.detail_visn('INVOKE_DEFAULT', True) == {'FINISHED'}


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({**{k:v for k,v in state.items() if k != 'pixels'},
        'ok':ok,'error':error,'version':bpy.app.version_string}, indent=2), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    global md
    try:
        with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            mat = current()
            if state['step'] == 0:
                assert md.root_material(bpy.context) == mat
                state['pixels'] = render('before')
                bpy.ops.ed.undo_push(message='Before normal detail')
            elif state['step'] == 1:
                add()
                assert len(mat.node_tree.nodes) == state['original_nodes'] + 7
                state['first'] = md.operations(mat)[0]['id']
                assert mat.material_detail_visn.remembered_target == 'A'
            elif state['step'] == 2:
                diff = [abs(a-b) for a,b in zip(render('after'), state['pixels'])]
                state['neutral_mae'], state['neutral_max'] = sum(diff)/len(diff), max(diff)
                assert state['neutral_mae'] < .0002 and state['neutral_max'] < .008
                assert bpy.ops.ed.undo() == {'FINISHED'}
            elif state['step'] == 3:
                assert len(mat.node_tree.nodes) == state['original_nodes']
                assert not mat.material_detail_visn.target_uuid
                assert mat.node_tree.nodes['A'].inputs['Normal'].links[0].from_node.type == 'BUMP'
                assert bpy.ops.ed.redo() == {'FINISHED'}
            elif state['step'] == 4:
                assert md.verify(mat, 'DATA', state['first'])['valid']
                assert mat.material_detail_visn.remembered_target == 'A'
                select(mat)
                assert md.shader_target(mat).name == 'A'
                select(mat, 'B')
                add()
                select(mat)
                assert md.shader_target(mat).name == 'B'
                add()
                assert len(md.operations(mat)) == 3
                assert all(md.verify(mat, op['kind'], op['id'])['valid'] for op in md.operations(mat))
                state['undo_redo_and_target_switch'] = True
            elif state['step'] == 5:
                select(mat)
                importlib.import_module(ROOT.name + '.core.debug')._reload_addon_from_disk()
                md = importlib.import_module(ROOT.name + '.core.material_detail')
                assert md.shader_target(mat).name == 'B'
                assert all(md.verify(mat, op['kind'], op['id'])['valid'] for op in md.operations(mat))
                state['target_after_reload'] = True
                blend = mat.node_tree.nodes['A'].inputs['Normal'].links[0].from_node
                blend.inputs['B 强度'].default_value = 1
                diff = [abs(a-b) for a,b in zip(render('contribution'), state['pixels'])]
                state['contribution_mae'] = sum(diff)/len(diff)
                assert state['contribution_mae'] > .0005
                select(mat)
                assert md.shader_target(mat).name == 'B'
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'normal.blend'))
                library = md.channels
                first_nodes = [node for node in mat.node_tree.nodes if node.get(library.OWNER) == state['first']]
                for node in mat.node_tree.nodes:
                    node.select = node in first_nodes or node.name == 'A' or node.type == 'BUMP'
                bpy.ops.node.view_selected()
            else:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'interface.png'))
                finish(True)
        state['step'] += 1
        return 1
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
