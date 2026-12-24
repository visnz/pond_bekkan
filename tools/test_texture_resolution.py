"""隔离后台：像素量分档、全局色框、原布局/选择保留、重复执行与压缩联动。"""
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
assert addon_utils.enable(ROOT.name, default_set=True)
core = importlib.import_module(ROOT.name + '.core.texture_resolution')
downscale = importlib.import_module(ROOT.name + '.core.image_downscale')
OUT = ROOT / 'temp' / ('texture-resolution-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)

for size, band in (((512, 512), '1K'), ((1024, 1024), '1K'), ((1024, 1025), '2K'),
                   ((2048, 2048), '2K'), ((4096, 1024), '2K'), ((2048, 2049), '4K'),
                   ((3000, 5000), '4K'), ((4096, 4096), '4K'), ((4096, 4097), '8K'),
                   ((8192, 8192), '8K'), ((8193, 8192), '>8K')):
    assert core.band_for_size(*size)[0] == band, size
assert core.band_for_size(0, 0) is None

material = bpy.data.materials.new('Resolution Test')
material.use_fake_user = True
tree = material.node_tree
outer = tree.nodes.new('NodeFrame')
outer.label, outer.location = 'User frame retained', (900, 100)
outer.use_custom_color, outer.color = True, (.2, .1, .3)
im = bpy.data.images.new('Low resolution', width=1024, height=1024)
image = tree.nodes.new('ShaderNodeTexImage')
image.image, image.parent, image.location = im, outer, (80, -60)
image.select = True
tree.nodes.active = image
shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
tree.links.new(image.outputs['Color'], shader.inputs['Base Color'])
world = bpy.context.scene.world
env = world.node_tree.nodes.new('ShaderNodeTexEnvironment')
env.image = im
group = bpy.data.node_groups.new('Shared Resolution Group', 'ShaderNodeTree')
group.use_fake_user = True
internal = group.nodes.new('ShaderNodeTexImage')
internal.image = im
for _ in range(2):
    node = tree.nodes.new('ShaderNodeGroup')
    node.node_tree = group
geometry = bpy.data.node_groups.new('Geometry not touched', 'GeometryNodeTree')
geometry.nodes.new('GeometryNodeImageTexture').inputs['Image'].default_value = im
positions = {n: core._absolute(n).copy() for t in (tree, world.node_tree, group) for n in t.nodes}
selected = {n: n.select for n in tree.nodes}
active = tree.nodes.active
links = [(link.from_socket, link.to_socket) for link in tree.links]
result = core.annotate_all()
assert result['nodes'] == 3 and result['images'] == 1
assert image.parent.get(core.FRAME) and image.parent.parent == outer
assert outer.label == 'User frame retained'
assert max(abs(a-b) for a,b in zip(outer.color, (.2, .1, .3))) < 1e-6
for n, pos in positions.items():
    assert (core._absolute(n) - pos).length < 1e-4, n.name
assert {n: n.select for n in selected} == selected and tree.nodes.active == active
assert [(link.from_socket, link.to_socket) for link in tree.links] == links
for n in (image, env, internal):
    assert n.parent.label == '' and n.parent.use_custom_color
    assert max(abs(a-b) for a,b in zip(n.parent.color, core.BANDS[0][2])) < 1e-6
assert len(geometry.nodes) == 1
counts = [(t, len(t.nodes)) for t in (tree, world.node_tree, group)]
core.annotate_all()
assert all(len(t.nodes) == count for t, count in counts)
orphan = tree.nodes.new('NodeFrame')
orphan[core.FRAME] = True
orphan_name = orphan.name
core.annotate_all()
assert tree.nodes.get(orphan_name) is None

# 外部库的只读节点保持原样；共享的本地图片不受影响。
linked_source = bpy.data.materials.new('Linked Resolution Material')
linked_node = linked_source.node_tree.nodes.new('ShaderNodeTexImage')
linked_node.image = im
library_path = OUT/'linked-resolution.blend'
bpy.data.libraries.write(str(library_path), {linked_source}, compress=True)
bpy.data.materials.remove(linked_source)
with bpy.data.libraries.load(str(library_path),link=True) as (_,dst):
    dst.materials = ['Linked Resolution Material']
linked = dst.materials[0]
assert core.annotate_all()['readonly'] == 1
assert all(not n.get(core.FRAME) for n in linked.node_tree.nodes)

# 用户改变图片后再次标色更新同一框；缺图的框移除，原Frame和位置保留。
mid = bpy.data.images.new('Mid resolution', width=2048, height=1024)
frame = image.parent
image.image = mid
core.annotate_all()
assert image.parent == frame
assert max(abs(a-b) for a,b in zip(frame.color, core.BANDS[1][2])) < 1e-6
image.image = None
core.annotate_all()
assert image.parent == outer and (core._absolute(image)-positions[image]).length < 1e-4

# 真实操作器压缩后，全局所有Shader节点的框一起更新，ALL为默认值。
bpy.context.object.data.materials.clear()
bpy.context.object.data.materials.append(material)
bpy.context.view_layer.update()
image.image = mid
for n in tree.nodes:
    n.select = n == image
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
area.type = 'NODE_EDITOR'
area.spaces.active.tree_type = 'ShaderNodeTree'
area.spaces.active.shader_type = 'OBJECT'
area.spaces.active.path.start(tree)
env.image = mid
internal.image = mid
assert bpy.ops.node.downscale_selected_images_visn.get_rna_type().properties['scope'].default == 'ALL'
with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
    op = SimpleNamespace(targets=json.dumps({'material':material.session_uid,'tree':tree.session_uid,
        'path':[],'nodes':[(image.name,mid.session_uid)]}), references='', size='1024', scope='ALL',
        operation='SCALE', report=lambda *args: None)
    assert downscale.NODE_OT_downscale_selected_images_visn.execute(op,bpy.context) == {'FINISHED'}
assert image.image == env.image == internal.image and tuple(image.image.size) == (1024, 512)
for n in (image, env, internal):
    assert max(abs(a-b) for a,b in zip(n.parent.color, core.BANDS[0][2])) < 1e-6
assert (core._absolute(image)-positions[image]).length < 1e-4

# 标记Frame也随文件保存；重开后更新不会再套第二层。
path = OUT/'resolution.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
before = sum(len(t.nodes) for t in core.shader_trees())
core.annotate_all()
assert sum(len(t.nodes) for t in core.shader_trees()) == before
(OUT/'result.json').write_text(json.dumps({'ok': True, 'version': bpy.app.version_string,
    'bands': [x[0] for x in core.BANDS], 'layout_preserved': True, 'compression_updates_all': True}), encoding='utf-8')
print('PASS_TEXTURE_RESOLUTION', bpy.app.version_string)
