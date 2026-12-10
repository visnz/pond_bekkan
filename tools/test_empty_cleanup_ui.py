"""隔离GUI：清理操作的Undo/Redo保留控制器、父级及原生引用。"""
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
core = importlib.import_module(ROOT.name+'.core.empty_cleanup')
OUT = ROOT/'temp'/('empty-cleanup-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
bpy.context.preferences.view.show_splash = False
window = bpy.context.window
area = next(a for a in window.screen.areas if a.type=='VIEW_3D')
scene = window.scene
for name in ('Protected Parent','Focus','Unwired','Unused Parent','Unused Child'):
    obj = bpy.data.objects.new(name,None)
    scene.collection.objects.link(obj)
scene.objects['Focus'].parent = scene.objects['Protected Parent']
scene.objects['Unused Child'].parent = scene.objects['Unused Parent']
scene.camera.data.dof.focus_object = scene.objects['Focus']
core.mark_control_empty(scene.objects['Unwired'],'future_helper')
state = {'phase':0,'ticks':0}


def verify(deleted):
    assert ('Unused Parent' not in bpy.data.objects) == deleted
    assert ('Unused Child' not in bpy.data.objects) == deleted
    assert scene.camera.data.dof.focus_object == scene.objects['Focus']
    assert scene.objects['Focus'].parent == scene.objects['Protected Parent']
    assert scene.objects['Unwired'][core.CONTROL_ROLE] == 'future_helper'


def advance():
    global scene
    try:
        state['ticks'] += 1
        assert state['ticks'] < 30
        scene = window.scene  # Undo后重新获取RNA，不复用旧ID。
        with bpy.context.temp_override(window=window,area=area,
                                      region=next(r for r in area.regions if r.type=='WINDOW')):
            if state['phase']==0:
                bpy.ops.ed.undo_push(message='Before safe empty cleanup')
                assert bpy.ops.object.delete_empty_null_visn()=={'FINISHED'}
                bpy.ops.ed.undo_push(message='After safe empty cleanup')
                state['phase']=1
            elif state['phase']==1:
                verify(True)
                bpy.ops.ed.undo()
                state['phase']=2
            elif state['phase']==2:
                verify(False)
                bpy.ops.ed.redo()
                state['phase']=3
            else:
                verify(True)
                (OUT/'result.json').write_text(json.dumps({**state,'ok':True,'version':bpy.app.version_string},
                    ensure_ascii=False,indent=2),encoding='utf-8')
                os._exit(0)
        return .5
    except Exception:
        (OUT/'result.json').write_text(json.dumps({**state,'ok':False,'error':traceback.format_exc()},
            ensure_ascii=False,indent=2),encoding='utf-8')
        os._exit(1)


bpy.app.timers.register(advance,first_interval=1)
