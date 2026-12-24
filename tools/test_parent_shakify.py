"""隔离后台：真实Camera Shakify 0.5.1，既有运动/摇晃保留与运镜上级。"""
import importlib,importlib.util,json,math,os,sys
from pathlib import Path
from unittest.mock import patch

import bpy
from mathutils import Matrix

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
h=importlib.import_module(ROOT.name+'.core.hierarchy')
adapter=importlib.import_module(ROOT.name+'.core.hierarchy_shakify')
source=Path(os.environ.get('VISN_TEST_SHAKIFY_DIR',str(Path.home()/'AppData/Roaming/Blender Foundation/Blender'/
    f'{bpy.app.version[0]}.{bpy.app.version[1]}'/'extensions/blender_org/camera_shakify')))
spec=importlib.util.spec_from_file_location('visn_test_shakify',source/'__init__.py',submodule_search_locations=[str(source)])
shakify=importlib.util.module_from_spec(spec);sys.modules[spec.name]=shakify;spec.loader.exec_module(shakify)
shakify.register();h.register()
bpy.context.preferences.filepaths.use_scripts_auto_execute=True
OUT=ROOT/'temp'/('parent-shakify-'+str(bpy.app.version[1]));OUT.mkdir(parents=True,exist_ok=True)


def select(obj):
    for o in bpy.context.selected_objects:o.select_set(False)
    obj.select_set(True);bpy.context.view_layer.objects.active=obj


def make_camera(name,parented=False,muted=False):
    scene=bpy.data.scenes.new(name);bpy.context.window.scene=scene
    parent=None
    if parented:
        parent=bpy.data.objects.new('Existing Camera Rig',None);scene.collection.objects.link(parent)
        parent.location=(2,-3,.5);parent.rotation_euler=(.3,-.2,.6);parent.scale=(1.5,.7,1.1)
        parent.keyframe_insert('location',frame=1)
        parent.location.x=4;parent.keyframe_insert('location',frame=40)
    cam=bpy.data.objects.new(name,bpy.data.cameras.new(name));scene.collection.objects.link(cam)
    cam.location=(1.3,-1.7,.68);cam.rotation_euler=(1.9,-.4,.8)
    cam.delta_location=(.2,-.1,.05);cam.scale=(1.1,.9,1.2) if parented else (1,1,1)
    if parent:
        cam.parent=parent;bpy.context.view_layer.update();cam.matrix_parent_inverse=parent.matrix_world.inverted()
    scene.camera=cam;select(cam)
    for i,key in enumerate(('INVESTIGATION',list(shakify.SHAKE_LIST)[1])):
        item=cam.camera_shakes.add();item.shake_type=key
        item.influence=.2+i*.1;item.scale=.2+i*.15;item.speed=1.1;item.offset=8+i
    cam.keyframe_insert('camera_shakes[0].influence',frame=1)
    cam.camera_shakes[0].influence=.35;cam.keyframe_insert('camera_shakes[0].influence',frame=40)
    cam.keyframe_insert('location',index=0,frame=1)
    cam.location.x+=.3;cam.keyframe_insert('location',index=0,frame=40)
    for c in cam.constraints:c.mute=muted
    child=bpy.data.objects.new('Camera child control',None);scene.collection.objects.link(child);child.parent=cam;child.location=(0,0,-2)
    scene.frame_set(17,subframe=.25);bpy.context.view_layer.update()
    return cam,child,parent


def snapshot(cam):
    ad=cam.animation_data
    return dict(constraints=[(c.as_pointer(),c.name,c.type,c.mute,c.target.as_pointer(),c.owner_space,c.target_space)
                             for c in cam.constraints],
        drivers=[(f.as_pointer(),f.data_path,f.driver.expression,
                  [(v.name,v.type,[(t.id.as_pointer() if t.id else None,t.data_path) for t in v.targets]) for v in f.driver.variables])
                 for f in ad.drivers],action=ad.action,
        shakes=[{p.identifier:getattr(s,p.identifier) for p in s.bl_rna.properties if p.identifier!='rna_type'} for s in cam.camera_shakes],
        helpers={c.target for c in cam.constraints},collections=set(cam.users_collection))


FRAMES=(1,1.5,7,17.25,31,40,72)
def sample(cam,child):
    scene=bpy.context.scene;old=scene.frame_current+scene.frame_subframe
    result={}
    for t in FRAMES:
        scene.frame_set(math.floor(t),subframe=t%1);bpy.context.view_layer.update()
        result[t]=(cam.matrix_world.copy(),child.matrix_world.copy())
    scene.frame_set(math.floor(old),subframe=old%1);bpy.context.view_layer.update()
    return result


def run_case(parented=False,muted=False):
    cam,child,parent=make_camera('Shakify test '+str(parented)+str(muted),parented,muted)
    before=sample(cam,child);data=snapshot(cam);channels=h._p2e_transform_state(cam)
    assert all(f.driver.is_valid for f in cam.animation_data.drivers)
    if not muted:
        assert any(not h._p2e_matrix_close(world,cam.matrix_basis) for world,_c in before.values())
    assert bpy.ops.object.parent_to_empty_visn()=={'FINISHED'}
    empty=bpy.context.active_object
    assert empty.type=='EMPTY' and cam.parent.parent==empty and empty.parent==parent
    bridge=cam.parent
    assert bridge.get('pond_bekkan_control_role')==('hierarchy.camera_shakify_space' if parented else 'hierarchy.camera_shakify_animation')
    current=snapshot(cam)
    if not parented:current['action']=data['action']
    assert snapshot(cam)['constraints']==data['constraints'] and current==data
    if parented:assert h._p2e_transform_state(cam)==channels
    assert empty.get('pond_bekkan_control_role')=='hierarchy.camera_shakify_motion'
    after=sample(cam,child)
    assert all(h._p2e_matrix_close(before[t][i],after[t][i]) for t in FRAMES for i in (0,1))
    # 在新上级新增推移关键帧，摇晃和相机原动画按上级增量组合。
    local=empty.matrix_parent_inverse @ empty.matrix_basis
    empty.keyframe_insert('location',frame=1)
    empty.location.x+=.45;empty.keyframe_insert('location',frame=40)
    for t in FRAMES:
        bpy.context.scene.frame_set(math.floor(t),subframe=t%1);bpy.context.view_layer.update()
        base_world=(parent.matrix_world if parent else Matrix.Identity(4)) @ local
        expected=empty.matrix_world @ base_world.inverted() @ before[t][0]
        assert h._p2e_matrix_close(cam.matrix_world,expected),(t,cam.name)
    print('PASS_SHAKIFY_PRESERVED_AND_PARENT_MOTION',parented,muted)
    return cam,empty


try:
    run_case()
    run_case(parented=True)
    cam,empty=run_case(muted=True)
    other_type=list(shakify.SHAKE_LIST)[2]
    # 仍可由原Shakify面板换预设/重建，不依赖我们的运行时监听或重建钩子。
    cam.camera_shakes[0].shake_type=other_type
    bpy.context.view_layer.update()
    assert cam.parent.parent==empty and len(cam.camera_shakes)==2
    assert all(f.driver.is_valid for f in cam.animation_data.drivers)
    for c in cam.constraints:c.mute=True
    print('PASS_NATIVE_SHAKIFY_REBUILD_AFTER_GROUP')
    # 注入失败时删除本次上级，保留第三方设置和原层级/通道/集合/选择。
    other,child,parent=make_camera('Rollback',False,False)
    before=snapshot(other);channels=h._p2e_transform_state(other);ids=set(bpy.data.objects)
    with patch.object(adapter,'mark_control_empty',side_effect=RuntimeError('Injected failure')):
        assert bpy.ops.object.parent_to_empty_visn()=={'CANCELLED'}
    assert set(bpy.data.objects)==ids and snapshot(other)==before and h._p2e_transform_state(other)==channels
    assert other.parent is None and bpy.context.active_object==other and other.select_get()
    print('PASS_SHAKIFY_FAILURE_ROLLBACK')
    original_attach=adapter.attach;old_actions=set(bpy.data.actions)
    def late_failure(*args,**kwargs):
        original_attach(*args,**kwargs);raise ValueError('Injected late failure')
    with patch.object(adapter,'attach',side_effect=late_failure):
        assert bpy.ops.object.parent_to_empty_visn()=={'CANCELLED'}
    assert set(bpy.data.objects)==ids and set(bpy.data.actions)==old_actions
    assert snapshot(other)==before and h._p2e_transform_state(other)==channels
    print('PASS_SHAKIFY_SPLIT_ACTION_LATE_FAILURE_ROLLBACK')
    # 保存后重新读取，原生约束/驱动仍工作，无需插件额外运行时处理。
    bpy.context.window.scene=cam.users_scene[0]
    name,empty_name=cam.name,empty.name
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'shakify_motion.blend'))
    bpy.ops.wm.open_mainfile(filepath=str(OUT/'shakify_motion.blend'))
    assert bpy.data.objects[name].parent.parent==bpy.data.objects[empty_name]
    assert len(bpy.data.objects[name].camera_shakes)==2
    assert all(c.mute for c in bpy.data.objects[name].constraints)
    (OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string,'shakify':str(source)}),encoding='utf-8')
    print('PASS_PARENT_SHAKIFY',bpy.app.version_string)
finally:
    h.unregister();shakify.unregister()
