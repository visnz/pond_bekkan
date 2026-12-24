"""隔离后台：所选图片压缩、引用统计、脏像素、共享组隔离及打包持久化。"""
from array import array
import hashlib
import importlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import addon_utils, bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
core=importlib.import_module(ROOT.name+'.core.image_downscale')
OUT=ROOT/'temp'/('shader-downscale-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)

def material(name):
    mat=bpy.data.materials.new(name)
    mat.use_fake_user=True
    return mat

def image(name,width=4096,height=128):
    im=bpy.data.images.new(name,width=width,height=height,alpha=True,float_buffer=True)
    im.colorspace_settings.name='Non-Color'
    im.pixels.foreach_set(array('f',[.23,.47,.71,.35])*(width*height))
    im.use_fake_user=True
    return im

def tex(tree,im,name):
    n=tree.nodes.new('ShaderNodeTexImage')
    n.name=name
    n.image=im
    return n

def target(mat,tree,nodes,path=()):
    return {'material':mat.session_uid,'tree':tree.session_uid,'path':list(path),
            'nodes':[(n.name,n.image.session_uid) for n in nodes]}

def pixel(im,rgba=(.23,.47,.71,.35),tolerance=1e-3):
    assert max(abs(a-b) for a,b in zip(im.pixels[:4],rgba))<tolerance,(im.name,im.pixels[:4])

def counts():return (len(bpy.data.images),len(bpy.data.node_groups))

shared=image('Shared Source')
untouched=image('Untouched Source')
a,b,c=material('Material A'),material('Material B'),material('Material C')
n1=tex(a.node_tree,shared,'Selected A')
n2=tex(a.node_tree,shared,'Selected B')
n3=tex(a.node_tree,shared,'Unselected A')
other=tex(a.node_tree,untouched,'Unselected Other')
nb=tex(b.node_tree,shared,'Shared B')
group=bpy.data.node_groups.new('Shared Group','ShaderNodeTree')
ng=tex(group,shared,'Internal Image')
for mat in (a,c):
    node=mat.node_tree.nodes.new('ShaderNodeGroup')
    node.node_tree=group
world=bpy.context.scene.world
env=world.node_tree.nodes.new('ShaderNodeTexEnvironment')
env.image=shared
plan=target(a,a.node_tree,[n1,n2])
refs=core.reference_report(plan)
assert refs[0]['materials']==['Material A','Material B','Material C']
result=core.compress(plan,2048,'SELECTED')
assert result['images']==1 and result['nodes']==2
reduced=n1.image
assert n2.image==reduced and reduced!=shared and tuple(reduced.size)==(2048,64)
assert n3.image==nb.image==ng.image==env.image==shared
assert other.image==untouched and tuple(untouched.size)==(4096,128)
assert tuple(shared.size)==(4096,128)
assert reduced.colorspace_settings.name=='Non-Color' and reduced.alpha_mode==shared.alpha_mode
assert reduced.packed_file and reduced.is_float
pixel(shared)
pixel(reduced)
before=counts()
assert core.compress(target(a,a.node_tree,[n1,n2]),2048,'SELECTED')['images']==0
assert counts()==before
print('PASS_SELECTION_SHARED_REFERENCE_COUNTS_FLOAT_DIRTY_PIXELS_2K')

result=core.compress(target(b,b.node_tree,[nb]),1024,'ALL')
all_copy=nb.image
assert result['images']==1 and tuple(all_copy.size)==(1024,32)
assert n3.image==ng.image==env.image==all_copy
assert n1.image==n2.image==reduced
assert tuple(shared.size)==(4096,128)
pixel(all_copy)
print('PASS_ALL_REFERENCES_ONLY_SELECTED_IMAGES_1K')

# 在共享节点组内部选图时，复制当前材质所编辑的那一组实例。
group.interface.new_socket(name='Keep Input',in_out='INPUT',socket_type='NodeSocketFloat')
ga=next(n for n in a.node_tree.nodes if n.type=='GROUP')
gc=next(n for n in c.node_tree.nodes if n.type=='GROUP')
ga.inputs['Keep Input'].default_value=.37
internal_source=image('Internal Large Source')
ng.image=internal_source
before_group_nodes=set(bpy.data.node_groups)
result=core.compress(target(a,group,[ng],[ga.name]),1024,'SELECTED')
assert result['localized']
assert ga.node_tree!=group and gc.node_tree==group
assert ng.image==internal_source and ga.node_tree.nodes[ng.name].image!=internal_source
assert abs(ga.inputs['Keep Input'].default_value-.37)<1e-6
assert tuple(ga.node_tree.nodes[ng.name].image.size)==(1024,32)
print('PASS_SHARED_GROUP_INSTANCE_LOCALIZATION')

# 第二张图片失败时不能留下第一张副本，或改变任何节点引用。
failure_image=image('Rollback Source')
nf=tex(a.node_tree,failure_image,'Failure Image')
baseline=counts()
original=core._compressed_copy
def injected(im,size):
    if im==failure_image:raise RuntimeError('injected failure')
    return original(im,size)
with patch.object(core,'_compressed_copy',side_effect=injected):
    try:
        core.compress(target(a,a.node_tree,[n1,nf]),1024,'SELECTED')
        raise AssertionError('must fail')
    except ValueError as exc:assert 'injected failure' in str(exc)
assert counts()==baseline and n1.image==reduced and nf.image==failure_image
print('PASS_BATCH_FAILURE_ROLLBACK')

# 真实PNG、打包源图以及未保存的绘制修改，原磁盘文件应保持原样。
source=image('File Source',3072,96)
source.file_format='PNG'
source.filepath_raw=str(OUT/'source.png')
source.save()
disk=Path(source.filepath)
digest=hashlib.sha256(disk.read_bytes()).hexdigest()
loaded=bpy.data.images.load(str(disk),check_existing=False)
loaded.colorspace_settings.name='Non-Color'
loaded.pack()
loaded.pixels.foreach_set(array('f',[.1,.2,.3,.6])*(3072*96))
loaded.update()
file_node=tex(a.node_tree,loaded,'Painted Packed Image')
core.compress(target(a,a.node_tree,[file_node]),1024,'SELECTED')
file_copy=file_node.image
assert tuple(file_copy.size)==(1024,32) and file_copy.packed_file
pixel(file_copy,tuple(loaded.pixels[:4]),tolerance=.01)
assert hashlib.sha256(disk.read_bytes()).hexdigest()==digest
assert tuple(loaded.size)==(3072,96)
print('PASS_PACKED_PNG_PAINTED_PIXELS_ORIGINAL_DISK_PROTECTED')

file_copy_name=file_copy.name
float_name=reduced.name
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'compressed.blend'))
bpy.ops.wm.open_mainfile(filepath=str(OUT/'compressed.blend'))
assert tuple(bpy.data.images[file_copy_name].size)==(1024,32)
assert tuple(bpy.data.images[float_name].size)==(2048,64)
pixel(bpy.data.images[float_name])
assert hashlib.sha256(disk.read_bytes()).hexdigest()==digest
(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string,
    'material_references':3,'sizes':[[2048,64],[1024,32]],'packed_reload':True}),encoding='utf-8')
addon_utils.disable(ROOT.name,default_set=True)
print('SHADER_DOWNSCALE_TEST_OK',bpy.app.version_string)
