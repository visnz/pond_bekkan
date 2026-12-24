"""隔离验证：灯光锥体原点/局部PSR、闭合朝外网格、体积材质与错误回滚。"""
import importlib, json, sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import addon_utils, bmesh, bpy
from mathutils import Matrix, Vector

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
core=importlib.import_module(ROOT.name+'.core.light_probe')
scene=bpy.context.scene
OUT=ROOT/'temp'/('tyndall-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
icons=bpy.types.UILayout.bl_rna.functions['prop'].parameters['icon'].enum_items
assert 'MESH_CONE' in icons

def choose(obj):
    for old in bpy.context.selected_objects: old.select_set(False)
    if obj:obj.select_set(True)
    bpy.context.view_layer.objects.active=obj

def same_matrix(first,second):
    return max(abs(first[i][j]-second[i][j]) for i in range(4) for j in range(4))<1e-5

outer=bpy.data.collections.new('Tyndall Parent')
nested=bpy.data.collections.new('Tyndall Active')
scene.collection.children.link(outer)
outer.children.link(nested)
parent=bpy.data.objects.new('Light parent',None)
scene.collection.objects.link(parent)
parent.location=(3,-4,6)
parent.rotation_euler=(.2,-.4,.6)
parent.scale=(1.4,.7,1.2)
light=bpy.data.objects['Light']
light.data.type='SPOT'
light.parent=parent
light.location=(1,2,3)
light.rotation_euler=(.3,-.5,.7)
light.scale=(1.2,.8,1.6)
bpy.context.view_layer.update()
layer=bpy.context.view_layer.layer_collection.children[outer.name].children[nested.name]
bpy.context.view_layer.active_layer_collection=layer
choose(light)
light_matrix=light.matrix_world.copy()
cursor=scene.cursor.matrix.copy()
before=set(bpy.data.objects)
assert bpy.ops.object.create_tyndall_cone_visn()=={'FINISHED'}
cone=bpy.context.active_object
assert set(bpy.data.objects)-before=={cone}
assert cone.type=='MESH' and cone.parent==light
assert set(cone.users_collection)=={nested}
assert bpy.context.view_layer.active_layer_collection==layer
assert tuple(cone.location)==tuple(cone.rotation_euler)==(0,0,0)
assert tuple(cone.scale)==(1,1,1)
assert cone.matrix_parent_inverse==Matrix.Identity(4)
assert cone.matrix_basis==Matrix.Identity(4)
assert same_matrix(cone.matrix_world,light_matrix)
assert light.matrix_world==light_matrix and scene.cursor.matrix==cursor
assert cone.display_type=='WIRE' and not cone.visible_shadow and not cone.hide_render
assert cone.visible_camera
assert set(bpy.context.selected_objects)=={cone}
verts=cone.data.vertices
assert len(verts)==33 and len(cone.data.polygons)==33
assert sum(v.co.length<1e-7 for v in verts)==1
assert all(abs(v.co.z+2)<1e-6 for v in verts if v.co.length>1e-7)
bm=bmesh.new()
try:
    bm.from_mesh(cone.data)
    assert all(e.is_manifold and e.is_contiguous for e in bm.edges)
    assert all(f.calc_area()>1e-8 for f in bm.faces)
    assert abs(bm.calc_volume(signed=True)-2.080963)<1e-5
finally:bm.free()
mat=cone.active_material
assert len(mat.node_tree.nodes)==7 and len(mat.node_tree.links)==6
scatter=next(n for n in mat.node_tree.nodes if n.type=='VOLUME_SCATTER')
output=next(n for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL')
assert abs(scatter.inputs['Density'].default_value-.02)<1e-7
coordinate=next(n for n in mat.node_tree.nodes if n.type=='TEX_COORD')
mapping=next(n for n in mat.node_tree.nodes if n.type=='MAPPING')
noise=next(n for n in mat.node_tree.nodes if n.type=='TEX_NOISE')
contrast=next(n for n in mat.node_tree.nodes if n.type=='BRIGHTCONTRAST')
density=next(n for n in mat.node_tree.nodes if n.type=='MAP_RANGE')
assert coordinate.object is None
assert mapping.vector_type=='POINT' and tuple(mapping.inputs['Scale'].default_value)==(10,1,1)
assert tuple(mapping.inputs['Location'].default_value)==tuple(mapping.inputs['Rotation'].default_value)==(0,0,0)
assert noise.noise_dimensions=='3D' and noise.noise_type=='FBM' and noise.normalize
for name,value in (('Scale',3),('Detail',10),('Roughness',.5),('Lacunarity',2),('Distortion',0)):
    assert abs(noise.inputs[name].default_value-value)<1e-6
assert contrast.inputs['Brightness'].default_value==0 and contrast.inputs['Contrast'].default_value==5
assert density.data_type=='FLOAT' and density.interpolation_type=='LINEAR' and density.clamp
for name,value in (('From Min',0),('From Max',1),('To Min',0),('To Max',.03)):
    assert abs(density.inputs[name].default_value-value)<1e-6
for source,target in ((coordinate.outputs['Object'],mapping.inputs['Vector']),
    (mapping.outputs['Vector'],noise.inputs['Vector']),(noise.outputs['Factor'],contrast.inputs['Color']),
    (contrast.outputs['Color'],density.inputs['Value']),(density.outputs['Result'],scatter.inputs['Density'])):
    assert target.links[0].from_socket==source
assert scatter.inputs['Anisotropy'].default_value==0
default_scatter=mat.node_tree.nodes.new('ShaderNodeVolumeScatter')
assert tuple(scatter.inputs['Color'].default_value)==tuple(default_scatter.inputs['Color'].default_value)
mat.node_tree.nodes.remove(default_scatter)
assert output.inputs['Volume'].links[0].from_node==scatter
assert not output.inputs['Surface'].is_linked
cone.scale=(2,3,4)
parent.rotation_euler.z+=.5
light.location.z+=2
bpy.context.view_layer.update()
assert (cone.matrix_world@Vector((0,0,0))-light.matrix_world.translation).length<1e-5
assert same_matrix(cone.matrix_world,light.matrix_world@cone.matrix_basis)
choose(light)
second=core.create_tyndall_cone(bpy.context)
assert second.active_material!=mat
assert abs(next(n for n in second.active_material.node_tree.nodes if n.type=='MAP_RANGE').inputs['To Max'].default_value-.03)<1e-7

counts=lambda:(len(bpy.data.objects),len(bpy.data.meshes),len(bpy.data.materials))
baseline=counts()
with patch.object(core,'_tyndall_material',side_effect=RuntimeError('Injected material failure')):
    try:
        core.create_tyndall_cone(bpy.context)
        raise AssertionError('must fail')
    except RuntimeError:pass
assert counts()==baseline and bpy.context.active_object==light
choose(bpy.data.objects['Cube'])
assert not bpy.ops.object.create_tyndall_cone_visn.poll()
choose(None)
assert not bpy.ops.object.create_tyndall_cone_visn.poll()
choose(light)
for kind in ('POINT','SUN','AREA','SPOT'):
    light.data.type=kind
    assert bpy.ops.object.create_tyndall_cone_visn.poll()
readonly=SimpleNamespace(view_layer=SimpleNamespace(active_layer_collection=SimpleNamespace(collection=SimpleNamespace(is_editable=False))))
with patch.object(core,'_tyndall_light',return_value=light):
    try:
        core.create_tyndall_cone(readonly)
        raise AssertionError('must reject read-only collection')
    except ValueError as exc: assert '不可编辑' in str(exc)
assert counts()==baseline
(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string,
    'vertices':33,'faces':33,'triangles':62,'density_range':[0,.03]},indent=2),encoding='utf-8')
print('TYNDALL_CONE_TEST_OK',bpy.app.version_string)
addon_utils.disable(ROOT.name,default_set=True)
