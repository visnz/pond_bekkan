"""隔离后台：原生按框复制、框内手改、框外跳过、追加/替换及事务回退。"""
import importlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
md=importlib.import_module(ROOT.name+'.core.material_detail')
sync=importlib.import_module(ROOT.name+'.core.material_detail_sync')
md.register()


def material(name,color):
    mat=bpy.data.materials.new(name)
    mat.use_nodes=True
    shader=mat.node_tree.nodes.get('Principled BSDF')
    image=bpy.data.images.new(name+' image',width=4,height=4)
    image.generated_color=(*color,1)
    texture=mat.node_tree.nodes.new('ShaderNodeTexImage')
    texture.image=image
    mat.node_tree.links.new(texture.outputs['Color'],shader.inputs['Base Color'])
    return mat,shader,texture


def snapshot(mat):
    tree=mat.node_tree
    return {'nodes':[(n.name,n.bl_idname,n.parent.name if n.parent else None,tuple(n.location),
        {key:n[key] for lib in md.LIBRARIES.values() for key in (lib.OWNER,lib.ROLE,lib.MANIFEST) if key in n}) for n in tree.nodes],
        'links':[(l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier) for l in tree.links]}


try:
    a,sa,ta=material('Source',(.3,.4,.5))
    b,sb,tb=material('Target',(.8,.2,.1))
    a.material_detail_visn.normal_asset_file=os.environ.get('VISN_TEST_NORMAL_ASSET','')
    tree=a.node_tree
    _,first,_=md.apply(a,channel='COLOR')
    mix1=sa.inputs['Base Color'].links[0].from_node
    mix1.inputs[0].default_value=.42
    candidate=mix1.inputs[2].links[0].from_node
    gamma=tree.nodes.new('ShaderNodeGamma')
    gamma.name='Inside Gamma'
    gamma.parent=mix1.parent
    gamma.inputs['Gamma'].default_value=1.8
    tree.links.new(candidate.outputs['Color'],gamma.inputs['Color'])
    tree.links.new(gamma.outputs['Color'],mix1.inputs[2])
    ramp=tree.nodes.new('ShaderNodeValToRGB')
    ramp.name='Inside Ramp'
    nested=tree.nodes.new('NodeFrame')
    nested.name='Inside Nested Frame'
    nested.parent=mix1.parent
    ramp.parent=nested
    ramp.color_ramp.elements.new(.37).color=(.1,.2,.3,1)
    outside=tree.nodes.new('ShaderNodeGamma')
    outside.name='Outside Middle'
    tree.links.new(mix1.outputs[0],outside.inputs['Color'])
    tree.links.new(outside.outputs[0],sa.inputs['Base Color'])
    _,second,_=md.apply(a,channel='COLOR')
    mix2=sa.inputs['Base Color'].links[0].from_node
    mix2.inputs[0].default_value=.27
    inside_tail=tree.nodes.new('ShaderNodeGamma')
    inside_tail.name='Inside Tail'
    inside_tail.parent=mix2.parent
    inside_tail.inputs['Gamma'].default_value=1.2
    tree.links.new(mix2.outputs[0],inside_tail.inputs['Color'])
    tail=tree.nodes.new('ShaderNodeGamma')
    tail.name='Outside Tail'
    tree.links.new(inside_tail.outputs[0],tail.inputs['Color'])
    tree.links.new(tail.outputs[0],sa.inputs['Base Color'])
    sa.inputs['Roughness'].default_value=.23
    md.apply(a,channel='ROUGHNESS')
    sb.inputs['Roughness'].default_value=.73
    # 法线组、图片继续共用，源/目标原有法线入口不同。
    if a.material_detail_visn.normal_asset_file:
        normal=tree.nodes.new('ShaderNodeNormalMap')
        tree.links.new(normal.outputs['Normal'],sa.inputs['Normal'])
        md.apply(a,channel='NORMAL')
        sa.inputs['Normal'].links[0].from_node.inputs['B 强度'].default_value=.31
        base_normal=b.node_tree.nodes.new('ShaderNodeBump')
        b.node_tree.links.new(base_normal.outputs['Normal'],sb.inputs['Normal'])
    source_before=snapshot(a)
    obj=bpy.context.active_object
    obj.data.materials.clear()
    obj.data.materials.append(b)
    area=next(area for area in bpy.context.screen.areas if area.type=='VIEW_3D')
    area.type='NODE_EDITOR'
    area.spaces.active.tree_type='ShaderNodeTree'
    area.spaces.active.shader_type='OBJECT'
    area.spaces.active.path.clear()
    area.spaces.active.path.start(b.node_tree)
    region=next(region for region in area.regions if region.type=='WINDOW')
    with bpy.context.temp_override(area=area,region=region):
        count=4 if a.material_detail_visn.normal_asset_file else 3
        result=sync.synchronize(bpy.context,b,a)
        assert result['layers']==count and snapshot(a)==source_before
        assert not any(n.name.startswith('Outside') for n in b.node_tree.nodes)
        copied_gamma=next(n for n in b.node_tree.nodes if n.name.startswith('Inside Gamma'))
        assert abs(copied_gamma.inputs['Gamma'].default_value-1.8)<1e-6
        copied_ramp=next(n for n in b.node_tree.nodes if n.name.startswith('Inside Ramp'))
        assert len(copied_ramp.color_ramp.elements)==3
        assert any(abs(e.position-.37)<1e-6 for e in copied_ramp.color_ramp.elements)
        assert copied_ramp.parent.name.startswith('Inside Nested Frame')
        last_unit=sync._chains(b,sb)['COLOR']['layers'][-1]
        last=last_unit['mix']
        assert last_unit['output'].node.name.startswith('Inside Tail')
        previous=last.inputs[1].links[0].from_node
        assert abs(last.inputs[0].default_value-.27)<1e-6
        assert abs(previous.inputs[0].default_value-.42)<1e-6
        assert previous.inputs[1].links[0].from_node==tb
        assert previous.inputs[2].links[0].from_node==copied_gamma
        rough=sb.inputs['Roughness'].links[0].from_node
        assert not rough.inputs[1].is_linked and abs(rough.inputs[1].default_value[0]-.73)<1e-6
        assert all(md.verify(b,op['kind'],op['id'])['valid'] for op in md.operations(b))
        print('PASS_SYNC_NATIVE_CONTENTS_CHANNEL_ORDER_TARGET_INPUTS')
        if count==4:
            blend=sb.inputs['Normal'].links[0].from_node
            assert blend.node_tree==sa.inputs['Normal'].links[0].from_node.node_tree
            assert blend.inputs['法线 A'].links[0].from_node==base_normal
            assert abs(blend.inputs['B 强度'].default_value-.31)<1e-6
        # 追加后保留既有层，替换保留框外调整和B基础贴图。
        old=set(b.node_tree.nodes)
        sync.synchronize(bpy.context,b,a)
        assert old.issubset(set(b.node_tree.nodes)) and len(md.operations(b))==count*2
        extra=b.node_tree.nodes.new('ShaderNodeGamma')
        extra.name='Target Outside Tail'
        b.node_tree.links.new(sb.inputs['Base Color'].links[0].from_socket,extra.inputs['Color'])
        b.node_tree.links.new(extra.outputs['Color'],sb.inputs['Base Color'])
        sync.synchronize(bpy.context,b,a,'REPLACE')
        assert len(md.operations(b))==count and extra in list(b.node_tree.nodes)
        assert extra.inputs['Color'].links[0].from_node==tb
        assert sync._chains(b,sb)['COLOR']['layers'][0]['inlet'].links[0].from_node==extra
        assert all(md.verify(b,op['kind'],op['id'])['valid'] for op in md.operations(b))
        print('PASS_SYNC_APPEND_REPLACE_PRESERVE_OUTSIDE')
        before=snapshot(b)
        materials=set(bpy.data.materials)
        original=sync._record
        def fail(*args):
            original(*args)
            raise ValueError('Injected sync failure')
        with patch.object(sync,'_record',side_effect=fail):
            try:
                sync.synchronize(bpy.context,b,a,'REPLACE')
                raise AssertionError('Expected rollback')
            except ValueError as error:
                assert 'Injected' in str(error)
        assert snapshot(b)==before and set(bpy.data.materials)==materials
        assert snapshot(a)==source_before
        print('PASS_SYNC_FAILURE_ROLLBACK_SOURCE_UNCHANGED')
        # 跨分支引用不可被替换误删。
        output=sync._chains(b,sb)['COLOR']['layers'][-1]['output']
        branch=b.node_tree.links.new(output,sb.inputs['Emission Color'])
        before=snapshot(b)
        try:
            sync.synchronize(bpy.context,b,a,'REPLACE')
            raise AssertionError('Expected shared-branch refusal')
        except ValueError as error:
            assert '多个分支' in str(error)
        assert snapshot(b)==before
        b.node_tree.links.remove(branch)
        # 同步过的层可以继续新增，再作为来源复制。
        md.apply(b,channel='COLOR')
        assert all(md.verify(b,op['kind'],op['id'])['valid'] for op in md.operations(b))
        c,sc,tc=material('Third',(.1,.1,.1))
        obj.data.materials[0]=c
        area.spaces.active.path.clear()
        area.spaces.active.path.start(c.node_tree)
        before=snapshot(b)
        try:
            sync.synchronize(bpy.context,b,a)
            raise AssertionError('Expected changed-editor refusal')
        except ValueError as error:
            assert '编辑器' in str(error)
        assert snapshot(b)==before
        sync.synchronize(bpy.context,c,b)
        if count==4:
            normal_chain=sync._chains(c,sc)['NORMAL']['layers']
            assert normal_chain[0]['inlet'].links[0].from_node.type=='NEW_GEOMETRY'
        assert len(md.operations(c))==count+1
        assert all(md.verify(c,op['kind'],op['id'])['valid'] for op in md.operations(c))
        print('PASS_SYNC_REUSABLE_AND_CONTINUED_ADD')
finally:
    md.unregister()
print('PASS_DETAIL_SYNC',bpy.app.version_string)
