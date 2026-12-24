"""隔离后台：定位、独显、角色姿态、Time Stretching及NLA时间换算。"""
import importlib,json,math,runpy
from pathlib import Path

import bpy

ROOT=Path(__file__).resolve().parents[1]
fixture=runpy.run_path(str(ROOT/'tools/test_keyframe_audit_ui.py'))
bpy.app.timers.unregister(fixture['advance'])
audit=fixture['audit'];nav=importlib.import_module(ROOT.name+'.core.keyframe_audit_navigation')
rig=fixture['rig'];action=fixture['action'];slot=fixture['slot'];bag=fixture['bag'];area=fixture['main']
print('BONE_ATTRS',hasattr(rig.pose.bones['Spine'],'hide'),hasattr(rig.data.bones['Spine'],'is_visible'))
OUT=ROOT/'temp'/('keyframe-audit-navigation-'+str(bpy.app.version[1]));OUT.mkdir(parents=True,exist_ok=True)
scene=bpy.context.scene
with bpy.context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
    report=audit.scan(bpy.context)
    index=next(i for i,item in enumerate(report['items']) if item['kind']=='WRAP')
    values=[[(tuple(k.co),tuple(k.handle_left),tuple(k.handle_right)) for k in f.keyframe_points] for f in bag.fcurves]
    visibility=[(f.hide,f.select,[(k.select_control_point,k.select_left_handle,k.select_right_handle) for k in f.keyframe_points]) for f in bag.fcurves]
    scene.render.frame_map_old=100;scene.render.frame_map_new=200
    result=nav.focus(bpy.context,report,index)
    assert bpy.context.mode=='POSE' and rig.data.bones.active.name=='Spine'
    assert abs(scene.frame_current+scene.frame_subframe-29)<1e-5
    assert abs(scene.frame_current_final-14.5)<1e-5
    assert area.spaces.active.show_cursor and abs(area.spaces.active.cursor_position_x-14.5)<1e-5
    visible=[f for f in bag.fcurves if not f.hide]
    assert len(visible)==1 and visible[0].data_path.endswith('rotation_euler') and visible[0].array_index==2
    assert [k.co.x for k in visible[0].keyframe_points if k.select_control_point]==list(range(9,21))
    assert values==[[(tuple(k.co),tuple(k.handle_left),tuple(k.handle_right)) for k in f.keyframe_points] for f in bag.fcurves]
    # 定位改变的隐藏/选择不使报告失效；修复仍使用扫描时冻结的范围。
    audit._resolve(report['groups'][report['items'][index]['group']])
    nav.restore(bpy.context)
    assert visibility==[(f.hide,f.select,[(k.select_control_point,k.select_left_handle,k.select_right_handle) for k in f.keyframe_points]) for f in bag.fcurves]
    print('PASS_POSE_FOCUS_ISOLATION_TIME_STRETCH_RESTORE_NO_KEY_CHANGES')
    # NLA时移、缩放与Time Stretching叠加；优先最近的重复。
    ad=rig.animation_data
    base=action.copy();base.name='Original Active Action'
    ad.action=base;ad.action_slot=base.slots[0]
    track=ad.nla_tracks.new();strip=track.strips.new('Character Clip',40,action)
    strip.action_slot=slot;strip.action_frame_start=1;strip.action_frame_end=20
    strip.scale=2;strip.repeat=3
    expected_eval=40+(14.5-1)*2+38
    scene.frame_set(int(expected_eval*2+1))
    report=audit.scan(bpy.context)
    index=next(i for i,item in enumerate(report['items']) if item['kind']=='WRAP' and report['groups'][item['group']]['ref']['action_uid']==action.session_uid)
    result=nav.focus(bpy.context,report,index)
    assert result['cycle']==1 and abs(result['timeline_frame']-expected_eval*2)<1e-5,result
    assert ad.use_tweak_mode and ad.action==action and scene.is_nla_tweakmode
    assert abs(scene.frame_current_final-expected_eval)<1e-5
    expected_value=next(f for f in bag.fcurves if f.data_path.endswith('rotation_euler') and f.array_index==2).evaluate(14.5)
    assert abs(rig.pose.bones['Spine'].rotation_euler.z-expected_value)<1e-4,(rig.pose.bones['Spine'].rotation_euler.z,expected_value)
    assert abs(area.spaces.active.cursor_position_x-67)<1e-5
    assert abs(ad.nla_tweak_strip_time_to_scene(14.5)-(40+27))<1e-5
    nav.restore(bpy.context)
    assert not ad.use_tweak_mode and ad.action==base and not scene.is_nla_tweakmode
    print('PASS_NLA_SCALE_REPEAT_TIME_STRETCH_NATIVE_TWEAK_AND_RESTORE')
    # 已经在NLA调整模式/固定时间模式下也正确定位并还原。
    ad.nla_tracks.active=track;strip.select=True
    nav._nla_mode(bpy.context,rig,area,True)
    ad.use_pin=True
    report=audit.scan(bpy.context)
    index=next(i for i,item in enumerate(report['items']) if item['kind']=='WRAP' and report['groups'][item['group']]['ref']['action_uid']==action.session_uid)
    nav.focus(bpy.context,report,index)
    assert ad.use_tweak_mode and not ad.use_pin
    nav.restore(bpy.context)
    assert ad.use_tweak_mode and ad.use_pin
    nav._nla_mode(bpy.context,rig,area,False)
    print('PASS_EXISTING_TWEAK_AND_PIN_MODE')
    # 截取/不足一整次重复；无法精确求逆时拒绝而非错跳。
    strip.repeat=1.25
    pos=nav.clip_position(strip,9,20,1000)
    assert pos['cycle']==0
    strip.use_animated_time=True
    try:
        nav.clip_position(strip,9,20,0)
        raise AssertionError('Expected nonlinear mapping refusal')
    except ValueError:pass
    strip.use_animated_time=False
    print('PASS_PARTIAL_REPEAT_AND_NONLINEAR_GUARD')
    # 保存前退出临时独显和NLA定位，避免写入无法恢复的隐藏状态。
    strip.repeat=3
    report=audit.scan(bpy.context)
    index=next(i for i,item in enumerate(report['items']) if item['kind']=='WRAP' and report['groups'][item['group']]['ref']['action_uid']==action.session_uid)
    nav.focus(bpy.context,report,index)
    assert nav.active() and ad.use_tweak_mode
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'navigation.blend'))
    assert not nav.active() and not ad.use_tweak_mode and ad.action==base
    assert visibility==[(f.hide,f.select,[(k.select_control_point,k.select_left_handle,k.select_right_handle) for k in f.keyframe_points]) for f in bag.fcurves]
    print('PASS_SAVE_EXITS_TEMPORARY_ISOLATION_AND_TWEAK')
(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
