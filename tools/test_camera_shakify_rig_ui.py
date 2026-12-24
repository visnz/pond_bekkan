"""独立GUI：真实Shakify+P2E/C-P操作器，撤销重做及原Camera/预设子级保留。"""
import importlib,json,os,sys,traceback
from pathlib import Path

import bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
fixture=importlib.import_module('test_cp_camera_upgrade')
h=importlib.import_module(ROOT.name+'.core.hierarchy');h.register()
bpy.context.preferences.view.show_splash=False
scene,cam,child,_parent,_shared=fixture.fixture(shake=True)
area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
area.spaces.active.camera=cam;area.spaces.active.region_3d.view_perspective='CAMERA'
props=next(a for a in bpy.context.screen.areas if a.type=='PROPERTIES');props.spaces.active.context='DATA'
OUT=ROOT/'temp'/('camera-shakify-rig-ui-'+str(bpy.app.version[1]));OUT.mkdir(parents=True,exist_ok=True)
state={'phase':0,'camera':cam.name,'child':child.name,'uid':cam.session_uid,'lens':cam.data.lens}
world=cam.matrix_world.copy()


def camera():return bpy.data.objects[state['camera']]


def verify():
    c=camera()
    assert c.session_uid==state['uid'] and c.data.lens==state['lens']
    assert bpy.data.objects[state['child']].parent==c
    assert len(c.camera_shakes)==1 and len(c.constraints)==2
    assert h._p2e_matrix_close(world,c.matrix_world)


def shot(name):
    bpy.ops.screen.screenshot(filepath=str(OUT/(name+'.png')))


def advance():
    try:
        with bpy.context.temp_override(area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
            p=state['phase']
            if p==0:
                verify();bpy.ops.ed.undo_push(message='Original Shakify camera')
                assert bpy.ops.object.parent_to_empty_visn()=={'FINISHED'}
                assert camera().parent==bpy.context.active_object
                verify();bpy.ops.ed.undo_push(message='Shakify motion parent')
                fixture.select(camera());state['phase']=1
            elif p==1:
                shot('shakify_motion_parent')
                bpy.ops.ed.undo();state['phase']=2
            elif p==2:
                assert camera().parent is None;verify()
                bpy.ops.ed.redo();state['phase']=3
            elif p==3:
                assert camera().parent is not None;verify()
                bpy.ops.ed.undo();state['phase']=4
            elif p==4:
                verify();fixture.select(camera())
                bpy.ops.ed.undo_push(message='Before CP upgrade')
                assert bpy.ops.object.fast_camera_visn()=={'FINISHED'}
                verify();assert camera().parent.constraints[0].type=='DAMPED_TRACK'
                assert camera().parent.parent==bpy.context.active_object
                bpy.ops.ed.undo_push(message='CP same Camera upgraded')
                fixture.select(camera());state['phase']=5
            elif p==5:
                shot('cp_same_camera')
                bpy.ops.ed.undo();state['phase']=6
            elif p==6:
                assert camera().parent is None;verify()
                bpy.ops.ed.redo();state['phase']=7
            else:
                assert camera().parent.parent is not None;verify()
                (OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
                os._exit(0)
        return .7
    except Exception:
        (OUT/'result.json').write_text(json.dumps({'ok':False,'phase':state['phase'],'error':traceback.format_exc()}),encoding='utf-8')
        os._exit(1)


bpy.app.timers.register(advance,first_interval=2)
