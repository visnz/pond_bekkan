"""隔离后台：场景过滤、集合解锁/锁回、不改变对象开关、父级限制、保存和生命周期。"""
import importlib,json
from pathlib import Path
import sys
from types import SimpleNamespace
import addon_utils,bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent))
assert addon_utils.enable(ROOT.name,default_set=True)
core=importlib.import_module(ROOT.name+'.core.unselectable_collections')
ui=importlib.import_module(ROOT.name+'.ui.bekkan.unselectable_panel')
OUT=ROOT/'temp'/('unselectable-collections-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True,exist_ok=True)
scene=bpy.context.scene
parent=bpy.data.collections.new('Locked Parent')
scene.collection.children.link(parent)
child=bpy.data.collections.new('Locked Child')
parent.children.link(child)
parent.hide_select=child.hide_select=True
obj=bpy.data.objects.new('Individually Locked Object',None)
child.objects.link(obj)
obj.hide_select=True
obj.hide_render=True
other_scene=bpy.data.scenes.new('Other Scene')
foreign=bpy.data.collections.new('Foreign Locked')
other_scene.collection.children.link(foreign)
foreign.hide_select=True
bpy.context.view_layer.update()

def action(col,action):
    return bpy.ops.collection.manage_unselectable_visn(target_uid=str(col.session_uid),action=action)

def shown(search=''):
    flags,_=ui.BEKKAN_UL_unselectable_collections.filter_items(
        SimpleNamespace(filter_name=search,bitflag_filter_item=1),bpy.context,bpy.data,'collections')
    return {c for c,f in zip(bpy.data.collections,flags) if f}

assert shown()=={parent,child}
assert shown('child')=={child}
assert core.collection_status(bpy.context,child)[0]=='上级禁选'
assert action(child,'EDIT')=={'FINISHED'}
assert child.hide_select and parent.hide_select and not child.bekkan_selection_adjusting
before=(obj.hide_select,obj.hide_viewport,obj.hide_render)
active=bpy.context.view_layer.objects.active
assert action(parent,'EDIT')=={'FINISHED'}
assert not parent.hide_select and parent.bekkan_selection_adjusting
assert bpy.context.view_layer.active_layer_collection.collection==parent
assert action(child,'EDIT')=={'FINISHED'}
assert not child.hide_select and child.bekkan_selection_adjusting
assert bpy.context.view_layer.active_layer_collection.collection==child
assert bpy.context.view_layer.objects.active==active
assert (obj.hide_select,obj.hide_viewport,obj.hide_render)==before
assert shown()=={parent,child}
assert action(child,'LOCK')=={'FINISHED'}
assert child.hide_select and not child.bekkan_selection_adjusting
child.hide_viewport=True
assert core.collection_status(bpy.context,child)[0]=='隐藏'
assert action(child,'EDIT')=={'FINISHED'} and child.hide_select and child.hide_viewport
child.hide_viewport=False
layer=bpy.context.view_layer.layer_collection.children[parent.name].children[child.name]
layer.exclude=True
assert core.collection_status(bpy.context,child)[0]=='视图层外'
assert action(child,'LOCATE')=={'FINISHED'} and layer.exclude and child.hide_select
layer.exclude=False
assert action(child,'EDIT')=={'FINISHED'}
assert action(child,'FORGET')=={'FINISHED'} and child not in shown()
assert not child.hide_select
assert action(parent,'LOCK')=={'FINISHED'}
assert foreign not in shown()
assert action(parent,'EDIT')=={'FINISHED'}
parent_name=parent.name
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'collections.blend'))
bpy.ops.wm.open_mainfile(filepath=str(OUT/'collections.blend'))
parent=bpy.data.collections[parent_name]
assert not parent.hide_select and parent.bekkan_selection_adjusting and parent in shown()
addon_utils.disable(ROOT.name,default_set=True)
assert not hasattr(bpy.types.Collection,'bekkan_selection_adjusting')
assert addon_utils.enable(ROOT.name,default_set=True)
assert parent.bekkan_selection_adjusting and parent in shown()
(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string}),encoding='utf-8')
print('PASS_UNSELECTABLE_COLLECTIONS',bpy.app.version_string)
