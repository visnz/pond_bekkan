"""隔离后台：C-P原Camera复用、数据/子树/构图、真实Shakify与回退。"""
import importlib,importlib.util,json,math,os,sys
from pathlib import Path
from unittest.mock import patch

import bpy

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT.parent))
stage=importlib.import_module(ROOT.name+'.core.stage')
rigmod=importlib.import_module(ROOT.name+'.core.camera_rig')
source=Path(os.environ.get('VISN_TEST_SHAKIFY_DIR',str(Path.home()/'AppData/Roaming/Blender Foundation/Blender'/
    f'{bpy.app.version[0]}.{bpy.app.version[1]}'/'extensions/blender_org/camera_shakify')))
spec=importlib.util.spec_from_file_location('visn_test_shakify_cp',source/'__init__.py',submodule_search_locations=[str(source)])
shakify=importlib.util.module_from_spec(spec);sys.modules[spec.name]=shakify;spec.loader.exec_module(shakify)
shakify.register();stage.register();bpy.context.preferences.filepaths.use_scripts_auto_execute=True
OUT=ROOT/'temp'/('cp-camera-upgrade-'+str(bpy.app.version[1]));OUT.mkdir(parents=True,exist_ok=True)


def select(obj):
    for o in bpy.context.selected_objects:o.select_set(False)
    obj.select_set(True);bpy.context.view_layer.objects.active=obj


def fixture(shake=False,parented=False,animated=False):
    scene=bpy.data.scenes.new('Upgrade '+str(shake)+str(parented)+str(animated));bpy.context.window.scene=scene
    parent=None
    if parented:
        parent=bpy.data.objects.new('Old Protection',None);scene.collection.objects.link(parent)
        parent.location=(3,2,1);parent.rotation_euler=(.1,.2,.4);parent.scale=(1.1,)*3
    cam=bpy.data.objects.new('My original camera',bpy.data.cameras.new('Original camera data'))
    scene.collection.objects.link(cam);cam.parent=parent;cam.location=(1.3,-1.7,.7);cam.rotation_euler=(1.9,-.4,.8)
    cam.data.lens=85;cam.data.shift_x=.17;cam.data.shift_y=-.06
    cam.data.sensor_width=36;cam.data.clip_end=1234;cam.data.dof.use_dof=True;cam.data.dof.aperture_fstop=1.7
    child=bpy.data.objects.new('Render Preset child',None);scene.collection.objects.link(child)
    child.parent=cam;child.location=(0,0,-4);child['preset']='keep original ID reference'
    child['camera_reference']=cam.name;cam['my_render_presets']=dict(mode='C20',samples=64)
    if shake and animated:
        focus=bpy.data.objects.new('Independent DOF focus',None);scene.collection.objects.link(focus);focus.location=(0,0,-3)
        cam.data.dof.focus_object=focus
    else:
        cam.data.dof.focus_object=child
    shared=bpy.data.objects.new('Shares camera data',cam.data);scene.collection.objects.link(shared)
    scene.camera=cam;select(cam)
    if shake:
        item=cam.camera_shakes.add();item.shake_type='INVESTIGATION'
        item.influence=.4;item.scale=.2;item.speed=1.3;item.offset=7
    if animated:
        cam.keyframe_insert('location',index=0,frame=1)
        cam.location.x+=.3;cam.keyframe_insert('location',index=0,frame=40)
    scene.frame_set(17,subframe=.25);bpy.context.view_layer.update()
    child.update_tag(refresh={'OBJECT'});bpy.context.view_layer.update()
    return scene,cam,child,parent,shared


def check_case(shake=False,parented=False,animated=False):
    scene,cam,child,parent,shared=fixture(shake,parented,animated)
    camera_ids={o for o in bpy.data.objects if o.type=='CAMERA'}
    data=cam.data;children=set(cam.children);world=cam.matrix_world.copy();cw=child.matrix_world.copy()
    custom=cam['my_render_presets'].to_dict();props=(data.lens,data.shift_x,data.shift_y,data.dof.focus_object,data.dof.aperture_fstop)
    constraints=[c.as_pointer() for c in cam.constraints]
    samples={}
    for frame in (1,7,17.25,40):
        scene.frame_set(math.floor(frame),subframe=frame%1);samples[frame]=cam.matrix_world.copy()
    scene.frame_set(17,subframe=.25)
    assert bpy.ops.object.fast_camera_visn()=={'FINISHED'}
    central=bpy.context.active_object
    protection=next(o for o in central.children if o.get('pond_bekkan_control_role')=='camera.cp.protection')
    assert cam.data==data==shared.data and set(cam.children)==children and child.parent==cam
    assert child['camera_reference']==cam.name and cam['my_render_presets'].to_dict()==custom
    assert props==(data.lens,data.shift_x,data.shift_y,data.dof.focus_object,data.dof.aperture_fstop)
    assert camera_ids=={o for o in bpy.data.objects if o.type=='CAMERA'}
    assert rigmod._p2e_matrix_close(world,cam.matrix_world) and rigmod._p2e_matrix_close(cw,child.matrix_world)
    assert [c.as_pointer() for c in cam.constraints]==constraints
    assert all(cam.lock_location) and all(cam.lock_rotation)
    assert scene.camera==cam and protection.parent==central and central.parent is None
    if parent:assert parent.name in scene.objects and not any(o==cam for o in parent.children_recursive)
    assert protection.constraints[0].target==central
    for frame in samples:
        scene.frame_set(math.floor(frame),subframe=frame%1);bpy.context.view_layer.update()
        assert rigmod._p2e_matrix_close(samples[frame],cam.matrix_world),(shake,parented,animated,frame,
            list(map(list,samples[frame])),list(map(list,cam.matrix_world)),tuple(cam.location),tuple(cam.parent.location))
    print('PASS_REUSE_SAME_CAMERA_DATA_CHILDREN_WORLD_SHAKE',shake,parented,animated)
    return scene,cam,central


def run_tests():
    try:
        check_case()
        check_case(parented=True)
        check_case(animated=True)
        check_case(shake=True)
        check_case(shake=True,parented=True)
        check_case(shake=True,animated=True)
        scene,cam,child,parent,shared=fixture(True,True,False)
        ids=set(bpy.data.objects);world=cam.matrix_world.copy();data=cam.data
        with patch.object(rigmod,'_p2e_matrix_close',return_value=False):
            assert bpy.ops.object.fast_camera_visn()=={'CANCELLED'}
        assert set(bpy.data.objects)==ids and cam.parent==parent and cam.data==data
        assert rigmod._p2e_matrix_close(world,cam.matrix_world) and bpy.context.active_object==cam
        print('PASS_CP_FAILURE_ROLLBACK')
        scene,cam,child,parent,shared=fixture(True,False,True)
        ids=set(bpy.data.objects);action_ids=set(bpy.data.actions);old_action=cam.animation_data.action
        attach=rigmod.shakify.attach
        def late_failure(*args,**kwargs):
            attach(*args,**kwargs);raise ValueError('Injected late failure')
        with patch.object(rigmod.shakify,'attach',side_effect=late_failure):
            assert bpy.ops.object.fast_camera_visn()=={'CANCELLED'}
        assert set(bpy.data.objects)==ids and set(bpy.data.actions)==action_ids
        assert cam.parent is None and cam.animation_data.action==old_action and child.parent==cam
        print('PASS_CP_LATE_SPLIT_ACTION_ROLLBACK')
        for o in bpy.context.selected_objects:o.select_set(False)
        bpy.context.view_layer.objects.active=None
        area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
        with bpy.context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
            count=sum(o.type=='CAMERA' for o in scene.objects)
            assert bpy.ops.object.fast_camera_visn()=={'FINISHED'}
            assert sum(o.type=='CAMERA' for o in scene.objects)==count+1
        print('PASS_LEGACY_NEW_CAMERA_PATH')
        (OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
    finally:
        stage.unregister();shakify.unregister()


if __name__=='__main__':run_tests()
