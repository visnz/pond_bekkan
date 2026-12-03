"""隔离后台：当前文件/只读资产目录、JSON路径交接、按需载图与图片预览。"""
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')
gallery = importlib.import_module(ROOT.name + '.ui.bekkan.material_detail_gallery')
OUT = ROOT / 'temp' / ('detail-sources-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
md.register()
gallery.register()
try:
    mat = bpy.data.materials.new('Sources test')
    mat.use_nodes = True
    bpy.context.active_object.data.materials.clear()
    bpy.context.active_object.data.materials.append(mat)
    tree = mat.node_tree
    shader = tree.nodes.get('Principled BSDF')
    source = bpy.data.images.new('Original data', width=64, height=32)
    source.colorspace_settings.name = 'Non-Color'
    texture = tree.nodes.new('ShaderNodeTexImage')
    texture.image = source
    tree.links.new(texture.outputs['Color'], shader.inputs['Roughness'])
    tree.links.new(texture.outputs['Color'], shader.inputs['Base Color'])
    for node in tree.nodes:
        node.select = node == shader
    paths = []
    for index in range(12):
        path = OUT / f'scratch-{index:02d}.png'
        source.save_render(str(path))
        paths.append(path)
    metadata = OUT / 'description.json'
    metadata.write_text(json.dumps({'description': 'Agent decides the material use', 'mode': 'MULTIPLY', 'factor': 0.8}), encoding='utf-8')
    original_json = metadata.read_bytes()
    before = (len(tree.nodes), len(tree.links))
    ids = set(bpy.data.images)
    settings = mat.material_detail_visn
    settings.use_image_prefix = False  # 保留此组对全部图片来源的兼容回归。
    assert settings.count == 1 and settings.borrow_a
    assert gallery.selected_image(mat) == source
    assert 'file_' + str(source.session_uid) in [item[0] for item in gallery._items(mat, None)]
    mat.detail_gallery_visn = 'file_' + str(source.session_uid)
    assert settings.image_a == source and not settings.borrow_a
    mat.detail_gallery_visn = 'ORIGINAL'
    assert settings.image_a is None and settings.borrow_a
    settings.image_source = 'ASSET'
    settings.library_root = str(OUT)
    result = md.asset_catalog(OUT)
    assert len(result['images']) == 12
    assert str(metadata) in result['json_files']
    assert str(metadata) in json.loads(settings.asset_json_files)
    assert len(settings.asset_files) == 12 and set(bpy.data.images) == ids
    assert len(gallery._items(mat, None)) == 13
    mat.detail_gallery_visn = 'asset_11'
    assert settings.asset_path == str(paths[-1])
    assert set(bpy.data.images) == ids and (len(tree.nodes), len(tree.links)) == before
    assert metadata.read_bytes() == original_json
    preview = md.plan(mat, channel='ROUGHNESS')[2]
    assert preview['requires_image_load'] and set(bpy.data.images) == ids
    kind, op, report = md.apply(mat, operation_id='agent-layer', channel='ROUGHNESS')
    assert report['status'] == 'applied' and len(md.layer_units(mat)) == 1
    candidate = next(node.image for node in tree.nodes if node.get(md.channels.OWNER) == op and node.type == 'TEX_IMAGE')
    assert candidate.source == 'FILE' and candidate.colorspace_settings.name == 'Non-Color'
    assert len(set(bpy.data.images) - ids) == 1
    mix = next(node for node in tree.nodes if node.get(md.channels.OWNER) == op and node.type == 'MIX_RGB')
    assert mix.blend_type == 'MIX' and mix.inputs[0].default_value == 0
    assert md.apply(mat, operation_id='agent-layer', channel='ROUGHNESS')[2]['status'] == 'already_applied'
    assert len(md.layer_units(mat)) == 1
    kind, other, report = md.apply(mat, channel='ROUGHNESS')
    assert len(md.layer_units(mat)) == 2 and len(set(bpy.data.images) - ids) == 1
    assert md.verify(mat, kind, op)['valid'] and md.verify(mat, kind, other)['valid']
    md.remove(mat, kind, op)
    assert md.verify(mat, kind, other)['valid']
    md.remove(mat, kind, other)
    assert (len(tree.nodes), len(tree.links)) == before
    assert metadata.read_bytes() == original_json
    print('PASS_CURRENT_ASSET_LAZY_AGENT')
    # 不可读资产不留下Image或半个新层。
    corrupt = OUT / 'broken.png'
    corrupt.write_bytes(b'not an image')
    before_ids = set(bpy.data.images)
    try:
        md.apply(mat, image_path=str(corrupt), channel='ROUGHNESS')
        raise AssertionError('Expected invalid image refusal')
    except (ValueError, RuntimeError):
        pass
    assert set(bpy.data.images) == before_ids and not md.layer_units(mat)
    corrupt.unlink()
    # 刷新当前文件预览保留生成图/打包图原像素和尺寸，不建材质节点。
    settings.image_source = 'CURRENT'
    packed = bpy.data.images.load(str(paths[0]), check_existing=False)
    packed.pack()
    packed.filepath_raw = '//missing-packed-source.png'
    pixels = list(source.pixels)
    fake = SimpleNamespace(space_data=SimpleNamespace(type='NODE_EDITOR', tree_type='ShaderNodeTree',
        shader_type='OBJECT', id=mat, edit_tree=tree), area=SimpleNamespace(tag_redraw=lambda: None))
    assert gallery.WM_OT_detail_refresh_previews_visn.execute(SimpleNamespace(report=lambda *args: None), fake) == {'FINISHED'}
    assert tuple(gallery._state['previews'][str(packed.session_uid)].image_size) == (64, 32)
    assert tuple(source.size) == (64, 32) and list(source.pixels) == pixels
    assert (len(tree.nodes), len(tree.links)) == before
    print('PASS_CURRENT_MEMORY_PREVIEWS')
finally:
    gallery.unregister()
    assert gallery._state['previews'] is None
    md.unregister()
print('PASS_DETAIL_SOURCES', bpy.app.version_string)
