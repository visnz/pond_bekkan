"""隔离后台：角色骨骼旋转/位移、分层Slot、选择域、只读扫描及事务修复。"""
import importlib
import json
import math
from pathlib import Path
import sys
from unittest.mock import patch

import addon_utils
import bpy
from mathutils import Euler,Quaternion

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
audit=importlib.import_module(ROOT.name+'.core.keyframe_audit')
OUT=ROOT/'temp'/('keyframe-audit-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
arm=bpy.data.armatures.new('Character')
rig=bpy.data.objects.new('Character',arm)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active=rig
for o in bpy.context.selected_objects:o.select_set(False)
rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
for name in ('QSign','QSpike','EulerWrap','EulerSpike','Translation','Healthy','Partial','Staggered','Zero','Missing'):
    bone=arm.edit_bones.new(name);bone.head=(0,0,0);bone.tail=(0,0,1)
bpy.ops.object.mode_set(mode='OBJECT')
action=bpy.data.actions.new('角色连续性测试')
rig.animation_data_create().action=action
slot=action.slots.new(id_type='OBJECT',name=rig.name)
rig.animation_data.action_slot=slot
layer=action.layers.new('角色动作')
strip=layer.strips.new(type='KEYFRAME')
bag=strip.channelbag(slot,ensure=True)


def curves(bone,prop,values,times=None,interpolation='LINEAR',target=bag):
    p=rig.pose.bones[bone]
    p.rotation_mode='XYZ' if prop=='rotation_euler' else 'QUATERNION'
    result=[]
    for ci,vs in enumerate(zip(*values)):
        fc=target.fcurves.new(p.path_from_id(prop),index=ci)
        for t,v in zip(times or range(1,len(values)+1),vs):
            k=fc.keyframe_points.insert(t,v,options={'FAST'});k.interpolation=interpolation
        fc.update();result.append(fc)
    return result


qsign=curves('QSign','rotation_quaternion',
    [tuple(Quaternion((0,0,1),math.radians(i*.3))*(-1.5 if 7<=i<=9 else 1.5)) for i in range(20)],interpolation='BEZIER')
qspike=curves('QSpike','rotation_quaternion',
    [tuple(Quaternion((0,1,0),math.radians(90 if i==10 else i*.1))) for i in range(21)])
ewrap=curves('EulerWrap','rotation_euler',
    [(0,0,math.radians(-i if i<8 else 360-i)) for i in range(20)],interpolation='BEZIER')
espike=curves('EulerSpike','rotation_euler',
    [(0,math.radians(90 if i in (10,11) else 0),0) for i in range(24)])
rig.pose.bones['EulerSpike'].rotation_mode='ZYX'
trans=curves('Translation','location',[(float(2 if 10<=i<=12 else i*.001),0,0) for i in range(26)])
healthy=curves('Healthy','rotation_quaternion',
    [tuple(Quaternion((1,0,0),math.radians(0 if i<8 else 90))) for i in range(20)])
stagger=curves('Staggered','rotation_quaternion',[(1,0,0,0)]*10)
stagger[-1].keyframe_points[-1].co.x+=.1
partial=curves('Partial','rotation_quaternion',[(1,0,0,0)]*6+[(-1,0,0,0)]*10)
partial[-1].lock=True
zero=curves('Zero','rotation_quaternion',[(0,0,0,0)]+[(1,0,0,0)]*10)
missing=curves('Missing','rotation_quaternion',[(1,0,0,0)]*11)
bag.fcurves.remove(missing[-1])
# 多Slot同一路径不能互相凑齐；另一Slot有残留全选。
slot2=action.slots.new(id_type='OBJECT',name='Unused Slot')
bag2=strip.channelbag(slot2,ensure=True)
foreign=curves('QSign','rotation_quaternion',[(1,0,0,0)]*6+[(-1,0,0,0)]*14,target=bag2)
for f in foreign:
    for k in f.keyframe_points:k.select_control_point=True


def identify(report,kind,bone):
    return [i for i,it in enumerate(report['items']) if it['kind']==kind and
            bone in report['groups'][it['group']]['ref']['path'] and
            report['groups'][it['group']]['ref']['slot']==slot.handle]


def before():
    return repr([(a.session_uid,audit._snapshot(list(b.fcurves))) for a,_l,_s,b in audit.bags()])


snap=before(); frame=bpy.context.scene.frame_current
report=audit.scan(bpy.context)
assert before()==snap and bpy.context.scene.frame_current==frame
for kind,bone in (('SIGN','QSign'),('ROTATION','QSpike'),('WRAP','EulerWrap'),('ROTATION','EulerSpike'),('SCALAR','Translation')):
    assert identify(report,kind,bone),(kind,bone,report['items'])
assert not identify(report,'ROTATION','Healthy')
assert identify(report,'SKIP','Staggered') and identify(report,'SKIP','Partial')
assert identify(report,'SKIP','Zero') and identify(report,'SKIP','Missing')
assert len(identify(report,'SIGN','QSign'))==1
print('PASS_READ_ONLY_CHARACTER_CANDIDATES_ACTION_SLOT_ISOLATION')

# SIGN保持原始长度和姿态，Euler整段平移后保留逐帧朝向与相对差值。
oldq=[Quaternion([f.keyframe_points[i].co.y for f in qsign]) for i in range(20)]
olde=[ewrap[2].keyframe_points[i].co.y for i in range(20)]
chosen=identify(report,'SIGN','QSign')+identify(report,'WRAP','EulerWrap')
audit.repair(report,chosen)
newq=[Quaternion([f.keyframe_points[i].co.y for f in qsign]) for i in range(20)]
assert all(abs(a.magnitude-b.magnitude)<1e-6 and audit.calc.angle(a,b)<.001 for a,b in zip(oldq,newq))
assert all(a.normalized().dot(b.normalized())>0 for a,b in zip(newq,newq[1:]))
for i,k in enumerate(ewrap[2].keyframe_points):
    assert abs((k.co.y-olde[i])/(2*math.pi)-round((k.co.y-olde[i])/(2*math.pi)))<1e-6
assert abs(ewrap[2].keyframe_points[-1].co.y-math.radians(-19))<1e-5
assert not identify(audit.scan(bpy.context),'SIGN','QSign')
assert not identify(audit.scan(bpy.context),'WRAP','EulerWrap')
for i in range(4,48):
    t=i/4
    assert Quaternion([f.evaluate(t) for f in qsign]).magnitude>.95
print('PASS_QUATERNION_POSES_SUBFRAMES_EULER_TAIL_SHIFT')

# 真正尖峰使用姿态SLERP，不分别拟合四元数分量；标量按实际帧距预测。
report=audit.scan(bpy.context)
chosen=identify(report,'ROTATION','QSpike')+identify(report,'ROTATION','EulerSpike')+identify(report,'SCALAR','Translation')
assert len(chosen)==3,chosen
audit.repair(report,chosen)
assert audit.calc.angle(Quaternion([f.evaluate(11) for f in qspike]),Quaternion((0,1,0),math.radians(1)))<.001
assert abs(espike[1].evaluate(11))<1e-5
assert abs(trans[0].evaluate(12)-.011)<1e-5
assert len(trans[0].keyframe_points)==26
print('PASS_ROTATION_SLERP_SCALAR_INTERPOLATION')

# 选区从Graph上下文取得，其他Slot和隐藏曲线的残留选择不能混入。
area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
area.type='GRAPH_EDITOR'
area.spaces.active.dopesheet.show_only_selected=False
for bone in rig.pose.bones:bone.select=True
action.update_tag()
bpy.context.view_layer.update()
bpy.context.scene.frame_set(bpy.context.scene.frame_current)
for f in bag.fcurves:
    f.select=True
    for k in f.keyframe_points:k.select_control_point=False
for f in partial:
    f.lock=False
    for k in f.keyframe_points:k.select_control_point=6<=k.co.x<=10
with bpy.context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
    print('GRAPH_CONTEXT',len(bpy.context.selected_editable_fcurves or ()),len(bpy.context.visible_fcurves or ()),bpy.context.active_object.name)
    selected=audit.scan(bpy.context,'SELECTED')
    ids=identify(selected,'SIGN','Partial')
    assert ids and not selected['items'][ids[0]]['ready']
    assert not any(g['ref']['slot']==slot2.handle for g in selected['groups'])
    for f in partial:
        for k in f.keyframe_points:k.select_control_point=k.co.x>=7
    selected=audit.scan(bpy.context,'SELECTED')
    ids=identify(selected,'SIGN','Partial')
    assert len(ids)==1 and selected['items'][ids[0]]['ready']
    partial[0].hide=True
    hidden=audit.scan(bpy.context,'SELECTED')
    assert not hidden['items'][identify(hidden,'SIGN','Partial')[0]]['ready']
    partial[0].hide=False
    # 修改报告后任意锚点或手柄会使快照失效。
    partial[0].keyframe_points[0].handle_left.y+=.2
    try:
        audit.repair(selected,ids)
        raise AssertionError('Expected stale report refusal')
    except ValueError as error:assert '重新检查' in str(error)
print('PASS_GRAPH_SELECTION_PARTIAL_QUATERNION_STALE_REPORT')

# 共享Action需明确确认，事务失败不能遗留前半部分修复。
other=bpy.data.objects.new('Shared User',None)
bpy.context.scene.collection.objects.link(other)
other.animation_data_create().action=action
other.animation_data.action_slot=slot
report=audit.scan(bpy.context)
ids=identify(report,'SIGN','Partial')
snap=before()
try:
    audit.repair(report,ids)
    raise AssertionError('Expected shared Action refusal')
except ValueError as error:assert '共享' in str(error)
assert before()==snap
original=audit._restore
calls=[]
def failure(curves,snapshot):
    original(curves,snapshot);calls.append(1)
    if len(calls)==1:raise ValueError('Injected failure')
with patch.object(audit,'_restore',side_effect=failure):
    try:
        audit.repair(report,ids,allow_shared=True)
        raise AssertionError('Expected rollback')
    except ValueError as error:assert 'Injected' in str(error)
assert before()==snap
print('PASS_SHARED_SCOPE_AND_FAILURE_ROLLBACK')

# 常数阶梯、稀疏、Modifier、零长度都只报告；支持非均匀实际帧距。
for f in healthy:f.keyframe_points[1].interpolation='CONSTANT'
ewrap[0].modifiers.new('NOISE')
for f in qspike:
    for k in f.keyframe_points:k.co.x*=10
for f in stagger:f.keyframe_points[0].co.y=0
report=audit.scan(bpy.context)
assert identify(report,'SKIP','Healthy') and identify(report,'SKIP','EulerWrap') and identify(report,'SKIP','QSpike')
t=[0,.5,1,1.5,2,2.5,3,4,5,6,7,8]
v=[x*.001+(2 if x==3 else 0) for x in t]
assert audit.calc.spikes(t,v)[0]['predicted']==[.003]
print('PASS_DENSE_GATES_CONSTANT_MODIFIER_SPARSE_NONUNIFORM_TIME')
prefs=bpy.context.preferences.addons[ROOT.name].preferences
prefs.mode='POND'
importlib.import_module(ROOT.name).ui.apply_mode('POND')
assert hasattr(bpy.types.WindowManager,'keyframe_audit_visn')
assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_keyframe_audit_graph') is None
prefs.mode='BEKKAN'
importlib.import_module(ROOT.name).ui.apply_mode('BEKKAN')
assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_keyframe_audit_graph') is not None
print('PASS_CORE_RESIDENT_UI_MODE_SWITCH')
audit.publish(bpy.context,report)
action_name=action.name
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'character_audit.blend'))
bpy.ops.wm.open_mainfile(filepath=str(OUT/'character_audit.blend'))
assert audit.last_report() is None
loaded=bpy.data.actions[action_name].layers[0].strips[0].channelbags[0]
assert next(f for f in loaded.fcurves if f.data_path.endswith('rotation_euler') and 'EulerWrap' in f.data_path and f.array_index==2).keyframe_points[-1].co.y<0
print('PASS_SAVE_REOPEN_AND_REPORT_INVALIDATION')

(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string,'groups':len(report['groups'])}),encoding='utf-8')
print('PASS_KEYFRAME_AUDIT',bpy.app.version_string)
