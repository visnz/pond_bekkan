"""隔离验证Fab贴花副本、真实素材识别、透明度链、回滚和共享网格隔离。"""
import importlib
import json
import shutil
from itertools import combinations
from pathlib import Path
import sys

import addon_utils
import bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
fab=importlib.import_module(ROOT.name+'.core.fab_material')
decal=importlib.import_module(ROOT.name+'.core.fab_decal')
boxes=importlib.import_module(ROOT.name+'.core.decals')
tools=importlib.import_module(ROOT.name+'.core.shader_tools')
OUT=ROOT/'temp'/('fab-decal-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
folder=OUT/'fixture'
folder.mkdir(exist_ok=True)

def fixture(role, suffix='2K', color=(.4,.3,.2,1)):
    image=bpy.data.images.new('Fab fixture',width=16,height=16,alpha=True)
    image.pixels.foreach_set(list(color)*256)
    image.filepath_raw=str(folder/f'Fixture_{suffix}_{role}.png')
    image.file_format='PNG'
    image.save()
    bpy.data.images.remove(image)

for role in ('BaseColor','Roughness','Specular','Normal','Displacement','AO','Opacity'):
    fixture(role)
(folder/'asset.json').write_text(json.dumps({'name':'Fab Decal Fixture'}),encoding='utf-8')
assert len(fab.discover_textures(folder)[3])==6
assert len(fab.discover_textures(folder,include_opacity=True)[3])==7
# Opacity必须与选中的材质家族和分辨率一致。
fixture('Opacity','4K')
assert fab.discover_textures(folder,include_opacity=True)[3]['opacity']['path'].stem.endswith('2K_Opacity')
for role in ('Alpha','Mask'):
    assert fab._parse_texture(folder/f'Test_2K_{role}.png',include_opacity=True)[0]=='opacity'
    assert fab._parse_texture(folder/f'Test_2K_{role}.png') is None

def graph(mat):
    return ([(n.name,n.bl_idname,tuple(n.location),n.select) for n in mat.node_tree.nodes],
            [(l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier)
             for l in mat.node_tree.links])

def assert_material(mat,source,opacity=True):
    tree=mat.node_tree
    projection=decal._projection_node(mat)
    assert projection.node_tree==decal._projection_node(source).node_tree
    for a,b in zip(projection.inputs,decal._projection_node(source).inputs):
        if hasattr(a,'default_value'): assert a.default_value==b.default_value
    mapping=next(n for n in tree.nodes if n.type=='MAPPING')
    shader=next(n for n in tree.nodes if n.type=='BSDF_PRINCIPLED')
    output=next(n for n in tree.nodes if n.type=='OUTPUT_MATERIAL')
    assert len([n for n in tree.nodes if n.type=='OUTPUT_MATERIAL'])==1
    assert output.is_active_output and output.inputs['Surface'].links[0].from_node==shader
    assert mapping.inputs['Vector'].links[0].from_socket==projection.outputs['UV 坐标']
    assert mapping.inputs['Scale'].links[0].from_node.type=='VALUE'
    assert not any(n.type=='TEX_COORD' for n in tree.nodes)
    mask=shader.inputs['Alpha'].links[0].from_node
    assert mask.operation=='MULTIPLY' and mask.use_clamp
    assert mask.inputs[1].links[0].from_socket==projection.outputs['不透明度遮罩']
    original=mask.inputs[0].links[0].from_socket
    assert original.node.label==('Opacity' if opacity else 'Base Color')
    assert original.name==('Color' if opacity else 'Alpha')
    assert mat.displacement_method=='BUMP' and not mat.get(boxes.BASE)
    textures=[n for n in tree.nodes if n.type=='TEX_IMAGE']
    for n in textures:
        assert n.inputs['Vector'].links[0].from_node==mapping
        assert n.image.colorspace_settings.name==('sRGB' if n.label=='Base Color' else 'Non-Color')
    ao=next(n for n in textures if n.label.startswith('AO'))
    assert not any(s.is_linked for s in ao.outputs)
    if any(n.type=='DISPLACEMENT' for n in tree.nodes): assert output.inputs['Displacement'].is_linked
    for a,b in combinations(tree.nodes,2):
        aw,ah=tools._node_size(a,1)
        bw,bh=tools._node_size(b,1)
        overlap_x=min(a.location.x+aw,b.location.x+bw)-max(a.location.x,b.location.x)
        overlap_y=min(a.location.y,b.location.y)-max(a.location.y-ah,b.location.y-bh)
        assert overlap_x<=0 or overlap_y<=0,(a.name,b.name)

scene=bpy.context.scene
obj=boxes.create_box(scene)
other=obj.copy()
scene.collection.objects.link(other)
source=obj.active_material
source.node_tree.nodes.active=decal._projection_node(source)
source_graph=graph(source)
group=decal._projection_node(source)
group.inputs['边缘衰减'].default_value=.65
group.inputs['最大投影夹角'].default_value=.8
source_graph=graph(source)
mat,res,maps=decal.import_decal_material(obj,source,0,str(folder))
assert mat.name=='Fab Decal Fixture' and res==2
assert obj.active_material==mat and other.active_material==source
assert obj.material_slots[0].link=='OBJECT' and other.material_slots[0].link=='DATA'
assert graph(source)==source_graph
assert_material(mat,source)
assert not obj.visible_shadow
print('PASS_FAB_DECAL_COPY_MASK_MAPPING_SHARED_MESH')

maps=dict(maps)
maps.pop('opacity')
fallback=decal.copy_decal_material(source,'Base Alpha fallback',maps)
assert_material(fallback,source,opacity=False)
print('PASS_FAB_DECAL_BASE_ALPHA_FALLBACK')

# 带错误数据的导入，以及基础导入完成后新建Opacity失败，都应无残留。
for stage in ('layout','opacity'):
    fresh=OUT/('rollback-'+stage)
    fresh.mkdir(exist_ok=True)
    for path in folder.glob('*.png'):
        shutil.copyfile(path,fresh/path.name)
    fresh_maps=fab.discover_textures(fresh,include_opacity=True)[3]
    # 原本无使用者的图片也属于用户数据；回滚不得误删。
    keep=bpy.data.images.load(str(fresh_maps['basecolor']['path']),check_existing=False)
    keep.colorspace_settings.name='sRGB'
    original=fab._arrange_imported_nodes if stage=='layout' else fab._load_image
    calls=[0]
    def injected(*args,**kwargs):
        calls[0]+=1
        if (stage=='layout' and calls[0]==2) or (stage=='opacity' and args[0].stem.endswith('_Opacity')):
            raise ValueError('injected '+stage+' failure')
        return original(*args,**kwargs)
    key='_arrange_imported_nodes' if stage=='layout' else '_load_image'
    setattr(fab,key,injected)
    before=({m.session_uid for m in bpy.data.materials},{i.session_uid for i in bpy.data.images})
    try:
        try:
            decal.copy_decal_material(source,'Must roll back',fresh_maps)
            raise AssertionError('should fail')
        except ValueError as exc: assert 'injected' in str(exc)
        assert before==({m.session_uid for m in bpy.data.materials},{i.session_uid for i in bpy.data.images})
        assert graph(source)==source_graph and other.active_material==source
    finally:
        setattr(fab,key,original)
print('PASS_FAB_DECAL_TRANSACTION_ROLLBACK')

area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
for o in bpy.context.selected_objects:o.select_set(False)
obj.hide_select=False
obj.select_set(True)
bpy.context.view_layer.objects.active=obj
bpy.context.view_layer.update()
with bpy.context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
    decal.current_decal(bpy.context)
    assert bpy.ops.material.import_fab_decal_visn.poll()
    before=obj.active_material
    assert bpy.ops.material.import_fab_decal_visn(directory=str(folder))=={'FINISHED'}
    assert obj.active_material!=before and other.active_material==source
    assert_material(obj.active_material,before)
area.type='NODE_EDITOR'
area.spaces.active.tree_type='ShaderNodeTree'
area.spaces.active.shader_type='OBJECT'
area.spaces.active.path.clear()
area.spaces.active.path.start(group.node_tree)
with bpy.context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
    assert not bpy.ops.material.import_fab_decal_visn.poll()
print('PASS_FAB_DECAL_3D_OPERATOR_AND_NESTED_EDITOR_GUARD')

vault=Path('C:/ProgramData/Epic/EpicGamesLauncher/VaultCache/FabLibrary')
real=[]
for asset,subfolder in (
    ('Road_Dust-36a71c86','road_dust_sgzh1so_4k_extracted'),
    ('Scattered_Sea_Stones-cce43874','scattered_sea_stones_sg2_extracted')):
    path=vault/asset/'texture-set'/'high'/subfolder
    if path.is_dir():
        _,name,res,maps=fab.discover_textures(path,include_opacity=True)
        assert 'opacity' in maps and res==4
        loaded=decal.copy_decal_material(source,name,maps)
        assert_material(loaded,source)
        real.append({'name':name,'resolution':res,'maps':list(maps)})
print('PASS_REAL_FAB_DECAL_ASSETS',real)
(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string,'real_assets':real},ensure_ascii=False,indent=2),encoding='utf-8')
addon_utils.disable(ROOT.name,default_set=True)
print('FAB_DECAL_TEST_OK',bpy.app.version_string)
