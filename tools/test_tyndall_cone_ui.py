"""隔离GUI：真实按钮创建/局部视图/Undo/Redo；可用本机QA缓存检查几何。"""
import importlib, json, os, sys, traceback
from pathlib import Path

import addon_utils, bpy
from mathutils import Vector

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
addon=importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode='BEKKAN'
addon.ui.apply_mode('BEKKAN')
panels=importlib.import_module(ROOT.name+'.ui.bekkan.light_compose_panel')
OUT=ROOT/'temp'/('tyndall-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
state={'step':0,'draws':0}
original=panels.BEKKAN_PT_light_compose.draw
panels.unregister()
panels.BEKKAN_PT_light_compose.bl_options=set()
def draw(self,context):
    original(self,context)
    state['draws']+=1
panels.BEKKAN_PT_light_compose.draw=draw
panels.register()
bpy.context.preferences.view.show_splash=False
area=next(a for a in bpy.context.screen.areas if a.type=='VIEW_3D')
window=bpy.context.window
area.spaces.active.show_region_ui=True
light=bpy.data.objects['Light']
light.data.type='SPOT'
light.location=(0,0,3)
light.rotation_euler=(0,0,0)
light.data.energy=1500
light.data.spot_size=1.1
collection=bpy.data.collections.new('Active Cone Collection')
bpy.context.scene.collection.children.link(collection)
bpy.context.view_layer.update()
bpy.context.view_layer.active_layer_collection=bpy.context.view_layer.layer_collection.children[collection.name]
for o in bpy.context.selected_objects:o.select_set(False)
light.select_set(True)
bpy.context.view_layer.objects.active=light
state['before']=[len(bpy.data.objects),len(bpy.data.meshes),len(bpy.data.materials)]

def finish(error=None):
    (OUT/'result.json').write_text(json.dumps({**state,'ok':error is None,'error':error,
        'version':bpy.app.version_string},ensure_ascii=False,indent=2),encoding='utf-8')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if error is None else 1)

def advance():
    try:
        with bpy.context.temp_override(window=window,area=area,region=next(r for r in area.regions if r.type=='WINDOW')):
            step=state['step']
            if step==0:
                next(r for r in area.regions if r.type=='UI').active_panel_category='别馆'
                bpy.ops.view3d.localview(frame_selected=False)
                bpy.ops.ed.undo_push(message='Before Tyndall Cone')
                assert bpy.ops.object.create_tyndall_cone_visn()=={'FINISHED'}
                cone=bpy.context.active_object
                state['object']=cone.name
                assert cone.local_view_get(area.spaces.active)
                assert cone.parent==light and cone.display_type=='WIRE' and not cone.visible_shadow
                area.spaces.active.region_3d.view_rotation=(Vector((4,-6,3))-Vector((0,0,2))).to_track_quat('Z','Y')
                bpy.ops.view3d.view_selected()
                for other in window.screen.areas:
                    if other.type=='PROPERTIES':other.spaces.active.context='OBJECT'
                qa_dir=os.environ.get('BEKKAN_QA_SCRIPTS')
                if qa_dir:
                    sys.path.insert(0,qa_dir)
                    import qa_check
                    state['qa']=qa_check.run(objects=[cone.name],profile='render',uv=False)
                    assert state['qa']['pass'],state['qa']
                # 脚本驱动需显式提交Undo快照；实际按钮由REGISTER/UNDO处理。
                bpy.ops.ed.undo_push(message='Created Tyndall Cone')
            elif step==1:
                assert state['draws']>0
                bpy.ops.screen.screenshot(filepath=str(OUT/'wire.png'))
                bpy.ops.ed.undo()
            elif step==2:
                assert bpy.data.objects.get(state['object']) is None
                assert [len(bpy.data.objects),len(bpy.data.meshes),len(bpy.data.materials)]==state['before']
                bpy.ops.ed.redo()
            elif step==3:
                cone=bpy.data.objects[state['object']]
                assert cone.parent.name=='Light' and not cone.visible_shadow and cone.display_type=='WIRE'
                assert tuple(cone.location)==tuple(cone.rotation_euler)==(0,0,0)
                assert tuple(cone.scale)==(1,1,1)
                bpy.ops.view3d.localview(frame_selected=False)
                bpy.ops.object.camera_add(location=(5,-7,4))
                camera=bpy.context.active_object
                camera.rotation_euler=(Vector((0,0,2))-camera.location).to_track_quat('-Z','Y').to_euler()
                camera.data.type='ORTHO'
                camera.data.ortho_scale=4.6
                scene=bpy.context.scene
                scene.camera=camera
                # 移出默认方块以获得单一圆锥体积的隔离渲染。
                bpy.data.objects['Cube'].hide_render=True
                scene.world.color=(0,0,0)
                if scene.world.node_tree:
                    for n in scene.world.node_tree.nodes:
                        if n.type=='BACKGROUND':n.inputs['Strength'].default_value=0
                scene.render.engine='CYCLES'
                scene.cycles.device='CPU'
                scene.cycles.samples=24
                scene.cycles.use_denoising=False
                scene.render.resolution_x=scene.render.resolution_y=256
                scene.render.resolution_percentage=100
                scene.render.image_settings.media_type='IMAGE'
                scene.render.image_settings.file_format='PNG'
                scene.render.filepath=str(OUT/'volume.png')
                assert bpy.ops.render.render(write_still=True)=={'FINISHED'}
                image=bpy.data.images.load(scene.render.filepath,check_existing=False)
                state['render_peak']=max(image.pixels[:])
                # 检查RGB，而不是Alpha，确认体积确实获得灯光。
                assert max(v for i,v in enumerate(image.pixels[:]) if i%4!=3)>.01
                bpy.data.images.remove(image)
                for o in bpy.context.selected_objects:o.select_set(False)
                cone.select_set(True)
                bpy.context.view_layer.objects.active=cone
                area.type='NODE_EDITOR'
                area.spaces.active.tree_type='ShaderNodeTree'
                area.spaces.active.shader_type='OBJECT'
            elif step==4:
                cone=bpy.data.objects[state['object']]
                assert area.spaces.active.id==cone.active_material
                assert len(cone.active_material.node_tree.nodes)==7
                bpy.ops.node.view_all()
            elif step==5:
                bpy.ops.screen.screenshot(filepath=str(OUT/'shader.png'))
                bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'tyndall.blend'))
                finish()
        state['step']+=1
        return .8
    except Exception:
        finish(traceback.format_exc())

bpy.app.timers.register(advance,first_interval=2)
