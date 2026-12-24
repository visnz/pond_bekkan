"""隔离GUI：真实创建、Shadow默认、共享组路由/60度输入显示及保存。"""
import importlib,json,os,sys,traceback
from pathlib import Path

import addon_utils,bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
addon=importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode='BEKKAN'
addon.ui.apply_mode('BEKKAN')
trace=importlib.import_module(ROOT.name+'.core.decal_trace')
OUT=ROOT/'temp'/('decal-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
bpy.context.preferences.view.show_splash=False
state={'step':0}

def finish(ok,error=None):
    (OUT/'result.json').write_text(json.dumps({**state,'ok':ok,'error':error,'version':bpy.app.version_string},indent=2),encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)

def advance():
    try:
        region=next(r for r in area.regions if r.type=='WINDOW')
        with bpy.context.temp_override(area=area,region=region):
            step=state['step']
            if step==0:
                assert bpy.ops.object.place_decal_visn()=={'FINISHED'}
                obj=bpy.context.active_object
                assert not obj.visible_shadow
                state['object']=obj.name
                mat=obj.active_material
                state['material']=mat.name
                group=next(n for n in mat.node_tree.nodes if n.type=='GROUP' and n.node_tree and n.node_tree.get('bekkan_decal_dual_projection'))
                assert abs(group.inputs[trace.ANGLE_SOCKET].default_value-__import__('math').radians(60))<1e-6
                state['group']=group.name
                area.type='NODE_EDITOR'
                space=area.spaces.active
                space.tree_type,space.shader_type='ShaderNodeTree','OBJECT'
                space.path.clear()
                space.path.start(mat.node_tree)
            elif step==1:
                mat=bpy.data.materials[state['material']]
                for node in mat.node_tree.nodes:node.select=node.name==state['group']
                bpy.ops.node.view_selected()
            elif step==2:
                bpy.ops.screen.screenshot(filepath=str(OUT/'parameters.png'))
                mat=bpy.data.materials[state['material']]
                group=mat.node_tree.nodes[state['group']]
                area.spaces.active.path.append(group.node_tree)
            elif step==3:
                projection=area.spaces.active.edit_tree
                route=trace.ensure_trace_routes(projection)
                for node in projection.nodes:node.select=node==route['node']
                bpy.ops.node.view_selected()
                state['choices']={str(k):v.name for k,v in route['options'].items()}
            elif step==4:
                bpy.ops.screen.screenshot(filepath=str(OUT/'router.png'))
                projection=area.spaces.active.edit_tree
                trace.set_trace_budget(projection,5)
                trace.set_trace_budget(projection,15)
                trace.set_trace_budget(projection,10)
                assert len([n for n in trace.receiver_node(projection).node_tree.nodes if n.type=='GROUP'])==10
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'projection.blend'))
                finish(True)
        state['step']+=1
        return .7
    except Exception:
        finish(False,traceback.format_exc())

bpy.app.timers.register(advance,first_interval=2)
