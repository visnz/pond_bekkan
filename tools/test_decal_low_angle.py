"""低机位/大投射盒回归：真实求交、盒外拒绝及旧组幂等升级，不改用户工程。"""
import importlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
trace = importlib.import_module(ROOT.name + '.core.decal_trace')
OUT = ROOT / 'temp' / ('decal-lowangle-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
source = ROOT / ('temp/decal_base_trace_candidate.blend' if '--candidate' in sys.argv else 'core/decal_base.blend')
with bpy.data.libraries.load(str(source)) as (_, dst):
    dst.materials = ['Decal · 基础']
projection = next(n.node_tree for n in dst.materials[0].node_tree.nodes
                  if n.type == 'GROUP' and n.node_tree and n.node_tree.get('bekkan_decal_dual_projection'))
trace.ensure_trace_routes(projection)
counts = (len(projection.nodes), len(projection.links))
trace.ensure_trace_routes(projection)
assert counts == (len(projection.nodes), len(projection.links))
assert trace.receiver_node(projection).node_tree.get(trace.BUDGET) == 10
assert trace.receiver_node(projection).inputs['Length'].is_linked
assert next(n for n in projection.nodes if n.bl_idname == 'ShaderNodeRaycast').inputs['Length'].is_linked

# 模拟来自旧工程的无升级组，确保旧值/档位与外部连接均保留。
legacy = projection.copy()
output = next(n for n in legacy.nodes if n.type == 'GROUP_OUTPUT' and n.is_active_output)
gate = next(n for n in legacy.nodes if n.label == '投影遮罩 × 盒内范围')
legacy.links.new(gate.inputs[0].links[0].from_socket, output.inputs['不透明度遮罩'])
frame = legacy.nodes['Decal Ray Range']
for child in [n for n in legacy.nodes if n.parent == frame]:
    legacy.nodes.remove(child)
legacy.nodes.remove(frame)
legacy.pop(trace.DISTANCE_VERSION)
baseline = legacy.copy()
old_receiver = trace.receiver_node(legacy)
old_receiver.inputs['Length'].default_value = 73
trace.set_trace_budget(legacy, 15)
assert old_receiver.node_tree.get(trace.BUDGET) == 15
assert abs(old_receiver.inputs['Length'].default_value - 73) < 1e-6
assert old_receiver.inputs['Length'].is_linked

for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
scene = bpy.context.scene
scene.render.resolution_x = scene.render.resolution_y = 65
scene.render.resolution_percentage = 100
scene.render.image_settings.media_type = 'IMAGE'
scene.render.image_settings.file_format = 'OPEN_EXR'
scene.render.image_settings.color_depth = '32'
scene.render.dither_intensity = 0
scene.cycles.samples = 1
scene.cycles.use_denoising = False
scene.cycles.transparent_max_bounces = 32
scene.world.color = (0, 0, 0)
bpy.ops.mesh.primitive_plane_add(size=1000)
floor = bpy.context.object
black = bpy.data.materials.new('Black receiver')
black.use_nodes = True
tree = black.node_tree
tree.nodes.clear()
emission = tree.nodes.new('ShaderNodeEmission')
emission.inputs['Color'].default_value = (0, 0, 0, 1)
output = tree.nodes.new('ShaderNodeOutputMaterial')
tree.links.new(emission.outputs[0], output.inputs['Surface'])
floor.data.materials.append(black)
bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 50, 0))
box = bpy.context.object
box.scale = (8, 40, 1.6)
box.visible_shadow = False
attr = box.data.attributes.new('decal_projector', 'FLOAT', 'FACE')
attr.data.foreach_set('value', [1] * len(box.data.polygons))
material = bpy.data.materials.new('Projection mask diagnostic')
material.use_nodes = True
material.surface_render_method = 'BLENDED'
tree = material.node_tree
tree.nodes.clear()
instance = tree.nodes.new('ShaderNodeGroup')
instance.node_tree = projection
instance.inputs['朝向衰减'].default_value = .9
instance.inputs[trace.ANGLE_SOCKET].default_value = math.radians(60)
emission = tree.nodes.new('ShaderNodeEmission')
emission.inputs['Color'].default_value = (1, 0, 0, 1)
transparent = tree.nodes.new('ShaderNodeBsdfTransparent')
mix = tree.nodes.new('ShaderNodeMixShader')
output = tree.nodes.new('ShaderNodeOutputMaterial')
tree.links.new(instance.outputs['不透明度遮罩'], mix.inputs[0])
tree.links.new(transparent.outputs[0], mix.inputs[1])
tree.links.new(emission.outputs[0], mix.inputs[2])
tree.links.new(mix.outputs[0], output.inputs['Surface'])
box.data.materials.append(material)
bpy.ops.object.camera_add()
camera = bpy.context.object
camera.data.lens = 80
scene.camera = camera


def aim(elevation, target_y=50):
    camera.location = (0, 0, target_y * math.tan(math.radians(elevation)))
    camera.rotation_euler = (Vector((0, target_y, 0)) - camera.location).to_track_quat('-Z', 'Y').to_euler()
    bpy.context.view_layer.update()


def render(label):
    scene.render.filepath = str(OUT / (label + '.exr'))
    assert bpy.ops.render.render(write_still=True) == {'FINISHED'}
    image = bpy.data.images.load(scene.render.filepath, check_existing=False)
    pixel = image.pixels[4 * (32 * 65 + 32)]
    bpy.data.images.remove(image)
    print('LOW_ANGLE', label, pixel, flush=True)
    return pixel


results = []
for engine in ('CYCLES', 'BLENDER_EEVEE'):
    scene.render.engine = engine
    for angle in (30, 5, 1):
        aim(angle)
        instance.node_tree = projection
        value = render(engine + '_fixed_' + str(angle))
        assert value > .95, (engine, angle, value)
        results.append((engine, 'fixed', angle, value))
    aim(5)
    instance.node_tree = baseline
    value = render(engine + '_baseline_10m')
    assert value < .01, (engine, value)
    results.append((engine, 'baseline10m', 5, value))
    instance.node_tree = projection
    # 留足像素足迹余量：低机位下一个像素覆盖很长地面，不能采样紧贴盒边的位置。
    aim(1, target_y=160)
    value = render(engine + '_outside_box')
    assert value < .01, (engine, value)
    results.append((engine, 'outside_box', 1, value))

(OUT / 'result.json').write_text(json.dumps({'version': bpy.app.version_string, 'results': results,
                                            'ok': True}, indent=2), encoding='utf-8')
print('PASS_DECAL_LOW_ANGLE', bpy.app.version_string)
