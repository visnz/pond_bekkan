"""独立GUI：五档无标题色框、全局压缩/撤销、JPG弹窗及真实Shader上下文。"""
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
addon = importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode = 'BEKKAN'
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash = False
core = importlib.import_module(ROOT.name+'.core.texture_resolution')
down = importlib.import_module(ROOT.name+'.core.image_downscale')
OUT = ROOT/'temp'/('texture-tools-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
state = {'phase':0,'ticks':0,'draws':0}
live = {}
cls = down.NODE_OT_downscale_selected_images_visn
original_draw = cls.draw
down.unregister()


def draw(self,context):
    state['draws'] += 1
    live['dialog'] = self
    original_draw(self,context)


cls.draw = draw
down.register()
mat = bpy.data.materials.new('Texture Tools Visual Test')
mat.use_fake_user = True
mat.node_tree.nodes.clear()
bpy.context.object.data.materials.clear()
bpy.context.object.data.materials.append(mat)
other = bpy.data.materials.new('Shared Texture User')
other.use_fake_user = True
names = []
for index, (name, size) in enumerate((('Blue', (512,512)), ('Green',(1536,1536)),
                                     ('Yellow',(3000,3000)), ('Red',(4096,4097)),
                                     ('Purple',(8192,8193)))):
    im = bpy.data.images.new(name,width=size[0],height=size[1])
    im.colorspace_settings.name = 'Non-Color'
    node = mat.node_tree.nodes.new('ShaderNodeTexImage')
    node.name = name
    node.image = im
    node.location = (index*360,0)
    node.select = index == 1
    names.append(name)
    if index == 1:
        shared = other.node_tree.nodes.new('ShaderNodeTexImage')
        shared.name = 'Shared'
        shared.image = im
mat.node_tree.nodes.active = mat.node_tree.nodes['Green']
window = bpy.context.window
area = next(a for a in window.screen.areas if a.type=='VIEW_3D')
area.type = 'NODE_EDITOR'
area.spaces.active.tree_type = 'ShaderNodeTree'
area.spaces.active.shader_type = 'OBJECT'
area.spaces.active.show_region_ui = True
before = {name:list(mat.node_tree.nodes[name].location) for name in names}


def tree():
    return bpy.data.materials['Texture Tools Visual Test'].node_tree


def color(node, index):
    return max(abs(a-b) for a,b in zip(node.parent.color, core.BANDS[index][2])) < 1e-5


def screenshot(name):
    with bpy.context.temp_override(window=window):
        bpy.ops.screen.screenshot(filepath=str(OUT/(name+'.png')))


def advance():
    try:
        state['ticks'] += 1
        assert state['ticks'] < 90
        with bpy.context.temp_override(window=window,area=area,
                                      region=next(r for r in area.regions if r.type=='WINDOW')):
            nodes = tree().nodes
            selected = nodes['Green']
            shared = bpy.data.materials['Shared Texture User'].node_tree.nodes['Shared']
            phase = state['phase']
            if phase == 0:
                next(r for r in area.regions if r.type=='UI').active_panel_category='别馆'
                assert bpy.ops.node.mark_texture_resolution_visn() == {'FINISHED'}
                bpy.ops.node.view_all()
                bpy.ops.ed.undo_push(message='Before texture tools compression')
                state['phase'] = 1
            elif phase == 1:
                for index,name in enumerate(names):
                    node = nodes[name]
                    assert color(node,index) and node.parent.label == ''
                    assert max(abs(a-b) for a,b in zip(core._absolute(node),before[name])) < 1e-3
                screenshot('colors')
                assert bpy.ops.node.downscale_selected_images_visn(size='1024',operation='SCALE') == {'FINISHED'}
                bpy.ops.ed.undo_push(message='After global compression and recolor')
                state['phase'] = 2
            elif phase == 2:
                assert tuple(selected.image.size)==(1024,1024) and shared.image==selected.image
                assert color(selected,0) and color(shared,0)
                bpy.ops.ed.undo()
                state['phase'] = 3
            elif phase == 3:
                assert tuple(selected.image.size)==(1536,1536)
                assert color(selected,1) and color(shared,1)
                bpy.ops.ed.redo()
                state['phase'] = 4
            elif phase == 4:
                assert tuple(selected.image.size)==(1024,1024) and color(selected,0)
                assert bpy.ops.node.downscale_selected_images_visn('INVOKE_DEFAULT',operation='JPEG') == {'RUNNING_MODAL'}
                state['phase'] = 5
            elif phase == 5 and state['draws']:
                dialog = live['dialog']
                assert dialog.scope=='ALL' and dialog.operation=='JPEG'
                screenshot('jpg_confirmation')
                assert dialog.execute(bpy.context)=={'FINISHED'}
                assert selected.image==shared.image
                assert bytes(selected.image.packed_file.data).startswith(b'\xff\xd8\xff')
                assert tuple(selected.image.size)==(1024,1024) and color(selected,0)
                (OUT/'result.json').write_text(json.dumps({**state,'ok':True,'version':bpy.app.version_string,
                    'undo_recolor':True,'jpeg_default_all':True},ensure_ascii=False,indent=2),encoding='utf-8')
                os._exit(0)
        return .7
    except Exception:
        (OUT/'result.json').write_text(json.dumps({**state,'ok':False,'error':traceback.format_exc()},
                                                ensure_ascii=False,indent=2),encoding='utf-8')
        os._exit(1)


bpy.app.timers.register(advance,first_interval=2)
