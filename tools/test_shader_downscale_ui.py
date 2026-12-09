"""一次性GUI：两种范围、Undo/Redo、共享组编辑以及原生确认弹窗绘制。"""
from array import array
import importlib, json, os, sys, traceback
from pathlib import Path

import addon_utils, bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
addon=importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode='BEKKAN'
addon.ui.apply_mode('BEKKAN')
core=importlib.import_module(ROOT.name+'.core.image_downscale')
OUT=ROOT/'temp'/('shader-downscale-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
state={'phase':'INIT','executions':[],'cancelled':False,'draws':0,'ticks':0}
live={}
cls=core.NODE_OT_downscale_selected_images_visn
draw,execute=cls.draw,cls.execute
core.unregister()
def wrapped_draw(self,context):
    live['dialog']=self
    state['draws']+=1
    state['dialog_default']=self.scope
    draw(self,context)
def wrapped_execute(self,context):
    result=execute(self,context)
    state['executions'].append({'scope':self.scope,'size':self.size,'result':list(result)})
    return result
def cancel(self,context):state['cancelled']=True
cls.draw,cls.execute,cls.cancel=wrapped_draw,wrapped_execute,cancel
core.register()
bpy.context.preferences.view.show_splash=False
window=bpy.context.window
area=next(a for a in window.screen.areas if a.type=='VIEW_3D')
source=bpy.data.images.new('共享贴图_测试',width=3072,height=96,float_buffer=True,alpha=True)
source.colorspace_settings.name='Non-Color'
source.pixels.foreach_set(array('f',[.3,.4,.5,.6])*(3072*96))
source.pack()
source.use_fake_user=True
state['source']=source.name
for name in ('Compression Material A','Compression Material B'):
    mat=bpy.data.materials.new(name)
    mat.use_fake_user=True
    for index in range(2 if name.endswith(' A') else 1):
        node=mat.node_tree.nodes.new('ShaderNodeTexImage')
        node.name=f'Image {index}'
        node.image=source
        node.location=(-600+index*350,0)
        node.select=index==0
mat=bpy.data.materials['Compression Material A']
bpy.context.object.active_material=mat
state['object']=bpy.context.object.name
area.type='NODE_EDITOR'
area.spaces.active.tree_type='ShaderNodeTree'
area.spaces.active.shader_type='OBJECT'
area.spaces.active.show_region_ui=True
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/('ShaderTextureCompressionUITest'+str(bpy.app.version[1])+'.blend')))

def nodes():
    a=bpy.data.materials['Compression Material A'].node_tree
    b=bpy.data.materials['Compression Material B'].node_tree
    return a,a.nodes['Image 0'],a.nodes['Image 1'],b.nodes['Image 0']

def finish(error=None):
    (OUT/'result.json').write_text(json.dumps({**state,'ok':error is None,'error':error,
        'version':bpy.app.version_string},ensure_ascii=False,indent=2),encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if error is None else 1)

def advance():
    try:
        state['ticks']+=1
        assert state['ticks']<1200,'UI confirmation timed out'
        with bpy.context.temp_override(window=window,area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
            phase=state['phase']
            tree,n1,n2,nb=nodes()
            if phase=='INIT':
                next(r for r in area.regions if r.type=='UI').active_panel_category='别馆'
                bpy.ops.node.view_all()
                bpy.ops.ed.undo_push(message='Before compression')
                assert bpy.ops.node.downscale_selected_images_visn(size='2048',scope='SELECTED')=={'FINISHED'}
                bpy.ops.ed.undo_push(message='Selected copy compressed')
                state['phase']='WAIT_COPY'
            elif phase=='WAIT_COPY':
                if n1.image!=n2.image:
                    assert tuple(n1.image.size)==(2048,64)
                    assert tuple(n2.image.size)==tuple(nb.image.size)==(3072,96)
                    assert state['executions'][-1]['scope']=='SELECTED'
                    state['phase']='START_ALL'
            elif phase=='START_ALL':
                n1.select=False
                n2.select=True
                assert bpy.ops.node.downscale_selected_images_visn(size='1024',scope='ALL')=={'FINISHED'}
                bpy.ops.ed.undo_push(message='All selected image references compressed')
                state['phase']='WAIT_ALL'
            elif phase=='WAIT_ALL':
                if tuple(nb.image.size)==(1024,32):
                    assert n2.image==nb.image and tuple(n1.image.size)==(2048,64)
                    assert state['executions'][-1]['scope']=='ALL'
                    bpy.ops.ed.undo()
                    state['phase']='UNDO'
            elif phase=='UNDO':
                assert tuple(nb.image.size)==(3072,96) and n2.image==nb.image
                assert tuple(n1.image.size)==(2048,64)
                bpy.ops.ed.redo()
                state['phase']='REDO'
            elif phase=='REDO':
                assert tuple(nb.image.size)==(1024,32) and n2.image==nb.image
                assert abs(nb.image.pixels[0]-.3)<.001
                group=bpy.data.node_groups.new('Shared Compression Group','ShaderNodeTree')
                internal=group.nodes.new('ShaderNodeTexImage')
                internal.name='Internal Image'
                internal.image=bpy.data.images[state['source']]
                internal.select=True
                for mat in (bpy.data.materials['Compression Material A'],bpy.data.materials['Compression Material B']):
                    gn=mat.node_tree.nodes.new('ShaderNodeGroup')
                    gn.name='Compression Group'
                    gn.node_tree=group
                    mat.node_tree.nodes.active=gn
                ga=tree.nodes['Compression Group']
                area.spaces.active.path.append(group,node=ga)
                state['phase']='START_NESTED'
            elif phase=='START_NESTED':
                assert bpy.ops.node.downscale_selected_images_visn(size='1024',scope='SELECTED')=={'FINISHED'}
                state['phase']='WAIT_NESTED'
            elif phase=='WAIT_NESTED':
                ga=tree.nodes['Compression Group']
                gb=bpy.data.materials['Compression Material B'].node_tree.nodes['Compression Group']
                if ga.node_tree!=gb.node_tree:
                    assert tuple(ga.node_tree.nodes['Internal Image'].image.size)==(1024,32)
                    assert tuple(gb.node_tree.nodes['Internal Image'].image.size)==(3072,96)
                    assert area.spaces.active.edit_tree==ga.node_tree
                    ga.node_tree.nodes['Internal Image'].image=bpy.data.images[state['source']]
                    state['before_cancel']=len(bpy.data.images)
                    assert bpy.ops.node.downscale_selected_images_visn('INVOKE_DEFAULT',size='1024')=={'RUNNING_MODAL'}
                    state['phase']='WAIT_DIALOG'
            elif phase=='WAIT_DIALOG' and state['draws']:
                dialog=live['dialog']
                assert dialog.scope=='SELECTED'
                assert len(json.loads(dialog.references)[0]['materials'])==2
                bpy.ops.screen.screenshot(filepath=str(OUT/'confirmation.png'))
                dialog.cancel(bpy.context)
                assert state['cancelled'] and len(bpy.data.images)==state['before_cancel']
                dialog.scope='ALL'
                state['phase']='CONFIRM_ALL_DIALOG'
            elif phase=='CONFIRM_ALL_DIALOG':
                bpy.ops.screen.screenshot(filepath=str(OUT/'confirmation_all.png'))
                assert live['dialog'].execute(bpy.context)=={'FINISHED'}
                ga=tree.nodes['Compression Group']
                gb=bpy.data.materials['Compression Material B'].node_tree.nodes['Compression Group']
                assert tuple(ga.node_tree.nodes['Internal Image'].image.size)==(1024,32)
                assert ga.node_tree.nodes['Internal Image'].image==gb.node_tree.nodes['Internal Image'].image
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'confirmed.blend'))
                finish()
        (OUT/'progress.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
        return .5
    except Exception:
        finish(traceback.format_exc())

bpy.app.timers.register(advance,first_interval=2)
