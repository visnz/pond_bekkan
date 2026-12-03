"""新进程读取实际GUI保存文件，核对目标记忆、资产引用和持续添加/移除。"""
import importlib
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')
md.register()
try:
    path = ROOT / 'temp' / ('normal-ui-' + str(bpy.app.version[1])) / 'normal.blend'
    bpy.ops.wm.open_mainfile(filepath=str(path))
    mat = bpy.data.materials['Normal UI material']
    assert not any(node.select for node in mat.node_tree.nodes)
    assert md.shader_target(mat).name == 'B'
    assert mat.material_detail_visn.remembered_target == 'B'
    assert len(md.operations(mat)) == 3
    assert all(md.verify(mat, op['kind'], op['id'])['valid'] for op in md.operations(mat))
    a, b = (mat.node_tree.nodes[name] for name in ('A', 'B'))
    blend_a = a.inputs['Normal'].links[0].from_node
    assert blend_a.type == 'GROUP' and blend_a.inputs['B 强度'].default_value == 1
    assert blend_a.inputs['法线 A'].links[0].from_node.type == 'BUMP'
    # 已保存的组可直接复用，清空外部路径后不依赖本机资产库目录。
    mat.material_detail_visn.normal_asset_file = ''
    assert md.normal_asset.resolve(mat.material_detail_visn)['path'] == ''
    original = b.inputs['Normal'].links[0].from_socket
    kind, op, _ = md.apply(mat, channel='NORMAL')
    assert md.shader_target(mat) == b and a.inputs['Normal'].links[0].from_node == blend_a
    assert b.inputs['Normal'].links[0].from_node.inputs['法线 A'].links[0].from_socket == original
    md.remove(mat, kind, op)
    assert b.inputs['Normal'].links[0].from_socket == original
    assert len(md.operations(mat)) == 3
    print('PASS_NORMAL_TARGET_SAVED', bpy.app.version_string)
finally:
    md.unregister()
