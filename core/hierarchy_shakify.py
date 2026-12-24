"""Shakify相机保留局部求值空间，给其插入独立运镜上级。

不删除/重建第三方约束、驱动或摇晃项。Shakify在相机LOCAL空间求值：已有父级时
保留原父空间和通道；原本无父级时让基准层承接原变换/动画，Camera中性化。
"""
import bpy
from mathutils import Matrix

from .empty_cleanup import mark_control_empty

TRANSFORMS={'location','rotation_euler','rotation_quaternion','rotation_axis_angle','scale',
            'delta_location','delta_rotation_euler','delta_rotation_quaternion','delta_scale'}


def action_curves(action,slot):
    if action is None or slot is None:return []
    return [f for layer in action.layers for strip in layer.strips for bag in getattr(strip,'channelbags',())
            if bag.slot_handle==slot.handle for f in bag.fcurves]


def check_unparented(camera):
    # 不同轴缩放与旋转不交换，重挂父级后Shakify的LOCAL约束会产生另一种剪切。
    scales=[camera.scale[i]*camera.delta_scale[i] for i in range(3)]
    if min(scales)<=0 or max(scales)-min(scales)>1e-5:
        raise ValueError('无父级Shakify相机含负缩放或非均匀缩放，请先整理相机缩放')
    ad=camera.animation_data
    if not ad:return
    if any(f.data_path in TRANSFORMS for f in ad.drivers):
        raise ValueError('相机PSR含驱动，无法安全隔离到上级；未修改原驱动')
    for track in ad.nla_tracks:
        if any(any(f.data_path in TRANSFORMS for f in action_curves(s.action,s.action_slot)) for s in track.strips if s.type=='CLIP'):
            raise ValueError('无父级相机的PSR含NLA动画，暂不自动迁移')
    if any(f.data_path in {'scale','delta_scale'} for f in action_curves(ad.action,ad.action_slot)):
        raise ValueError('相机有缩放动画，无法保证Shakify重挂后的空间一致')


def _part(action,slot,transforms,created):
    result=action.copy();created.append(result);result.use_fake_user=False
    result.name=action.name+(' · 相机基准运动' if transforms else ' · 相机参数')
    for layer in result.layers:
        for strip in layer.strips:
            for bag in list(getattr(strip,'channelbags',())):
                if bag.slot_handle!=slot.handle:
                    strip.channelbags.remove(bag);continue
                for fc in list(bag.fcurves):
                    if (fc.data_path in TRANSFORMS)!=transforms:bag.fcurves.remove(fc)
    return result,next(s for s in result.slots if s.handle==slot.handle)


def attach(context,camera,controller,old_parent_world,old_inverse,channels,set_local_matrix,created,actions,was_parented):
    """保持Shakify原求值空间：有父级保留其空间，无父级用中性相机+原始基准运动。"""
    if was_parented:
        bridge=bpy.data.objects.new(camera.name+'_摇晃空间',None);created.append(bridge)
        bridge.empty_display_type='PLAIN_AXES';bridge.empty_display_size=.05
        for collection in camera.users_collection:collection.objects.link(bridge)
        bridge.parent=controller
        set_local_matrix(bridge,controller.matrix_world.inverted() @ old_parent_world)
        mark_control_empty(bridge,'hierarchy.camera_shakify_space')
        context.view_layer.update()
        camera.parent=bridge;camera.parent_type='OBJECT';camera.matrix_parent_inverse=old_inverse
        return
    check_unparented(camera)
    ad=camera.animation_data
    curves=action_curves(ad.action,ad.action_slot) if ad else []
    animated=any(f.data_path in TRANSFORMS for f in curves)
    if animated:
        # 原PSR动画独立保留在基准层，用户在外层另做推拉摇移；参数动画仍绑定原Camera。
        carrier=bpy.data.objects.new(camera.name+'_基准动画',None);created.append(carrier)
        carrier.rotation_mode=camera.rotation_mode;carrier.empty_display_size=.15
        for collection in camera.users_collection:collection.objects.link(carrier)
        carrier.parent=controller;carrier.matrix_parent_inverse=controller.matrix_world.inverted()
        for field,values in channels.items():setattr(carrier,field,values)
        a,slot=_part(ad.action,ad.action_slot,True,actions)
        carrier.animation_data_create().action=a;carrier.animation_data.action_slot=slot
        a,slot=_part(ad.action,ad.action_slot,False,actions)
        if action_curves(a,slot):
            ad.action=a;ad.action_slot=slot
        else:
            ad.action=None;actions.remove(a);bpy.data.actions.remove(a)
        mark_control_empty(carrier,'hierarchy.camera_shakify_animation')
        context.view_layer.update()
        camera.parent=carrier
    else:
        camera.parent=controller
    camera.parent_type='OBJECT'
    set_local_matrix(camera,Matrix.Identity(4))


def has_shakify(obj):
    return obj.type=='CAMERA' and bool(getattr(obj,'camera_shakes',()))


def parent_camera(operator,context,camera,set_local_matrix,matrix_close,transform_state):
    if camera.parent_type!='OBJECT':
        operator.report({'WARNING'},'Shakify相机暂只支持普通对象父级；未修改骨骼/顶点父级')
        return {'CANCELLED'}
    parent=camera.parent
    parent_world=parent.matrix_world.copy() if parent else Matrix.Identity(4)
    inverse=camera.matrix_parent_inverse.copy()
    channels=transform_state(camera)
    old_action=camera.animation_data.action if camera.animation_data else None
    old_slot=camera.animation_data.action_slot if camera.animation_data else None
    # W_base = P @ I @ B；新上级承接未叠加摇晃的基准姿态。
    effective_parent=parent_world @ inverse
    base_world=effective_parent @ camera.matrix_basis
    try:
        parent_inverse=parent_world.inverted()
        base_world.inverted()
    except ValueError:
        operator.report({'WARNING'},'相机或父级矩阵不可逆，未创建运镜上级')
        return {'CANCELLED'}
    tracked={camera}
    pending=list(camera.children)
    while pending:
        child=pending.pop();tracked.add(child);pending.extend(child.children)
    for child in tracked-{camera}:child.update_tag(refresh={'OBJECT'})
    context.view_layer.update()
    worlds={obj:obj.matrix_world.copy() for obj in tracked}
    previous_selection=list(context.selected_objects)
    previous_active=context.view_layer.objects.active
    empty=None;created=[];actions=[]
    try:
        if parent is None:check_unparented(camera)
        empty=bpy.data.objects.new(camera.name+'_运镜',None)
        created.append(empty)
        empty.empty_display_type='PLAIN_AXES'
        empty.rotation_mode=camera.rotation_mode
        for collection in camera.users_collection:collection.objects.link(empty)
        empty.parent=parent
        set_local_matrix(empty,parent_inverse @ base_world)
        mark_control_empty(empty,'hierarchy.camera_shakify_motion')
        context.view_layer.update()
        attach(context,camera,empty,parent_world,inverse,channels,set_local_matrix,created,actions,parent is not None)
        context.view_layer.update()
        if parent is not None and transform_state(camera)!=channels:
            raise ValueError('相机原变换通道被驱动改变，已恢复原层级')
        if not matrix_close(empty.matrix_world,base_world):
            raise ValueError('父级坐标空间未能保留，已恢复原层级')
        if any(not matrix_close(obj.matrix_world,world) for obj,world in worlds.items()):
            raise ValueError('现有约束仍改变相机/子级世界变换，已恢复原层级')
        for obj in previous_selection:obj.select_set(False)
        empty.select_set(True)
        context.view_layer.objects.active=empty
    except Exception as error:
        camera.parent=parent
        camera.matrix_parent_inverse=inverse
        if camera.animation_data:
            camera.animation_data.action=old_action
            if old_action:camera.animation_data.action_slot=old_slot
        for field,values in channels.items():setattr(camera,field,values)
        for obj in reversed(created):bpy.data.objects.remove(obj,do_unlink=True)
        for action in actions:
            if action.users==0:bpy.data.actions.remove(action)
        for obj in previous_selection:obj.select_set(True)
        context.view_layer.objects.active=previous_active
        context.view_layer.update()
        operator.report({'WARNING'},f'Shakify运镜上级创建未完成：{error}')
        return {'CANCELLED'}
    operator.report({'INFO'},'已保留Shakify并创建运镜上级；既有基准动画保留，请在最外层运镜上级新增运动')
    return {'FINISHED'}
