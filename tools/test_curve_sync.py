"""Blender 隔离回归：按 Action Slot 同步，求值、失败回退与保存重开。"""
import importlib
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import addon_utils
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
assert addon_utils.enable(ROOT.name, default_set=True)
sync = importlib.import_module(ROOT.name + '.core.curve_sync')
speed = importlib.import_module(ROOT.name + '.core.fcurve_speed')


def owner(name, action=None, slot=None):
    obj = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(obj)
    if action is None:
        action = bpy.data.actions.new(name)
        action.layers.new('Base').strips.new(type='KEYFRAME')
    if slot is None:
        slot = action.slots.new(id_type='OBJECT', name=name)
    ad = obj.animation_data_create()
    ad.action, ad.action_slot = action, slot
    return obj, action, slot


def curve(binding, path, index, keys):
    obj, action, slot = binding
    fc = action.layers[0].strips[0].channelbag(slot, ensure=True).fcurves.new(path, index=index)
    for frame, value in keys:
        key = fc.keyframe_points.insert(frame, value)
        key.interpolation = 'BEZIER'
        key.handle_left_type = key.handle_right_type = 'AUTO_CLAMPED'
    fc.update()
    return sync.CurveRef(obj, action, slot.handle, 0, 0, path, index), fc


def resolved(obj, path, index):
    ad = obj.animation_data
    ref = sync.CurveRef(obj, ad.action, ad.action_slot_handle, 0, 0, path, index)
    return ref, sync._bound_curve(ad.action, ref)


mother, source = curve(owner('Dolly'), 'location', 2, [(540, 0.0), (560, 0.24), (568, 0.48)])
pan_binding = owner('Framing')
pan, pan_curve = curve(pan_binding, 'location', 1, [(540, .211), (550, .15), (565, .04), (568, 0)])
unselected, _, _ = owner('Unselected', *pan_binding[1:])
roll, roll_curve = curve(owner('Roll'), 'rotation_euler', 2, [(540, math.radians(7.5)), (568, 0)])
# 同一 Action 里的另外一个 Slot，即使路径和下标一样也不能被误写。
outside, outside_curve = curve(owner('Other Slot', pan_binding[1]), 'location', 1, [(540, 4), (568, 1)])
bad, _ = curve(owner('Bad Range'), 'location', 1, [(540, 1), (567, 0)])
before = {fc: sync._read_keys(fc) for fc in (source, pan_curve, roll_curve, outside_curve)}
actions = set(bpy.data.actions)


def refuse(targets, message):
    try:
        sync.synchronize_curves(mother, targets)
    except ValueError as error:
        assert message in str(error), str(error)
    else:
        raise AssertionError('应拒绝同步')
    assert set(bpy.data.actions) == actions
    assert all(sync._read_keys(fc) == keys for fc, keys in before.items())


refuse([pan, bad], 'Bad Range · Y 位置')
roll_curve.lock = True
refuse([pan, roll], 'Roll · Z 欧拉旋转')
roll_curve.lock = False
foreign = sync.CurveRef(roll.owner, pan.action, pan.slot, 0, 0, pan.path, pan.index)
refuse([pan, foreign], '当前 Action 或 Slot 已改变')
track = roll.owner.animation_data.nla_tracks.new()
strip = track.strips.new('Stashed Roll', start=1, action=roll.action)
refuse([pan, roll], 'NLA')
track.mute = True

# 第一条可以原地写入，第二条走隔离复制。模拟写入后验证失败，检查两边都恢复。
verify = sync._verify


def fail_pan(fc, keys, samples):
    if fc.data_path == 'location':
        raise ValueError('injected verification failure')
    verify(fc, keys, samples)


with patch.object(sync, '_verify', side_effect=fail_pan):
    refuse([roll, pan], 'injected verification failure')

state = bpy.context.scene.curve_sync_visn
state.store_mother(pan)
assert sync.synchronize_curves(mother, [pan, roll]) == 2
assert unselected.animation_data.action == pan.action and strip.action == roll.action
assert all(sync._read_keys(fc) == keys for fc, keys in before.items())
assert state.active_mother.action == pan.owner.animation_data.action != pan.action
assert roll.owner.animation_data.action != roll.action
assert outside.owner.animation_data.action_slot_handle == outside.slot
state.store_mother(mother)


def check_shape(source, target, endpoints):
    for ref, fc in (source, target):
        assert [key.co.x for key in fc.keyframe_points] == [540, 560, 568]
    source, target = source[1], target[1]
    s0, s1 = source.keyframe_points[0].co.y, source.keyframe_points[-1].co.y
    t0, t1 = target.keyframe_points[0].co.y, target.keyframe_points[-1].co.y
    assert math.isclose(t0, endpoints[0], abs_tol=1e-7) and math.isclose(t1, endpoints[1], abs_tol=1e-7)
    for a, b in zip(source.keyframe_points, target.keyframe_points):
        assert b.interpolation == 'BEZIER' and b.handle_left_type == b.handle_right_type == 'FREE'
        for field in ('co', 'handle_left', 'handle_right'):
            a_xy, b_xy = getattr(a, field), getattr(b, field)
            assert a_xy.x == b_xy.x
            assert math.isclose((a_xy.y - s0) / (s1 - s0), (b_xy.y - t0) / (t1 - t0), abs_tol=2e-6)
    progress = lambda fc, t, start, end: (fc.evaluate(t) - start) / (end - start)
    for i in range(113):
        t = 540 + i * .25
        assert math.isclose(progress(source, t, s0, s1), progress(target, t, t0, t1), abs_tol=2e-6)
    frames, velocity, accel = speed.sample_motion(source, 540, 568, .1, with_accel=True)
    child_frames, child_velocity, child_accel = speed.sample_motion(target, 540, 568, .1, with_accel=True)
    np.testing.assert_array_equal(frames, child_frames)
    np.testing.assert_allclose(velocity / (s1 - s0), child_velocity / (t1 - t0), atol=2e-5)
    np.testing.assert_allclose(accel / (s1 - s0), child_accel / (t1 - t0), atol=2e-5)


check_shape((mother, source), resolved(pan.owner, pan.path, pan.index), (.211, 0))
check_shape((mother, source), resolved(roll.owner, roll.path, roll.index), (math.radians(7.5), 0))
for frame in (541.25, 550.5, 560.75, 567.25):
    bpy.context.scene.frame_set(int(frame), subframe=frame % 1)
    graph = bpy.context.evaluated_depsgraph_get()
    assert math.isclose(pan.owner.evaluated_get(graph).location.y,
                        resolved(pan.owner, pan.path, pan.index)[1].evaluate(frame), abs_tol=1e-6)
    assert math.isclose(roll.owner.evaluated_get(graph).rotation_euler.z,
                        resolved(roll.owner, roll.path, roll.index)[1].evaluate(frame), abs_tol=1e-6)
    assert math.isclose(unselected.evaluated_get(graph).location.y, pan_curve.evaluate(frame), abs_tol=1e-6)
source.keyframe_points[1].co.y += .08
source.update()
actions = set(bpy.data.actions)
assert sync.synchronize_curves(state.active_mother, [
    resolved(pan.owner, pan.path, pan.index)[0], resolved(roll.owner, roll.path, roll.index)[0],
]) == 2
assert set(bpy.data.actions) == actions, '重复同步独占 Action 不应生成副本'
check_shape((mother, source), resolved(pan.owner, pan.path, pan.index), (.211, 0))

scratch = ROOT / 'temp'
scratch.mkdir(exist_ok=True)
with TemporaryDirectory(dir=scratch) as directory:
    blend = Path(directory) / 'curve-sync.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    state = bpy.context.scene.curve_sync_visn
    assert state.active_mother.owner.name == 'Dolly'
    assert set(state.keys()) == {'mother'}

# 每次只同步 Graph Editor 当下所选的多条子线。
mother, source = resolved(bpy.data.objects['Dolly'], 'location', 2)
pan, pan_curve = resolved(bpy.data.objects['Framing'], 'location', 1)
roll, roll_curve = resolved(bpy.data.objects['Roll'], 'rotation_euler', 2)
bad, bad_curve = resolved(bpy.data.objects['Bad Range'], 'location', 1)
lift_binding = owner('Lift')
lift, lift_original = curve(lift_binding, 'location', 0, [(540, -.2), (568, 0)])
lift_other, _, _ = owner('Other Lift', *lift_binding[1:])
lift_before = sync._read_keys(lift_original)
window = bpy.context.window
area = next(area for area in window.screen.areas if area.type == 'VIEW_3D')
area.type = 'GRAPH_EDITOR'
area.spaces.active.dopesheet.show_only_selected = False
for obj in window.view_layer.objects:
    obj.select_set(obj in {mother.owner, pan.owner, roll.owner, lift.owner, bad.owner})
region = next(region for region in area.regions if region.type == 'WINDOW')
with bpy.context.temp_override(window=window, area=area, region=region):
    for selected_curve in bpy.context.selected_visible_fcurves:
        selected_curve.select = False
    roll_curve.select = lift_original.select = bad_curve.select = True
    roll_before = sync._read_keys(roll_curve)
    pan_before = sync._read_keys(pan_curve)
    assert bpy.ops.anim.curve_sync_visn(operation='SYNC') == {'CANCELLED'}
    assert sync._read_keys(roll_curve) == roll_before
    assert lift.owner.animation_data.action == lift.action and sync._read_keys(lift_original) == lift_before
    bad_curve.select = False
    assert bpy.ops.anim.curve_sync_visn(operation='SYNC') == {'FINISHED'}
    lift_ref, lift_curve = resolved(lift.owner, lift.path, lift.index)
    check_shape((mother, source), (roll, roll_curve), (math.radians(7.5), 0))
    check_shape((mother, source), (lift_ref, lift_curve), (-.2, 0))
    assert not lift_original.select, '隔离 Action 后，旧通道不应保留这次选中'
    assert bpy.ops.anim.curve_sync_visn(operation='SYNC') == {'FINISHED'}
    assert lift_other.animation_data.action == lift.action and sync._read_keys(lift_original) == lift_before
    assert sync._read_keys(pan_curve) == pan_before

    synced = {fc: sync._read_keys(fc) for fc in (roll_curve, lift_curve)}
    roll_curve.select = lift_curve.select = False
    source.keyframe_points[1].co.y -= .12
    source.update()
    assert bpy.ops.anim.curve_sync_visn(operation='SYNC') == {'CANCELLED'}
    source.select = True
    assert bpy.ops.anim.curve_sync_visn(operation='SYNC') == {'CANCELLED'}
    pan_curve.select = True
    assert bpy.ops.anim.curve_sync_visn(operation='SYNC') == {'FINISHED'}
    check_shape((mother, source), (pan, pan_curve), (.211, 0))
    assert all(sync._read_keys(fc) == keys for fc, keys in synced.items())

    source.select = False
    assert bpy.ops.anim.curve_sync_visn(operation='MOTHER') == {'FINISHED'}
    assert state.active_mother == pan and set(state.keys()) == {'mother'}

print('PASS_CURVE_SYNC', bpy.app.version_string, 'normalized values, derivatives, slots, isolation, rollback, save/reopen and selection-only sync')
