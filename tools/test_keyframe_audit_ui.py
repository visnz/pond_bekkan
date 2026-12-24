"""独立GUI：角色报告、Graph选区、确认窗口以及真实操作器Undo/Redo。"""
import importlib,json,math,os,sys,traceback
from pathlib import Path

import addon_utils,bpy
from mathutils import Quaternion

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
addon=importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode='BEKKAN'
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash=False
audit=importlib.import_module(ROOT.name+'.core.keyframe_audit')
ui=importlib.import_module(ROOT.name+'.ui.bekkan.keyframe_audit_panel')
ui.unregister();ui.BEKKAN_PT_keyframe_audit_graph.bl_options=set();ui.register()
OUT=ROOT/'temp'/('keyframe-audit-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
arm=bpy.data.armatures.new('Character UI')
rig=bpy.data.objects.new('Character UI',arm)
bpy.context.scene.collection.objects.link(rig)
for ob in bpy.context.selected_objects:ob.select_set(False)
bpy.context.view_layer.objects.active=rig;rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
for name in ('Spine','UpperArm.L'):
    bone=arm.edit_bones.new(name);bone.head=(0,0,0);bone.tail=(0,0,1)
bpy.ops.object.mode_set(mode='POSE')
action=bpy.data.actions.new('角色动作连续性示例')
slot=action.slots.new(id_type='OBJECT',name=rig.name)
rig.animation_data_create().action=action;rig.animation_data.action_slot=slot
strip=action.layers.new('Motion').strips.new(type='KEYFRAME')
bag=strip.channelbag(slot,ensure=True)
for name,prop in (('Spine','rotation_euler'),('UpperArm.L','rotation_quaternion')):
    bone=rig.pose.bones[name];bone.select=True
    bone.rotation_mode='XYZ' if prop=='rotation_euler' else 'QUATERNION'
    frames=[(0,0,math.radians(-i if i<8 else 360-i)) if prop=='rotation_euler' else
            tuple(Quaternion((1,0,0),math.radians(i))*(-1 if 7<=i<=9 else 1)) for i in range(20)]
    for c,values in enumerate(zip(*frames)):
        fc=bag.fcurves.new(bone.path_from_id(prop),index=c)
        for frame,value in enumerate(values,1):
            key=fc.keyframe_points.insert(frame,value,options={'FAST'});key.interpolation='BEZIER'
            key.select_control_point=True
        fc.select=True;fc.update()
action.update_tag();bpy.context.view_layer.update();bpy.context.scene.frame_set(1)
main=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
main.type='GRAPH_EDITOR';main.spaces.active.show_region_ui=True
main.spaces.active.dopesheet.show_only_selected=False
window=bpy.context.window
state={'phase':0}


def shader_curves():
    a=bpy.data.actions['角色动作连续性示例']
    return next(iter(a.layers[0].strips[0].channelbags)).fcurves


def wrap_value():
    return next(f for f in shader_curves() if f.data_path.endswith('rotation_euler') and f.array_index==2).keyframe_points[-1].co.y


def shot(name):
    with bpy.context.temp_override(window=window):
        bpy.ops.screen.screenshot(filepath=str(OUT/(name+'.png')))


def advance():
    try:
        with bpy.context.temp_override(window=window,area=main,region=next(r for r in main.regions if r.type=='WINDOW')):
            phase=state['phase']
            if phase==0:
                next(r for r in main.regions if r.type=='UI').active_panel_category='别馆'
                report=audit.scan(bpy.context,'SELECTED')
                assert len([i for i in report['items'] if i['ready']])==2
                audit.publish(bpy.context,report)
                for row in bpy.context.window_manager.keyframe_audit_visn.rows:row.chosen=row.ready
                bpy.ops.graph.view_all()
                state['phase']=1
            elif phase==1:
                shot('graph_panel')
                bpy.ops.ed.undo_push(message='Before continuity fix')
                assert bpy.ops.anim.keyframe_audit_fix_visn()=={'FINISHED'}
                assert wrap_value()<0
                bpy.ops.ed.undo_push(message='Continuity fixed')
                bpy.ops.ed.undo()
                state['phase']=2
            elif phase==2:
                assert wrap_value()>5.5,wrap_value()
                bpy.ops.ed.redo()
                state['phase']=3
            elif phase==3:
                assert wrap_value()<0
                bpy.ops.ed.undo()
                state['phase']=4
            elif phase==4:
                assert wrap_value()>5.5,wrap_value()
                assert bpy.ops.anim.keyframe_audit_visn(scope='SELECTED')=={'FINISHED'}
                report=audit.last_report()
                bpy.context.window_manager.keyframe_audit_visn.index=next(i for i,it in enumerate(report['items']) if it['kind']=='WRAP')
                for row in bpy.context.window_manager.keyframe_audit_visn.rows:row.chosen=row.ready
                state['phase']=5
            elif phase==5:
                shot('candidate_report')
                bpy.ops.anim.keyframe_audit_fix_visn('INVOKE_DEFAULT')
                state['phase']=6
            else:
                shot('repair_confirmation')
                (OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
                os._exit(0)
        return .8
    except Exception:
        (OUT/'result.json').write_text(json.dumps({'ok':False,**state,'error':traceback.format_exc()}),encoding='utf-8')
        os._exit(1)


bpy.app.timers.register(advance,first_interval=2)
