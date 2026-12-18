"""隔离GUI：基础Bump/Normal Map接入、Undo及不可选集合面板/定位。"""
import importlib,json,os,sys,traceback
from pathlib import Path
import addon_utils,bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
addon=importlib.import_module(ROOT.name)
bpy.context.preferences.addons[ROOT.name].preferences.mode='BEKKAN'
addon.ui.apply_mode('BEKKAN')
bpy.context.preferences.view.show_splash=False
md=importlib.import_module(ROOT.name+'.core.material_detail')
uc=importlib.import_module(ROOT.name+'.ui.bekkan.unselectable_panel')
uc.unregister()
uc.BEKKAN_PT_unselectable.bl_options=set()
uc.register()
OUT=ROOT/'temp'/('normal-collections-ui-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
window=bpy.context.window
main=next(a for a in window.screen.areas if a.type=='VIEW_3D')
with bpy.context.temp_override(window=window,area=main):
    bpy.ops.screen.area_split(direction='VERTICAL',factor=.6)
areas=sorted([a for a in window.screen.areas if a.type=='VIEW_3D'],key=lambda a:a.x)
node_area,view_area=areas
node_area.type='NODE_EDITOR'
node_area.spaces.active.tree_type='ShaderNodeTree'
node_area.spaces.active.shader_type='OBJECT'
node_area.spaces.active.show_region_ui=True
view_area.spaces.active.show_region_ui=True
mat=bpy.data.materials.new('Normal Collections UI')
bpy.context.object.data.materials.clear()
bpy.context.object.data.materials.append(mat)
for name,color in (('00_detail_gray',(.3,.3,.3,1)),('00_detail_purple',(.5,.5,1,1))):
    im=bpy.data.images.new(name,width=8,height=8)
    im.generated_color=color
    im.colorspace_settings.name='Non-Color'
mat.material_detail_visn.channel='NORMAL'
mat.material_detail_visn.image_a=bpy.data.images['00_detail_gray']
mat.material_detail_visn.borrow_a=False
col=bpy.data.collections.new('不可选集合测试')
window.scene.collection.children.link(col)
col.hide_select=True
for name,locked in (('成员保持禁选',True),('成员保持可选',False)):
    ob=bpy.data.objects.new(name,None)
    col.objects.link(ob)
    ob.hide_select=locked
state={'phase':0,'ticks':0}

def context(area):
    return bpy.context.temp_override(window=window,area=area,region=next(r for r in area.regions if r.type=='WINDOW'))

def shader():
    return next(n for n in bpy.data.materials['Normal Collections UI'].node_tree.nodes if n.type=='BSDF_PRINCIPLED')

def collection():return bpy.data.collections['不可选集合测试']

def shot(name):
    with bpy.context.temp_override(window=window):
        bpy.ops.screen.screenshot(filepath=str(OUT/(name+'.png')))

def advance():
    try:
        state['ticks']+=1
        assert state['ticks']<60
        with context(node_area):
            phase=state['phase']
            if phase==0:
                for area, category in ((node_area, '别馆'), (view_area, '别馆管理')):
                    next(r for r in area.regions if r.type=='UI').active_panel_category=category
                bpy.ops.ed.undo_push(message='Before basic normal')
                assert bpy.ops.material.detail_visn(action='ADD')=={'FINISHED'}
                bpy.ops.ed.undo_push(message='Basic height connected')
                bpy.ops.node.view_all()
                state['phase']=1
            elif phase==1:
                assert shader().inputs['Normal'].links[0].from_node.type=='BUMP'
                bpy.ops.node.view_all()
                state['phase']='bump_shot'
            elif phase=='bump_shot':
                shot('basic_bump')
                bpy.ops.ed.undo()
                state['phase']=2
            elif phase==2:
                assert not shader().inputs['Normal'].is_linked
                bpy.ops.ed.redo()
                state['phase']=3
            elif phase==3:
                mat=bpy.data.materials['Normal Collections UI']
                record=md.operations(mat)[0]
                md.remove(mat,record['kind'],record['id'])
                mat.material_detail_visn.image_a=bpy.data.images['00_detail_purple']
                mat.material_detail_visn.borrow_a=False
                assert bpy.ops.material.detail_visn(action='ADD')=={'FINISHED'}
                assert shader().inputs['Normal'].links[0].from_node.type=='NORMAL_MAP'
                bpy.ops.node.view_all()
                state['phase']=4
            elif phase==4:
                bpy.ops.node.view_all()
                state['phase']='normal_shot'
            elif phase=='normal_shot':
                shot('basic_normal')
                with context(view_area):
                    assert bpy.ops.collection.manage_unselectable_visn(target_uid=str(collection().session_uid),action='EDIT')=={'FINISHED'}
                    assert not collection().hide_select and collection().bekkan_selection_adjusting
                    assert bpy.context.view_layer.active_layer_collection.collection==collection()
                    assert bpy.data.objects['成员保持禁选'].hide_select
                    assert not bpy.data.objects['成员保持可选'].hide_select
                state['phase']=5
            elif phase==5:
                shot('collection_unlocked')
                with context(view_area):
                    bpy.ops.ed.undo_push(message='Collection unlocked')
                    assert bpy.ops.collection.manage_unselectable_visn(target_uid=str(collection().session_uid),action='LOCK')=={'FINISHED'}
                    bpy.ops.ed.undo_push(message='Collection locked')
                    bpy.ops.ed.undo()
                state['phase']=6
            elif phase==6:
                assert not collection().hide_select and collection().bekkan_selection_adjusting
                bpy.ops.ed.redo()
                state['phase']=7
            elif phase==7:
                assert collection().hide_select and not collection().bekkan_selection_adjusting
                with context(view_area):
                    layer=bpy.context.view_layer.layer_collection.children[collection().name]
                    layer.exclude=True
                    assert bpy.ops.collection.manage_unselectable_visn(target_uid=str(collection().session_uid),action='LOCATE')=={'FINISHED'}
                    assert layer.exclude
                state['phase']=8
            else:
                shot('collection_excluded_located')
                (OUT/'result.json').write_text(json.dumps({**state,'ok':True,'version':bpy.app.version_string},ensure_ascii=False,indent=2),encoding='utf-8')
                os._exit(0)
        return .6
    except Exception:
        (OUT/'result.json').write_text(json.dumps({**state,'ok':False,'error':traceback.format_exc()},ensure_ascii=False,indent=2),encoding='utf-8')
        os._exit(1)

bpy.app.timers.register(advance,first_interval=2)
