"""保留既有灯光：沿照射方向命中表面，建立中心控制器和 Damped Track。"""
import bpy
from mathutils import Matrix, Vector

from .empty_cleanup import mark_control_empty, CONTROL_ROLE
from .hierarchy import _p2e_transform_state, _p2e_set_local_matrix, _p2e_matrix_close

_ROLE = 'light.surface_center'
_CONSTRAINT = '中心约束 · 表面目标'
_TRANSFORM_PATHS = ('location', 'rotation_euler', 'rotation_quaternion', 'rotation_axis_angle',
                    'scale', 'delta_location', 'delta_rotation_euler',
                    'delta_rotation_quaternion', 'delta_scale')


def _has_transform_animation(obj):
    data = obj.animation_data
    if data is None:
        return False
    curves = list(data.drivers)
    actions = {data.action} if data.action else set()
    actions.update(strip.action for track in data.nla_tracks for strip in track.strips if strip.action)
    for action in actions:
        for layer in action.layers:
            for strip in layer.strips:
                for bag in getattr(strip, 'channelbags', ()):
                    curves.extend(bag.fcurves)
    return any(curve.data_path in _TRANSFORM_PATHS for curve in curves)


def first_surface(context, light, max_distance=1e6):
    depsgraph = context.evaluated_depsgraph_get()
    world = light.evaluated_get(depsgraph).matrix_world
    direction = world.to_3x3() @ Vector((0, 0, -1))
    if direction.length < 1e-10:
        raise ValueError('灯光变换不可逆或方向无效，未修改灯光')
    direction.normalize()
    epsilon = max(1e-5, world.translation.length * 1e-8)
    origin = world.translation + direction * epsilon
    ignored = {light, *light.children_recursive}
    remaining = max_distance
    for _ in range(128):
        hit, position, normal, face, obj, matrix = context.scene.ray_cast(
            depsgraph, origin, direction, distance=remaining)
        if not hit:
            raise ValueError('沿灯光正面（本地 −Z）未命中表面，未修改灯光')
        if getattr(obj, 'original', obj) not in ignored:
            return position.copy(), getattr(obj, 'original', obj)
        distance = (position - origin).length + epsilon
        remaining -= distance
        if remaining <= 0:
            break
        origin = position + direction * epsilon
    raise ValueError('未找到灯光自身子级以外的有效表面，未修改灯光')


def bind_existing_light(context, light):
    if light.type != 'LIGHT' or not light.is_editable:
        raise ValueError('请选择可编辑的灯光对象')
    if light.parent and light.parent_type != 'OBJECT':
        raise ValueError('当前灯光使用骨骼或顶点父级，请先处理其层级；未修改灯光')
    if _has_transform_animation(light):
        raise ValueError('灯光已有位置/旋转/缩放动画或驱动，不能直接改写相对通道；未修改灯光')
    if (light.parent and light.parent.get(CONTROL_ROLE) == _ROLE
            and any(c.type == 'DAMPED_TRACK' and c.target == light.parent for c in light.constraints)):
        return light.parent, None, False
    context.view_layer.update()
    point, surface = first_surface(context, light)
    world = light.matrix_world.copy()
    children = {child: child.matrix_world.copy() for child in light.children_recursive}
    old_parent, old_type, old_bone = light.parent, light.parent_type, light.parent_bone
    old_inverse, old_channels = light.matrix_parent_inverse.copy(), _p2e_transform_state(light)
    selected, active = list(context.selected_objects), context.view_layer.objects.active
    target = track = None
    try:
        target = bpy.data.objects.new('约束灯光组', None)
        collection = context.collection
        if collection is None or not collection.is_editable:
            collection = next((c for c in light.users_collection if c.is_editable), context.scene.collection)
        collection.objects.link(target)
        target.empty_display_type = 'PLAIN_AXES'
        target.empty_display_size = .25
        target.parent = old_parent
        if old_parent:
            target.matrix_parent_inverse = old_parent.matrix_world.inverted()
        target.matrix_basis = Matrix.Translation(point)
        mark_control_empty(target, _ROLE)
        context.view_layer.update()
        light.parent = target
        light.parent_type = 'OBJECT'
        light.parent_bone = ''
        _p2e_set_local_matrix(light, target.matrix_world.inverted() @ world)
        track = light.constraints.new('DAMPED_TRACK')
        track.name = _CONSTRAINT
        track.target, track.track_axis = target, 'TRACK_NEGATIVE_Z'
        context.view_layer.update()
        if (not _p2e_matrix_close(light.matrix_world, world)
                or any(not _p2e_matrix_close(child.matrix_world, matrix) for child, matrix in children.items())):
            raise ValueError('原有约束或变换阻止保留灯光/子级姿态，已恢复原状态')
        return target, surface, True
    except Exception:
        if track is not None:
            light.constraints.remove(track)
        light.parent, light.parent_type, light.parent_bone = old_parent, old_type, old_bone
        light.matrix_parent_inverse = old_inverse
        for field, value in old_channels.items():
            setattr(light, field, value)
        if target is not None:
            bpy.data.objects.remove(target, do_unlink=True)
        context.view_layer.update()
        for obj in context.selected_objects:
            obj.select_set(False)
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
        raise


def execute_existing_light(operator, context, light):
    try:
        target, surface, added = bind_existing_light(context, light)
    except Exception as error:
        operator.report({'WARNING'}, str(error))
        return {'CANCELLED'}
    operator.report({'INFO'}, f'已复用当前灯光，在「{surface.name}」表面创建中心约束' if added
                    else '当前灯光已具有表面中心约束')
    return {'FINISHED'}
