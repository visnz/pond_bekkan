"""隔离后台：无Normal时按图识别创建基础接入，计划只读/移除恢复/失败回退。"""
from array import array
import importlib,json
from pathlib import Path
import sys
from unittest.mock import patch

import bpy
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
md=importlib.import_module(ROOT.name+'.core.material_detail')
md.register()
OUT=ROOT/'temp'/('normal-base-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
try:
    mat=bpy.data.materials.new('Basic Normal')
    obj=bpy.context.object
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    tree=mat.node_tree
    shader=next(n for n in tree.nodes if n.type=='BSDF_PRINCIPLED')
    for n in tree.nodes:n.select=n==shader
    gray=bpy.data.images.new('Gray',width=8,height=8,float_buffer=True)
    gray.generated_color=(.3,.3,.3,1)
    gray.pixels.foreach_set(array('f',[.3,.3,.3,1])*64)
    purple=bpy.data.images.new('Purple',width=8,height=8,float_buffer=True)
    purple.generated_color=(.5,.5,1,1)
    purple.pixels.foreach_set(array('f',[.5,.5,1,1])*64)
    before=set(tree.nodes)
    for image,kind in ((gray,'BUMP'),(purple,'NORMAL_MAP')):
        old_space=image.colorspace_settings.name
        plan=md.plan(mat,image=image,channel='NORMAL')
        assert plan[1]['channels'][0]['normal_base'] and not plan[1].get('normal_asset')
        assert set(tree.nodes)==before and image.colorspace_settings.name==old_space
        kind_id,token,result=md.apply(mat,image=image,channel='NORMAL')
        decoder=shader.inputs['Normal'].links[0].from_node
        assert decoder.type==kind and image.colorspace_settings.name=='Non-Color'
        texture=decoder.inputs['Height' if kind=='BUMP' else 'Color'].links[0].from_node
        assert texture.image==image
        mapping=texture.inputs['Vector'].links[0].from_node
        assert mapping.type=='MAPPING' and mapping.inputs['Scale'].links[0].from_node.type=='VALUE'
        coord=mapping.inputs['Vector'].links[0].from_socket
        assert coord.node.type=='TEX_COORD' and coord.name=='UV'
        assert len(set(tree.nodes)-before)==6
        assert md.verify(mat,kind_id,token)['valid']
        assert md.apply(mat,operation_id=token,channel='NORMAL')[2]['status']=='already_applied'
        md.remove(mat,kind_id,token)
        assert not shader.inputs['Normal'].is_linked and set(tree.nodes)==before
    weird=bpy.data.images.new('Unknown',width=8,height=8,float_buffer=True)
    weird.generated_color=(1,.05,.05,1)
    weird.pixels.foreach_set(array('f',[1,.05,.05,1])*64)
    try:
        md.apply(mat,image=weird,channel='NORMAL')
        raise AssertionError('Ambiguous map must ask for decoder override')
    except ValueError as error:
        assert '法线图类型' in str(error)
    assert set(tree.nodes)==before
    mat.material_detail_visn.normal_decode='BUMP'
    k,token,_=md.apply(mat,image=weird,channel='NORMAL')
    assert shader.inputs['Normal'].links[0].from_node.type=='BUMP'
    md.remove(mat,k,token)
    mat.material_detail_visn.normal_decode='AUTO'
    build=md.channels._build_layer
    def fail(*args,**kwargs):
        result=build(*args,**kwargs)
        raise RuntimeError('base failure')
    with patch.object(md.channels,'_build_layer',side_effect=fail):
        try:
            md.apply(mat,image=gray,channel='NORMAL')
            raise AssertionError('Expected rollback')
        except RuntimeError:pass
    assert set(tree.nodes)==before and not shader.inputs['Normal'].is_linked
    k,token,_=md.apply(mat,image=purple,channel='NORMAL')
    # 基础法线框仍支持跨材质同步及替换；已有独立法线不得被静默覆盖。
    sync=importlib.import_module(ROOT.name+'.core.material_detail_sync')
    target=bpy.data.materials.new('Basic Normal Sync')
    obj.data.materials[0]=target
    area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
    area.type='NODE_EDITOR'
    area.spaces.active.tree_type='ShaderNodeTree'
    area.spaces.active.shader_type='OBJECT'
    area.spaces.active.path.clear()
    area.spaces.active.path.start(target.node_tree)
    target_shader=next(n for n in target.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    region=next(r for r in area.regions if r.type=='WINDOW')
    with bpy.context.temp_override(area=area,region=region):
        assert sync.synchronize(bpy.context,target,mat)['layers']==1
        linked=target_shader.inputs['Normal'].links[0].from_node
        assert linked.type=='NORMAL_MAP',(linked.type,linked.name,[(n.name,n.type) for n in target.node_tree.nodes])
        assert all(md.verify(target,op['kind'],op['id'])['valid'] for op in md.operations(target))
        try:
            sync.synchronize(bpy.context,target,mat)
            raise AssertionError('Existing normal must not be overwritten in append mode')
        except ValueError as error:
            assert '目标Normal需为空' in str(error)
        assert sync.synchronize(bpy.context,target,mat,'REPLACE')['layers']==1
        assert len(md.operations(target))==1
        record=md.operations(target)[0]
        md.remove(target,record['kind'],record['id'])
        assert not target_shader.inputs['Normal'].is_linked
    obj.data.materials[0]=mat
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'base.blend'))
    bpy.ops.wm.open_mainfile(filepath=str(OUT/'base.blend'))
    assert md.verify(bpy.data.materials['Basic Normal'],k,token)['valid']
    (OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
    print('PASS_NORMAL_BASE',bpy.app.version_string)
finally:
    md.unregister()
