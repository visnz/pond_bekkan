"""隔离后台测试：blender -b --factory-startup --python-exit-code 1 -P 本文件。"""
import importlib
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
tools = importlib.import_module(ROOT.name + '.core.shader_tools')


def example():
    material = bpy.data.materials.new('ShaderLayoutTest')
    tree = material.node_tree
    shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
    output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
    coordinate = tree.nodes.new('ShaderNodeTexCoord')
    mapping = tree.nodes.new('ShaderNodeMapping')
    bump = tree.nodes.new('ShaderNodeBump')
    images = [tree.nodes.new('ShaderNodeTexImage') for _ in range(4)]
    for node, name in zip(images, ('Color', 'Roughness', 'Height', 'Alpha')):
        node.name = name
    tree.links.new(coordinate.outputs['UV'], mapping.inputs['Vector'])
    for node in images:
        tree.links.new(mapping.outputs['Vector'], node.inputs['Vector'])
    tree.links.new(images[0].outputs['Color'], shader.inputs['Base Color'])
    tree.links.new(images[1].outputs['Color'], shader.inputs['Roughness'])
    tree.links.new(images[2].outputs['Color'], bump.inputs['Height'])
    tree.links.new(bump.outputs['Normal'], shader.inputs['Normal'])
    tree.links.new(images[3].outputs['Alpha'], shader.inputs['Alpha'])
    for i, node in enumerate(tree.nodes):
        node.location = ((i % 3) * 45, -30 * (i % 2))
    return material, images, output


def topology(tree):
    return {(l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier)
            for l in tree.links}


def check_layout(tree, *, left_to_right=True, ui_scale=1, stack=()):
    for a, b in combinations(tree.nodes, 2):
        if a.parent != b.parent or (a in stack and b in stack):
            continue
        aw, ah = tools._node_size(a, ui_scale)
        bw, bh = tools._node_size(b, ui_scale)
        x_overlap = min(a.location.x + aw, b.location.x + bw) - max(a.location.x, b.location.x)
        y_overlap = min(a.location.y, b.location.y) - max(a.location.y - ah, b.location.y - bh)
        assert x_overlap <= 0 or y_overlap <= 0, (a.name, b.name, 'overlap')
    if not left_to_right:
        return
    for link in tree.links:
        if link.from_node.parent == link.to_node.parent:
            assert link.to_node.location.x >= link.from_node.location.x + tools._node_size(link.from_node, 1)[0]


def canvas(tree):
    return {n.name: (tuple(n.location), n.width, n.height, n.parent.name if n.parent else None)
            for n in tree.nodes}


def frame_return(tree, nested=False):
    frame = tree.nodes.new('NodeFrame')
    if nested:
        frame.parent = tree.nodes.new('NodeFrame')
    a, b, c = [tree.nodes.new('ShaderNodeMath') for _ in range(3)]
    a.name, b.name, c.name = 'A', 'B', 'C'
    a.parent, b.parent, c.parent = frame, frame.parent, frame
    a.inputs[0].default_value = .35
    a.inputs[1].default_value = .15
    b.operation = 'MULTIPLY'
    b.inputs[1].default_value = .6
    c.inputs[1].default_value = .1
    tree.links.new(a.outputs[0], b.inputs[0])
    tree.links.new(b.outputs[0], c.inputs[0])
    return a, b, c


def check_frame_return(tree, a, b, c, output, run):
    parents = {n: n.parent for n in tree.nodes}
    old = canvas(tree)
    old_anchor = output.location_absolute.copy()
    old_topology = topology(tree)
    old_params = [(n.operation, tuple(s.default_value for s in n.inputs)) for n in (a, b, c)]
    old_selection = {n: n.select for n in tree.nodes}
    run()
    assert canvas(tree) != old
    check_layout(tree, left_to_right=False)
    assert c.parent == a.parent != b.parent
    assert output.location_absolute == old_anchor
    assert topology(tree) == old_topology
    assert {n: n.parent for n in tree.nodes} == parents
    assert [(n.operation, tuple(s.default_value for s in n.inputs)) for n in (a, b, c)] == old_params
    assert {n: n.select for n in tree.nodes} == old_selection
    arranged = canvas(tree)
    run()
    assert canvas(tree) == arranged


addon.register()
try:
    material, images, output = example()
    tree = material.node_tree
    original_topology = topology(tree)
    original_output = output.location.copy()
    selection = {n.name: n.select for n in tree.nodes}
    default_roughness = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs['Roughness'].default_value
    assert tools.arrange_shader_tree(tree) == 9
    check_layout(tree)
    assert topology(tree) == original_topology and output.location == original_output
    assert {n.name: n.select for n in tree.nodes} == selection
    assert next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs['Roughness'].default_value == default_roughness
    positions = {n.name: tuple(n.location) for n in tree.nodes}
    tools.arrange_shader_tree(tree)
    assert positions == {n.name: tuple(n.location) for n in tree.nodes}, '重复排列应稳定'

    # 框架和备用节点：父级/链接不变，框架内也整理；不展开或修改引用节点组。
    frame = tree.nodes.new('NodeFrame')
    frame.label = 'Texture Sources'
    nested = tree.nodes.new('NodeFrame')
    nested.parent = frame
    for image in images:
        image.parent = nested
    spare = tree.nodes.new('ShaderNodeValue')
    group_tree = bpy.data.node_groups.new('UnchangedNestedShader', 'ShaderNodeTree')
    internal = group_tree.nodes.new('ShaderNodeValue')
    internal.location = (113, -217)
    group = tree.nodes.new('ShaderNodeGroup')
    group.node_tree = group_tree
    parent_before = {n: n.parent for n in tree.nodes}
    tools.arrange_shader_tree(tree)
    assert {n: n.parent for n in tree.nodes} == parent_before
    assert topology(tree) == original_topology
    assert tuple(internal.location) == (113, -217)
    check_layout(tree)

    # Shader Editor 材质上下文专用；禁用 World/Geometry/其他编辑器。
    space = SimpleNamespace(type='NODE_EDITOR', tree_type='ShaderNodeTree',
                            shader_type='OBJECT', id=material, edit_tree=tree)
    context = SimpleNamespace(space_data=space)
    assert tools.current_material_tree(context) == tree
    space.edit_tree = group_tree
    assert tools.current_material_tree(context) == group_tree
    space.shader_type = 'WORLD'
    assert tools.current_material_tree(context) is None
    space.shader_type, space.tree_type = 'OBJECT', 'GeometryNodeTree'
    assert tools.current_material_tree(context) is None
    space.type = 'VIEW_3D'
    assert tools.current_material_tree(context) is None

    # 只改选中贴图引用；共用图片去重，无图节点与其他类型忽略。
    for node in tree.nodes:
        node.select = False
    first = bpy.data.images.new('SharedSelectedImage', 1, 1)
    second = bpy.data.images.new('UnselectedImage', 1, 1)
    first.colorspace_settings.name = second.colorspace_settings.name = 'sRGB'
    images[0].image = images[1].image = first
    images[2].image = second
    images[0].select = images[1].select = images[3].select = True
    spare.select = True
    assert tools.selected_images_to_non_color(tree) == (1, 0, 0)
    assert first.colorspace_settings.name == 'Non-Color'
    assert second.colorspace_settings.name == 'sRGB'
    assert tools.selected_images_to_non_color(tree) == (0, 1, 0)
    for node in tree.nodes:
        node.select = False
    assert tools.selected_images_to_non_color(tree) == (0, 0, 0)

    # 材质顶层：真实信号 A → B → C，折叠框架后才形成 Frame → B → Frame。
    top = bpy.data.materials.new('Frame return material').node_tree
    a, b, c = frame_return(top)
    top_shader = next(n for n in top.nodes if n.type == 'BSDF_PRINCIPLED')
    top_output = next(n for n in top.nodes if n.type == 'OUTPUT_MATERIAL')
    top.links.new(c.outputs[0], top_shader.inputs['Roughness'])
    check_frame_return(top, a, b, c, top_output, lambda: tools.arrange_shader_tree(top))

    # 共享组的嵌套框架：只整理当前组画布，两个外层材质和组内引用的其他树都保留。
    shared = bpy.data.node_groups.new('Shared frame return', 'ShaderNodeTree')
    shared.interface.new_socket(name='Result', in_out='OUTPUT', socket_type='NodeSocketFloat')
    output = shared.nodes.new('NodeGroupOutput')
    a, b, c = frame_return(shared, nested=True)
    shared.links.new(c.outputs[0], output.inputs['Result'])
    spare_group = shared.nodes.new('ShaderNodeGroup')
    spare_group.node_tree = group_tree
    materials = [bpy.data.materials.new(name) for name in ('Owner A', 'Owner B')]
    instances = [owner.node_tree.nodes.new('ShaderNodeGroup') for owner in materials]
    for instance in instances:
        instance.node_tree = shared
    old_owners = [canvas(owner.node_tree) for owner in materials]
    other_canvas = canvas(group_tree)
    interface = [(item.identifier, item.name) for item in shared.interface.items_tree]
    space.type, space.tree_type, space.id, space.edit_tree = 'NODE_EDITOR', 'ShaderNodeTree', materials[0], shared
    assert tools.current_material_tree(context) == shared
    check_frame_return(shared, a, b, c, output,
                       lambda: tools.arrange_shader_tree(tools.current_material_tree(context)))
    assert instances[0].node_tree == instances[1].node_tree == shared
    assert [canvas(owner.node_tree) for owner in materials] == old_owners
    assert canvas(group_tree) == other_canvas
    assert [(item.identifier, item.name) for item in shared.interface.items_tree] == interface

    # 真实循环图取消前不改变任何位置、框架尺寸或父级。
    cycle = bpy.data.node_groups.new('CycleGuard', 'ShaderNodeTree')
    a, b = cycle.nodes.new('ShaderNodeMath'), cycle.nodes.new('ShaderNodeMath')
    frame = cycle.nodes.new('NodeFrame')
    frame.shrink = False
    frame.width, frame.height = 531, 422
    a.parent = frame
    cycle.links.new(a.outputs[0], b.inputs[0])
    cycle.links.new(b.outputs[0], a.inputs[0])
    before = canvas(cycle)
    try:
        tools.arrange_shader_tree(cycle)
    except ValueError as error:
        assert '循环' in str(error) and a.name in str(error) and b.name in str(error)
    else:
        raise AssertionError('循环图应给出可理解的取消结果')
    assert before == canvas(cycle)

    # 合成编辑器沿用整理按钮，同时可在进入合成组后只整理当前编辑层。
    comp = bpy.data.node_groups.new('Arrange compositor', 'CompositorNodeTree')
    bpy.context.scene.compositing_node_group = comp
    inner = bpy.data.node_groups.new('Arrange compositor group', 'CompositorNodeTree')
    for current in (comp, inner):
        current.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    instance = comp.nodes.new('CompositorNodeGroup')
    instance.node_tree = inner
    outer_output = comp.nodes.new('NodeGroupOutput')
    comp.links.new(instance.outputs[0], outer_output.inputs[0])
    frame = inner.nodes.new('NodeFrame')
    a, b, c = [inner.nodes.new('CompositorNodeBlur') for _ in range(3)]
    a.parent = c.parent = frame
    inner_output = inner.nodes.new('NodeGroupOutput')
    for source, target in ((a, b), (b, c), (c, inner_output)):
        inner.links.new(source.outputs['Image'], target.inputs['Image'])
    comp_topology, inner_topology = topology(comp), topology(inner)
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    area.type = 'NODE_EDITOR'
    area.ui_type = 'CompositorNodeTree'
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region):
        editor = area.spaces.active
        editor.path.start(comp)
        assert tools.current_compositor_tree(bpy.context) == comp
        assert bpy.ops.node.arrange_material_visn() == {'FINISHED'}
        check_layout(comp)
        outer_canvas, old_inner = canvas(comp), canvas(inner)
        editor.path.append(inner, node=instance)
        assert tools.current_compositor_tree(bpy.context) == inner
        assert bpy.ops.node.arrange_material_visn() == {'FINISHED'}
        check_layout(inner, left_to_right=False)
        assert canvas(inner) != old_inner and a.parent == c.parent == frame and b.parent is None
        assert canvas(comp) == outer_canvas
        assert topology(comp) == comp_topology and topology(inner) == inner_topology
    area.type = 'VIEW_3D'

    # 几何节点：同一多输入插口按原有插槽顺序错位叠放，同时给其他节点留足位置。
    geometry = bpy.data.node_groups.new('Arrange geometry', 'GeometryNodeTree')
    geometry.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    output = geometry.nodes.new('NodeGroupOutput')
    join = geometry.nodes.new('GeometryNodeJoinGeometry')
    preview = geometry.nodes.new('GeometryNodeTransform')
    sources = [geometry.nodes.new('GeometryNodeObjectInfo') for _ in range(4)]
    for i, node in enumerate(sources):
        node.width = 145 + 20 * i
        node.select = i % 2 == 0
    for node in (sources[2], sources[0], sources[3], sources[1]):
        geometry.links.new(node.outputs['Geometry'], join.inputs[0])
    geometry.links.new(sources[3].outputs['Geometry'], preview.inputs['Geometry'])
    geometry.links.new(join.outputs['Geometry'], output.inputs['Geometry'])
    original_order = [(l.from_node, l.multi_input_sort_id) for l in join.inputs[0].links]
    stack = [node for node, _ in sorted(original_order, key=lambda entry: -entry[1])
             if node != sources[3]]
    original_links = topology(geometry)
    selection = [node.select for node in geometry.nodes]
    output_pos = output.location.copy()

    area.type = 'NODE_EDITOR'
    area.ui_type = 'GeometryNodeTree'
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region):
        editor = area.spaces.active
        editor.pin = True
        editor.node_tree = geometry
        assert tools.current_geometry_tree(bpy.context) == geometry
        assert bpy.ops.node.arrange_material_visn() == {'FINISHED'}
        for upper, lower in zip(stack, stack[1:]):
            assert upper.location.x + upper.width > lower.location.x + lower.width
            assert 0 < upper.location.y - lower.location.y < tools._node_size(upper, 1)[1]
        check_layout(geometry, stack=stack)
        assert output.location == output_pos
        assert topology(geometry) == original_links
        assert [(l.from_node, l.multi_input_sort_id) for l in join.inputs[0].links] == original_order
        assert [node.select for node in geometry.nodes] == selection
        arranged = canvas(geometry)
        assert bpy.ops.node.arrange_material_visn() == {'FINISHED'}
        assert canvas(geometry) == arranged
    area.type = 'VIEW_3D'

    icons = bpy.types.UILayout.bl_rna.functions['operator'].parameters['icon'].enum_items
    assert 'NODETREE' in icons and 'IMAGE_DATA' in icons
    for show_ui in (True, False, True):
        if show_ui:
            addon.ui.register()
        else:
            addon.ui.unregister()
        panel = bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_shader_scripts')
        assert (panel is not None) == show_ui
        if panel:
            assert panel.bl_space_type == 'NODE_EDITOR'
    print('PASS_SHADER_TOOLS', bpy.app.version_string,
          '9-node reference, no overlap, left-to-right links, frames, spare nodes, nested group preservation, idempotence, context, selected Non-Color, cycles, geometry stacks, UI registration')
finally:
    addon.unregister()
