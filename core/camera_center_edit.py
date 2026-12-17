"""别馆 C-P / C-SP-ZT 机组的临时 C 点编辑。"""
import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

from .unselectable import access_status


# 直接 importlib.reload 时保留快照；禁用插件、切换界面或读写文件时退出。
_sessions = globals().get('_sessions', {})
_HISTORY_ORIENTATION = '_bekkan_camera_center_original_orientation'
_VIEW_FIELDS = ('view_distance', 'view_location', 'view_rotation', 'view_camera_zoom',
                'view_camera_offset', 'view_perspective')


def camera_center_edit_enabled(scene):
    return scene.session_uid in _sessions


def _rig_central(camera):
    # 两种机组均由 Central 的直属空对象以 -Z 追踪 Central。
    # 沿相机祖先查找，同时兼容旧机组、重命名和额外的相机上级。
    child = camera
    while child.parent is not None and child.parent_type == 'OBJECT':
        parent = child.parent
        if (child.type == parent.type == 'EMPTY'
                and any(constraint.type == 'DAMPED_TRACK' and constraint.target == parent
                        and constraint.track_axis == 'TRACK_NEGATIVE_Z'
                        for constraint in child.constraints)):
            return parent
        child = parent
    return None


def _editing_view(context, camera):
    """优先复用同一视图层的相机视口，保留用户已有的观察视角。"""
    windows = [context.window]
    windows.extend(window for window in context.window_manager.windows
                   if window != context.window and window.scene == context.scene
                   and window.view_layer == context.view_layer)
    views = [(window, area) for window in windows for area in window.screen.areas
             if area.type == 'VIEW_3D' and area.spaces.active.region_3d is not None
             and not area.spaces.active.region_quadviews]
    camera_views = [(window, area) for window, area in views
                    if area.spaces.active.region_3d.view_perspective == 'CAMERA']
    matching = [(window, area) for window, area in camera_views
                if not area.spaces.active.use_local_camera or area.spaces.active.camera == camera]
    alternatives = [(window, area) for window, area in views if area != context.area]
    window, area = (matching or camera_views or alternatives or views)[0]
    has_observer = any(other != area and other.spaces.active.region_3d.view_perspective != 'CAMERA'
                       for _, other in views)
    return window, area, has_observer


def _add_observer(context, window, area, state):
    """常规工作区在原视口右侧分栏，全屏视口则使用 Blender 的临时窗口。"""
    with context.temp_override(window=window, area=area):
        screen = window.screen
        if not (screen.show_fullscreen or screen.is_temporary) and bpy.ops.screen.area_split.poll():
            before = {item.as_pointer() for item in screen.areas}
            if bpy.ops.screen.area_split(direction='VERTICAL', factor=0.62) == {'FINISHED'}:
                observer = next(item for item in screen.areas if item.as_pointer() not in before)
                state['observer_space'] = observer.spaces.active.as_pointer()
                return observer
        windows = {item.as_pointer() for item in context.window_manager.windows}
        if bpy.ops.wm.window_new() == {'FINISHED'}:
            observer_window = next((item for item in context.window_manager.windows
                                    if item.as_pointer() not in windows), None)
            if observer_window is not None:
                state['observer_window'] = (observer_window.as_pointer(), observer_window.screen.session_uid)
                observer_window.scene = window.scene
                observer_window.view_layer = window.view_layer
                return next(item for item in observer_window.screen.areas if item.type == 'VIEW_3D')
    raise ValueError('无法创建临时观察视口')


def _frame_observer(area, camera, central):
    space = area.spaces.active
    view = space.region_3d
    camera_pos = camera.matrix_world.translation
    center_pos = central.matrix_world.translation
    separation = (camera_pos - center_pos).length
    rotation = camera.matrix_world.to_quaternion()
    direction = rotation @ Vector((1.0, 0.38, 0.48))

    space.lock_camera = False
    space.lock_object = None
    space.lock_cursor = False
    space.show_region_ui = False
    space.shading.type = 'SOLID'
    space.overlay.show_overlays = True
    space.overlay.show_extras = True
    space.show_object_viewport_empty = True
    space.show_object_viewport_camera = True
    view.view_perspective = 'PERSP'
    view.view_location = (camera_pos + center_pos) * 0.5
    view.view_distance = max(separation * 1.6, 1.5)
    view.view_rotation = direction.to_track_quat('Z', 'Y')
    area.tag_redraw()


def _close_observer(state, screen):
    context = bpy.context
    windows = context.window_manager.windows
    if 'observer_window' in state:
        pointer, screen_uid = state['observer_window']
        for window in windows:
            if window.as_pointer() == pointer and window.screen.session_uid == screen_uid:
                with context.temp_override(window=window):
                    return bpy.ops.wm.window_close() == {'FINISHED'}
        return True
    if screen is None or 'observer_space' not in state:
        return True

    panes = {area.spaces.active.as_pointer(): area for area in screen.areas}
    original = panes.get(state['space'])
    observer = panes.get(state['observer_space'])
    if observer is None:
        return True
    # 只合并本次新增且仍为同一对相邻视口的区域。
    if original is None or original.y != observer.y or original.height != observer.height:
        return False
    if not 0 <= observer.x - original.x - original.width <= 8:
        return False
    window = next((window for window in windows if window.screen == screen), None)
    if window is None:
        window = next((window for window in windows if window.as_pointer() == state['window']), None)
    if window is None:
        return False

    source = (original.x + original.width // 2, original.y + original.height // 2)
    target = (observer.x + observer.width // 2, observer.y + observer.height // 2)
    try:
        with context.temp_override(window=window, screen=screen, area=original):
            return bpy.ops.screen.area_join(source_xy=source, target_xy=target) == {'FINISHED'}
    except (RuntimeError, ValueError):
        return False


def _snapshot(context):
    scene = context.scene
    layer = context.view_layer
    space = context.space_data
    view = space.region_3d
    view_values = {}
    for field in _VIEW_FIELDS:
        value = getattr(view, field)
        view_values[field] = value.copy() if hasattr(value, 'copy') else value
    return {
        'orientation': scene.transform_orientation_slots[0].type,
        'pivot': scene.tool_settings.transform_pivot_point,
        'cursor': tuple(scene.cursor.location),
        'skip_children': scene.tool_settings.use_transform_skip_children,
        'layer': layer.name,
        'selected': {obj.session_uid for obj in layer.objects if obj.select_get(view_layer=layer)},
        'active': layer.objects.active.session_uid if layer.objects.active else None,
        'window': context.window.as_pointer(),
        'screen': context.screen.session_uid,
        'space': space.as_pointer(),
        'view_camera': space.camera.session_uid if space.camera else None,
        'local_camera': space.use_local_camera,
        'lock_camera': space.lock_camera,
        'view': view_values,
    }


def _restore_orientation(scene, orientation):
    slot = scene.transform_orientation_slots[0]
    try:
        slot.type = orientation
    except TypeError:
        # 撤销到创建自定义坐标系之前时，原坐标系可能已不存在。
        slot.type = 'GLOBAL'


def _restore(scene, state):
    _restore_orientation(scene, state['orientation'])
    scene.tool_settings.transform_pivot_point = state['pivot']
    scene.cursor.location = state['cursor']
    scene.tool_settings.use_transform_skip_children = state['skip_children']
    scene.pop(_HISTORY_ORIENTATION, None)

    layer = scene.view_layers.get(state['layer'])
    if layer is not None:
        active = None
        for obj in layer.objects:
            uid = obj.session_uid
            selected = uid in state['selected']
            if obj.select_get(view_layer=layer) != selected:
                obj.select_set(selected, view_layer=layer)
            if uid == state['active']:
                active = obj
        layer.objects.active = active

    screen = next((screen for screen in bpy.data.screens if screen.session_uid == state['screen']), None)
    _restore_view(screen, state)
    return _close_observer(state, screen)


def _restore_view(screen, state):
    if screen is None:
        return
    for area in screen.areas:
        for space in area.spaces:
            if space.as_pointer() != state['space'] or space.type != 'VIEW_3D':
                continue
            camera_uid = state['view_camera']
            space.camera = next((obj for obj in bpy.data.objects if obj.session_uid == camera_uid), None)
            space.use_local_camera = state['local_camera']
            space.lock_camera = state['lock_camera']
            for field, value in state['view'].items():
                setattr(space.region_3d, field, value)
            area.tag_redraw()
            return


def _show_camera_in_outliner(context, camera):
    if camera.name not in context.view_layer.objects:
        return
    for area in context.screen.areas:
        if area.type != 'OUTLINER':
            continue
        region = next((r for r in area.regions if r.type == 'WINDOW'), None)
        if region is None:
            continue
        with context.temp_override(area=area, region=region, active_object=camera):
            if bpy.ops.outliner.show_active.poll():
                context.view_layer.objects.active = camera
                bpy.ops.outliner.show_active()
                return


def _set_view_orientation(scene, state):
    # Blender 的移动撤销栈会记录 Scene 的坐标系。把原值随该记录一起保存，
    # 退出后重做 C 点移动时就能恢复原坐标系。
    scene[_HISTORY_ORIENTATION] = state['orientation']
    scene.transform_orientation_slots[0].type = 'VIEW'


def _end_edit(scene, state):
    observer_closed = _restore(scene, state)
    del _sessions[scene.session_uid]
    return observer_closed


@persistent
def _on_history(_scene):
    for scene in bpy.data.scenes:
        state = _sessions.get(scene.session_uid)
        if state is None:
            orientation = scene.pop(_HISTORY_ORIENTATION, None)
            if orientation is not None:
                _restore_orientation(scene, orientation)
            continue

        layer = scene.view_layers.get(state['layer'])
        central = None
        if layer is not None:
            central = next((obj for obj in layer.objects if obj.session_uid == state['central']), None)
        if central is None:
            _end_edit(scene, state)
            continue
        _set_view_orientation(scene, state)
        if bpy.context.scene == scene and bpy.context.view_layer == layer and bpy.context.mode == 'OBJECT':
            for obj in bpy.context.selected_objects:
                if obj != central:
                    obj.select_set(False)
            central.select_set(True)
            layer.objects.active = central


class VIEW3D_OT_toggle_camera_center_edit(bpy.types.Operator):
    bl_idname = 'view3d.toggle_camera_center_edit_visn'
    bl_label = 'C 点编辑'
    bl_description = ('选中机组 Central，在相机视口按 G Z 沿镜头方向移动，另一视口观察位置。'
                      '需要时打开临时观察视口，再次点击恢复视图与工具设置')

    @classmethod
    def poll(cls, context):
        return context.scene is not None and context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        scene = context.scene
        key = scene.session_uid
        state = _sessions.get(key)
        if state is not None:
            if not _end_edit(scene, state):
                self.report({'WARNING'}, '已结束 C 点编辑，观察区所在布局已改变，请手动合并观察区')
            return {'FINISHED'}

        camera = scene.camera
        space = context.space_data
        if not scene.is_editable:
            self.report({'WARNING'}, '当前场景是只读链接数据')
            return {'CANCELLED'}
        if context.mode != 'OBJECT' or space.region_3d is None or space.region_quadviews:
            self.report({'WARNING'}, '请在物体模式的单个 3D 视图中编辑 C 点')
            return {'CANCELLED'}
        if camera is None:
            self.report({'WARNING'}, '当前场景没有渲染相机')
            return {'CANCELLED'}
        central = _rig_central(camera)
        if central is None:
            self.report({'WARNING'}, f'当前渲染相机「{camera.name}」没有 C-P 或 C-SP-ZT 机组')
            return {'CANCELLED'}
        window, edit_area, has_observer = _editing_view(context, camera)
        edit_space = edit_area.spaces.active
        region = next(r for r in edit_area.regions if r.type == 'WINDOW')
        with context.temp_override(window=window, area=edit_area, region=region):
            status, reason = access_status(context, central)
            if status or central.hide_select:
                self.report({'WARNING'}, f'无法编辑「{central.name}」：{reason or "对象被禁止选择"}')
                return {'CANCELLED'}
            state = _snapshot(context)
        state['central'] = central.session_uid
        try:
            if not has_observer:
                observer = _add_observer(context, window, edit_area, state)
                _frame_observer(observer, camera, central)
            layer = context.view_layer
            for obj in layer.objects:
                if obj.session_uid in state['selected']:
                    obj.select_set(False, view_layer=layer)
            central.select_set(True)
            if not central.select_get():
                raise ValueError(f'无法选中「{central.name}」')
            _show_camera_in_outliner(context, camera)
            context.view_layer.objects.active = central

            edit_space.lock_camera = False
            edit_space.use_local_camera = True
            edit_space.camera = camera
            edit_space.region_3d.view_perspective = 'CAMERA'
            edit_area.tag_redraw()
            scene.cursor.location = camera.matrix_world.translation
            _set_view_orientation(scene, state)
            scene.tool_settings.transform_pivot_point = 'CURSOR'
            scene.tool_settings.use_transform_skip_children = True
        except (RuntimeError, TypeError, ValueError) as error:
            _restore(scene, state)
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        _sessions[key] = state
        return {'FINISHED'}


@persistent
def end_camera_center_edits(_filepath=None):
    if _sessions:
        for scene in bpy.data.scenes:
            state = _sessions.get(scene.session_uid)
            if state is not None:
                _restore(scene, state)
        _sessions.clear()


def register():
    bpy.utils.register_class(VIEW3D_OT_toggle_camera_center_edit)
    bpy.app.handlers.load_pre.append(end_camera_center_edits)
    bpy.app.handlers.save_pre.append(end_camera_center_edits)
    bpy.app.handlers.undo_post.append(_on_history)
    bpy.app.handlers.redo_post.append(_on_history)


def unregister():
    end_camera_center_edits()
    bpy.app.handlers.redo_post.remove(_on_history)
    bpy.app.handlers.undo_post.remove(_on_history)
    bpy.app.handlers.save_pre.remove(end_camera_center_edits)
    bpy.app.handlers.load_pre.remove(end_camera_center_edits)
    bpy.utils.unregister_class(VIEW3D_OT_toggle_camera_center_edit)
