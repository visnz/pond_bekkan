"""一次性GUI：Shader入口、文件夹确认/取消、目标重命名、独立赋材质和撤销重做。"""
import importlib, json, os, sys, traceback
from pathlib import Path

import addon_utils, bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
addon=importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode='BEKKAN'
addon.ui.apply_mode('BEKKAN')
boxes=importlib.import_module(ROOT.name+'.core.decals')
panel=importlib.import_module(ROOT.name+'.ui.bekkan.shader_panel')
tools=importlib.import_module(ROOT.name+'.core.shader_tools')
OUT=ROOT/'temp'/('fab-decal-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
folder=ROOT/'temp'/('fab-decal-'+str(bpy.app.version[1]))/'fixture'
assert folder.is_dir()
window=bpy.context.window
area=next(a for a in window.screen.areas if a.type=='VIEW_3D')
bpy.context.preferences.view.show_splash=False
state={'step':0,'draws':0,'draw_error':None}
original_draw=panel.BEKKAN_PT_shader_scripts.draw
panel.unregister()
def draw(self,context):
    try:
        original_draw(self,context)
        state['draws']+=1
    except Exception:
        state['draw_error']=traceback.format_exc()
        raise
panel.BEKKAN_PT_shader_scripts.draw=draw
panel.register()

def finish(error=None):
    result={**state,'ok':error is None and state['draw_error'] is None,'error':error,'version':bpy.app.version_string}
    (OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if result['ok'] else 1)

def find_obj():
    return bpy.data.objects.get(state['obj']) or bpy.data.objects.get(state['original_obj'])

def advance():
    try:
        step=state['step']
        if step in (3,4,12):
            win, browser=next((w,a) for w in bpy.context.window_manager.windows for a in w.screen.areas if a.type=='FILE_BROWSER')
            with bpy.context.temp_override(window=win,area=browser,region=next(r for r in browser.regions if r.type=='WINDOW')):
                if step==3:
                    browser.spaces.active.params.directory=os.fsencode(str(folder)+os.sep)
                elif step==4:
                    bpy.ops.screen.screenshot(filepath=str(OUT/'picker.png'))
                    source=find_obj().active_material
                    source.name='Renamed source while picking'
                    find_obj().name='Renamed decal while picking'
                    state['obj']='Renamed decal while picking'
                    assert bpy.ops.file.execute()=={'FINISHED'}
                else:
                    assert bpy.ops.file.cancel()=={'FINISHED'}
        else:
            with bpy.context.temp_override(window=window,area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
                if step==0:
                    assert bpy.ops.object.place_decal_visn()=={'FINISHED'}
                    obj=bpy.context.active_object
                    state['obj']=state['original_obj']=obj.name
                    other=obj.copy()
                    other.name='Unchanged shared-base decal'
                    bpy.context.scene.collection.objects.link(other)
                    state['other']=other.name
                    state['source']=obj.active_material.name
                    state['before_material_count']=len(bpy.data.materials)
                    area.type='NODE_EDITOR'
                    area.spaces.active.tree_type='ShaderNodeTree'
                    area.spaces.active.shader_type='OBJECT'
                    area.spaces.active.show_region_ui=True
                elif step==1:
                    assert area.spaces.active.id==find_obj().active_material
                    assert bpy.ops.material.import_fab_decal_visn.poll()
                    next(r for r in area.regions if r.type=='UI').active_panel_category='别馆'
                    bpy.ops.ed.undo_push(message='Before Fab Decal Import')
                elif step==2:
                    assert bpy.ops.material.import_fab_decal_visn('INVOKE_DEFAULT')=={'RUNNING_MODAL'}
                elif step==5:
                    obj=find_obj()
                    assert obj.active_material.name=='Fab Decal Fixture'
                    assert bpy.data.objects[state['other']].active_material!=obj.active_material
                    assert len(bpy.data.materials)==state['before_material_count']+1
                    assert area.spaces.active.id==obj.active_material
                    bpy.ops.node.view_all()
                elif step==6:
                    assert state['draws']>0
                    bpy.ops.screen.screenshot(filepath=str(OUT/'shader.png'))
                    mat=find_obj().active_material
                    nodes=list(mat.node_tree.nodes)
                    for a in nodes:
                        for b in nodes:
                            if a==b: continue
                            aw,ah=tools._node_size(a,1)
                            bw,bh=tools._node_size(b,1)
                            x=min(a.location.x+aw,b.location.x+bw)-max(a.location.x,b.location.x)
                            y=min(a.location.y,b.location.y)-max(a.location.y-ah,b.location.y-bh)
                            assert x<=0 or y<=0,('overlap',a.name,b.name)
                    bpy.ops.ed.undo()
                elif step==7:
                    assert find_obj().active_material==bpy.data.objects[state['other']].active_material
                    assert len(bpy.data.materials)==state['before_material_count']
                    bpy.ops.ed.redo()
                elif step==8:
                    obj=find_obj()
                    assert obj.active_material.name=='Fab Decal Fixture'
                    assert bpy.data.objects[state['other']].active_material!=obj.active_material
                    # 旧贴花管理定时器会在Undo后结束编辑；重新执行正常激活流程。
                    boxes.activate(bpy.context,obj)
                    area.spaces.active.path.clear()
                    area.spaces.active.path.start(obj.active_material.node_tree)
                    projection=next(n for n in obj.active_material.node_tree.nodes if n.type=='GROUP')
                    area.spaces.active.path.append(projection.node_tree,node=projection)
                elif step==9:
                    assert not bpy.ops.material.import_fab_decal_visn.poll()
                    area.spaces.active.path.pop()
                elif step==10:
                    assert bpy.ops.material.import_fab_decal_visn.poll()
                    state['before_cancel_count']=len(bpy.data.materials)
                elif step==11:
                    assert bpy.ops.material.import_fab_decal_visn('INVOKE_DEFAULT')=={'RUNNING_MODAL'}
                elif step==13:
                    assert len(bpy.data.materials)==state['before_cancel_count']
                    assert find_obj().active_material.name=='Fab Decal Fixture'
                    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'imported.blend'))
                    finish()
        state['step']+=1
        return .65
    except Exception:
        finish(traceback.format_exc())

bpy.app.timers.register(advance,first_interval=2)
