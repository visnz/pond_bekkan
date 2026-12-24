"""独立GUI：折叠子栏、3D拆分Graph、跳转/独显/Time Stretching和定位后修复。"""
import importlib,json,os,runpy,traceback
from pathlib import Path

import bpy

ROOT=Path(__file__).resolve().parents[1]
fixture=runpy.run_path(str(ROOT/'tools/test_keyframe_audit_ui.py'))
bpy.app.timers.unregister(fixture['advance'])
audit=fixture['audit'];nav=importlib.import_module(ROOT.name+'.core.keyframe_audit_navigation')
panels=importlib.import_module(ROOT.name+'.ui.bekkan.panels')
panels.unregister()
for cls in panels._classes:
    if issubclass(cls,bpy.types.Panel) and not getattr(cls,'bl_parent_id',''):
        cls.bl_options=set() if cls.__name__=='VIEW3D_PT_rig_animation_visn' else {'DEFAULT_CLOSED'}
panels.register()
main=fixture['main'];main.type='VIEW_3D';main.spaces.active.show_region_ui=True
window=bpy.context.window
OUT=ROOT/'temp'/('keyframe-audit-navigation-ui-'+str(bpy.app.version[1]));OUT.mkdir(parents=True,exist_ok=True)
state={'phase':0}


def curves():return bpy.data.actions['角色动作连续性示例'].layers[0].strips[0].channelbags[0].fcurves


def shot(name):
    with bpy.context.temp_override(window=window):bpy.ops.screen.screenshot(filepath=str(OUT/(name+'.png')))


def region_context(area):
    return bpy.context.temp_override(window=window,area=area,region=next(r for r in area.regions if r.type=='WINDOW'))


def advance():
    try:
        phase=state['phase']
        with region_context(main):
            if phase==0:
                next(r for r in main.regions if r.type=='UI').active_panel_category='别馆'
                state['phase']=1
            elif phase==1:
                shot('collapsible_binding_section')
                report=audit.scan(bpy.context)
                audit.publish(bpy.context,report)
                state['index']=next(i for i,item in enumerate(report['items']) if item['kind']=='WRAP')
                bpy.context.window_manager.keyframe_audit_visn.index=state['index']
                bpy.context.scene.render.frame_map_old=100;bpy.context.scene.render.frame_map_new=200
                state['visibility']=[(f.data_path,f.array_index,f.hide) for f in curves()]
                bpy.ops.object.mode_set(mode='OBJECT')
                assert bpy.ops.anim.keyframe_audit_focus_visn(index=state['index'])=={'FINISHED'}
                state['graph']=nav._session['area']
                state['phase']=2
            elif phase==2:
                graph=state['graph']
                with region_context(graph):
                    assert bpy.context.mode=='POSE' and bpy.context.active_pose_bone.name=='Spine'
                    assert abs(bpy.context.scene.frame_current_final-14.5)<1e-4
                    assert bpy.context.scene.frame_current==29
                    visible=list(bpy.context.visible_fcurves or ())
                    assert len(visible)==1 and visible[0].array_index==2 and 'Spine' in visible[0].data_path,[(f.data_path,f.array_index) for f in visible]
                    region=bpy.context.region
                    x0=region.view2d.region_to_view(0,0)[0];x1=region.view2d.region_to_view(region.width,0)[0]
                    assert x0<8 and x1>20,(x0,x1)
                    assert abs(graph.spaces.active.cursor_position_x-14.5)<1e-5
                    next(r for r in graph.regions if r.type=='UI').active_panel_category='别馆'
                shot('focus_time_stretch')
                # 定位后仍可直接修复；Undo后退出独显能重新解析RNA并恢复显示。
                bpy.ops.ed.undo_push(message='Before fix after focus')
                wm=bpy.context.window_manager.keyframe_audit_visn
                wm.rows[state['index']].chosen=True
                assert bpy.ops.anim.keyframe_audit_fix_visn()=={'FINISHED'}
                bpy.ops.ed.undo_push(message='Fixed after focus')
                bpy.ops.ed.undo()
                state['phase']=3
            elif phase==3:
                assert bpy.ops.anim.keyframe_audit_exit_focus_visn()=={'FINISHED'}
                assert [(f.data_path,f.array_index,f.hide) for f in curves()]==state['visibility']
                assert not nav.active()
                shot('restored_after_undo')
                rig=bpy.data.objects['Character UI'];ad=rig.animation_data
                action=bpy.data.actions['角色动作连续性示例'];slot=action.slots[0]
                base=action.copy();base.name='Original active action'
                ad.action=base;ad.action_slot=base.slots[0]
                track=ad.nla_tracks.new();strip=track.strips.new('Repeated clip',40,action)
                strip.action_slot=slot;strip.action_frame_start=1;strip.action_frame_end=20
                strip.scale=2;strip.repeat=3
                bpy.context.scene.frame_set(211)
                report=audit.scan(bpy.context)
                audit.publish(bpy.context,report)
                index=next(i for i,it in enumerate(report['items']) if it['kind']=='WRAP' and report['groups'][it['group']]['ref']['action_uid']==action.session_uid)
                assert bpy.ops.anim.keyframe_audit_focus_visn(index=index)=={'FINISHED'}
                state['phase']=4
            elif phase==4:
                graph=state['graph']
                with region_context(graph):
                    assert bpy.context.scene.is_nla_tweakmode
                    assert bpy.context.scene.frame_current==210
                    assert abs(bpy.context.scene.frame_current_final-105)<1e-4
                    assert abs(graph.spaces.active.cursor_position_x-67)<1e-4
                    assert len(bpy.context.visible_fcurves)==1
                    region=bpy.context.region
                    x0=region.view2d.region_to_view(0,0)[0];x1=region.view2d.region_to_view(region.width,0)[0]
                    assert x0<54 and x1>78,(x0,x1)
                shot('focus_nla_repeat_time_stretch')
                assert bpy.ops.anim.keyframe_audit_exit_focus_visn()=={'FINISHED'}
                (OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
                os._exit(0)
        return .9
    except Exception:
        (OUT/'result.json').write_text(json.dumps({'ok':False,'phase':state['phase'],'error':traceback.format_exc()}),encoding='utf-8')
        os._exit(1)


bpy.app.timers.register(advance,first_interval=2)
