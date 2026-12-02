"""隔离后台：常数通道保值、空候选、非图像信号、叠层/移除、旧v1记录和失败回退。"""
import importlib
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')
md.register()
try:
    mat = bpy.data.materials.new('Constant detail')
    mat.use_nodes = True
    bpy.context.active_object.data.materials.clear()
    bpy.context.active_object.data.materials.append(mat)
    tree, settings = mat.node_tree, mat.material_detail_visn
    shader = tree.nodes.get('Principled BSDF')
    for node in tree.nodes:
        node.select = node == shader
    images_before = set(bpy.data.images)
    for channel, socket_name, default in (
        ('METALLIC', 'Metallic', 0.591), ('ROUGHNESS', 'Roughness', 0.213),
        ('SPECULAR', 'Specular IOR Level', 0.723),
        ('COLOR', 'Base Color', (0.12, 0.42, 0.64, 1.0)),
    ):
        target = shader.inputs[socket_name]
        target.default_value = default
        stored = float(target.default_value) if target.type == 'VALUE' else tuple(target.default_value)
        before = (len(tree.nodes), len(tree.links), set(bpy.data.images))
        kind, config, preview = md.plan(mat, channel=channel)
        assert preview['status'] == 'planned' and preview['new_node_count'] == 7
        assert (len(tree.nodes), len(tree.links), set(bpy.data.images)) == before
        kind, first, report = md.apply(mat, channel=channel)
        assert report['status'] == 'applied' and md.verify(mat, kind, first)['valid']
        lib = md.LIBRARIES[kind]
        owned = [node for node in tree.nodes if node.get(lib.OWNER) == first]
        assert len(owned) == 7
        original = next(node for node in owned if node.get(lib.ROLE) == 'original_0')
        assert original.type == ('VALUE' if channel != 'COLOR' else 'RGB')
        actual = original.outputs[0].default_value
        assert (actual == stored if isinstance(stored, float) else tuple(actual) == stored)
        mix = next(node for node in owned if node.type == 'MIX_RGB')
        assert mix.inputs[1].links[0].from_node == original and mix.inputs[0].default_value == 0
        assert next(node for node in owned if node.type == 'TEX_IMAGE').image is None
        assert set(bpy.data.images) == images_before
        assert md.apply(mat, operation_id=first, channel=channel)[2]['status'] == 'already_applied'
        # 常数起点反复叠加，移除中间/首层/末层恢复原未连接状态及精确值。
        _, middle, _ = md.apply(mat, channel=channel)
        _, last, _ = md.apply(mat, channel=channel)
        assert all(md.verify(mat, kind, token)['valid'] for token in (first, middle, last))
        for token in (middle, first, last):
            md.remove(mat, kind, token)
            assert all(md.verify(mat, op['kind'], op['id'])['valid'] for op in md.operations(mat))
        assert not target.is_linked
        restored = float(target.default_value) if target.type == 'VALUE' else tuple(target.default_value)
        assert restored == stored and len(tree.nodes) == 2
        print('PASS_CONSTANT_STACK', channel)
    # 已连 Value/程序信号时保留信号来源，不替换为当前帧快照。
    value = tree.nodes.new('ShaderNodeValue')
    value.outputs[0].default_value = 0.591
    target = shader.inputs['Metallic']
    tree.links.new(value.outputs[0], target)
    for node in tree.nodes:
        node.select = node == shader
    kind, op, _ = md.apply(mat, channel='METALLIC')
    mix = next(node for node in tree.nodes if node.get(md.channels.OWNER) == op and node.type == 'MIX_RGB')
    assert mix.inputs[1].links[0].from_node == value
    assert len([node for node in tree.nodes if node.get(md.channels.OWNER) == op]) == 6
    md.remove(mat, kind, op)
    assert target.links[0].from_node == value
    tree.nodes.remove(value)
    # 常数动画/驱动必须拒绝，不能冻结成当前帧值。
    target.keyframe_insert('default_value', frame=1)
    before = (len(tree.nodes), len(tree.links))
    try:
        md.apply(mat, channel='METALLIC')
        raise AssertionError('Expected animated constant refusal')
    except ValueError:
        assert (len(tree.nodes), len(tree.links)) == before
    tree.animation_data_clear()
    # 缩放/原数值扩展失败只回退本次内容。
    original_verify = md.verify
    md.verify = lambda *args: {'valid': False}
    try:
        try:
            md.apply(mat, channel='METALLIC')
            raise AssertionError('Expected rollback')
        except ValueError:
            assert len(tree.nodes) == 2 and not target.is_linked
            assert set(bpy.data.images) == images_before
    finally:
        md.verify = original_verify
    # 旧版不含新字段的config仍有相同哈希；旧运行库默认仍跳过常数通道。
    legacy = {'operation_id': 'legacy', 'allow_shared': True, 'skip_without_image': True,
              'channels': [{'channel': 'Metallic', 'label': 'Metallic', 'target_node': shader.name,
                            'target_socket': 'Metallic', 'data_type': 'RGBA', 'layers': []}]}
    normalized = md.channels._normalize(legacy)
    assert normalized == legacy
    assert md.channels.plan_channel_staging(mat, legacy)['status'] == 'nothing_to_stage'
    print('PASS_SIGNAL_ANIMATION_ROLLBACK_LEGACY')
finally:
    md.unregister()
print('PASS_MATERIAL_DETAIL_CONSTANTS', bpy.app.version_string)
