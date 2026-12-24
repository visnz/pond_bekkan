"""隔离后台：插件适配、重复/手调、共享、依赖保护、文件目标锁定与旧 manifest 兼容。"""
import importlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')


def state(tree):
    return ([(node.name, node.label, tuple(node.location), node.parent.name if node.parent else None,
              node.get(md.color.OWNER), node.get(md.channels.OWNER)) for node in tree.nodes],
            sorted((link.from_node.name, link.from_socket.identifier, link.to_node.name,
                    link.to_socket.identifier) for link in tree.links))


def graph(snapshot):
    # 移除恢复拓扑；已让出的节点间距保留，位置恢复由原生撤销负责。
    return ([(row[0], row[1], *row[3:]) for row in snapshot[0]], snapshot[1])


def refuse(function, *args):
    before = state(tree)
    try:
        function(*args)
        raise AssertionError('Expected refusal')
    except ValueError:
        assert state(tree) == before


def image(name, data=False):
    result = bpy.data.images.new(name, width=4, height=4)
    if data:
        result.colorspace_settings.name = 'Non-Color'
    return result


md.register()
try:
    obj = bpy.context.active_object
    mat = bpy.data.materials.new('Adapter material')
    mat.use_nodes = True
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    tree = mat.node_tree
    shader = tree.nodes.get('Principled BSDF')
    color_tex = tree.nodes.new('ShaderNodeTexImage')
    color_tex.image = image('Color source')
    tree.links.new(color_tex.outputs['Color'], shader.inputs['Base Color'])
    data_tex = tree.nodes.new('ShaderNodeTexImage')
    data_tex.image = image('Data source', True)
    tree.links.new(data_tex.outputs['Color'], shader.inputs['Roughness'])
    tree.links.new(data_tex.outputs['Color'], shader.inputs['Specular IOR Level'])
    normal_tex = tree.nodes.new('ShaderNodeTexImage')
    normal_tex.image = image('Normal source', True)
    normal = tree.nodes.new('ShaderNodeNormalMap')
    normal.inputs['Strength'].default_value = 0.35
    tree.links.new(normal_tex.outputs['Color'], normal.inputs['Color'])
    tree.links.new(normal.outputs['Normal'], shader.inputs['Normal'])
    settings = mat.material_detail_visn
    settings.normal_asset_file = os.environ.get('VISN_TEST_NORMAL_ASSET', '')
    assert settings.borrow_a and settings.borrow_b
    # 旧目标/UV覆盖字段不再参与选择；只认当前恰好单选的 BSDF。
    settings.target_node = 'Ignored legacy node'
    settings.uv_a = settings.uv_b = 'Ignored legacy UV'
    for node in tree.nodes:
        node.select = False
    assert md.shader_target(mat) == shader  # 唯一BSDF无需选择。
    shader.select = True
    color_tex.select = True
    assert md.shader_target(mat) == shader
    color_tex.select = False
    assert md.shader_target(mat) == shader
    baseline = state(tree)
    kind, config, preview = md.plan(mat)
    assert preview['new_node_count'] == 6 and state(tree) == baseline
    assert all('占位' in layer['label'] for layer in config['layers'])
    kind, op, result = md.apply(mat)
    assert result['status'] == 'applied' and md.verify(mat, kind, op)['valid']
    assert [node for node in tree.nodes if node.select] == [shader]
    nodes = [node for node in tree.nodes if node.get(md.color.OWNER) == op]
    mix = next(node for node in nodes if node.type == 'MIX_RGB')
    mapping = next(node for node in nodes if node.type == 'MAPPING')
    for item in nodes:
        if item.type == 'MAPPING':
            control = item.inputs['Scale'].links[0].from_node
            assert control.type == 'VALUE' and control.parent == item.parent
            assert control.outputs[0].default_value == 1
    assert mix.blend_type == 'MIX' and mix.inputs[0].default_value == 0
    assert not mix.use_clamp
    mix.blend_type = 'MULTIPLY'
    mix.inputs[0].default_value = 0.42
    mapping.inputs['Scale'].default_value = (3, -3, 1)
    mix.name = 'User renamed mix'
    settings.borrow_a = settings.borrow_b = False
    settings.image_a = settings.image_b = None
    tuned = state(tree)
    assert md.apply(mat, operation_id=op)[2]['status'] == 'already_applied'
    assert state(tree) == tuned and abs(mix.inputs[0].default_value - 0.42) < 1e-6
    assert tuple(mapping.inputs['Scale'].default_value) == (3, -3, 1)
    print('PASS_PREVIEW_REPEAT_TUNING')
    # 默认每次一层；显式ID才表示Agent幂等重试，叠层后各层记录保持有效。
    settings.borrow_a = True
    first = op
    _, second, _ = md.apply(mat)
    _, third, _ = md.apply(mat)
    assert len({first, second, third}) == 3 and len(md.layer_units(mat)) == 3
    assert all(md.verify(mat, 'COLOR', token)['valid'] for token in (first, second, third))
    md.remove(mat, 'COLOR', second)
    assert md.verify(mat, 'COLOR', first)['valid'] and md.verify(mat, 'COLOR', third)['valid']
    md.remove(mat, 'COLOR', first)
    assert md.verify(mat, 'COLOR', third)['valid']
    md.remove(mat, 'COLOR', third)
    assert graph(state(tree)) == graph(baseline)
    for node in tree.nodes:
        node.select = node == shader
    kind, op, result = md.apply(mat)
    mix = next(node for node in tree.nodes if node.get(md.color.OWNER) == op and node.type == 'MIX_RGB')
    print('PASS_STACK_SPLICE')
    # 用户在候选图和Mix之间手加Gamma并放进层Frame后，仍可连续叠加。
    frame = mix.parent
    candidate = mix.inputs[2].links[0].from_socket
    gamma = tree.nodes.new('ShaderNodeGamma')
    gamma.parent = frame
    gamma.inputs['Gamma'].default_value = 1.8
    tree.links.new(candidate, gamma.inputs['Color'])
    tree.links.new(gamma.outputs['Color'], mix.inputs[2])
    original_manifest = frame[md.color.MANIFEST]
    manual = state(tree)
    assert not md.verify(mat, kind, op)['valid']
    _, first_extra, _ = md.apply(mat)
    assert frame[md.color.MANIFEST] == original_manifest
    assert md.verify(mat, kind, first_extra)['valid']
    _, second_extra, _ = md.apply(mat)
    assert md.verify(mat, kind, first_extra)['valid'] and md.verify(mat, kind, second_extra)['valid']
    assert gamma.parent == frame and abs(gamma.inputs['Gamma'].default_value - 1.8) < 1e-6
    assert mix.inputs[2].links[0].from_node == gamma
    # 删除任意新层不能删除、认领或覆盖手动Gamma；改过的旧层仍拒绝自动删除。
    md.remove(mat, kind, first_extra)
    assert md.verify(mat, kind, second_extra)['valid']
    md.remove(mat, kind, second_extra)
    assert graph(state(tree)) == graph(manual) and frame[md.color.MANIFEST] == original_manifest
    refuse(md.remove, mat, kind, op)
    tree.links.new(candidate, mix.inputs[2])
    tree.nodes.remove(gamma)
    assert md.verify(mat, kind, op)['valid']
    print('PASS_MANUAL_GAMMA_STACK_PRESERVED')
    # 外连冲突、外部驱动以及 NLA 依赖不能被移除操作破坏。
    extra = tree.links.new(mix.outputs[0], shader.inputs['Emission Color'])
    refuse(md.remove, mat, kind, op)
    tree.links.remove(extra)
    obj['detail_probe'] = 0.0
    curve = obj.driver_add('["detail_probe"]')
    variable = curve.driver.variables.new()
    variable.type = 'SINGLE_PROP'
    variable.targets[0].id_type = 'NODETREE'
    variable.targets[0].id = tree
    variable.targets[0].data_path = mix.inputs[0].path_from_id('default_value')
    refuse(md.remove, mat, kind, op)
    obj.driver_remove('["detail_probe"]')
    mix.inputs[0].keyframe_insert('default_value', frame=1)
    animation = tree.animation_data
    action = animation.action
    track = animation.nla_tracks.new()
    track.strips.new('Detail NLA', 1, action)
    animation.action = None
    refuse(md.remove, mat, kind, op)
    animation.nla_tracks.remove(track)
    md.remove(mat, kind, op)
    assert graph(state(tree)) == graph(baseline)
    print('PASS_REMOVAL_DEPENDENCIES')
    settings.borrow_a = settings.borrow_b = True
    original_verify = md.verify
    rollback_before = state(tree)
    md.verify = lambda *args: {'valid': False}
    try:
        try:
            md.apply(mat)
            raise AssertionError('Expected scale rollback')
        except ValueError:
            assert state(tree) == rollback_before
    finally:
        md.verify = original_verify
    print('PASS_SCALE_ROLLBACK')
    # 原始未连接颜色的 NLA 动画不能被一个当前帧常数替代。
    link = shader.inputs['Base Color'].links[0]
    tree.links.remove(link)
    shader.inputs['Base Color'].keyframe_insert('default_value', frame=2)
    animation = tree.animation_data
    action = animation.action
    track = animation.nla_tracks.new()
    track.strips.new('Original color NLA', 1, action)
    animation.action = None
    settings.borrow_a = settings.borrow_b = False
    settings.image_a = settings.image_b = color_tex.image
    refuse(md.plan, mat)
    animation.nla_tracks.remove(track)
    tree.links.new(color_tex.outputs['Color'], shader.inputs['Base Color'])
    # 法线在原解码之后，原图/Strength保留，新组A接原法线，B接候选解码。
    settings.channel = 'NORMAL'
    settings.borrow_a = settings.borrow_b = True
    kind, op, result = md.apply(mat)
    assert result['status'] == 'applied'
    assert md.verify(mat, kind, op)['neutral']
    assert len([node for node in tree.nodes if node.type == 'NORMAL_MAP']) == 2
    assert abs(normal.inputs['Strength'].default_value - 0.35) < 1e-6
    blend = shader.inputs['Normal'].links[0].from_node
    assert blend.type == 'GROUP' and blend.inputs['法线 A'].links[0].from_node == normal
    assert blend.inputs['B 强度'].default_value == 0
    for node in tree.nodes:
        if node.get(md.channels.OWNER) == op and node.type == 'MAPPING':
            assert tuple(node.inputs['Rotation'].default_value) == (0, 0, 0)
            assert tuple(node.inputs['Scale'].default_value) == (1, 1, 1)
    # metadata 由新适配器识别，但保留原型 v1 API 直接检查/移除兼容性。
    assert md.operations(mat)[0]['manifest']['version'] == 1
    assert md.channels.verify_channel_staging(mat, op)['valid']
    settings.channel = 'METALLIC'
    before = state(tree)
    metal_kind, metal_op, metal_result = md.apply(mat)
    assert metal_result['status'] == 'applied' and md.verify(mat, metal_kind, metal_op)['valid']
    metal_nodes = [node for node in tree.nodes if node.get(md.channels.OWNER) == metal_op]
    assert any(node.type == 'VALUE' and node.get(md.channels.ROLE) == 'original_0' for node in metal_nodes)
    assert next(node for node in metal_nodes if node.type == 'TEX_IMAGE').image is None
    md.remove(mat, metal_kind, metal_op)
    assert graph(state(tree)) == graph(before) and not shader.inputs['Metallic'].is_linked
    settings.channel = 'ROUGHNESS'
    second = bpy.data.objects.new('Shared mesh user', obj.data)
    bpy.context.collection.objects.link(second)
    assert mat.users == 1 and md.shared(mat)
    settings.allow_shared = False  # 旧文件里的开关不再阻止原生共享材质编辑。
    assert md.apply(mat)[2]['status'] == 'applied'
    md.remove(mat, kind, op)
    assert second.data.materials[0] == obj.data.materials[0] == mat
    print('PASS_NORMAL_METALLIC_SHARED_MESH')
    # 多个 BSDF 选中也必须拒绝；支持只有 Color 输入的 Diffuse BSDF。
    diffuse = tree.nodes.new('ShaderNodeBsdfDiffuse')
    tree.links.new(color_tex.outputs['Color'], diffuse.inputs['Color'])
    diffuse.select = shader.select = True
    refuse(md.plan, mat)
    shader.select = False
    settings.channel = 'COLOR'
    settings.borrow_a = settings.borrow_b = True
    k, operation_id, result = md.apply(mat)
    assert result['status'] == 'applied'
    assert next(item for item in md.operations(mat) if item['id'] == operation_id)['targets'][0]['node'] == diffuse.name
    md.remove(mat, k, operation_id)
    tree.nodes.remove(diffuse)
    shader.select = True
    print('PASS_SINGLE_BSDF_SELECTION')
    # 固定编辑器按 space.id；组内及 World 不能借同名节点定位到根层。
    fake = SimpleNamespace(space_data=SimpleNamespace(type='NODE_EDITOR', tree_type='ShaderNodeTree',
        shader_type='OBJECT', id=mat, edit_tree=tree))
    assert md.root_material(fake) == mat
    group = bpy.data.node_groups.new('Nested material', 'ShaderNodeTree')
    fake.space_data.edit_tree = group
    assert md.root_material(fake) is None
    fake.space_data.edit_tree = tree
    fake.space_data.shader_type = 'WORLD'
    assert md.root_material(fake) is None
    uid, tree_uid = str(mat.session_uid), str(tree.session_uid)
    mat.name = 'Renamed captured material'
    assert md._resolve_material(fake, uid, tree_uid) == mat
    print('PASS_PIN_ROOT_UID')
    # 损坏的私有记录以错误项显示，不能把检查/移除变成无提示成功。
    operation = md.operations(mat)[0]
    library = md.LIBRARIES[operation['kind']]
    frame = next(node for node in tree.nodes if node.get(library.MANIFEST))
    record = frame[library.MANIFEST]
    frame[library.MANIFEST] = '[]'
    assert md.operations(mat)[0]['error']
    refuse(md.verify, mat, operation['kind'], operation['id'])
    refuse(md.remove, mat, operation['kind'], operation['id'])
    frame[library.MANIFEST] = record
    print('PASS_CORRUPT_RECORD')
finally:
    md.unregister()
print('PASS_MATERIAL_DETAIL_ADAPTER', bpy.app.version_string)
