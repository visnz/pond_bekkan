"""候选定位：原生姿态/Graph上下文、曲线独显和Action→场景时间换算。"""
import math

import bpy
from bpy.app.handlers import persistent

_session = None


def timeline_frame(scene,evaluation_frame):
    """frame_current_final = timeline * Old/New，不能直接用Action帧设播放头。"""
    return evaluation_frame * scene.render.frame_map_new / scene.render.frame_map_old


def clip_position(strip,left,right,near):
    if strip.use_animated_time or strip.use_reverse:
        raise ValueError('此条带使用动画时间或反向播放，请先在NLA中手动定位；未作近似跳转')
    lo=max(left,strip.action_frame_start)
    hi=min(right,strip.action_frame_end)
    if hi<lo:
        raise ValueError('问题段落在此NLA条带的Action截取范围之外')
    middle=(lo+hi)/2
    period=(strip.action_frame_end-strip.action_frame_start)*strip.scale
    if period<=1e-8:
        raise ValueError('NLA条带没有有效时长')
    base=strip.frame_start+(middle-strip.action_frame_start)*strip.scale
    maximum=min(math.ceil(strip.repeat)-1,math.floor((strip.frame_end-base+1e-5)/period))
    if maximum<0:
        raise ValueError('问题段不在条带实际播放的重复范围内')
    cycle=max(0,min(maximum,round((near-base)/period)))
    return dict(action_left=lo,action_right=hi,middle=middle,
        evaluation_frame=base+cycle*period,cycle=cycle,strip=strip)


def _bag(group,require_curves=True):
    ref=group['ref']
    action=next((a for a in bpy.data.actions if a.session_uid==ref['action_uid']),None)
    if action is None:raise ValueError('Action已删除，请重新检查')
    try:
        bag=next(b for b in action.layers[ref['layer']].strips[ref['strip']].channelbags if b.slot_handle==ref['slot'])
        curves=[next(f for f in bag.fcurves if f.data_path==ref['path'] and f.array_index==i)
                for i in group['components']] if require_curves else []
    except (IndexError,StopIteration):
        raise ValueError('Action层、Slot或曲线已改变，请重新检查') from None
    if not action.is_editable or action.library or action.override_library:
        raise ValueError('此Action为链接/覆盖或只读，无法改变曲线独显状态')
    return action,bag,curves


def _matching(ad,action,slot):
    return ad.action==action and ad.action_slot_handle==slot


def _clips(ad,action,slot):
    return [(track,strip) for track in ad.nla_tracks for strip in track.strips
            if strip.type=='CLIP' and strip.action==action and strip.action_slot_handle==slot]


def _target(context,action,bag,item):
    candidates=[]
    near=context.scene.frame_current_final
    for obj in bag.slot.users():
        if not isinstance(obj,bpy.types.Object) or obj.name not in context.view_layer.objects or not obj.visible_get():
            continue
        ad=obj.animation_data
        if ad is None:continue
        direct=_matching(ad,action,bag.slot_handle)
        clips=_clips(ad,action,bag.slot_handle)
        active=next(((t,s) for t,s in clips if s.select and t==ad.nla_tracks.active),None)
        if direct and not ad.use_tweak_mode:
            position=dict(action_left=item['start'],action_right=item['end'],
                middle=(item['start']+item['end'])/2,evaluation_frame=(item['start']+item['end'])/2,
                cycle=0,strip=None)
            candidates.append((obj,None,position))
            continue
        for track,strip in clips:
            if track.mute or strip.mute or track.lock:continue
            if ad.use_tweak_mode and direct and active and strip!=active[1]:continue
            try:position=clip_position(strip,item['start'],item['end'],near)
            except ValueError:continue
            candidates.append((obj,track,position))
    if not candidates:
        raise ValueError('没有可定位的场景使用者：请检查对象显隐、Action Slot、NLA锁定/静音及截取范围；动画时间/反向或Meta条带需手动定位')
    active=context.active_object
    preferred=[entry for entry in candidates if entry[0]==active]
    pool=preferred or candidates
    owners={entry[0] for entry in pool}
    if len(owners)>1:
        raise ValueError('此Slot有多个角色使用者，请先激活要检查的角色再跳转')
    return min(pool,key=lambda e:abs(e[2]['evaluation_frame']-near))


def _graph(context):
    if context.area and context.area.type=='GRAPH_EDITOR':return context.area
    areas=[a for a in context.screen.areas if a.type=='GRAPH_EDITOR']
    if areas:return max(areas,key=lambda a:a.width*a.height)
    source=max((a for a in context.screen.areas if a.type=='VIEW_3D'),
               key=lambda a:a.width*a.height,default=None)
    if source is None:raise ValueError('当前工作区没有Graph Editor或可拆分的3D视图')
    before={a.as_pointer() for a in context.screen.areas}
    with context.temp_override(area=source):
        if bpy.ops.screen.area_split(direction='HORIZONTAL',factor=.55)!={'FINISHED'}:
            raise ValueError('未能创建Graph Editor')
    area=next(a for a in context.screen.areas if a.as_pointer() not in before)
    area.type='GRAPH_EDITOR'
    return area


def _nla_mode(context,obj,area,enter):
    previous=area.type
    area.type='NLA_EDITOR'
    try:
        region=next(r for r in area.regions if r.type=='WINDOW')
        with context.temp_override(window=context.window,area=area,region=region,
                active_object=obj,object=obj,selected_objects=[obj],selected_editable_objects=[obj]):
            op=bpy.ops.nla.tweakmode_enter if enter else bpy.ops.nla.tweakmode_exit
            if op()!={'FINISHED'}:raise ValueError('未能进入/退出NLA调整模式')
    finally:
        area.type=previous


def active():
    return _session is not None


def _capture_curve(fc):
    return (fc.data_path,fc.array_index,fc.hide,fc.select,[(float(k.co.x),k.select_control_point,k.select_left_handle,k.select_right_handle)
                                for k in fc.keyframe_points])


def restore(context=None):
    """恢复独显及本工具临时进入的NLA上下文，保留跳转后的帧与角色选择。"""
    global _session
    state,_session=_session,None
    if state is None:return
    try:
        action,bag,_curves=_bag(state['group'],False)
    except ValueError:return
    lookup={(f.data_path,f.array_index):f for f in bag.fcurves}
    for path,component,hidden,chosen,keys in state['curves']:
        fc=lookup.get((path,component))
        if fc is None:continue
        try:
            fc.hide,fc.select=hidden,chosen
            if len(keys)==len(fc.keyframe_points) and all(abs(k.co.x-old[0])<1e-5 for k,old in zip(fc.keyframe_points,keys)):
                for k,old in zip(fc.keyframe_points,keys):
                    k.select_control_point,k.select_left_handle,k.select_right_handle=old[1:]
        except (ReferenceError,RuntimeError):pass
    try:
        area=state['area']
        if area.type=='GRAPH_EDITOR':
            for name,value in state['filters'].items():setattr(area.spaces.active.dopesheet,name,value)
            for name,value in state['graph_ui'].items():setattr(area.spaces.active,name,value)
        obj=next(o for o in bpy.data.objects if o.session_uid==state['object_uid']);ad=obj.animation_data
        ctx=context or bpy.context
        with ctx.temp_override(window=state['window']):
            if state['entered_tweak'] and ad.use_tweak_mode and ad.action==action:
                _nla_mode(ctx,obj,area,False)
            for track_name,strip_name,selected in state['strips']:
                track=ad.nla_tracks.get(track_name)
                if track and strip_name in track.strips:track.strips[strip_name].select=selected
            ad.nla_tracks.active=ad.nla_tracks.get(state['active_track']) if state['active_track'] else None
            baseline=ad.action.session_uid if ad.action else None
            if state['left_tweak'] and not ad.use_tweak_mode and baseline==state['baseline_action_uid']:
                _nla_mode(ctx,obj,area,True)
            ad.use_pin=state['pin']
        area.tag_redraw()
    except (ReferenceError,RuntimeError,ValueError,TypeError,StopIteration):
        pass  # 用户关闭窗口、删除条带或手动离开上下文时，不猜测重建动画数据。


def focus(context,report,index):
    global _session
    from . import keyframe_audit as audit
    if not 0<=index<len(report['items']):raise ValueError('候选已失效，请重新检查')
    item=report['items'][index];group=report['groups'][item['group']]
    action,bag,curves=_bag(group)
    if audit._fingerprint(curves)!=group['fingerprint']:
        raise ValueError('关键帧内容已改变，请重新检查后定位')
    obj,track,position=_target(context,action,bag,item)
    if not obj.is_editable:raise ValueError('角色对象不可编辑，无法进入姿态模式')
    bone=None
    path=group['ref']['path']
    if path.startswith('pose.bones['):
        import json,re
        match=re.match(r'^pose\.bones\[("(?:\\.|[^"\\])*")\]',path)
        bone=obj.pose.bones.get(json.loads(match[1])) if match and obj.type=='ARMATURE' else None
        if bone is None:raise ValueError('当前角色没有对应骨骼')
        collections=bone.bone.collections
        if bone.hide or (collections and not any(getattr(c,'is_visible_effectively',c.is_visible) for c in collections)):
            raise ValueError('目标骨骼被隐藏，请先打开对应骨骼/骨骼集合可见性')
    if any(o!=obj and o.animation_data and o.animation_data.use_tweak_mode for o in context.scene.objects):
        raise ValueError('请先退出其他角色的NLA调整模式，再跳转此角色')
    restore(context)
    area=_graph(context)
    ad=obj.animation_data
    strip=position['strip']
    ds=area.spaces.active.dopesheet
    filter_names=('show_only_selected','show_only_slot_of_active_object','show_hidden','filter_text',
                  'filter_fcurve_name','filter_collection','show_only_errors','use_filter_invert')
    state=dict(area=area,window=context.window,object_uid=obj.session_uid,group=group,
        curves=[_capture_curve(f) for f in bag.fcurves],
        filters={name:getattr(ds,name) for name in filter_names},
        graph_ui={name:getattr(area.spaces.active,name) for name in
                  ('mode','show_cursor','cursor_position_x','cursor_position_y')},
        active_track=ad.nla_tracks.active.name if ad.nla_tracks.active else '',
        strips=[(t.name,s.name,s.select) for t in ad.nla_tracks for s in t.strips],
        pin=ad.use_pin,entered_tweak=False,left_tweak=False)
    baseline_action=ad.action_tweak_storage if ad.use_tweak_mode else ad.action
    state['baseline_action_uid']=baseline_action.session_uid if baseline_action else None
    _session=state
    try:
        if context.object and context.object.mode!='OBJECT':bpy.ops.object.mode_set(mode='OBJECT')
        for selected in context.selected_objects:selected.select_set(False)
        context.view_layer.objects.active=obj;obj.select_set(True)
        if ad.use_tweak_mode and (not _matching(ad,action,bag.slot_handle) or strip is None):
            _nla_mode(context,obj,area,False);state['left_tweak']=True
        if strip and not ad.use_tweak_mode:
            for t in ad.nla_tracks:
                for s in t.strips:s.select=s==strip
            ad.nla_tracks.active=track
            _nla_mode(context,obj,area,True);state['entered_tweak']=True
        if not _matching(ad,action,bag.slot_handle):raise ValueError('NLA上下文未能切到报告所示Action/Slot')
        ad.use_pin=False
        if bone:
            bpy.ops.object.mode_set(mode='POSE')
            for b in obj.pose.bones:b.select=b==bone
            obj.data.bones.active=bone.bone
        space=area.spaces.active
        space.mode='FCURVES';space.show_region_ui=True
        ds=space.dopesheet
        ds.show_only_selected=True;ds.show_only_slot_of_active_object=True
        ds.show_hidden=True;ds.filter_text='';ds.filter_collection=None
        ds.show_only_errors=False;ds.use_filter_invert=False;ds.filter_fcurve_name=''
        components={e['component'] for e in item['edits']} or set(range(len(curves)))
        shown={curves[i] for i in components}
        left,right=position['action_left'],position['action_right']
        for fc in bag.fcurves:
            fc.hide=fc not in shown;fc.select=fc in shown
            for k in fc.keyframe_points:
                k.select_control_point=fc in shown and left-1e-5<=k.co.x<=right+1e-5
                k.select_left_handle=k.select_right_handle=False
        target=timeline_frame(context.scene,position['evaluation_frame'])
        context.scene.frame_set(math.floor(target),subframe=target-math.floor(target))
        context.view_layer.update()
        graph_frame=ad.nla_tweak_strip_time_to_scene(position['middle']) if strip else position['middle']
        space.show_cursor=True;space.cursor_position_x=graph_frame
        value=next(iter(shown)).evaluate(position['middle'])
        space.cursor_position_y=0 if space.use_normalization else math.degrees(value) if path.endswith('rotation_euler') else value
        state.update(shown=shown,left=left,right=right)
        def frame_region():
            if _session is not state:return None
            try:
                region=next(r for r in area.regions if r.type=='WINDOW')
                with bpy.context.temp_override(window=state['window'],area=area,region=region):
                    for fc in shown:
                        keys=fc.keyframe_points
                        before=[k for k in keys if k.co.x<left];after=[k for k in keys if k.co.x>right]
                        if before:before[-1].select_control_point=True
                        if after:after[0].select_control_point=True
                    bpy.ops.graph.view_selected(include_handles=False)
                    for fc in shown:
                        for k in fc.keyframe_points:k.select_control_point=left-1e-5<=k.co.x<=right+1e-5
                area.tag_redraw()
            except (ReferenceError,RuntimeError,StopIteration):return None
            state['views']=state.get('views',0)+1
            return .12 if state['views']<2 else None
        bpy.app.timers.register(frame_region,first_interval=.05)
        context.window_manager.keyframe_audit_visn.navigation_summary=(
            f'Action {left:g}–{right:g} → 时间轴 {target:g}'
            + (f' · NLA第{position["cycle"]+1}次' if strip else ''))
        return dict(action_frame=position['middle'],timeline_frame=target,
                    graph_frame=graph_frame,evaluation_frame=position['evaluation_frame'],cycle=position['cycle'],area=area)
    except Exception:
        restore(context)
        raise


class ANIM_OT_keyframe_audit_focus_visn(bpy.types.Operator):
    bl_idname='anim.keyframe_audit_focus_visn'
    bl_label='跳转到问题曲线'
    bl_description='激活对应角色/骨骼，进入姿态及Graph曲线独显，选中并框入问题段；中点换算Time Stretching及NLA缩放/重复。共享Slot时先激活要检查的角色'
    index:bpy.props.IntProperty(default=-1,options={'HIDDEN'})

    def execute(self,context):
        from .keyframe_audit import last_report
        report=last_report()
        if report is None:
            self.report({'WARNING'},'请先检查动作连续性')
            return {'CANCELLED'}
        index=self.index if self.index>=0 else context.window_manager.keyframe_audit_visn.index
        try:focus(context,report,index)
        except (ValueError,RuntimeError,AttributeError,TypeError) as error:
            self.report({'WARNING'},str(error));return {'CANCELLED'}
        self.report({'INFO'},context.window_manager.keyframe_audit_visn.navigation_summary)
        return {'FINISHED'}


class ANIM_OT_keyframe_audit_exit_focus_visn(bpy.types.Operator):
    bl_idname='anim.keyframe_audit_exit_focus_visn'
    bl_label='退出曲线独显'
    bl_description='恢复定位前曲线显示/选择、过滤器及本工具临时切换的NLA上下文，保留当前时间和角色选择'

    def execute(self,context):
        restore(context)
        context.window_manager.keyframe_audit_visn.navigation_summary=''
        return {'FINISHED'}


@persistent
def _load(_dummy):
    global _session
    _session=None


@persistent
def _save(_dummy):
    restore()  # 不把本工具临时的曲线隐藏/选择及NLA上下文固化到保存的工程。


_classes=(ANIM_OT_keyframe_audit_focus_visn,ANIM_OT_keyframe_audit_exit_focus_visn)


def register():
    for cls in _classes:bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_load)
    bpy.app.handlers.save_pre.append(_save)


def unregister():
    restore()
    if _load in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(_load)
    if _save in bpy.app.handlers.save_pre:bpy.app.handlers.save_pre.remove(_save)
    for cls in reversed(_classes):bpy.utils.unregister_class(cls)
