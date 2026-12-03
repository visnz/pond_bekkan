"""隔离GUI：同步入口/弹窗、追加替换、撤销重做、法线旁路渲染与保存。"""
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import addon_utils
import bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
addon=importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode='BEKKAN'
addon.ui.apply_mode('BEKKAN')
md=importlib.import_module(ROOT.name+'.core.material_detail')
OUT=ROOT/'temp'/('detail-sync-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
source=bpy.data.materials.new('Source Detail')
source.use_nodes=True
shader=source.node_tree.nodes.get('Principled BSDF')
source.material_detail_visn.normal_asset_file=os.environ['VISN_TEST_NORMAL_ASSET']
candidate=bpy.data.images.new('00_detail_Sync',width=4,height=4)
candidate.generated_color=(.5,.5,1,1)
md.apply(source,image=candidate,channel='COLOR')
normal=source.node_tree.nodes.new('ShaderNodeNormalMap')
source.node_tree.links.new(normal.outputs['Normal'],shader.inputs['Normal'])
md.apply(source,image=candidate,channel='NORMAL')
material=bpy.data.materials.new('Sync Target')
material.use_nodes=True
material.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(.05,.3,.6,1)
obj=bpy.context.active_object
obj.data.materials.clear()
obj.data.materials.append(material)
area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
area.type='NODE_EDITOR'
space=area.spaces.active
space.tree_type,space.shader_type='ShaderNodeTree','OBJECT'
space.show_region_ui=True
space.path.clear()
space.path.start(material.node_tree)
scene=bpy.context.scene
scene.render.engine='CYCLES'
scene.cycles.device,scene.cycles.samples='CPU',8
scene.cycles.use_denoising=False
scene.render.resolution_x=scene.render.resolution_y=128
scene.render.resolution_percentage=100
scene.render.image_settings.media_type,scene.render.image_settings.file_format='IMAGE','PNG'
scene.render.dither_intensity=0
bpy.context.preferences.view.show_splash=False
state={'step':0,'before_nodes':len(material.node_tree.nodes)}


def current():
    return bpy.data.materials['Sync Target']


def render(name):
    assert bpy.ops.render.render()=={'FINISHED'}
    path=OUT/(name+'.png')
    bpy.data.images['Render Result'].save_render(str(path))
    image=bpy.data.images.load(str(path),check_existing=False)
    result=list(image.pixels)
    bpy.data.images.remove(image)
    return result


def sync(mode):
    with bpy.context.temp_override(region=next(r for r in area.regions if r.type=='UI')):
        assert bpy.ops.material.detail_sync_visn('EXEC_DEFAULT',True,
            source_material='Source Detail',mode=mode)=={'FINISHED'}


def finish(ok,error=None):
    (OUT/'result.json').write_text(json.dumps({**{k:v for k,v in state.items() if k!='pixels'},
        'ok':ok,'error':error,'version':bpy.app.version_string},indent=2),encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)


def advance():
    global md
    try:
        region=next(r for r in area.regions if r.type=='WINDOW')
        with bpy.context.temp_override(area=area,region=region):
            mat=current()
            step=state['step']
            if step==0:
                assert md.root_material(bpy.context)==mat
                state['pixels']=render('before')
                bpy.ops.ed.undo_push(message='Before sync')
            elif step==1:
                sync('APPEND')
                state['ids']=[op['id'] for op in md.operations(mat)]
                assert len(state['ids'])==2
                assert all(md.verify(mat,op['kind'],op['id'])['valid'] for op in md.operations(mat))
                state['after_nodes']=len(mat.node_tree.nodes)
            elif step==2:
                pixels=render('after')
                diff=[abs(a-b) for a,b in zip(pixels,state['pixels'])]
                state['neutral_mae'],state['neutral_max']=sum(diff)/len(diff),max(diff)
                assert state['neutral_mae']<.0002 and state['neutral_max']<.008
                assert bpy.ops.ed.undo()=={'FINISHED'}
            elif step==3:
                assert len(mat.node_tree.nodes)==state['before_nodes'] and not md.operations(mat)
                assert bpy.ops.ed.redo()=={'FINISHED'}
            elif step==4:
                assert len(mat.node_tree.nodes)==state['after_nodes']
                assert [op['id'] for op in md.operations(mat)]==state['ids']
                sync('REPLACE')
                assert len(mat.node_tree.nodes)==state['after_nodes'] and len(md.operations(mat))==2
                assert not set(state['ids']) & {op['id'] for op in md.operations(mat)}
                assert bpy.ops.ed.undo()=={'FINISHED'}
            elif step==5:
                assert [op['id'] for op in md.operations(mat)]==state['ids']
                assert bpy.ops.ed.redo()=={'FINISHED'}
                state['append_replace_undo_redo']=True
            elif step==6:
                importlib.import_module(ROOT.name+'.core.debug')._reload_addon_from_disk()
                md=importlib.import_module(ROOT.name+'.core.material_detail')
                assert all(md.verify(mat,op['kind'],op['id'])['valid'] for op in md.operations(mat))
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'sync.blend'))
                owned=[n for n in mat.node_tree.nodes if any(n.get(lib.OWNER) for lib in md.LIBRARIES.values())]
                for node in mat.node_tree.nodes:
                    node.select=node in owned
                bpy.ops.node.view_selected()  # 测试截图取景；生产同步不会调用。
                bpy.ops.wm.call_panel(name='BEKKAN_PT_material_detail',keep_open=True)
            elif step==7:
                bpy.ops.screen.screenshot(filepath=str(OUT/'interface.png'))
                assert bpy.ops.material.detail_sync_visn('INVOKE_DEFAULT',source_material='Source Detail')=={'RUNNING_MODAL'}
            else:
                bpy.ops.screen.screenshot(filepath=str(OUT/'dialog.png'))
                finish(True)
        state['step']+=1
        return 1
    except Exception:
        finish(False,traceback.format_exc())


bpy.app.timers.register(advance,first_interval=2)
