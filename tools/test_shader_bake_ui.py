"""一次性 GUI：真实 Shader 上下文、输出对话框、取消、替换及 Undo/Redo。"""
import json
import os
from pathlib import Path
import sys
import traceback

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_shader_bake import addon, bake, fixture, links, pixels

OUT = ROOT / 'temp' / ('shader-bake-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
state = {'step': 0}
(OUT / 'result.json').write_text('{"ok":false,"status":"running"}', encoding='utf-8')
addon.register()
entry = bpy.context.preferences.addons.new()
entry.module = addon.__name__
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash = False
mat, mix, shader, sources, obj = fixture()
for factor in (.21, .43):
    stage = mat.node_tree.nodes.new('ShaderNodeMixRGB')
    stage.inputs[0].default_value = factor
    stage.location = (mix.location.x + 240, mix.location.y)
    mat.node_tree.links.new(mix.outputs[0], stage.inputs[1])
    mat.node_tree.links.new(sources[1].outputs['Color'], stage.inputs[2])
    mix = stage
for name in ('Base Color', 'Emission Color'):
    mat.node_tree.links.new(mix.outputs[0], shader.inputs[name])
shader.location.x = mix.location.x + 600
state['shared_branch'] = bpy.app.version[1] == 3
if not state['shared_branch']:
    mat.node_tree.links.remove(shader.inputs['Alpha'].links[0])
state.update(material=mat.name, source=mix.name, consumer=shader.name,
             image_node=sources[0].name)
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.type = 'NODE_EDITOR'
area.ui_type = 'ShaderNodeTree'
area.spaces.active.shader_type = 'OBJECT'
area.spaces.active.show_region_ui = True
path = OUT / 'gui.png'
path.unlink(missing_ok=True)
op_class = bake.NODE_OT_bake_replace_output_visn
old_invoke = op_class.invoke


def capture(self, context, event):
    result = old_invoke(self, context, event)
    state['dialog_path'] = self.filepath
    state['dialog_items'] = [item[0] for item in bake._output_items(self, context)]
    return result


op_class.invoke = capture


def tree():
    return bpy.data.materials[state['material']].node_tree


def snapshot():
    t = tree()
    s = bpy.context.scene
    return (links(t), set(t.nodes.keys()), {n.name: dict(n.items()) for n in t.nodes},
            sorted(n.name for n in t.nodes if n.select), t.nodes.active.name,
            s.render.engine, s.render.filepath, s.cycles.device,
            s.view_settings.view_transform, bpy.data.colorspace.working_space)


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({
        'ok': ok, 'version': bpy.app.version_string, 'step': state['step'], 'error': error,
        'checks': ['multi_output_native_dialog_cancel', 'box_selection_final_mix_not_active_image',
                   'two_consumers', 'collapsed_backup_group', 'shared_branch_protection',
                   'undo_redo', 'backup_restore_undo', 'shader_panel_draw'],
    }, ensure_ascii=False), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(area=area, region=region):
            step = state['step']
            t = tree()
            if step == 0:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆'
                assert bpy.ops.node.bake_replace_output_visn.get_rna_type().properties['resolution'].default == 4096
                image = t.nodes[state['image_node']]
                for node in t.nodes:
                    node.select = node == image
                t.nodes.active = image
                state['before_dialog'] = snapshot()
                assert bpy.ops.node.bake_replace_output_visn('INVOKE_DEFAULT', resolution=128) == {'RUNNING_MODAL'}
                assert len(state['dialog_items']) == 2
            elif step == 1:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'output_dialog.png'))
                bpy.context.window.event_simulate(type='ESC', value='PRESS')
            elif step == 2:
                assert snapshot() == state['before_dialog']
                assert not Path(state['dialog_path']).exists()
                mix = t.nodes[state['source']]
                for n in t.nodes:
                    n.select = n.type not in {'BSDF_PRINCIPLED', 'OUTPUT_MATERIAL'}
                # 模拟截图：框选整条链，但最后活跃的是中间的图片。
                t.nodes.active = t.nodes[state['image_node']]
                candidates = bake.selection.selected_outputs(t)
                assert len(candidates) == 1 and candidates[0][0] == mix
                reference_path = OUT / 'reference.png'
                reference_path.unlink(missing_ok=True)
                reference, _ = bake.bake_uv_image(bpy.context, bpy.data.materials[state['material']],
                    mix, 0, 'TestUV', 128, 'COLOR', str(reference_path))
                state['reference'] = pixels(reference).copy()
                state['before'] = snapshot()
                image_count = len(bpy.data.images)
                group_count = len(bpy.data.node_groups)
                original_archive = bake.selection.make_archive
                def archive_failure(*args):
                    raise RuntimeError('Injected archive failure')
                bake.selection.make_archive = archive_failure
                try:
                    try:
                        bake.bake_and_replace(bpy.context, bpy.data.materials[state['material']],
                            mix, 0, 128, 'COLOR', str(path),
                            collapse_nodes=bake.selection.selected_region(t))
                    except RuntimeError as error:
                        assert 'Injected archive' in str(error)
                    else:
                        raise AssertionError('备份失败应完整回退')
                finally:
                    bake.selection.make_archive = original_archive
                assert snapshot() == state['before'] and not path.exists()
                assert len(bpy.data.images) == image_count and len(bpy.data.node_groups) == group_count
                bpy.ops.ed.undo_push(message='Before node output bake')
                assert bpy.ops.node.bake_replace_output_visn('EXEC_DEFAULT', True,
                    resolution=128, kind='COLOR', filepath=str(path)) == {'FINISHED'}
                texture = t.nodes.active
                assert texture.type == 'TEX_IMAGE' and texture.get(bake._BACKUP)
                backup = json.loads(texture[bake._BACKUP])
                assert backup.get('archive') and backup['archived_count'] > 1
                archive = next(n for n in t.nodes if n.get(bake._IDENTITY) == backup['source'])
                assert archive.type == 'GROUP' and archive.hide
                assert state['source'] not in t.nodes and state['source'] in archive.node_tree.nodes
                assert not texture.inputs['Vector'].links[0].from_node.inputs
                assert float(abs(pixels(texture.image) - state['reference']).max()) < .0002
                assert texture.location.x < t.nodes[state['consumer']].location.x
                if state['shared_branch']:
                    assert t.nodes[state['consumer']].inputs['Alpha'].links[0].from_node == t.nodes[state['image_node']]
                else:
                    assert state['image_node'] not in t.nodes
                assert all(t.nodes[state['consumer']].inputs[name].links[0].from_node == texture
                           for name in ('Base Color', 'Emission Color'))
                state['after'] = snapshot()
            elif step == 3:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'baked_shader.png'))
                bpy.ops.ed.undo()
            elif step == 4:
                assert snapshot() == state['before']
                assert path.exists()
                bpy.ops.ed.redo()
            elif step == 5:
                assert snapshot() == state['after']
                backup = json.loads(t.nodes.active[bake._BACKUP])
                original = next(n for n in t.nodes if n.get(bake._IDENTITY) == backup['source'])
                assert bpy.ops.node.restore_baked_output_visn('EXEC_DEFAULT', True) == {'FINISHED'}
                assert all(t.nodes[state['consumer']].inputs[name].links[0].from_node == original
                           for name in ('Base Color', 'Emission Color'))
                restored_path = OUT / 'restored.png'
                restored_path.unlink(missing_ok=True)
                restored, _ = bake.bake_uv_image(bpy.context, bpy.data.materials[state['material']],
                    original, 0, 'TestUV', 128, 'COLOR', str(restored_path))
                assert float(abs(pixels(restored) - state['reference']).max()) < .0002
            elif step == 6:
                bpy.ops.ed.undo()
            else:
                assert snapshot() == state['after']
                finish(True)
        state['step'] += 1
        return .8
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
