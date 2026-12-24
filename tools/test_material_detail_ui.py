"""隔离 GUI：双来源、叠层不跳视图、撤销/保存/重载和 Mix0 渲染对照。"""
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import addon_utils
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
OUT = ROOT / 'temp' / ('material-detail-ui-' + str(bpy.app.version[1]))
ASSETS = OUT / 'assets'
ASSETS.mkdir(parents=True, exist_ok=True)
assert addon_utils.enable(ROOT.name, default_set=True) is not None
bpy.context.preferences.addons[ROOT.name].preferences.mode = 'BEKKAN'
addon.ui.apply_mode('BEKKAN')
md = importlib.import_module(ROOT.name + '.core.material_detail')
bpy.context.preferences.view.show_splash = False
obj = bpy.context.scene.objects['Cube']
material = bpy.data.materials.new('UI Detail Material')
material.use_nodes = True
obj.data.materials.clear()
obj.data.materials.append(material)
tree = material.node_tree
shader = tree.nodes.get('Principled BSDF')
image = bpy.data.images.new('Original blue', width=8, height=8)
image.generated_color = (0.08, 0.3, 0.6, 1)
texture = tree.nodes.new('ShaderNodeTexImage')
texture.image = image
texture.location = (-500, 200)
tree.links.new(texture.outputs['Color'], shader.inputs['Base Color'])
candidate = bpy.data.images.new('00_detail_Red candidate', width=8, height=8)
candidate.generated_color = (0.8, 0.01, 0.01, 1)
other = bpy.data.objects.new('Other active object', obj.data.copy())
bpy.context.collection.objects.link(other)
other.location.x = 100
other.data.materials.clear()
other_material = bpy.data.materials.new('Other material, unchanged')
other_material.use_nodes = True
other.data.materials.append(other_material)
fixture = bpy.data.images.new('Scratch fixture', width=128, height=128)
ys, xs = np.indices((128, 128))
for index in range(12):
    pixels = np.zeros((128, 128, 4), dtype=np.float32)
    pixels[:, :, 3] = 1
    strokes = ((xs - (index + 1) * 0.15 * ys) % (8 + index * 2)) < (1 + index % 3)
    pixels[strokes, :3] = 1
    fixture.pixels.foreach_set(pixels.reshape(-1))
    fixture.save_render(str(ASSETS / f'00_detail_scratch-{index:02d}.png'))
bpy.data.images.remove(fixture)
(ASSETS / 'description.json').write_text('{"description":"Shader Agent chooses the use"}', encoding='utf-8')
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.type = 'NODE_EDITOR'
space = area.spaces.active
space.tree_type, space.shader_type = 'ShaderNodeTree', 'OBJECT'
space.show_region_ui = True
space.path.clear()
space.path.start(tree)
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = 8
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = 128
scene.render.resolution_percentage = 100
scene.render.image_settings.media_type = 'IMAGE'
scene.render.image_settings.file_format = 'PNG'
scene.render.dither_intensity = 0
state = {'step': 0, 'material': material.name, 'candidate_colorspace_before':candidate.colorspace_settings.name}


def current():
    return bpy.data.materials[state['material']]


def select_shader(mat):
    shader = mat.node_tree.nodes['Principled BSDF']
    for node in mat.node_tree.nodes:
        node.select = node == shader
    mat.node_tree.nodes.active = shader


select_shader(material)


def snapshot(mat):
    return {'nodes': [(n.name, n.label, n.bl_idname, n.get(md.color.OWNER), n.get(md.channels.OWNER))
                      for n in mat.node_tree.nodes],
            'links': sorted((l.from_node.name, l.from_socket.identifier, l.to_node.name,
                             l.to_socket.identifier) for l in mat.node_tree.links)}


def render(name):
    assert bpy.ops.render.render('EXEC_DEFAULT') == {'FINISHED'}
    path = OUT / (name + '.png')
    bpy.data.images['Render Result'].save_render(str(path))
    image = bpy.data.images.load(str(path), check_existing=False)
    pixels = list(image.pixels)
    bpy.data.images.remove(image)
    return pixels


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({**{k: v for k, v in state.items() if k != 'before_pixels'},
        'ok': ok, 'error': error, 'version': bpy.app.version_string}, ensure_ascii=False, indent=2), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def add_from_sidebar():
    with bpy.context.temp_override(region=next(r for r in area.regions if r.type == 'UI')):
        assert bpy.ops.material.detail_visn('INVOKE_DEFAULT', True, action='ADD') == {'FINISHED'}


def advance():
    global md
    try:
        with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            step = state['step']
            mat = current()
            settings = mat.material_detail_visn
            if step == 0:
                assert md.root_material(bpy.context) == mat
                space.pin = True
                bpy.context.view_layer.objects.active = other
                state['other_before'] = snapshot(other_material)
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_material_detail')
                gallery = importlib.import_module(ROOT.name + '.ui.bekkan.material_detail_gallery')
                graph_before = snapshot(mat)
                gallery._items(mat, bpy.context)
                mat.detail_gallery_visn = 'file_' + str(candidate.session_uid)
                assert settings.image_a == candidate and not settings.borrow_a
                assert bpy.ops.wm.detail_refresh_previews_visn() == {'FINISHED'}
                assert gallery.icon(candidate) > 0 and snapshot(mat) == graph_before
                state['current_source'] = True
                state['before_pixels'] = render('before')
            elif step == 1:
                assert md.root_material(bpy.context) == mat
                state['before'] = snapshot(mat)
                state['positions_before'] = {node.name: list(node.location) for node in mat.node_tree.nodes}
                region = next(region for region in area.regions if region.type == 'WINDOW')
                state['view_before'] = [*region.view2d.region_to_view(0,0),
                    *region.view2d.region_to_view(region.width,region.height)]
                bpy.ops.ed.undo_push(message='Before material detail')
            elif step == 2:
                add_from_sidebar()
                state['after'] = snapshot(mat)
                state['positions_after'] = {name:list(mat.node_tree.nodes[name].location) for name in state['positions_before']}
                assert len(md.layer_units(mat)) == 1 and len(mat.node_tree.nodes) == 9
                assert bpy.data.images['00_detail_Red candidate'].colorspace_settings.name == 'Non-Color'
                assert md.shader_target(mat).type == 'BSDF_PRINCIPLED'
            elif step == 3:
                owned = [node for node in mat.node_tree.nodes if node.get(md.color.OWNER)]
                assert all(node.select for node in owned)
                window_region = next(region for region in area.regions if region.type == 'WINDOW')
                view = window_region.view2d
                state['view_after'] = [*view.region_to_view(0,0),
                    *view.region_to_view(window_region.width,window_region.height)]
                assert all(abs(a-b)<.001 for a,b in zip(state['view_before'],state['view_after']))
                state['view_unchanged'] = True
                after = render('after')
                diff = [abs(a-b) for a,b in zip(after, state['before_pixels'])]
                state['render_mae'], state['render_max'] = sum(diff) / len(diff), max(diff)
                assert state['render_mae'] < 0.0002 and state['render_max'] < 0.008
                assert bpy.ops.ed.undo() == {'FINISHED'}
            elif step == 4:
                assert snapshot(current()) == state['before']
                assert {name:list(mat.node_tree.nodes[name].location) for name in state['positions_before']} == state['positions_before']
                assert bpy.data.images['00_detail_Red candidate'].colorspace_settings.name == state['candidate_colorspace_before']
                assert bpy.ops.ed.redo() == {'FINISHED'}
            elif step == 5:
                assert snapshot(current()) == state['after']
                assert {name:list(mat.node_tree.nodes[name].location) for name in state['positions_after']} == state['positions_after']
                assert bpy.data.images['00_detail_Red candidate'].colorspace_settings.name == 'Non-Color'
                state['colorspace_undo_redo'] = True
                state['add_undo_redo'] = True
                first = md.operations(mat)[0]
                mix = next(n for n in mat.node_tree.nodes if n.get(md.color.OWNER) == first['id'] and n.type == 'MIX_RGB')
                mix.inputs[0].default_value = 0.37
                mix.blend_type = 'MULTIPLY'
                value = next(n for n in mat.node_tree.nodes if n.get(md.color.OWNER) == first['id'] and n.type == 'VALUE')
                value.outputs[0].default_value = 2.5
                add_from_sidebar()
                assert len(md.layer_units(mat)) == 2
                assert abs(mix.inputs[0].default_value - 0.37) < 1e-6 and mix.blend_type == 'MULTIPLY'
                assert abs(value.outputs[0].default_value - 2.5) < 1e-6
                assert all(md.verify(mat, op['kind'], op['id'])['valid'] for op in md.operations(mat))
                state['tuning_preserved'] = True
            elif step == 6:
                assert bpy.types.Operator.bl_rna_get_subclass_py('MATERIAL_OT_detail_cycle_visn') is None
                select_shader(mat)
                images_before, graph_before = len(bpy.data.images), snapshot(mat)
                settings.image_source, settings.library_root = 'ASSET', str(ASSETS)
                gallery = importlib.import_module(ROOT.name + '.ui.bekkan.material_detail_gallery')
                assert len(gallery._items(mat, bpy.context)) == 13
                mat.detail_gallery_visn = 'asset_11'
                assert gallery._file_icon(settings.asset_path) > 0
                assert len(bpy.data.images) == images_before and snapshot(mat) == graph_before
                assert len(json.loads(settings.asset_json_files)) == 1
                state['asset_browse_lazy'] = True
            elif step == 7:
                images_before = len(bpy.data.images)
                add_from_sidebar()
                assert len(bpy.data.images) == images_before + 1 and len(md.layer_units(mat)) == 3
                assert all(md.verify(mat, op['kind'], op['id'])['valid'] for op in md.operations(mat))
                assert snapshot(bpy.data.materials['Other material, unchanged']) == state['other_before']
                state['asset_added'] = True
            elif step == 8:
                group = bpy.data.node_groups.new('Nested test group', 'ShaderNodeTree')
                space.path.append(group)
                assert not bpy.ops.material.detail_visn.poll()
                assert bpy.ops.node.tree_path_parent() == {'FINISHED'}
                assert md.root_material(bpy.context) == mat
                state['material'] = mat.name = 'Renamed pinned material'
                addon.ui.apply_mode('POND')
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_material_detail') is None
                gallery = importlib.import_module(ROOT.name + '.ui.bekkan.material_detail_gallery')
                assert gallery._state['previews'] is None
                assert bpy.ops.material.detail_visn.get_rna_type()
                addon.ui.apply_mode('BEKKAN')
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_material_detail')
                importlib.import_module(ROOT.name + '.core.debug')._reload_addon_from_disk()
                md = importlib.import_module(ROOT.name + '.core.material_detail')
                assert all(md.verify(current(), op['kind'], op['id'])['valid'] for op in md.operations(current()))
                state['root_modes_reload'] = True
            elif step == 9:
                assert len(md.layer_units(mat)) == 3 and len(settings.asset_files) == 12
                assert settings.image_a.name == '00_detail_Red candidate'
                gallery = importlib.import_module(ROOT.name + '.ui.bekkan.material_detail_gallery')
                assert len(gallery._items(mat, bpy.context)) == 13
                assert gallery._file_icon(settings.asset_path) > 0
                assert mat.detail_gallery_visn == 'asset_11'
                select_shader(mat)
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'detail.blend'))
                assert 'CANCELLED' not in bpy.ops.wm.call_panel(name='BEKKAN_PT_material_detail', keep_open=True)
            elif step == 10:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'interface.png'))
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_material_detail_settings')
                assert settings.use_image_prefix and settings.image_prefix == '00_detail_'
                assert 'CANCELLED' not in bpy.ops.wm.call_panel(name='BEKKAN_PT_material_detail_settings', keep_open=True)
            else:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'settings.png'))
                finish(True)
        state['step'] += 1
        return 1
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
