"""先运行 GUI 测试，新进程核对双来源和连续叠层持久化、显式重试、移除恢复。"""
import importlib
import json
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')
md.register()
try:
    path = ROOT / 'temp' / ('material-detail-ui-' + str(bpy.app.version[1])) / 'detail.blend'
    bpy.ops.wm.open_mainfile(filepath=str(path))
    material = bpy.data.materials['Renamed pinned material']
    settings = material.material_detail_visn
    operations = md.operations(material)
    assert settings.count == 1 and len(operations) == 3 and len(md.layer_units(material)) == 3
    assert settings.image_source == 'ASSET' and len(settings.asset_files) == 12
    assert Path(settings.library_root).resolve() == path.parent / 'assets'
    assert Path(settings.asset_path).name == 'scratch-11.png'
    assert Path(json.loads(settings.asset_json_files)[0]).name == 'description.json'
    assert settings.image_a.name == 'Red candidate' and not settings.borrow_a
    # 自定义ID属性在部分版本仍随文件保存；有值时必须指向现存层。
    assert not settings.focus_unit or settings.focus_unit in {unit['key'] for unit in md.layer_units(material)}
    first, second, third = operations
    for operation in operations:
        assert md.verify(material, operation['kind'], operation['id'])['valid']
        library = md.LIBRARIES[operation['kind']]
        nodes = [node for node in material.node_tree.nodes if node.get(library.OWNER) == operation['id']]
        assert len(nodes) == 6
        mapping = next(node for node in nodes if node.type == 'MAPPING')
        assert mapping.inputs['Scale'].links[0].from_node.type == 'VALUE'
    mix = next(node for node in material.node_tree.nodes if node.get(md.color.OWNER) == first['id'] and node.type == 'MIX_RGB')
    value = next(node for node in material.node_tree.nodes if node.get(md.color.OWNER) == first['id'] and node.type == 'VALUE')
    assert mix.blend_type == 'MULTIPLY' and abs(mix.inputs[0].default_value - 0.37) < 1e-6
    assert abs(value.outputs[0].default_value - 2.5) < 1e-6
    shader = material.node_tree.nodes['Principled BSDF']
    for node in material.node_tree.nodes:
        node.select = node == shader
    assert md.apply(material, operation_id=first['id'])[2]['status'] == 'already_applied'
    assert len(md.layer_units(material)) == 3 and abs(mix.inputs[0].default_value - 0.37) < 1e-6
    # 保存后仍能跳过任意中间层；其余层记录连通，最后回到原图。
    for operation in (second, first, third):
        md.remove(material, operation['kind'], operation['id'])
        assert all(md.verify(material, op['kind'], op['id'])['valid'] for op in md.operations(material))
    assert not md.operations(material) and len(material.node_tree.nodes) == 3
    assert shader.inputs['Base Color'].links[0].from_node == material.node_tree.nodes['Image Texture']
    assert len(bpy.data.materials['Other material, unchanged'].node_tree.nodes) == 2
    print('PASS_MATERIAL_DETAIL_SAVED', bpy.app.version_string)
finally:
    md.unregister()
