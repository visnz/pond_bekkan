"""把已选Camera原对象升级为C-P，不复制Camera数据或其子树。"""
import math

import bpy
from mathutils import Matrix,Vector

from .empty_cleanup import mark_control_empty
from .hierarchy import _p2e_set_local_matrix,_p2e_transform_state,_p2e_matrix_close
from . import hierarchy_shakify as shakify


def upgrade_cp(operator,context,camera):
    if context.mode!='OBJECT' or not camera.is_editable:
        operator.report({'WARNING'},'请在物体模式选择可编辑的摄像机')
        return {'CANCELLED'}
    context.view_layer.update()
    parent=camera.parent
    channels=_p2e_transform_state(camera)
    old=(parent,camera.parent_type,camera.parent_bone,camera.matrix_parent_inverse.copy())
    ad=camera.animation_data
    old_action,old_slot=(ad.action,ad.action_slot) if ad else (None,None)
    old_selection=list(context.selected_objects);old_active=context.active_object
    old_scene_camera=context.scene.camera
    space=context.space_data if context.space_data and context.space_data.type=='VIEW_3D' else None
    old_view_camera=space.camera if space else None
    locks=(tuple(camera.lock_location),tuple(camera.lock_rotation))
    tracked={camera};pending=list(camera.children)
    while pending:
        child=pending.pop();tracked.add(child);pending.extend(child.children)
    # DOF焦点位于Camera子树时，Shakify驱动可形成已有依赖环，子级缓存落后一帧。
    # 同帧显式刷新子树后再留快照，不把旧缓存当作需要“保位”的真实变换。
    for child in tracked-{camera}:child.update_tag(refresh={'OBJECT'})
    context.view_layer.update()
    worlds={o:o.matrix_world.copy() for o in tracked}
    has_shake=shakify.has_shakify(camera)
    parent_world=parent.matrix_world.copy() if parent else Matrix.Identity(4)
    if has_shake and camera.parent_type!='OBJECT':
        operator.report({'WARNING'},'Shakify相机的骨骼/顶点父级暂不自动转换')
        return {'CANCELLED'}
    rest_world=parent_world @ old[3] @ camera.matrix_basis if has_shake else worlds[camera].copy()
    created=[];actions=[]
    try:
        rest_world.inverted();camera.matrix_basis.inverted()
        if has_shake and parent is None:shakify.check_unparented(camera)
        # 沿原镜头朝向放置Central，避免取“选中Camera的原点”为目标导致零距离或构图跳变。
        forward=-(rest_world.to_3x3() @ Vector((0,0,1)))
        if forward.length<1e-8:raise ValueError('摄像机朝向无效')
        forward.normalize()
        distance=camera.data.dof.focus_distance
        if camera.data.dof.focus_object:
            distance=(camera.data.dof.focus_object.matrix_world.translation-rest_world.translation).length
        if not math.isfinite(distance) or distance<.001:distance=10.0
        central=bpy.data.objects.new('Camera Central',None);created.append(central)
        protection=bpy.data.objects.new('Camera Protection',None);created.append(protection)
        for obj in (central,protection):
            obj.empty_display_type='PLAIN_AXES'
            for collection in camera.users_collection:collection.objects.link(obj)
            mark_control_empty(obj,'camera.cp.central' if obj==central else 'camera.cp.protection')
        central.location=rest_world.translation+forward*distance
        protection.parent=central;protection.rotation_mode=camera.rotation_mode
        _p2e_set_local_matrix(protection,Matrix.Translation(-central.location) @ rest_world)
        track=protection.constraints.new('DAMPED_TRACK');track.target=central;track.track_axis='TRACK_NEGATIVE_Z'
        context.view_layer.update()
        if not _p2e_matrix_close(protection.matrix_world,rest_world):
            raise ValueError('当前缩放/剪切无法保持原镜头朝向')
        if has_shake:
            shakify.attach(context,camera,protection,parent_world,old[3],channels,
                           _p2e_set_local_matrix,created,actions,parent is not None)
        else:
            camera.parent=protection;camera.parent_type='OBJECT';camera.parent_bone=''
            camera.matrix_parent_inverse=protection.matrix_world.inverted() @ worlds[camera] @ camera.matrix_basis.inverted()
        context.view_layer.update()
        moved=[o.name for o,world in worlds.items() if not _p2e_matrix_close(o.matrix_world,world)]
        if moved:
            raise ValueError('现有约束/驱动改变了镜头或子级：'+', '.join(moved)+'；已回退')
        if not has_shake and _p2e_transform_state(camera)!=channels:
            raise ValueError('父级相关驱动改变了相机通道，已回退')
        camera.lock_location=camera.lock_rotation=(True,True,True)
        context.scene.camera=camera
        if space:space.camera=camera
        for obj in context.selected_objects:obj.select_set(False)
        central.select_set(True);context.view_layer.objects.active=central
    except Exception as error:
        camera.parent,camera.parent_type,camera.parent_bone=old[:3]
        camera.matrix_parent_inverse=old[3]
        if camera.animation_data:
            camera.animation_data.action=old_action
            if old_action:camera.animation_data.action_slot=old_slot
        for field,values in channels.items():setattr(camera,field,values)
        camera.lock_location,camera.lock_rotation=locks
        context.scene.camera=old_scene_camera
        if space:space.camera=old_view_camera
        for obj in reversed(created):bpy.data.objects.remove(obj,do_unlink=True)
        for action in actions:
            if action.users==0:bpy.data.actions.remove(action)
        for obj in old_selection:obj.select_set(True)
        context.view_layer.objects.active=old_active;context.view_layer.update()
        operator.report({'WARNING'},f'C-P升级未完成：{error}')
        return {'CANCELLED'}
    operator.report({'INFO'},f'已将原摄像机 {camera.name} 升级为C-P；镜头参数/子级保留，旧父级未删除')
    return {'FINISHED'}
