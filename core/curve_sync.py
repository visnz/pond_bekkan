"""按母线的原始 Action 帧和贝塞尔形状同步标量 F-Curve。"""
from collections import Counter
from dataclasses import dataclass
import math
import struct

import bpy


@dataclass(frozen=True)
class CurveRef:
    """一个对象当前绑定的 Action、Slot 及 channelbag 内的曲线身份。"""

    owner: bpy.types.Object
    action: bpy.types.Action
    slot: int
    layer: int
    strip: int
    path: str
    index: int


_REF_FIELDS = tuple(CurveRef.__dataclass_fields__)
_TRANSFORM_NAMES = {'location': '位置', 'rotation_euler': '欧拉旋转', 'scale': '缩放',
                    'delta_location': '增量位置', 'delta_rotation_euler': '增量旋转',
                    'delta_scale': '增量缩放'}
_KEY_SETTINGS = ('type', 'interpolation', 'easing', 'back', 'amplitude', 'period',
                 'select_control_point', 'select_left_handle', 'select_right_handle')
_FLOAT = struct.Struct('=f')
_OPERATIONS = (
    ('MOTHER', '设为母线', '使用选中的一条通道，建立或切换到它的同步组'),
    ('RECORD', '记录子线', '用当前选中的通道替换本组子线'),
    ('SYNC', '同步子线', '将选中的通道追加为子线，再用当前母线同步本组全部子线'),
    ('REMOVE', '移除同步组', '移除当前母线和子线的记录'),
)


def channel_label(path, index):
    prefix, _, name = path.rpartition('.')
    if name in _TRANSFORM_NAMES and 0 <= index < 3:
        label = f'{"XYZ"[index]} {_TRANSFORM_NAMES[name]}'
        return f'{prefix} · {label}' if prefix else label
    return f'{path}[{index}]'


def _label(ref):
    return f'{ref.owner.name if ref.owner else "已删除对象"} · {channel_label(ref.path, ref.index)}'


def _bound_curve(action, ref, slot=None):
    if ref.layer < 0 or ref.strip < 0 or ref.index < 0:
        raise ValueError('原 Action 通道定位无效')
    if slot is None:
        slot = next((slot for slot in action.slots if slot.handle == ref.slot), None)
    try:
        strip = action.layers[ref.layer].strips[ref.strip]
        bag = strip.channelbag(slot) if slot is not None and strip.type == 'KEYFRAME' else None
    except IndexError:
        bag = None
    curve = bag.fcurves.find(ref.path, index=ref.index) if bag is not None else None
    if curve is None:
        raise ValueError('找不到原 Action 层、Slot 或通道，请重新记录')
    return curve


def _resolve(ref, *, writing):
    owner, action = ref.owner, ref.action
    ad = owner.animation_data if owner else None
    if action is None or ad is None or ad.action != action or ad.action_slot_handle != ref.slot:
        raise ValueError('当前 Action 或 Slot 已改变，请重新记录')
    if ad.use_tweak_mode:
        raise ValueError('请退出 NLA 调整模式')
    if ad.use_nla:
        solo = any(track.is_solo for track in ad.nla_tracks)
        if any(not track.mute and (track.is_solo or not solo)
               and any(not strip.mute for strip in track.strips) for track in ad.nla_tracks):
            raise ValueError('通道有启用的 NLA 条带，请使用当前 Action 直接驱动的曲线')
        if ad.action_blend_type != 'REPLACE' or ad.action_influence != 1.0:
            raise ValueError('当前 Action 需要使用完整影响的替换模式')
    curve = _bound_curve(action, ref, ad.action_slot)
    if writing and (not owner.is_editable or not action.is_editable
                    or owner.library or action.library or owner.override_library or action.override_library):
        raise ValueError('对象或 Action 是链接、覆盖或只读数据')
    if writing and (curve.lock or (curve.group and curve.group.lock)):
        raise ValueError('曲线或所在通道组已锁定')
    if not curve.is_valid or curve.mute or (curve.group and curve.group.mute):
        raise ValueError('曲线无效或已静音')
    if curve.modifiers or curve.sampled_points or any(
            fc.data_path == ref.path and fc.array_index == ref.index for fc in ad.drivers):
        raise ValueError('只支持直接驱动的关键帧曲线，请检查曲线修改器、驱动或采样点')
    if ref.path.endswith(('rotation_quaternion', 'rotation_axis_angle')):
        raise ValueError('请使用欧拉角或其他独立的标量分量')
    try:
        value = owner.path_resolve(ref.path)
        if isinstance(value, float):
            if ref.index != 0:
                raise IndexError
        else:
            value = value[ref.index]
    except (ValueError, AttributeError, TypeError, IndexError, KeyError):
        raise ValueError('无法解析对象上的标量通道') from None
    if not isinstance(value, float):
        raise ValueError('只支持浮点标量通道')
    return curve


def _read_keys(curve):
    return [(tuple(key.co), tuple(key.handle_left), tuple(key.handle_right),
             key.handle_left_type, key.handle_right_type,
             tuple(getattr(key, attr) for attr in _KEY_SETTINGS)) for key in curve.keyframe_points]


def _validated_keys(ref, *, writing):
    try:
        curve = _resolve(ref, writing=writing)
        keys = _read_keys(curve)
        if len(keys) < 2 or any(a[0][0] >= b[0][0] for a, b in zip(keys, keys[1:])):
            raise ValueError('至少需要两个按帧递增的关键帧')
        if any(key[5][1] != 'BEZIER' for key in keys[:-1]):
            raise ValueError('首尾之间需要使用贝塞尔插值')
        if not all(math.isfinite(value) for key in keys for xy in key[:3] for value in xy):
            raise ValueError('关键帧或手柄存在无效数值')
        if keys[0][0][1] == keys[-1][0][1]:
            raise ValueError('首尾值相同，无法映射运动幅度')
        return curve, keys
    except ValueError as error:
        raise ValueError(f'{_label(ref)}：{error}') from None


def _map_keys(source, target):
    s_first, s_last = source[0][0][1], source[-1][0][1]
    t_first, t_last = target[0][0][1], target[-1][0][1]
    scale = (t_last - t_first) / (s_last - s_first)
    by_frame = {key[0][0]: key[5] for key in target}

    def mapped(point):
        x, y = point
        result = _FLOAT.unpack(_FLOAT.pack(t_first + (y - s_first) * scale))[0]
        if not math.isfinite(result):
            raise ValueError('映射后的值超出 Blender 数值范围')
        return x, result

    keys = []
    for co, left, right, _, _, settings in source:
        # 现有同帧的键保留标记和选中，新键沿用母线键类型。
        meta = by_frame.get(co[0], (*settings[:6], False, False, False))
        keys.append((mapped(co), mapped(left), mapped(right), 'FREE', 'FREE',
                     (meta[0], 'BEZIER', *meta[2:])))
    for index, value in [(0, t_first), (-1, t_last)]:
        co, *rest = keys[index]
        keys[index] = ((co[0], value), *rest)
    return keys


def _plan_sync(mother, children):
    source_curve, source = _validated_keys(mother, writing=False)
    start, end = source[0][0][0], source[-1][0][0]
    edits, errors = {}, []
    for ref in dict.fromkeys(children):
        if ref == mother:
            continue
        try:
            curve, before = _validated_keys(ref, writing=True)
        except ValueError as error:
            errors.append(str(error))
            continue
        first, last = before[0][0][0], before[-1][0][0]
        try:
            if (first, last) != (start, end):
                raise ValueError(f'首尾帧 {first:g}–{last:g} 与母线 {start:g}–{end:g} 不同')
            edits[ref] = (curve, before, _map_keys(source, before))
        except (ValueError, OverflowError) as error:
            errors.append(f'{_label(ref)}：{error}')
    if errors:
        raise ValueError('\n'.join(errors))
    if not edits:
        raise ValueError('请选择或记录至少一条子线')
    return source_curve, source, edits


def _write_keys(curve, keys):
    points = curve.keyframe_points
    points.clear()
    points.add(len(keys))
    for key, (co, left, right, left_type, right_type, settings) in zip(points, keys):
        key.co = co
        key.handle_left_type, key.handle_right_type = left_type, right_type
        key.handle_left, key.handle_right = left, right
        for attr, value in zip(_KEY_SETTINGS, settings):
            setattr(key, attr, value)
    curve.update()


def _restore_keys(curve, keys):
    _write_keys(curve, keys)
    # update() 会重算手柄，回退时以进入操作前的坐标为准。
    for key, (_, left, right, _, _, _) in zip(curve.keyframe_points, keys):
        key.handle_left, key.handle_right = left, right


def _verify(curve, keys, samples):
    if [key[:5] for key in _read_keys(curve)] != [key[:5] for key in keys]:
        raise ValueError('写入后关键帧或贝塞尔手柄发生变化')
    start = keys[0][0][1]
    span = keys[-1][0][1] - start
    for frame, progress in samples:
        actual = (curve.evaluate(frame) - start) / span
        if not math.isclose(actual, progress, rel_tol=3e-5, abs_tol=3e-5):
            raise ValueError(f'在 {frame:g} 帧求值与母线不一致')


def _saved_refs():
    for scene in bpy.data.scenes:
        state = getattr(scene, 'curve_sync_visn', None)
        if state is not None:
            for group in state.groups:
                yield group.mother
                yield from group.children


def synchronize_curves(mother, children):
    """独立调用入口。输入 CurveRef，整批验证和写入，失败时回退，返回同步条数。"""
    source_curve, source, edits = _plan_sync(mother, children)
    start, end = source[0][0][1], source[-1][0][1]
    frames = [left[0][0] + (right[0][0] - left[0][0]) * fraction
              for left, right in zip(source, source[1:]) for fraction in (0.25, 0.5, 0.75)]
    samples = [(frame, (source_curve.evaluate(frame) - start) / (end - start)) for frame in frames]
    refs = list(_saved_refs())
    # 工具自己的持久引用也计入 ID.users，但不会求值或共享动画。
    saved_users = Counter(item.action for item in refs if item.action is not None)
    copies, rebound, changed, updated_refs = {}, [], [], []
    label = _label(mother)
    try:
        for ref, (curve, before, keys) in edits.items():
            label = _label(ref)
            action = ref.action
            users = action.users - int(action.use_fake_user) - saved_users[action]
            binding = (ref.owner, action)
            if users > 1:
                # 每个目标对象复制一次完整 Action，保留其他通道及 Slot 句柄。
                if binding not in copies:
                    copies[binding] = action.copy()
                    copies[binding].use_fake_user = False
                action = copies[binding]
                curve = _bound_curve(action, ref)
            else:
                changed.append((curve, before, action))
            _write_keys(curve, keys)
            _verify(curve, keys, samples)
            action.update_tag()

        for (owner, action), copied in copies.items():
            label = owner.name
            ad = owner.animation_data
            old_slot = ad.action_slot
            slot = next(slot for slot in copied.slots if slot.handle == old_slot.handle)
            rebound.append((ad, action, old_slot))
            ad.action = copied
            ad.action_slot = slot
            if ad.action != copied or ad.action_slot != slot:
                raise ValueError(f'{owner.name} 无法绑定隔离后的 Action Slot')

        for item in refs:
            new_action = copies.get((item.owner, item.action))
            if new_action is not None:
                updated_refs.append((item, item.action))
                item.action = new_action
    except Exception as error:
        for item, action in reversed(updated_refs):
            item.action = action
        for ad, action, slot in reversed(rebound):
            ad.action, ad.action_slot = action, slot
        for curve, before, action in reversed(changed):
            _restore_keys(curve, before)
            action.update_tag()
        for copied in copies.values():
            bpy.data.actions.remove(copied)
        raise ValueError(f'{label}：同步已回退（{error}）') from error
    return len(edits)


def _selected_refs(context, *, mother=False, allow_empty=False):
    area = context.area
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    if region is None:
        raise ValueError('请在曲线编辑器中选择通道')
    with context.temp_override(region=region):
        curves = tuple(dict.fromkeys(context.selected_visible_fcurves or ()))
    if (mother and len(curves) != 1) or (not curves and not allow_empty):
        raise ValueError('请选择一条母线' if mother else '请选择要同步的子线')

    view_layer = context.view_layer
    sheet = area.spaces.active.dopesheet
    refs, errors = [], []
    for curve in curves:
        action = curve.id_data
        found = None
        if isinstance(action, bpy.types.Action):
            for li, layer in enumerate(action.layers):
                for si, strip in enumerate(layer.strips):
                    for bag in getattr(strip, 'channelbags', ()):
                        if bag.fcurves.find(curve.data_path, index=curve.array_index) == curve:
                            found = (li, si, bag.slot)
                            break
                    if found:
                        break
                if found:
                    break
        label = channel_label(curve.data_path, curve.array_index)
        if not found:
            errors.append(f'{action.name} · {label}：无法定位分层 Action Slot')
            continue
        li, si, slot = found
        owners = [obj for obj in slot.users() if isinstance(obj, bpy.types.Object)
                  and view_layer.objects.get(obj.name) == obj]
        if sheet.show_only_slot_of_active_object:
            owners = [obj for obj in owners if obj == view_layer.objects.active]
        elif sheet.show_only_selected or len(owners) > 1:
            owners = [obj for obj in owners if obj.select_get(view_layer=view_layer)]
        if not owners or (mother and len(owners) != 1):
            errors.append(f'{action.name} · {label}：请明确选择使用此 Slot 的对象')
            continue
        refs.extend(CurveRef(obj, action, slot.handle, li, si, curve.data_path, curve.array_index)
                    for obj in owners)
    if errors:
        raise ValueError('\n'.join(errors))
    return refs


def _current_binding(ref):
    ad = ref.owner.animation_data
    return CurveRef(ref.owner, ad.action, ad.action_slot_handle,
                    ref.layer, ref.strip, ref.path, ref.index)


class CurveSyncRef(bpy.types.PropertyGroup):
    owner: bpy.props.PointerProperty(type=bpy.types.Object)
    action: bpy.props.PointerProperty(type=bpy.types.Action)
    slot: bpy.props.IntProperty()
    layer: bpy.props.IntProperty()
    strip: bpy.props.IntProperty()
    path: bpy.props.StringProperty()
    index: bpy.props.IntProperty()

    def read(self):
        return CurveRef(*(getattr(self, field) for field in _REF_FIELDS))

    def write(self, ref):
        for field in _REF_FIELDS:
            setattr(self, field, getattr(ref, field))


class CurveSyncGroup(bpy.types.PropertyGroup):
    mother: bpy.props.PointerProperty(type=CurveSyncRef)
    children: bpy.props.CollectionProperty(type=CurveSyncRef)


class CurveSyncState(bpy.types.PropertyGroup):
    groups: bpy.props.CollectionProperty(type=CurveSyncGroup)
    index: bpy.props.IntProperty(default=0)

    @property
    def current(self):
        return self.groups[self.index] if 0 <= self.index < len(self.groups) else None


class ANIM_OT_curve_sync_visn(bpy.types.Operator):
    bl_idname = 'anim.curve_sync_visn'
    bl_label = '母线同步子线'
    bl_options = {'UNDO', 'INTERNAL'}

    operation: bpy.props.EnumProperty(items=_OPERATIONS, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return (context.scene and context.scene.is_editable and context.area
                and context.area.type == 'GRAPH_EDITOR' and context.space_data.mode == 'FCURVES')

    @classmethod
    def description(cls, context, properties):
        return next(text for identifier, _, text in _OPERATIONS if identifier == properties.operation)

    def execute(self, context):
        state = context.scene.curve_sync_visn
        try:
            if self.operation == 'MOTHER':
                self._set_mother(context, state)
            else:
                self._operate_group(context, state)
        except (ValueError, RuntimeError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        context.area.tag_redraw()
        return {'FINISHED'}

    def _set_mother(self, context, state):
        ref, = _selected_refs(context, mother=True)
        _validated_keys(ref, writing=False)
        for index, group in enumerate(state.groups):
            existing = group.mother.read()
            if existing == ref:
                state.index = index
                return
            if (existing.owner, existing.path, existing.index) == (ref.owner, ref.path, ref.index):
                ad = existing.owner.animation_data
                if existing.action != ad.action or existing.slot != ad.action_slot_handle:
                    group.mother.write(ref)
                    state.index = index
                    return
        group = state.groups.add()
        group.mother.write(ref)
        state.index = len(state.groups) - 1

    def _operate_group(self, context, state):
        group = state.current
        if group is None:
            raise ValueError('请先设为母线')
        if self.operation == 'REMOVE':
            state.groups.remove(state.index)
            state.index = max(0, min(state.index, len(state.groups) - 1))
            return
        mother = group.mother.read()
        replace = self.operation == 'RECORD'
        saved = {} if replace else dict.fromkeys(item.read() for item in group.children)
        selected = _selected_refs(context, allow_empty=not replace)
        children = [ref for ref in dict.fromkeys([*saved, *selected]) if ref != mother]
        detached = [ref for ref in [mother, *children] if ref.owner is None
                    or context.scene.objects.get(ref.owner.name) != ref.owner]
        if detached:
            raise ValueError('\n'.join(f'{_label(ref)}：对象已离开当前场景' for ref in detached))
        if self.operation == 'SYNC':
            count = synchronize_curves(mother, children)
            moved_selection, kept_selection = set(), set()
            for ref in selected:
                curve = _bound_curve(ref.action, ref)
                if ref.owner.animation_data.action != ref.action:
                    moved_selection.add(curve)
                else:
                    kept_selection.add(curve)
            # Action 副本继承了选择。清除旧通道的残留选择，避免下次追加未选使用者。
            for curve in moved_selection - kept_selection:
                curve.select = False
            self.report({'INFO'}, f'已同步 {count} 条子线')
        else:
            _plan_sync(mother, children)
        if replace:
            group.children.clear()
        for ref in children:
            if ref not in saved:
                # 同步可能为新子线建立独立 Action，记录对应的新绑定。
                group.children.add().write(_current_binding(ref))


_classes = (CurveSyncRef, CurveSyncGroup, CurveSyncState, ANIM_OT_curve_sync_visn)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.curve_sync_visn = bpy.props.PointerProperty(type=CurveSyncState)


def unregister():
    del bpy.types.Scene.curve_sync_visn
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
