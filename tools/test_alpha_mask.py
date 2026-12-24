"""Run: blender -b --factory-startup --python-exit-code 1 -P tools/test_alpha_mask.py -- OUTPUT_DIR"""
import math
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
from pond_bekkan.core import alpha_mask

DEST = Path(sys.argv[sys.argv.index('--') + 1])
DEST.mkdir(parents=True, exist_ok=True)


def rectangle(scene, name, material, left, right, bottom, top):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(left, bottom, 0), (right, bottom, 0),
                     (right, top, 0), (left, top, 0)], [], [(0, 1, 2, 3)])
    obj = bpy.data.objects.new(name, mesh)
    mesh.materials.append(material)
    scene.collection.objects.link(obj)
    return obj


scene = bpy.context.scene
for obj in list(scene.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = scene.cycles.preview_samples = 16
scene.cycles.use_adaptive_sampling = scene.cycles.use_denoising = False
scene.render.resolution_x, scene.render.resolution_y = (340, 144)
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'OPEN_EXR'
scene.render.image_settings.color_depth = '32'
scene.render.image_settings.color_mode = 'RGBA'
scene.view_settings.view_transform = 'Standard'

camera_data = bpy.data.cameras.new('Orthographic')
camera_data.type = 'ORTHO'
camera_data.ortho_scale = 8.5
scene.camera = bpy.data.objects.new('Alpha Mask Camera', camera_data)
scene.camera.location.z = 10
scene.collection.objects.link(scene.camera)

# Exercise the same registered operation used by the sidebar.
alpha_mask.register()
assert bpy.ops.render.create_alpha_mask_groups_visn() == {'FINISHED'}
encode = alpha_mask.ensure_group('ShaderNodeTree')
decode = alpha_mask.ensure_group('CompositorNodeTree')
assert bpy.ops.render.create_alpha_mask_groups_visn() == {'FINISHED'}
assert alpha_mask.ensure_group('ShaderNodeTree') == encode
assert alpha_mask.ensure_group('CompositorNodeTree') == decode
alpha_mask.unregister()

mats = []
centers = [-3.0, -1.0, 1.0, 3.0]
for ident, x in enumerate(centers):
    mat = bpy.data.materials.new(f'Mask ID {ident}')
    mats.append(mat)
    tree = mat.node_tree
    tree.nodes.clear()
    base = tree.nodes.new('ShaderNodeEmission')
    base.inputs[0].default_value = (0.25, 0.4, 0.6, 1.0)
    group = tree.nodes.new('ShaderNodeGroup')
    group.node_tree = encode
    group.inputs['Mask ID'].default_value = ident
    out = tree.nodes.new('ShaderNodeOutputMaterial')
    tree.links.new(base.outputs[0], group.inputs['Shader'])
    tree.links.new(group.outputs['Shader'], out.inputs['Surface'])
    rectangle(scene, f'Card {ident}', mat, x - 0.72, x + 0.72, 0.2, 1.45)

# A second use of ID 1, with an empty doorway between its posts.
door = bpy.data.objects.new('Moving Doorway', None)
scene.collection.objects.link(door)
for name, left, right, bottom, top in (
    ('Left post', -0.75, -0.32, -1.55, -0.35),
    ('Right post', 0.32, 0.75, -1.55, -0.35),
    ('Lintel', -0.32, 0.32, -0.65, -0.35),
):
    rectangle(scene, name, mats[1], left, right, bottom, top).parent = door
door.keyframe_insert(data_path='location', frame=1)
door.location.x = 1.7
door.keyframe_insert(data_path='location', frame=20)
scene.frame_set(1)

comp = bpy.data.node_groups.new('Alpha Mask Validation', 'CompositorNodeTree')
comp.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
if hasattr(scene, 'compositor_effects'):
    comp.interface.new_socket(name='Image', in_out='INPUT', socket_type='NodeSocketColor')
    effect = scene.compositor_effects.new(name='Alpha Mask Validation')
    effect.node_group = comp
    effect.enable_for_render = True
else:
    scene.compositing_node_group = comp
layers = comp.nodes.new('CompositorNodeRLayers')
layers.scene = scene
layers.layer = bpy.context.view_layer.name
layers.location = (-430, 120)
extract = comp.nodes.new('CompositorNodeGroup')
extract.name = 'Extract'
extract.node_tree = decode
extract.location = (-150, 40)
output = comp.nodes.new('NodeGroupOutput')
output.location = (190, 180)
viewer = comp.nodes.new('CompositorNodeViewer')
viewer.location = (190, -70)
comp.links.new(layers.outputs['Alpha'], extract.inputs['Alpha'])
comp.links.new(extract.outputs['Mask'], viewer.inputs['Image'])


def render_samples(name, source, channel, points):
    comp.links.new(source, output.inputs[0])
    path = DEST / f'{name}.exr'
    scene.render.filepath = str(path)
    assert bpy.ops.render.render(write_still=True) == {'FINISHED'}
    img = bpy.data.images.load(str(path))
    width, height = img.size
    pixels = img.pixels[:]
    values = []
    for x, y in points:
        i = int(width / 2 + x * width / camera_data.ortho_scale)
        j = int(height / 2 + y * width / camera_data.ortho_scale)
        values.append(pixels[4 * (i + j * width) + channel])
    bpy.data.images.remove(img)
    return values


points = [(x, 0.8) for x in centers]
for transparent in (False, True):
    scene.render.film_transparent = transparent
    alphas = render_samples(f'alpha_{int(transparent)}', layers.outputs['Image'], 3, points)
    print('FLOAT ALPHA', transparent, alphas, flush=True)
    assert all(math.isclose(a, 1 - i * alpha_mask.ALPHA_STEP, abs_tol=0.00002)
               for i, a in enumerate(alphas)), alphas
    for ident in (1, 2, 3):
        extract.inputs['Mask ID'].default_value = ident
        mask = render_samples(f'mask_{int(transparent)}_{ident}', extract.outputs['Mask'], 0,
                              points + [(-0.55, -1.0), (0.0, -1.0)])
        print('DECODE', transparent, ident, mask, flush=True)
        assert all(v >= 0.95 if i == ident else v <= 0.05 for i, v in enumerate(mask[:4])), mask
        assert (mask[4] >= 0.95 if ident == 1 else mask[4] <= 0.05) and mask[5] <= 0.05, mask

scene.frame_set(20)
extract.inputs['Mask ID'].default_value = 1
shift = render_samples('mask_animated', extract.outputs['Mask'], 0,
                       [(-0.55, -1.0), (1.15, -1.0), (1.7, -1.0)])
print('FRAME 20', shift, flush=True)
assert shift[0] <= 0.05 and shift[1] >= 0.95 and shift[2] <= 0.05, shift

# Keep the original Image output in the saved demo; Viewer remains separately wired.
scene.frame_set(1)
comp.links.new(layers.outputs['Image'], output.inputs[0])
scene.render.filepath = '//'
bpy.ops.wm.save_as_mainfile(filepath=str(DEST / 'demo.blend'))
print('ALPHA MASK ACCEPTANCE PASS', bpy.app.version_string, flush=True)
