"""角色动作连续性：只读扫描、可复核报告、显式确认后的事务修复。"""
import hashlib
import json
import math

import bpy
from bpy.app.handlers import persistent
from mathutils import Euler, Quaternion

from . import keyframe_audit_math as calc

_cache = {}
_KINDS = {'SIGN':'四元数符号翻转','WRAP':'欧拉角整周绕回','ROTATION':'旋转短尖峰',
          'SCALAR':'标量短尖峰','SKIP':'跳过'}


def bags():
    for action in bpy.data.actions:
        for li,layer in enumerate(action.layers):
            for si,strip in enumerate(layer.strips):
                for bag in getattr(strip,'channelbags',()):
                    yield action,li,si,bag


def _snapshot(curves):
    return [(f.data_path,f.array_index,f.lock,f.mute,f.hide,
             bool(f.group and f.group.lock),bool(f.group and f.group.mute),len(f.modifiers),
             [(tuple(k.co),tuple(k.handle_left),tuple(k.handle_right),k.handle_left_type,
               k.handle_right_type,k.interpolation,k.easing,k.select_control_point)
              for k in f.keyframe_points]) for f in curves]


def _hash_snapshot(snapshot):
    # 跳转/独显会改变显示与选择。修复范围已冻结在候选edits，不随当前选择扩大。
    data=[(*s[:4],*s[5:8],[k[:-1] for k in s[-1]]) for s in snapshot]
    return hashlib.sha256(repr(data).encode()).hexdigest()


def _fingerprint(curves):
    return _hash_snapshot(_snapshot(curves))


def _resolve(group):
    ref = group['ref']
    action = next((a for a in bpy.data.actions if a.session_uid==ref['action_uid']),None)
    if action is None or not action.is_editable or action.library or action.override_library:
        raise ValueError('Action已删除或不可编辑，请重新检查')
    try:
        bag = next(b for b in action.layers[ref['layer']].strips[ref['strip']].channelbags
                   if b.slot_handle==ref['slot'])
        curves = [next(f for f in bag.fcurves if f.data_path==ref['path'] and f.array_index==i)
                  for i in group['components']]
    except (IndexError,StopIteration):
        raise ValueError('曲线定位已改变，请重新检查') from None
    if _fingerprint(curves)!=group['fingerprint']:
        raise ValueError('曲线、手柄或锁定已改变，请重新检查')
    if group.get('order') and _rotation_order(bag,ref['path'])!=group['order']:
        raise ValueError('骨骼旋转顺序已改变，请重新检查')
    return action,curves


def _graph_selection(context):
    if context.area and context.area.type=='GRAPH_EDITOR':
        area = context.area
    else:
        areas = [a for a in context.screen.areas if a.type=='GRAPH_EDITOR'] if context.screen else []
        if len(areas)!=1:
            raise ValueError('请打开一个Graph Editor并选择关键帧；多个Graph窗口时请在目标窗口检查')
        area = areas[0]
    if area.spaces.active.mode!='FCURVES':
        raise ValueError('驱动编辑器不属于Action关键帧检查')
    with context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
        curves = list(context.selected_editable_fcurves or ())
        visible = {f.as_pointer() for f in (context.visible_fcurves or ())}
        selected = {f.as_pointer():{i for i,k in enumerate(f.keyframe_points) if k.select_control_point}
                    for f in curves if f.as_pointer() in visible and not f.hide}
    selected = {f:keys for f,keys in selected.items() if keys}
    if not selected:
        raise ValueError('当前Graph Editor没有选中的可编辑关键点')
    return selected


def _rotation_order(bag,path):
    orders = set()
    for owner in bag.slot.users():
        try:
            target = owner.path_resolve(path.rsplit('.',1)[0]) if '.' in path else owner
            orders.add(target.rotation_mode)
        except (AttributeError,ValueError,KeyError):
            continue
    return next(iter(orders)) if len(orders)==1 and next(iter(orders)) in {
        'XYZ','XZY','YXZ','YZX','ZXY','ZYX'} else None


def _edit(ci,index,value,factor=1.0,offset=None):
    return dict(component=ci,index=index,value=float(value),factor=factor,offset=offset)


def scan(context,scope='FILE',max_gap=2.0,sensitivity=6.0):
    """返回纯Python报告；不写Action/帧/关键帧或选择。"""
    if scope not in {'FILE','SELECTED'} or not 0<max_gap<=10 or not 3<=sensitivity<=20:
        raise ValueError('检查范围或阈值无效')
    selected = _graph_selection(context) if scope=='SELECTED' else None
    groups,items = [],[]
    for action,li,si,bag in bags():
        paths = {}
        for fc in bag.fcurves:
            paths.setdefault(fc.data_path,[]).append(fc)
        for path,curves in paths.items():
            curves.sort(key=lambda f:f.array_index)
            if selected is not None and not any(f.as_pointer() in selected for f in curves):
                continue
            # 四元数和Euler按同一channelbag内的同一路径聚合，其他标量逐轴检查。
            packs = [curves] if path.endswith(('rotation_quaternion','rotation_euler')) else [[f] for f in curves]
            for pack in packs:
                gi=len(groups)
                group=dict(ref=dict(action_uid=action.session_uid,action=action.name,layer=li,strip=si,
                     slot=bag.slot_handle,path=path),components=[f.array_index for f in pack],
                     fingerprint=_fingerprint(pack),slot=bag.slot.identifier,layer=action.layers[li].name,
                     users=action.users-int(action.use_fake_user),
                     user_names=[o.name for o in bag.slot.users()])
                groups.append(group)
                def emit(kind,detail,edits=(),score=0.0,frame_range=None):
                    reason=''
                    if selected is not None and any(e['index'] not in selected.get(pack[e['component']].as_pointer(),set()) for e in edits):
                        reason='仅部分选中：请选择整个待修片段；四元数需同时选中W/X/Y/Z'
                    frames=[pack[e['component']].keyframe_points[e['index']].co.x for e in edits]
                    if not frames and frame_range is None:
                        frames=[k.co.x for f in pack for k in f.keyframe_points]
                    item=dict(group=gi,kind=kind,detail=detail,score=float(score),edits=list(edits),
                        start=float(min(frames) if frames else frame_range[0] if frame_range else 0),
                        end=float(max(frames) if frames else frame_range[1] if frame_range else 0),
                        reason=reason,ready=bool(edits) and not reason)
                    items.append(item)
                reason = ('Action为链接/覆盖或只读' if not action.is_editable or action.library or action.override_library else
                          '含锁定通道/通道组' if any(f.lock or f.group and f.group.lock for f in pack) else
                          '静音通道/通道组不参与检查' if any(f.mute or f.group and f.group.mute for f in pack) else
                          '含F-Curve Modifier，需单独检查求值' if any(f.modifiers for f in pack) else
                          '采样曲线或无足够关键帧' if any(f.sampled_points or len(f.keyframe_points)<2 for f in pack) else
                          '含非有限值' if any(not math.isfinite(v) for f in pack for k in f.keyframe_points for v in (*k.co,*k.handle_left,*k.handle_right)) else
                          '含阶梯/特殊插值，保留原动作' if any(k.interpolation not in {'LINEAR','BEZIER'} for f in pack for k in f.keyframe_points[:-1]) else '')
                if reason:
                    emit('SKIP',reason)
                    continue
                times=[[float(k.co.x) for k in f.keyframe_points] for f in pack]
                values=[[float(k.co.y) for k in f.keyframe_points] for f in pack]
                if any(any(b-a<1e-5 for a,b in zip(t,t[1:])) for t in times):
                    emit('SKIP','重复或未排序的名义帧')
                    continue
                same=all(len(t)==len(times[0]) and all(abs(a-b)<1e-5 for a,b in zip(t,times[0])) for t in times)
                quaternion=path.endswith('rotation_quaternion')
                euler=path.endswith('rotation_euler')
                if quaternion:
                    if group['components']!=[0,1,2,3] or not same:
                        emit('SKIP','四元数缺少W/X/Y/Z或四条曲线名义帧不同')
                        continue
                    raw=list(zip(*values))
                    if any(Quaternion(v).magnitude<1e-8 for v in raw):
                        emit('SKIP','四元数含零长度，不能安全归一化')
                        continue
                    runs=calc.sign_runs(raw)
                    for run in runs:
                        edits=[_edit(c,j,-values[c][j],factor=-1.0,offset=0.0)
                               for c in range(4) for j in range(run['start'],run['end']+1)]
                        emit('SIGN',run['detail'],edits,run['score'])
                    if runs:
                        continue  # 先修复符号，再重新检查真实旋转尖峰，避免重叠写入。
                    data=[Quaternion(v).normalized() for v in raw]
                    for i in range(1,len(data)):
                        data[i].make_compatible(data[i-1])
                elif euler:
                    found=False
                    for c,(t,v) in enumerate(zip(times,values)):
                        for run in calc.wraps(t,v,max_gap):
                            edits=[_edit(c,j,v[j]+run['offset'],offset=run['offset'])
                                   for j in range(run['start'],run['end']+1)]
                            emit('WRAP',f'{"XYZ"[pack[c].array_index]}轴：'+run['detail'],edits,run['score'])
                            found=True
                    if found:
                        continue
                    order=_rotation_order(bag,path)
                    group['order']=order
                    if group['components']!=[0,1,2] or not same or not order:
                        emit('SKIP','欧拉绕回已逐轴检查；姿态尖峰需XYZ同帧及唯一可解析的旋转顺序')
                        continue
                    data=[Euler(v,order).to_quaternion() for v in zip(*values)]
                    for i in range(1,len(data)):
                        data[i].make_compatible(data[i-1])
                else:
                    if path.endswith('rotation_axis_angle'):
                        emit('SKIP','轴角旋转暂不修复')
                        continue
                    data=values[0]
                if not any(0<b-a<=max_gap for a,b in zip(times[0],times[0][1:])) or len(data)<9:
                    emit('SKIP','关键帧稀疏或少于9键：仅检查符号/整周绕回，不拟合短尖峰')
                    continue
                if any(b-a>max_gap for a,b in zip(times[0],times[0][1:])):
                    emit('SKIP','包含稀疏区间：短尖峰仅检查间距符合阈值的密集片段')
                for spike in calc.spikes(times[0],data,quaternion or euler,
                        floor=math.radians(12) if quaternion or euler else .02 if path.endswith('scale') else .01,
                        max_gap=max_gap,sensitivity=sensitivity):
                    edits=[]
                    previous=Euler([v[spike['start']-1] for v in values],order) if euler else None
                    for j,prediction in zip(range(spike['start'],spike['end']+1),spike['predicted']):
                        if quaternion:
                            left,right=spike['start']-1,spike['end']+1
                            t=(times[0][j]-times[0][left])/(times[0][right]-times[0][left])
                            length=Quaternion(raw[left]).magnitude*(1-t)+Quaternion(raw[right]).magnitude*t
                            prediction=prediction*length
                        if euler:
                            prediction=prediction.to_euler(order,previous)
                            previous=prediction
                        components=prediction if quaternion or euler else [prediction]
                        edits.extend(_edit(c,j,v,offset=v-values[c][j]) for c,v in enumerate(components))
                    emit('ROTATION' if quaternion or euler else 'SCALAR',spike['detail'],edits,spike['score'])
    return dict(scope=scope,groups=groups,items=items,max_gap=max_gap,sensitivity=sensitivity)


def last_report():
    return _cache.get('report')


def publish(context,report):
    _cache['report']=report
    state=context.window_manager.keyframe_audit_visn
    state.rows.clear()
    for item in report['items']:
        group=report['groups'][item['group']]
        row=state.rows.add()
        path=group['ref']['path']
        target=path.rsplit('.',1)[0].removeprefix('pose.bones[').removesuffix(']') if path.startswith('pose.bones[') else path
        row.title=f'{group["ref"]["action"]} · {target} · {_KINDS[item["kind"]]} · {item["start"]:g}–{item["end"]:g}'
        row.ready=item['ready']
        row.skipped=item['kind']=='SKIP'
    count=sum(i['kind']!='SKIP' for i in report['items'])
    state.summary=f'检查 {len(report["groups"])} 组通道 · 候选 {count} · 跳过 {len(report["items"])-count}'
    state.index=next((i for i,item in enumerate(report['items']) if item['kind']!='SKIP'),0)
    for window in context.window_manager.windows:
        for area in window.screen.areas:area.tag_redraw()


def _restore(curves,snap):
    for fc,s in zip(curves,snap):
        for key,old in zip(fc.keyframe_points,s[-1]):
            key.co=old[0]
            key.handle_left_type,key.handle_right_type=old[3:5]
            key.interpolation,key.easing=old[5:7]
        fc.update()
        # update会重算AUTO手柄；最后恢复快照的坐标，保留未确认键及其手柄。
        for key,old in zip(fc.keyframe_points,s[-1]):
            key.handle_left,key.handle_right=old[1:3]


def repair(report,indices,interpolation='KEEP',allow_shared=False):
    if interpolation not in {'KEEP','LINEAR'}:
        raise ValueError('未知插值策略')
    changes={}
    for index in indices:
        item=report['items'][index]
        if not item['ready']:
            raise ValueError('候选不可修复：'+(item['reason'] or item['detail']))
        for edit in item['edits']:
            key=(item['group'],edit['component'],edit['index'])
            if key in changes and changes[key]!=edit:
                raise ValueError('所选候选重叠，请分次修复并重新检查')
            changes[key]=edit
    if not changes:
        raise ValueError('请先勾选需要修复的候选')
    resolved={gi:_resolve(report['groups'][gi]) for gi in {key[0] for key in changes}}
    if not allow_shared and any(a.users-int(a.use_fake_user)>1 for a,_ in resolved.values()):
        raise ValueError('共享Action会影响所有引用，请在确认窗口勾选共享影响确认')
    snapshots={gi:_snapshot(curves) for gi,(_a,curves) in resolved.items()}
    desired={gi:_snapshot(curves) for gi,(_a,curves) in resolved.items()}
    try:
        for (gi,ci,ki),edit in changes.items():
            old=desired[gi][ci][-1][ki]
            factor=edit['factor']
            offset=edit['offset'] if edit['offset'] is not None else edit['value']-factor*old[0][1]
            desired[gi][ci][-1][ki]=((old[0][0],edit['value']),
                (old[1][0],old[1][1]*factor+offset),(old[2][0],old[2][1]*factor+offset),
                old[3],old[4],'LINEAR' if interpolation=='LINEAR' else old[5],old[6],old[7])
        for gi,(action,curves) in resolved.items():
            _restore(curves,desired[gi])
            action.update_tag()
            if _fingerprint(curves)!=_hash_snapshot(desired[gi]):
                # RNA float32舍入允许数值误差，但不能改帧数、未确认键或手柄。
                actual=_snapshot(curves)
                for ci,(before,after) in enumerate(zip(desired[gi],actual)):
                    if len(before[-1])!=len(after[-1]):
                        raise ValueError('关键帧数量改变，已回退')
                    for ki,(wanted,got) in enumerate(zip(before[-1],after[-1])):
                        if wanted[3:]!=got[3:] or any(abs(a-b)>max(2e-5,abs(a)*2e-6)
                                for av,bv in zip(wanted[:3],got[:3]) for a,b in zip(av,bv)):
                            raise ValueError('关键帧或手柄验证失败，已回退')
            if report['groups'][gi]['ref']['path'].endswith('rotation_quaternion'):
                times=sorted({curves[ci].keyframe_points[ki].co.x for g,ci,ki in changes if g==gi})
                keytimes=[k.co.x for k in curves[0].keyframe_points]
                bounds=[i for i,t in enumerate(keytimes) if times[0]<=t<=times[-1]]
                for i in range(max(0,min(bounds)-1),min(len(keytimes)-1,max(bounds)+1)):
                    previous=None
                    expected=calc.angle(Quaternion([f.keyframe_points[i].co.y for f in curves]),
                        Quaternion([f.keyframe_points[i+1].co.y for f in curves]))/(keytimes[i+1]-keytimes[i])
                    for step in range(9):
                        t=keytimes[i]+(keytimes[i+1]-keytimes[i])*step/8
                        q=Quaternion([f.evaluate(t) for f in curves])
                        if q.magnitude<1e-5 or not all(math.isfinite(v) for v in q):
                            raise ValueError('四元数亚帧仍接近零，请检查手柄或改用线性插值；已回退')
                        if previous and previous.normalized().dot(q.normalized())<0:
                            raise ValueError('四元数亚帧仍存在符号跳变，请检查手柄；已回退')
                        if previous and calc.angle(previous,q)*8/(keytimes[i+1]-keytimes[i])>max(math.radians(30),expected*4):
                            raise ValueError('四元数亚帧角速度仍异常，请检查手柄或改用线性插值；已回退')
                        previous=q
        return len(changes)
    except Exception:
        for gi,(action,curves) in resolved.items():
            _restore(curves,snapshots[gi])
            action.update_tag()
        raise


class KeyframeAuditRow(bpy.types.PropertyGroup):
    chosen:bpy.props.BoolProperty(name='确认修复此候选',default=False,options={'SKIP_SAVE'})
    title:bpy.props.StringProperty()
    ready:bpy.props.BoolProperty()
    skipped:bpy.props.BoolProperty()


class KeyframeAuditState(bpy.types.PropertyGroup):
    rows:bpy.props.CollectionProperty(type=KeyframeAuditRow,options={'SKIP_SAVE'})
    index:bpy.props.IntProperty(default=0)
    show_skipped:bpy.props.BoolProperty(name='显示跳过项',default=False)
    summary:bpy.props.StringProperty(default='尚未检查')
    navigation_summary:bpy.props.StringProperty(options={'SKIP_SAVE'})


class ANIM_OT_keyframe_audit_visn(bpy.types.Operator):
    bl_idname='anim.keyframe_audit_visn'
    bl_label='检查动作连续性'
    bl_description='只读检查骨骼/物体Action通道：四元数变号、欧拉整周绕回、密集1–3键尖峰；不求值IK/约束、驱动或NLA混合姿态'
    scope:bpy.props.EnumProperty(items=[('SELECTED','Graph选中关键帧','仅当前Graph可编辑的选中控制点'),
        ('FILE','全文件Action','包括未使用的Action，报告帧号为Action帧')],default='FILE')
    max_gap:bpy.props.FloatProperty(name='密集键最大间隔（Action帧）',default=2,min=.01,max=10)
    sensitivity:bpy.props.FloatProperty(name='异常阈值倍数',default=6,min=3,max=20,
        description='相对局部正常速度MAD的倍数，越大越保守；最小速度阈值仍保留')

    def invoke(self,context,event):
        return context.window_manager.invoke_props_dialog(self,width=460)

    def execute(self,context):
        try:
            publish(context,scan(context,self.scope,self.max_gap,self.sensitivity))
        except (ValueError,RuntimeError) as error:
            self.report({'WARNING'},str(error))
            return {'CANCELLED'}
        self.report({'INFO'},context.window_manager.keyframe_audit_visn.summary)
        try:
            bpy.ops.wm.keyframe_audit_report_visn('INVOKE_DEFAULT')
        except (RuntimeError,AttributeError):
            pass  # core常驻；池塘模式或后台测试未注册别馆报告UI。
        return {'FINISHED'}


class ANIM_OT_keyframe_audit_fix_visn(bpy.types.Operator):
    bl_idname='anim.keyframe_audit_fix_visn'
    bl_label='确认修复勾选候选'
    bl_description='仅修复手动勾选的候选，保留帧号和数量；同一Action Slot的使用者会一起改变，支持Undo'
    bl_options={'UNDO'}
    allow_shared:bpy.props.BoolProperty(name='已确认共享Action的影响范围',default=False,
        description='只写报告所示Slot的曲线；同一Slot的对象及NLA引用会一起改变')
    interpolation:bpy.props.EnumProperty(name='修复键插值',items=[('KEEP','保留原插值','手柄随键值变换，保留Bezier/Linear类型'),
        ('LINEAR','修复键改为线性','只改被修复键的向后插值，选区外左锚点及其手柄保持原样')],default='KEEP')

    def invoke(self,context,event):
        report=last_report()
        state=context.window_manager.keyframe_audit_visn
        chosen=[i for i,row in enumerate(state.rows) if row.chosen and row.ready]
        if not report or not chosen:
            self.report({'WARNING'},'请先检查并勾选候选')
            return {'CANCELLED'}
        self._chosen=chosen
        self._report=report
        return context.window_manager.invoke_props_dialog(self,width=640)

    def draw(self,context):
        report=getattr(self,'_report',last_report())
        if report is None:return
        chosen=getattr(self,'_chosen',[i for i,r in enumerate(context.window_manager.keyframe_audit_visn.rows) if r.chosen])
        self.layout.label(text=f'确认 {len(chosen)} 项候选；短尖峰可能是刻意动作，请先复核')
        self.layout.prop(self,'interpolation')
        shown=set()
        shared=False
        for gi in sorted({report['items'][i]['group'] for i in chosen}):
            group=report['groups'][gi]
            key=(group['ref']['action_uid'],group['ref']['slot'])
            if key in shown:continue
            shown.add(key)
            shared=shared or group['users']>1
            self.layout.label(text=f'{group["ref"]["action"]} / {group["slot"]} · Action引用 {group["users"]}')
            if group['user_names']:
                self.layout.label(text='使用者：'+', '.join(group['user_names'])[:100])
        if shared:self.layout.prop(self,'allow_shared')

    def execute(self,context):
        report=getattr(self,'_report',last_report())
        if report is None:
            self.report({'WARNING'},'报告已失效，请重新检查')
            return {'CANCELLED'}
        chosen=getattr(self,'_chosen',[i for i,r in enumerate(context.window_manager.keyframe_audit_visn.rows) if r.chosen and r.ready])
        try:
            count=repair(report,chosen,self.interpolation,self.allow_shared)
        except (ValueError,RuntimeError) as error:
            self.report({'WARNING'},str(error))
            return {'CANCELLED'}
        clear_report()
        context.window_manager.keyframe_audit_visn.rows.clear()
        context.window_manager.keyframe_audit_visn.summary=f'已修复 {len(chosen)} 项 / {count} 个分量键；请重新检查'
        self.report({'INFO'},context.window_manager.keyframe_audit_visn.summary)
        return {'FINISHED'}


@persistent
def clear_report(_dummy=None):
    _cache.clear()


_classes=(KeyframeAuditRow,KeyframeAuditState,ANIM_OT_keyframe_audit_visn,ANIM_OT_keyframe_audit_fix_visn)


def register():
    from . import keyframe_audit_navigation
    for cls in _classes:bpy.utils.register_class(cls)
    bpy.types.WindowManager.keyframe_audit_visn=bpy.props.PointerProperty(type=KeyframeAuditState,options={'SKIP_SAVE'})
    bpy.app.handlers.load_post.append(clear_report)
    keyframe_audit_navigation.register()


def unregister():
    from . import keyframe_audit_navigation
    keyframe_audit_navigation.unregister()
    if clear_report in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(clear_report)
    clear_report()
    del bpy.types.WindowManager.keyframe_audit_visn
    for cls in reversed(_classes):bpy.utils.unregister_class(cls)
