"""隔离后台：节点编辑器入口、原生重命名和当前编辑层边界。"""
import importlib
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
tools = importlib.import_module(ROOT.name + '.core.node_tools')
panels = importlib.import_module(ROOT.name + '.ui.bekkan.geometry_panel')


def topology(tree):
    return {(link.from_node.as_pointer(), link.from_socket.identifier,
             link.to_node.as_pointer(), link.to_socket.identifier) for link in tree.links}


def add_examples(tree):
    first = tree.nodes.new('ShaderNodeMath')
    first.name, first.label = 'A', 'B'
    second = tree.nodes.new('ShaderNodeMath')
    second.name, second.label = 'B', 'A'
    first.operation, second.operation = 'MULTIPLY', 'SUBTRACT'
    tree.links.new(first.outputs[0], second.inputs[0])
    blocker = tree.nodes.new('ShaderNodeValue')
    blocker.name = '重复'
    duplicates = [tree.nodes.new('ShaderNodeValue') for _ in range(2)]
    for node in duplicates:
        node.label = '重复'
    inner = bpy.data.node_groups.new('Protected inner', tree.bl_idname)
    inside = inner.nodes.new('ShaderNodeMath')
    inside.label, inside.show_options = '内部备注', False
    group = tree.nodes.new('GeometryNodeGroup' if tree.bl_idname == 'GeometryNodeTree' else 'ShaderNodeGroup')
    group.node_tree = inner
    group.label = '外层组备注'
    frame = tree.nodes.new('NodeFrame')
    frame.label = '框架备注'
    first.parent = frame
    try:
        comment = tree.nodes.new('NodeComment')
        comment.name, comment.label = '备注节点原名', '备注节点标签'
        comment.text = '保留备注文字和参数'
        comment['_visn_fotosketcher_preset'] = 'PAINT11'
    except RuntimeError:
        print('COMMENT_NODE_UNAVAILABLE', tree.bl_idname, bpy.app.version_string)
    for i, node in enumerate(tree.nodes):
        node.show_options = False
        node.select = i % 2 == 0
    tree.nodes.active = first
    driver, variable = None, None
    first.inputs[1].default_value = 0.6
    if tree.bl_idname == 'ShaderNodeTree':
        driver = first.inputs[0].driver_add('default_value')
        driver.driver.expression = '0.25'
        first.inputs[1].keyframe_insert('default_value', frame=1)
        referenced = blocker.outputs[0].driver_add('default_value')
        variable = referenced.driver.variables.new()
        variable.type = 'SINGLE_PROP'
        variable.targets[0].id_type = 'NODETREE'
        variable.targets[0].id = tree
        variable.targets[0].data_path = first.inputs[0].path_from_id('default_value')
    return first, second, blocker, duplicates, group, inside, driver, variable


def check(tree):
    first, second, blocker, duplicates, group, inside, driver, variable = add_examples(tree)
    old_topology = topology(tree)
    original = {node: (node.name, tuple(node.location), node.parent, node.select)
                for node in tree.nodes}
    count = len(tree.nodes)
    original_group_name = group.node_tree.name
    annotations = {node: (node.name, node.label, node.show_options, getattr(node, 'text', None))
                   for node in tree.nodes if node.bl_idname in {'NodeFrame', 'NodeComment'}}
    result = tools.labels_to_names(tree)
    assert result['renamed'] == 5 and result['opened'] == count - len(annotations)
    assert result['skipped'] == len(annotations)
    assert first.name == 'B' and second.name == 'A'
    assert blocker.name == '重复'
    assert {node.name for node in duplicates} == {'重复.001', '重复.002'}
    assert group.name == '外层组备注' and group.node_tree.name == original_group_name
    assert inside.label == '内部备注' and not inside.show_options
    assert first.operation == 'MULTIPLY' and second.operation == 'SUBTRACT'
    assert topology(tree) == old_topology and len(tree.nodes) == count
    assert tree.nodes.active == first
    for node in tree.nodes:
        if node in annotations:
            assert (node.name, node.label, node.show_options, getattr(node, 'text', None)) == annotations[node]
            if node.bl_idname == 'NodeComment':
                assert node['_visn_fotosketcher_preset'] == 'PAINT11'
        else:
            assert not node.label and node.show_options
        assert (tuple(node.location), node.parent, node.select) == original[node][1:]
    if driver:
        assert driver.data_path == first.inputs[0].path_from_id('default_value')
        assert variable.targets[0].data_path == driver.data_path
        action = tree.animation_data.action
        curves = [curve for layer in action.layers for strip in layer.strips
                  for bag in strip.channelbags for curve in bag.fcurves]
        assert curves[0].data_path == first.inputs[1].path_from_id('default_value')
    names = tuple(node.name for node in tree.nodes)
    assert tools.labels_to_names(tree)['renamed'] == 0
    assert names == tuple(node.name for node in tree.nodes)


material = bpy.data.materials.new('Labels material')
check(material.node_tree)
geometry = bpy.data.node_groups.new('Labels geometry', 'GeometryNodeTree')
geometry.is_modifier = True
geometry.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
geometry.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
input_node = geometry.nodes.new('NodeGroupInput')
output_node = geometry.nodes.new('NodeGroupOutput')
transform = geometry.nodes.new('GeometryNodeTransform')
transform.inputs['Translation'].default_value = (1, 2, 3)
geometry.links.new(input_node.outputs['Geometry'], transform.inputs['Geometry'])
geometry.links.new(transform.outputs['Geometry'], output_node.inputs['Geometry'])
cube = bpy.context.scene.objects['Cube']
modifier = cube.modifiers.new('Labels test', 'NODES')
modifier.node_group = geometry
bpy.context.view_layer.update()
before = tuple(tuple(v) for v in cube.evaluated_get(bpy.context.evaluated_depsgraph_get()).bound_box)
check(geometry)
bpy.context.view_layer.update()
assert tuple(tuple(v) for v in cube.evaluated_get(bpy.context.evaluated_depsgraph_get()).bound_box) == before
tools.register()
panels.register()
try:
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    area.type = 'NODE_EDITOR'
    space = area.spaces.active
    cube.data.materials.append(material)
    with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
        space.tree_type, space.shader_type = 'ShaderNodeTree', 'OBJECT'
        space.path.clear()
        space.path.start(material.node_tree)
        assert bpy.ops.node.labels_to_names_visn.poll()
        space.tree_type = 'GeometryNodeTree'
        space.path.clear()
        space.path.start(geometry)
        assert panels.BEKKAN_PT_geometry_scripts.poll(bpy.context)
        assert not panels.BEKKAN_PT_compositor_scripts.poll(bpy.context)
        assert bpy.ops.node.labels_to_names_visn.poll()
        assert bpy.ops.node.labels_to_names_visn() == {'FINISHED'}

        compositor = bpy.data.node_groups.new('Labels compositor', 'CompositorNodeTree')
        bpy.context.scene.compositing_node_group = compositor
        inner = bpy.data.node_groups.new('Inner compositor', 'CompositorNodeTree')
        group = compositor.nodes.new('CompositorNodeGroup')
        group.node_tree = inner
        group.label, group.show_options = '外层合成组', False
        frame = compositor.nodes.new('NodeFrame')
        frame.label, frame.show_options = '框架备注', False
        nested_frame = inner.nodes.new('NodeFrame')
        nested_frame.label = '组内备注'
        nested = inner.nodes.new('CompositorNodeGroup')
        nested.node_tree = bpy.data.node_groups.new('Leaf compositor', 'CompositorNodeTree')
        nested.label, nested.show_options = '当前组内节点', False
        space.tree_type = 'CompositorNodeTree'
        space.path.start(compositor)
        assert panels.BEKKAN_PT_compositor_scripts.poll(bpy.context)
        assert not panels.BEKKAN_PT_geometry_scripts.poll(bpy.context)
        assert bpy.ops.node.labels_to_names_visn() == {'FINISHED'}
        assert group.name == '外层合成组' and group.label == '' and group.show_options
        assert frame.label == '框架备注' and not frame.show_options
        assert nested.label == '当前组内节点' and not nested.show_options
        space.path.append(inner, node=group)
        assert panels.BEKKAN_PT_compositor_scripts.poll(bpy.context)
        assert bpy.ops.node.labels_to_names_visn() == {'FINISHED'}
        assert nested.name == '当前组内节点' and nested.label == '' and nested.show_options
        assert nested_frame.label == '组内备注'
finally:
    panels.unregister()
    tools.unregister()
print('PASS_NODE_LABELS', bpy.app.version_string)
