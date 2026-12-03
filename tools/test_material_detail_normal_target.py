"""隔离后台：真实用户法线资产、Bump/Normal Map、目标记忆及叠层回退。

VISN_TEST_NORMAL_ASSET 指向只读资产库blend文件；不保存该文件或用户工程。
"""
import importlib
import json
import os
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')
ASSET = Path(os.environ['VISN_TEST_NORMAL_ASSET']).resolve()
md.register()
try:
    mat = bpy.data.materials.new('Normal target test')
    mat.use_nodes = True
    obj = bpy.context.active_object
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    tree, settings = mat.node_tree, mat.material_detail_visn
    library = bpy.context.preferences.filepaths.asset_libraries.new(name='Normal fixture', directory=str(ASSET.parent))
    resolved = md.normal_asset.resolve(settings)
    assert Path(resolved['path']) == ASSET and not bpy.data.node_groups.get(resolved['group'])
    settings.normal_asset_file = str(ASSET)
    a = tree.nodes.get('Principled BSDF')
    a.name = 'A'
    candidate = bpy.data.images.new('00_detail_Normal', width=4, height=4)
    candidate.colorspace_settings.name = 'Non-Color'
    candidate.generated_color = (.5, .5, 1, 1)
    def select(*nodes):
        for node in tree.nodes:
            node.select = node in nodes
    # 唯一BSDF零选择/其他节点选择都可用，只读计划不提前写目标记忆。
    select()
    assert md.shader_target(mat) == a
    before = (len(tree.nodes), set(bpy.data.node_groups))
    md.plan(mat, channel='COLOR')
    assert not settings.target_uuid and (len(tree.nodes), set(bpy.data.node_groups)) == before
    select(tree.nodes.get('Material Output'))
    k, token, _ = md.apply(mat, channel='COLOR')
    md.remove(mat, k, token)
    assert settings.target_uuid
    # 三个BSDF：先清空记忆演练首次选择，再持续A→B；改名/复制/删除/失败不会误选。
    b, c = tree.nodes.new('ShaderNodeBsdfDiffuse'), tree.nodes.new('ShaderNodeBsdfPrincipled')
    b.name, c.name = 'B', 'C'
    settings.target_uuid = ''
    # Mute的BSDF不计数，即使选中也不干扰唯一目标；实际添加不得改到静音节点。
    b.mute = c.mute = True
    select(b, c)
    assert md.shader_target(mat) == a
    k, token, _ = md.apply(mat, channel='COLOR')
    assert md.operations(mat)[0]['targets'][0]['node'] == a.name
    assert not b.inputs['Color'].is_linked and not c.inputs['Base Color'].is_linked
    md.remove(mat, k, token)
    a.mute = True
    before = (len(tree.nodes), len(tree.links), settings.target_uuid)
    try:
        md.apply(mat, channel='COLOR')
        raise AssertionError('Expected all-muted refusal')
    except ValueError as error:
        assert '没有未 Mute' in str(error)
    assert (len(tree.nodes), len(tree.links), settings.target_uuid) == before
    a.mute = b.mute = c.mute = False
    settings.target_uuid = ''
    select()
    try:
        md.shader_target(mat)
        raise AssertionError('Expected first target selection')
    except ValueError:
        pass
    select(a)
    k, token, _ = md.apply(mat, channel='COLOR')
    md.remove(mat, k, token)
    select(tree.nodes.get('Material Output'))
    assert md.shader_target(mat) == a
    a.name = 'Renamed A'
    assert md.shader_target(mat) == a
    select(b)
    k, token, _ = md.apply(mat, channel='COLOR')
    md.remove(mat, k, token)
    select()
    assert md.shader_target(mat) == b
    # 记忆目标静音时不再复用；另一个未静音目标被明确选中时可以切换。
    b.mute = True
    select(b)
    try:
        md.shader_target(mat)
        raise AssertionError('Expected muted memory refusal with two available targets')
    except ValueError:
        pass
    select(a, b)
    assert md.shader_target(mat) == a
    c.mute = True
    select(b)
    assert md.shader_target(mat) == a
    b.mute = c.mute = False
    print('PASS_MUTED_COUNT_SELECTION_MEMORY_ALL_MUTED')
    mixed_image, mixed_bump = tree.nodes.new('ShaderNodeTexImage'), tree.nodes.new('ShaderNodeBump')
    mixed_image.image = candidate
    for target in (a, b):
        select(mixed_image, mixed_bump, target)
        assert md.shader_target(mat) == target
        k, token, _ = md.apply(mat, channel='COLOR')
        md.remove(mat, k, token)
        select(mixed_image, mixed_bump)
        assert md.shader_target(mat) == target
    tree.nodes.remove(mixed_image)
    tree.nodes.remove(mixed_bump)
    select()
    print('PASS_MIXED_IMAGE_BUMP_SINGLE_BSDF_AND_MEMORY')
    old_uuid = settings.target_uuid
    select(c)
    try:
        md.apply(mat, channel='NORMAL')
        raise AssertionError('Expected missing normal refusal')
    except ValueError:
        pass
    assert settings.target_uuid == old_uuid
    select()
    assert md.shader_target(mat) == b
    tree.nodes.remove(b)
    try:
        md.shader_target(mat)
        raise AssertionError('Expected deleted target refusal')
    except ValueError:
        pass
    select(a)
    print('PASS_AUTO_REMEMBER_SWITCH_RENAME_DELETE_FAILURE')
    collision = bpy.data.node_groups.new(md.normal_asset.GROUP_NAME, 'ShaderNodeTree')
    collision.use_fake_user = True  # 同名但错误接口的用户组不能被替换或清理。
    # 实际Bump前置条件，其他接到Bump的用户连接保持。
    bump = tree.nodes.new('ShaderNodeBump')
    bump.inputs['Distance'].default_value = .015
    tree.links.new(bump.outputs['Normal'], a.inputs['Normal'])
    tree.links.new(bump.outputs['Normal'], c.inputs['Normal'])
    prior_nodes, prior_images, prior_groups = set(tree.nodes), set(bpy.data.images), set(bpy.data.node_groups)
    plan = md.plan(mat, image=candidate, channel='NORMAL')[2]
    assert plan['new_node_count'] == 7 and set(bpy.data.node_groups) == prior_groups
    kind, first, _ = md.apply(mat, image=candidate, channel='NORMAL')
    blend = a.inputs['Normal'].links[0].from_node
    group = blend.node_tree
    assert group.name.startswith(md.normal_asset.GROUP_NAME)
    assert len(group.nodes) == 12 and len(group.links) == 16
    assert blend.type == 'GROUP' and blend.inputs['法线 A'].links[0].from_node == bump
    assert blend.inputs['A 强度'].default_value == 1 and blend.inputs['B 强度'].default_value == 0
    decoder = blend.inputs['法线 B'].links[0].from_node
    assert decoder.type == 'NORMAL_MAP' and decoder.space == 'TANGENT'
    assert decoder.inputs['Color'].links[0].from_node.image == candidate
    mapping = decoder.inputs['Color'].links[0].from_node.inputs['Vector'].links[0].from_node
    coordinate = mapping.inputs['Vector'].links[0].from_socket
    assert coordinate.node.type == 'TEX_COORD' and coordinate.name == 'UV'
    assert c.inputs['Normal'].links[0].from_node == bump
    assert set(bpy.data.images) == prior_images
    assert not any(node.type == 'MIX_RGB' for node in set(tree.nodes) - prior_nodes)
    assert md.verify(mat, kind, first)['neutral']
    blend.inputs['B 强度'].default_value = .43
    select()
    assert md.apply(mat, operation_id=first, channel='NORMAL')[2]['status'] == 'already_applied'
    _, middle, _ = md.apply(mat, image=candidate, channel='NORMAL')
    _, last, _ = md.apply(mat, image=candidate, channel='NORMAL')
    assert all(md.verify(mat, kind, op)['valid'] for op in (first, middle, last))
    assert all(node.node_tree == group for node in tree.nodes if node.get(md.channels.OWNER) and node.type == 'GROUP')
    for op in (middle, first, last):
        md.remove(mat, kind, op)
        assert all(md.verify(mat, item['kind'], item['id'])['valid'] for item in md.operations(mat))
    assert set(tree.nodes) == prior_nodes and a.inputs['Normal'].links[0].from_node == bump
    print('PASS_BUMP_USER_ASSET_VECTOR_CHAIN_SPLICE')
    # 原Normal Map模式以及旧编码RGB层仍兼容；新层放在Normal输出后。
    normal = tree.nodes.new('ShaderNodeNormalMap')
    normal.inputs['Strength'].default_value = .37
    texture = tree.nodes.new('ShaderNodeTexImage')
    texture.image = candidate
    tree.links.new(texture.outputs['Color'], normal.inputs['Color'])
    tree.links.new(normal.outputs['Normal'], a.inputs['Normal'])
    legacy = {'operation_id':'legacy-normal', 'allow_shared':True, 'skip_without_image':True,
        'channels':[{'channel':'Normal', 'target_node':normal.name, 'target_socket':'Color',
                     'layers':[{'image_name':candidate.name, 'uv_map':'UVMap'}]}]}
    md.channels.apply_channel_staging(mat, legacy)
    assert md.apply(mat, operation_id='legacy-normal', channel='NORMAL')[2]['status'] == 'already_applied'
    kind, op, _ = md.apply(mat, image=candidate, channel='NORMAL')
    assert a.inputs['Normal'].links[0].from_node.inputs['法线 A'].links[0].from_node == normal
    assert abs(normal.inputs['Strength'].default_value - .37) < 1e-6
    md.remove(mat, kind, op)
    md.remove(mat, kind, 'legacy-normal')
    assert normal.inputs['Color'].links[0].from_node == texture
    print('PASS_NORMAL_MAP_AND_LEGACY_RGB')
    # 新资产追加后扩展失败，回退新组/节点/连线，保留其他用户的组。
    bpy.data.node_groups.remove(group)
    groups_before, nodes_before = set(bpy.data.node_groups), set(tree.nodes)
    original = md._add_scale_controls
    md._add_scale_controls = lambda *args: (_ for _ in ()).throw(ValueError('Injected extension failure'))
    try:
        try:
            md.apply(mat, image=candidate, channel='NORMAL')
            raise AssertionError('Expected rollback')
        except ValueError as error:
            assert 'Injected' in str(error)
        assert set(bpy.data.node_groups) == groups_before and set(tree.nodes) == nodes_before
        assert a.inputs['Normal'].links[0].from_node == normal
    finally:
        md._add_scale_controls = original
    # 保存实际资产层和记忆，供独立进程复验。
    kind, op, _ = md.apply(mat, image=candidate, channel='NORMAL')
    select()
    out = ROOT / 'temp' / ('normal-target-' + str(bpy.app.version[1]))
    out.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / 'normal.blend'))
    print('PASS_ROLLBACK_ASSET_AND_SAVED', bpy.app.version_string)
finally:
    md.unregister()
print('PASS_NORMAL_TARGET', bpy.app.version_string)
