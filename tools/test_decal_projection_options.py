"""隔离验证：Shadow默认、静态求交档位、角度阈值/非均匀变换与参数钳制。"""
import importlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
trace=importlib.import_module(ROOT.name+'.core.decal_trace')
decals=importlib.import_module(ROOT.name+'.core.decals')
OUT=ROOT/'temp'/('decal-options-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
with bpy.data.libraries.load(str(ROOT/'core'/'decal_base.blend')) as (_,dst):
    dst.materials=['Decal · 基础']
projection=next(node.node_tree for node in dst.materials[0].node_tree.nodes
    if node.type=='GROUP' and node.node_tree and node.node_tree.get('bekkan_decal_dual_projection'))
template_instance=next(n for n in dst.materials[0].node_tree.nodes if n.type=='GROUP' and n.node_tree==projection)
assert abs(template_instance.inputs[trace.ANGLE_SOCKET].default_value-math.radians(60))<1e-6
# 构造旧六级/无角度参数夹具，不依赖仓库外的历史工程。
legacy=projection.copy()
gate=next(n for n in legacy.nodes if n.type=='MIX' and n.label=='超出夹角时隐藏')
legacy_output=next(n for n in legacy.nodes if n.type=='GROUP_OUTPUT' and n.is_active_output)
legacy.links.new(gate.inputs[2].links[0].from_socket,legacy_output.inputs['不透明度遮罩'])
angle_frame=legacy.nodes['Decal Angle Limit']
for child in [n for n in legacy.nodes if n.parent==angle_frame]:
    legacy.nodes.remove(child)
legacy.nodes.remove(angle_frame)
legacy.interface.remove(legacy.interface.items_tree[trace.ANGLE_SOCKET])
for key in (trace.ANGLE_VERSION,trace.RANGE_VERSION,trace.VERSION):
    legacy.pop(key,None)
for _,key,_,_,_ in trace.RANGES:
    clamp=legacy.nodes['Decal Clamp '+key]
    origin=clamp.inputs['Value'].links[0].from_socket
    for link in list(clamp.outputs[0].links):
        legacy.links.new(origin,link.to_socket)
    legacy.nodes.remove(clamp)
    legacy.interface.items_tree['边缘衰减' if key=='Falloff' else '朝向衰减'].min_value=0
old_receiver=trace.receiver_node(legacy)
old_receiver.node_tree=trace._build(old_receiver.node_tree,trace._step_tree(old_receiver.node_tree),6)
old_material=bpy.data.materials.new('Legacy instance fixture')
old_material.use_nodes=True
old_instance=old_material.node_tree.nodes.new('ShaderNodeGroup')
old_instance.node_tree=legacy
# 已存在实例必须得到60度，而不是新增插口时RNA先写入的0。
old_instance.inputs['朝向衰减'].default_value=0
trace.ensure_trace_routes(old_instance.node_tree)
assert abs(old_instance.inputs[trace.ANGLE_SOCKET].default_value-math.radians(60))<1e-6
assert abs(old_instance.inputs['朝向衰减'].default_value-.01)<1e-6
route=trace.ensure_trace_routes(projection)
assert route['budget']==10
node=route['node']
node.inputs['Length'].default_value=73
node.inputs['Bias'].default_value=.00002
def edge_refs(tree,target):
    return [(l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier)
            for l in tree.links if l.from_node==target or l.to_node==target]
before=edge_refs(projection,node)
for count in (5,15,10,5,10):
    # 直接模拟用户在节点组下拉菜单更换数据块，保留接口及参数。
    node.node_tree=route['options'][count]
    assert edge_refs(projection,node)==before
    assert abs(node.inputs['Length'].default_value-73)<1e-6
    assert abs(node.inputs['Bias'].default_value-.00002)<1e-9
    assert len([n for n in node.node_tree.nodes if n.type=='GROUP'])==count
    assert trace.ensure_trace_routes(projection)['budget']==count
assert len(route['options'])==3
for name,legacy,low,high,_ in trace.RANGES:
    item=projection.interface.items_tree[name]
    assert abs(item.min_value-low)<1e-6 and abs(item.max_value-high)<1e-6 and item.description
assert projection.interface.items_tree[trace.ANGLE_SOCKET].subtype=='ANGLE'
decals.register()
try:
    box=decals.create_box(bpy.context.scene)
    assert not box.visible_shadow and box.visible_raycast
    copy=box.copy()
    assert not copy.visible_shadow
    bpy.data.objects.remove(copy)
    bpy.data.objects.remove(box,do_unlink=True)
finally:
    decals.unregister()
print('PASS_TRACE_ROUTES_DEFAULTS_RANGES_SHADOW')

# 独立小场景，通过已标记的面数验证5/10/15确实对应不同的查询预算。
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
scene=bpy.context.scene
scene.render.engine='CYCLES'
scene.cycles.device='CPU'
scene.cycles.samples=1
scene.cycles.use_denoising=False
scene.render.resolution_x=scene.render.resolution_y=32
scene.render.resolution_percentage=100
scene.render.image_settings.media_type='IMAGE'
scene.render.image_settings.file_format='OPEN_EXR'
scene.render.image_settings.color_depth='32'
scene.render.image_settings.color_mode='RGBA'
scene.view_settings.view_transform='Standard'
scene.render.dither_intensity=0
bpy.ops.object.camera_add(location=(0,0,30))
scene.camera=bpy.context.object
scene.camera.data.type='ORTHO'
scene.camera.data.ortho_scale=1
bpy.ops.mesh.primitive_plane_add(size=5,location=(0,0,25))
display=bpy.context.object
display.name='Diagnostic display'
display.visible_raycast=False
mat=bpy.data.materials.new('Projection diagnostic')
mat.use_nodes=True
display.data.materials.append(mat)
tree=mat.node_tree
tree.nodes.clear()
output=tree.nodes.new('ShaderNodeOutputMaterial')
emission=tree.nodes.new('ShaderNodeEmission')
tree.links.new(emission.outputs[0],output.inputs['Surface'])
receiver=tree.nodes.new('ShaderNodeGroup')
receiver.node_tree=route['options'][10]
receiver.inputs['Position'].default_value=(0,0,20)
receiver.inputs['Direction'].default_value=(0,0,-1)
receiver.inputs['Length'].default_value=30
receiver.inputs['Bias'].default_value=.00001
tree.links.new(receiver.outputs['Is Hit'],emission.inputs['Color'])
bpy.ops.mesh.primitive_plane_add(size=5,location=(0,0,0))
ground=bpy.context.object
ground.visible_camera=False
blockers=[]
for i in range(14):
    bpy.ops.mesh.primitive_plane_add(size=5,location=(0,0,18-i))
    obj=bpy.context.object
    attr=obj.data.attributes.new('decal_projector','FLOAT','FACE')
    attr.data[0].value=1
    obj.visible_camera=False
    obj.visible_shadow=False
    blockers.append(obj)

def render(name):
    scene.render.filepath=str(OUT/(name+'.exr'))
    assert bpy.ops.render.render(write_still=True)=={'FINISHED'}
    image=bpy.data.images.load(scene.render.filepath,check_existing=False)
    pixels=list(image.pixels)
    width,height=image.size
    value=pixels[4*((height//2)*width+width//2)]
    bpy.data.images.remove(image)
    return value

results=[]
for blocked in (4,9,14):
    for i,obj in enumerate(blockers):
        obj.hide_render=i>=blocked
    for count in trace.BUDGETS:
        receiver.node_tree=route['options'][count]
        value=render(f'budget_{count}_blockers_{blocked}')
        expected=count>blocked
        assert (value>.5)==expected,(count,blocked,value)
        results.append((count,blocked,value))
print('PASS_RENDER_REAL_5_10_15_HIT_BUDGETS',results)

# 用诊断副本隔离角度门控，现有遮罩设为1，法线与Z轴均在世界空间计算。
tree.links.remove(emission.inputs['Color'].links[0])
angle=projection.copy()
angle.name='Angle diagnostic copy'
gate=next(n for n in angle.nodes if n.type=='MIX' and n.label=='超出夹角时隐藏')
# 本段只测角度信号；诊断显示面在盒外，绕开独立的盒内位置门控。
angle_output=next(n for n in angle.nodes if n.type=='GROUP_OUTPUT' and n.is_active_output)
angle.links.new(gate.outputs[0],angle_output.inputs['不透明度遮罩'])
for link in list(gate.inputs[2].links):
    angle.links.remove(link)
gate.inputs[2].default_value=1
normal=next(n for n in angle.nodes if n.label=='单位命中法线')
for link in list(normal.inputs[0].links):
    angle.links.remove(link)
instance=tree.nodes.new('ShaderNodeGroup')
instance.node_tree=angle
instance.inputs[trace.ANGLE_SOCKET].default_value=math.radians(60)
tree.links.new(instance.outputs['不透明度遮罩'],emission.inputs['Color'])
display.scale=(2,3,.5)
angle_results=[]
for degrees in (0,45,59,61,75,90,180):
    theta=math.radians(degrees)
    normal.inputs[0].default_value=(math.sin(theta),0,math.cos(theta))
    value=render(f'angle_{degrees}')
    assert (value>.5)==(degrees<=60),(degrees,value)
    angle_results.append((degrees,value))
display.rotation_euler=(.2,.4,.3)
bpy.context.view_layer.update()
axis=(display.matrix_world.to_3x3()@Vector((0,0,1))).normalized()
normal.inputs[0].default_value=axis
assert render('angle_rotated_scaled_parallel')>.9
normal.inputs[0].default_value=-axis
assert render('angle_rotated_scaled_opposite')<.1
print('PASS_RENDER_WORLD_ANGLE_LIMIT_NONUNIFORM_TRANSFORM',angle_results)

# 链接信号也经过shader钳制，不能通过驱动输入绕开数值范围。
group_output=next(n for n in angle.nodes if n.type=='GROUP_OUTPUT' and n.is_active_output)
mask_socket=group_output.inputs['不透明度遮罩']
range_results=[]
for name,legacy,low,high,_ in trace.RANGES:
    clamp=angle.nodes['Decal Clamp '+legacy]
    for link in list(clamp.inputs['Value'].links):
        angle.links.remove(link)
    angle.links.new(clamp.outputs[0],mask_socket)
    for test,expected in ((-100,low),(100,high)):
        clamp.inputs['Value'].default_value=test
        value=render(f'clamp_{legacy}_{test}')
        assert abs(value-expected)<1e-5,(name,test,value,expected)
        range_results.append((name,test,value))
print('PASS_RENDER_PARAMETER_CLAMPS',range_results)

# 两引擎的真实盒投影：90度允许楼梯立面，60度只保留地面。
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj,do_unlink=True)
from bpy_extras.object_utils import world_to_camera_view
bpy.ops.mesh.primitive_plane_add(size=10)
floor=bpy.context.object
bpy.ops.mesh.primitive_plane_add(size=4,location=(0,0,1),rotation=(math.radians(75),0,0))
wall=bpy.context.object
base=bpy.data.materials.new('Neutral receiver')
base.use_nodes=True
bsdf=next(n for n in base.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
bsdf.inputs['Base Color'].default_value=(.05,.05,.05,1)
floor.data.materials.append(base)
wall.data.materials.append(base)
white=bpy.data.images.new('Projection white mask',width=4,height=4)
white.generated_color=(1,1,1,1)
white.colorspace_settings.name='Non-Color'
material=dst.materials[0]
for n in material.node_tree.nodes:
    if n.type=='TEX_IMAGE':n.image=white
    if n.type=='RGB':n.outputs[0].default_value=(1,0,0,1)
instance=next(n for n in material.node_tree.nodes if n.type=='GROUP' and n.node_tree==projection)
instance.inputs['朝向衰减'].default_value=.01
bpy.ops.mesh.primitive_cube_add(size=2,location=(0,0,1))
box=bpy.context.object
box.scale=(2,2,2)
attribute=box.data.attributes.new('decal_projector','FLOAT','FACE')
attribute.data.foreach_set('value',[1]*len(box.data.polygons))
box.visible_shadow=False
box.data.materials.append(material)
bpy.ops.object.camera_add(location=(4,-6,5))
camera=bpy.context.object
camera.rotation_euler=(Vector((0,0,.7))-camera.location).to_track_quat('-Z','Y').to_euler()
scene.camera=camera
camera.data.type='ORTHO'
camera.data.ortho_scale=7
scene.render.resolution_x=scene.render.resolution_y=96
scene.cycles.transparent_max_bounces=32
bpy.context.view_layer.update()
points=[(1,-1,0),(0,0,1)]
def samples(name):
    render(name)
    image=bpy.data.images.load(scene.render.filepath,check_existing=False)
    pixels=list(image.pixels)
    width,height=image.size
    values=[]
    for point in points:
        p=world_to_camera_view(scene,camera,Vector(point))
        x,y=int(p.x*width),int(p.y*height)
        rgb=pixels[4*(y*width+x):4*(y*width+x)+3]
        values.append(rgb)
    bpy.data.images.remove(image)
    return values
real_results=[]
for engine in ('CYCLES','BLENDER_EEVEE'):
    scene.render.engine=engine
    for degrees in (90,60):
        instance.inputs[trace.ANGLE_SOCKET].default_value=math.radians(degrees)
        values=samples(f'real_{engine}_{degrees}')
        red=[rgb[0]-max(rgb[1:])>.3 for rgb in values]
        assert red==[True,degrees==90],(engine,degrees,values)
        real_results.append((engine,degrees,values))
print('PASS_REAL_FLOOR_WALL_BOTH_ENGINES',real_results)
(OUT/'result.json').write_text(json.dumps({'version':bpy.app.version_string,'budgets':results,
    'angles':angle_results,'ranges':range_results,'floor_wall':real_results,'ok':True},ensure_ascii=False,indent=2),encoding='utf-8')
print('PASS_DECAL_PROJECTION_OPTIONS',bpy.app.version_string)
