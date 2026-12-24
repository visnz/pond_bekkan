"""隔离 GUI：两套节点面板、每种一次撤销重做、模式切换和实际插件重载。

Git 命令在 test_debug_git_update.py 的本地 bare 仓库测；本测试替换网络工作线程，
只向 UI 投递完成结果，避免拉取正在开发的源码仓库。重载调用保留真实实现。
"""
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import bpy
import addon_utils

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
OUT = ROOT / 'temp' / ('node-debug-ui-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
state = {'step': 0, 'waits': 0}
assert addon_utils.enable(ROOT.name, default_set=True) is not None
entry = bpy.context.preferences.addons[ROOT.name]
entry.preferences.mode = 'BEKKAN'
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash = False
material = bpy.data.materials.new('UI Labels material')
cube = bpy.context.scene.objects['Cube']
cube.data.materials.clear()
cube.data.materials.append(material)
node = material.node_tree.nodes.new('ShaderNodeMath')
node.name, node.label, node.show_options = 'Original math', '亮度计算', False
node.operation = 'MULTIPLY'
node.location = (-500, 150)


def add_annotations(tree, child):
    frame = tree.nodes.new('NodeFrame')
    frame.name, frame.label, frame.show_options = 'Protected frame', '保留框架标题', False
    frame.location = (-600, 200)
    child.parent = frame
    try:
        comment = tree.nodes.new('NodeComment')
        comment.name, comment.label, comment.show_options = 'Protected comment', '保留备注标签', False
        comment.text = '备注内容不参与改名'
        comment.location = (0, 500)
    except RuntimeError:
        pass


add_annotations(material.node_tree, node)
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.type = 'NODE_EDITOR'
space = area.spaces.active
space.tree_type, space.shader_type = 'ShaderNodeTree', 'OBJECT'
space.show_region_ui = True
space.path.clear()
space.path.start(material.node_tree)


def snapshot(name, geometry=False):
    tree = bpy.data.node_groups[name] if geometry else bpy.data.materials[name].node_tree
    return {'nodes': [(n.name, n.label, n.show_options, n.select,
                        None, getattr(n, 'operation', None), n.bl_idname,
                        getattr(n, 'text', None)) for n in tree.nodes],
            'links': [(l.from_node.name, l.from_socket.identifier,
                       l.to_node.name, l.to_socket.identifier) for l in tree.links],
            'active': tree.nodes.active.name if tree.nodes.active else None}


def finish(ok, error=None):
    (OUT / 'result.json').write_text(json.dumps({
        'ok': ok, 'error': error, 'blender': bpy.app.version_string, 'step': state['step'],
        'shader_after': state.get('shader_after'), 'geometry_after': state.get('geometry_after'),
    }, ensure_ascii=False), encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    try:
        with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            step = state['step']
            if step == 0:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆'
                bpy.ops.node.view_all()
                state['shader_before'] = snapshot('UI Labels material')
                bpy.ops.ed.undo_push(message='Before shader labels')
            elif step == 1:
                assert bpy.ops.node.labels_to_names_visn('INVOKE_DEFAULT', True) == {'FINISHED'}
                state['shader_after'] = snapshot('UI Labels material')
                node = bpy.data.materials['UI Labels material'].node_tree.nodes['亮度计算']
                assert node.label == '' and node.show_options and node.operation == 'MULTIPLY'
                assert [row for row in state['shader_after']['nodes'] if row[6] in {'NodeFrame', 'NodeComment'}] == [
                    row for row in state['shader_before']['nodes'] if row[6] in {'NodeFrame', 'NodeComment'}]
            elif step == 2:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'shader.png'))
                bpy.ops.ed.undo()
            elif step == 3:
                assert snapshot('UI Labels material') == state['shader_before']
                bpy.ops.ed.redo()
            elif step == 4:
                assert snapshot('UI Labels material') == state['shader_after']
                geometry = bpy.data.node_groups.new('UI Labels geometry', 'GeometryNodeTree')
                geometry.is_modifier = True
                geometry.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
                geometry.nodes.new('NodeGroupOutput')
                transform = geometry.nodes.new('GeometryNodeTransform')
                transform.name, transform.label, transform.show_options = 'Original transform', '几何变换说明', False
                transform.location = (-400, 200)
                add_annotations(geometry, transform)
                modifier = bpy.context.scene.objects['Cube'].modifiers.new('UI Labels', 'NODES')
                modifier.node_group = geometry
                area.spaces.active.tree_type = 'GeometryNodeTree'
                area.spaces.active.path.clear()
                area.spaces.active.path.start(geometry)
                bpy.ops.node.view_all()
                state['geometry_before'] = snapshot('UI Labels geometry', True)
                bpy.ops.ed.undo_push(message='Before geometry labels')
            elif step == 5:
                assert bpy.ops.node.labels_to_names_visn('INVOKE_DEFAULT', True) == {'FINISHED'}
                state['geometry_after'] = snapshot('UI Labels geometry', True)
                assert all(not n.label and n.show_options for n in bpy.data.node_groups['UI Labels geometry'].nodes
                           if n.bl_idname not in {'NodeFrame', 'NodeComment'})
                assert [row for row in state['geometry_after']['nodes'] if row[6] in {'NodeFrame', 'NodeComment'}] == [
                    row for row in state['geometry_before']['nodes'] if row[6] in {'NodeFrame', 'NodeComment'}]
            elif step == 6:
                bpy.ops.screen.screenshot(filepath=str(OUT / 'geometry.png'))
                bpy.ops.ed.undo()
            elif step == 7:
                assert snapshot('UI Labels geometry', True) == state['geometry_before']
                bpy.ops.ed.redo()
            elif step == 8:
                assert snapshot('UI Labels geometry', True) == state['geometry_after']
                addon.ui.apply_mode('POND')
                assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_geometry_scripts') is None
                assert bpy.ops.node.labels_to_names_visn.get_rna_type()
                addon.ui.apply_mode('BEKKAN')
                for panel in ('BEKKAN_PT_geometry_scripts', 'BEKKAN_PT_shader_scripts',
                              'BEKKAN_PT_plugin_debug', 'BEKKAN_PT_motionstyle', 'BEKKAN_PT_3d_print'):
                    assert bpy.types.Panel.bl_rna_get_subclass_py(panel), panel
                area.type = 'VIEW_3D'
                area.spaces.active.show_region_ui = True
            elif step == 9:
                next(r for r in area.regions if r.type == 'UI').active_panel_category = '别馆'
                state['old_debug'] = importlib.import_module(ROOT.name + '.core.debug')
                def completed_job(job, root):
                    job['events'].put(('done', {'branch': 'isolated-ui-test', 'before': '1234567',
                        'after': '1234567', 'changed': False, 'output': 'Already up to date'}))
                state['old_debug']._pull_worker = completed_job
                assert bpy.ops.wm.pull_reload_pond_bekkan_visn('INVOKE_DEFAULT') == {'FINISHED'}
                assert not bpy.ops.wm.reload_pond_bekkan_visn.poll()
            elif step == 10:
                fresh_debug = importlib.import_module(ROOT.name + '.core.debug')
                if fresh_debug is state['old_debug']:
                    state['waits'] += 1
                    assert state['waits'] < 30, 'Actual reload did not complete'
                    return 0.5
                assert bpy.ops.wm.pull_reload_pond_bekkan_visn.poll()
                assert bpy.ops.node.labels_to_names_visn.get_rna_type()
                assert snapshot('UI Labels material') == state['shader_after']
                assert snapshot('UI Labels geometry', True) == state['geometry_after']
                bpy.ops.screen.screenshot(filepath=str(OUT / 'reloaded.png'))
                state['manual_debug'] = fresh_debug
                def manual_job(job, root):
                    job['events'].put(('manual', '本地有未提交内容，无法直接拉取。请先人工处理后重试。'))
                fresh_debug._pull_worker = manual_job
                assert bpy.ops.wm.pull_reload_pond_bekkan_visn('INVOKE_DEFAULT') == {'FINISHED'}
            else:
                fresh_debug = importlib.import_module(ROOT.name + '.core.debug')
                assert fresh_debug is state['manual_debug'], 'Manual intervention must not reload'
                if fresh_debug._pull_job is not None:
                    state['waits'] += 1
                    assert state['waits'] < 30
                    return 0.5
                assert bpy.ops.wm.pull_reload_pond_bekkan_visn.poll()
                assert snapshot('UI Labels material') == state['shader_after']
                assert snapshot('UI Labels geometry', True) == state['geometry_after']
                bpy.ops.screen.screenshot(filepath=str(OUT / 'manual-required.png'))
                finish(True)
        state['step'] += 1
        return 1
    except Exception:
        finish(False, traceback.format_exc())


bpy.app.timers.register(advance, first_interval=2)
