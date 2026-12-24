"""隔离后台：居中开槽、左右移动/嵌套框、Texture Coordinate UV、Non-Color及回退。"""
import importlib
from pathlib import Path
import sys
from unittest.mock import patch

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
md = importlib.import_module(ROOT.name + '.core.material_detail')
md.register()
try:
    mat = bpy.data.materials.new('Insert test')
    mat.use_nodes = True
    obj = bpy.context.active_object
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    tree = mat.node_tree
    shader = tree.nodes.get('Principled BSDF')
    output = tree.nodes.get('Material Output')
    source = tree.nodes.new('ShaderNodeTexImage')
    original = bpy.data.images.new('Original', width=4, height=4)
    source.image = original
    tree.links.new(source.outputs['Color'], shader.inputs['Base Color'])
    source.location, shader.location, output.location = (-500, 100), (0, 100), (400, 100)
    source.width, shader.width = 220, 220
    for uv_layer in list(obj.data.uv_layers):
        obj.data.uv_layers.remove(uv_layer)  # 普通通道采用原生默认UV输出，不强制指定命名UV层。
    candidate = bpy.data.images.new('00_detail_Insert', width=4, height=4)
    candidate.colorspace_settings.name = 'sRGB'
    shared = bpy.data.materials.new('Shared image user')
    shared.use_nodes = True
    shared_node = shared.node_tree.nodes.new('ShaderNodeTexImage')
    shared_node.image = candidate
    old_positions = {node:tuple(node.location) for node in tree.nodes}
    preview = md.plan(mat, image=candidate)[2]
    assert preview['requires_colorspace_change'] and candidate.colorspace_settings.name == 'sRGB'
    assert all(tuple(node.location)==position for node,position in old_positions.items())
    layout = md.detail_layout.plan(tree, shader.inputs['Base Color'], shader)
    kind, op, _ = md.apply(mat, image=candidate)
    assert candidate.colorspace_settings.name == shared_node.image.colorspace_settings.name == 'Non-Color'
    assert source.location.x < old_positions[source][0] and shader.location.x > old_positions[shader][0]
    assert output.location.x > old_positions[output][0]
    assert all(node.location.y==position[1] for node,position in old_positions.items())
    frame, = [unit['frame'] for unit in md.layer_units(mat)]
    assert tuple(frame.location)==tuple(layout['origin'])
    cx, cy = layout['center']
    hw, hh = layout['half_size']
    assert md._node_rect(source)[2] < cx-hw
    assert md._node_rect(shader)[0] > cx+hw
    nodes = [node for node in tree.nodes if node.get(md.color.OWNER)==op]
    coordinate = next(node for node in nodes if node.type=='TEX_COORD')
    mapping = next(node for node in nodes if node.type=='MAPPING')
    assert mapping.inputs['Vector'].links[0].from_socket == coordinate.outputs['UV']
    assert not any(node.type=='UVMAP' for node in nodes)
    scale = mapping.inputs['Scale'].links[0].from_node
    assert scale.location.y < coordinate.location.y-260
    md.remove(mat, kind, op)
    # 带有父Frame的源与目标在同一层开槽；根层Output也随Frame扩张向右让位。
    parent = tree.nodes.new('NodeFrame')
    parent.location = (100, 200)
    source.parent = shader.parent = parent
    source.location, shader.location = (-500, 100), (0, 100)
    parent_parent = parent.parent
    before_output = output.location.copy()
    kind, op, _ = md.apply(mat, image=candidate)
    frame = next(unit['frame'] for unit in md.layer_units(mat) if unit['id']==op)
    assert frame.parent == parent and source.parent == shader.parent == parent
    assert parent.parent == parent_parent and output.location.x > before_output.x
    assert md.verify(mat, kind, op)['valid']
    md.remove(mat, kind, op)
    print('PASS_CENTERED_HORIZONTAL_INSERT_TEXCOORD_UV_SHARED_NONCOLOR')
    # Data通道同样用Texture Coordinate的默认UV输出，并直接修改共享图片。
    candidate.colorspace_settings.name = 'sRGB'
    kind, op, _ = md.apply(mat, image=candidate, channel='ROUGHNESS')
    assert candidate.colorspace_settings.name=='Non-Color'
    data_image = next(node for node in tree.nodes if node.get(md.channels.OWNER)==op and node.type=='TEX_IMAGE')
    data_mapping = data_image.inputs['Vector'].links[0].from_node
    data_coordinate = data_mapping.inputs['Vector'].links[0].from_socket
    assert data_coordinate.node.type=='TEX_COORD' and data_coordinate.name=='UV'
    assert md.verify(mat, kind, op)['valid']
    md.remove(mat, kind, op)
    # 移动布局之后故障，位置、旧拓扑与图片色彩空间全部回退。
    candidate.colorspace_settings.name = 'sRGB'
    before_nodes, before_groups = set(tree.nodes), set(bpy.data.node_groups)
    before_positions = {node:tuple(node.location) for node in tree.nodes}
    before_links = {(link.from_socket, link.to_socket) for link in tree.links}
    real_layout = md.detail_layout.apply
    def fail_layout(*args):
        real_layout(*args)
        raise ValueError('Injected layout failure')
    with patch.object(md.detail_layout, 'apply', side_effect=fail_layout):
        try:
            md.apply(mat, image=candidate)
            raise AssertionError('Expected layout failure')
        except ValueError as error:
            assert 'Injected' in str(error)
    assert set(tree.nodes)==before_nodes and set(bpy.data.node_groups)==before_groups
    assert all(tuple(node.location)==position for node,position in before_positions.items())
    assert {(link.from_socket, link.to_socket) for link in tree.links} == before_links
    assert candidate.colorspace_settings.name=='sRGB'
    print('PASS_INSERT_COLORSPACE_FAILURE_ROLLBACK')
finally:
    md.unregister()
print('PASS_DETAIL_INSERT', bpy.app.version_string)
