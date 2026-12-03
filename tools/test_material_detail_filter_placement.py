"""隔离后台：前缀先筛选后读图、设置开关、双来源、根/嵌套框位置及不改变旧图。"""
import importlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')
gallery = importlib.import_module(ROOT.name + '.ui.bekkan.material_detail_gallery')
md.register()
gallery.register()
try:
    mat = bpy.data.materials.new('Filtered detail')
    mat.use_nodes = True
    bpy.context.active_object.data.materials.clear()
    bpy.context.active_object.data.materials.append(mat)
    tree, settings = mat.node_tree, mat.material_detail_visn
    shader = tree.nodes.get('Principled BSDF')
    source = tree.nodes.new('ShaderNodeTexImage')
    source.image = bpy.data.images.new('Original not a detail', width=8, height=8)
    tree.links.new(source.outputs['Color'], shader.inputs['Base Color'])
    for node in tree.nodes:
        node.select = node == shader
    keep = bpy.data.images.new('00_detail_Keep', width=8, height=8)
    excluded = [bpy.data.images.new(f'Unrelated_{i}', width=8, height=8) for i in range(30)]
    assert settings.use_image_prefix and settings.image_prefix == '00_detail_'
    with patch.object(gallery, 'icon', return_value=0) as read:
        items = gallery._items(mat, None)
        assert {item[0] for item in items} == {'ORIGINAL', 'file_' + str(keep.session_uid)}
        assert [call.args[0] for call in read.call_args_list] == [keep]
    mat.detail_gallery_visn = 'file_' + str(keep.session_uid)
    assert md.current_candidate(settings) == keep
    settings.image_prefix = 'Unrelated_'
    assert settings.image_a is None and settings.borrow_a
    with patch.object(gallery, 'icon', return_value=0) as read:
        assert len(gallery._items(mat, None)) == 31
        assert all(call.args[0] in excluded for call in read.call_args_list)
    settings.use_image_prefix = False
    assert keep in gallery._file_images(settings) and source.image in gallery._file_images(settings)
    settings.image_prefix, settings.use_image_prefix = '00_detail_', True
    folder = ROOT / 'temp' / ('detail-prefix-' + str(bpy.app.version[1]))
    folder.mkdir(parents=True, exist_ok=True)
    keep.save_render(str(folder / '00_detail_Keep.png'))
    keep.save_render(str(folder / 'Not_a_detail.png'))
    (folder / 'info.json').write_text('{"description":"Agent metadata"}', encoding='utf-8')
    before = set(bpy.data.images)
    settings.image_source, settings.library_root = 'ASSET', str(folder)
    assert len(settings.asset_files) == 1 and len(json.loads(settings.asset_json_files)) == 1
    with patch.object(gallery, '_file_icon', return_value=0) as read:
        assert len(gallery._items(mat, None)) == 2
        assert all(Path(call.args[0]).name.startswith('00_detail_') for call in read.call_args_list)
    settings.use_image_prefix = False
    assert len(settings.asset_files) == 2
    assert set(bpy.data.images) == before
    settings.image_source, settings.use_image_prefix = 'CURRENT', True
    print('PASS_PREFIX_BEFORE_PIXELS_CURRENT_ASSET')
    # 足够空间时框架中心等于BSDF/原图节点中心的中点；远处草稿不改变结果。
    source.location, shader.location = (-1800, 200), (1800, 200)
    tree.nodes.get('Material Output').location = (2200, 200)
    shader.width = source.width = 200
    anchor = ((md._node_rect(source)[0] + md._node_rect(source)[2]
               + md._node_rect(shader)[0] + md._node_rect(shader)[2]) / 4,
              (md._node_rect(source)[1] + md._node_rect(source)[3]
               + md._node_rect(shader)[1] + md._node_rect(shader)[3]) / 4)
    first = md.plan(mat)[1]['origin']
    assert abs(first[0] + 460 - anchor[0]) < 1e-6 and abs(first[1] - 320 - anchor[1]) < 1e-6
    far = tree.nodes.new('ShaderNodeValue')
    far.location = (-25000, -25000)
    far.select = False
    assert md.plan(mat)[1]['origin'] == first
    # 嵌套Frame转换为绝对坐标；旧节点完全保位，不被一起搬动。
    parent = tree.nodes.new('NodeFrame')
    parent.location = (300, -100)
    parent.select = False
    source.parent = parent
    source.location = (-2100, 300)
    # 框架作为整体占据空间，中点包含框架边距。
    first = md.plan(mat)[1]['origin']
    before = {node.name: (tuple(node.location), node.parent.name if node.parent else None) for node in tree.nodes}
    kind, op, _ = md.apply(mat)
    assert all((tuple(tree.nodes[name].location), tree.nodes[name].parent.name if tree.nodes[name].parent else None) == state
               for name, state in before.items())
    assert md.verify(mat, kind, op)['valid']
    unit, = md.layer_units(mat)
    assert tuple(unit['frame'].location) == tuple(first)
    # 第二层就近避让第一层；不能跳到远处草稿的全图最小Y。
    second = md.plan(mat)[1]['origin']
    assert second != first and abs(second[0]) < 5000 and abs(second[1]) < 5000
    md.remove(mat, kind, op)
    print('PASS_MIDPOINT_FRAMES_NO_DISTANT_DRAFT')
    settings.image_prefix, settings.use_image_prefix = 'custom_detail_', False
    saved = folder / 'filter.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(saved))
    bpy.ops.wm.open_mainfile(filepath=str(saved))
    restored = bpy.data.materials['Filtered detail'].material_detail_visn
    assert not restored.use_image_prefix and restored.image_prefix == 'custom_detail_'
    assert gallery._state['previews'] is None
    print('PASS_FILTER_SAVE_LOAD')
finally:
    gallery.unregister()
    md.unregister()
print('PASS_DETAIL_FILTER_PLACEMENT', bpy.app.version_string)
