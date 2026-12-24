"""隔离后台：原生引用图/实例/控制标记保护，真实孤立空链删除及错误时停止。"""
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
assert addon_utils.enable(ROOT.name, default_set=True)
core = importlib.import_module(ROOT.name+'.core.empty_cleanup')
checks = importlib.import_module(ROOT.name+'.core.analyzer.checks')
OUT = ROOT/'temp'/('empty-cleanup-'+str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)
protected = []


def new(name, keep=True, collection=None):
    obj = bpy.data.objects.new(name, None)
    (collection or bpy.context.scene.collection).objects.link(obj)
    if keep:
        protected.append(obj)
    return obj


def matrix(obj):
    return tuple(value for row in obj.matrix_world for value in row)


scene = bpy.context.scene
focus = new('Unparented DOF focus')
scene.camera.data.dof.focus_object = focus
scene.camera.data.dof.use_dof = False  # 暂未启用也不能丢失已配置引用。
mapping = new('World mapping')
node = scene.world.node_tree.nodes.new('ShaderNodeTexCoord')
node.object = mapping
group = bpy.data.node_groups.new('Unused nested shader', 'ShaderNodeTree')
group.use_fake_user = True
nested = new('Nested material mapping')
group.nodes.new('ShaderNodeTexCoord').object = nested
mat = bpy.data.materials.new('Mapping material')
mat.node_tree.nodes.new('ShaderNodeGroup').node_tree = group
modifier = new('Array offset')
bpy.context.object.modifiers.new('Offset array', 'ARRAY').offset_object = modifier
constraint = new('Muted constraint target')
c = bpy.context.object.constraints.new('COPY_LOCATION')
c.target, c.mute = constraint, True
armature = bpy.data.armatures.new('Pose armature')
rig = bpy.data.objects.new('Pose rig', armature)
scene.collection.objects.link(rig)
active = bpy.context.object
active.select_set(False)
rig.select_set(True)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
bone = armature.edit_bones.new('Bone')
bone.head, bone.tail = (0,0,0),(0,0,1)
bpy.ops.object.mode_set(mode='OBJECT')
bone_target = new('Bone constraint target')
rig.pose.bones['Bone'].constraints.new('COPY_LOCATION').target = bone_target
driver = new('Driver source')
fc = active.driver_add('location', 0)
var = fc.driver.variables.new()
var.name, var.type = 'control', 'TRANSFORMS'
var.targets[0].id = driver
fc.driver.expression = 'control'
geo = new('Geometry Object input')
gn = bpy.data.node_groups.new('Object input graph','GeometryNodeTree')
gn.interface.new_socket(name='Geometry',in_out='OUTPUT',socket_type='NodeSocketGeometry')
gn.nodes.new('NodeGroupOutput')
gn.nodes.new('GeometryNodeObjectInfo').inputs['Object'].default_value = geo
active.modifiers.new('Object geometry','NODES').node_group = gn
custom_id = new('Scene custom ID')
scene['empty_target'] = custom_id
col = bpy.data.collections.new('Instances')
scene.collection.children.link(col)
collection_id = new('Collection custom ID')
col.objects.link(collection_id)  # 归属 + 额外自定义ID不能被当成单纯归属忽略。
col['empty_target'] = collection_id
instance = new('Collection instance')
instance.instance_type, instance.instance_collection = 'COLLECTION', col
disabled_instance = new('Temporarily disabled instance')
disabled_instance.instance_collection = col
disabled_instance.instance_type = 'NONE'
metadata = new('Script data')
metadata['state'] = 0
marked = new('Unwired controller')
core.mark_control_empty(marked,'future_mapping')
marked.name = 'Renamed controller'
duplicate = marked.copy()
scene.collection.objects.link(duplicate)
protected.append(duplicate)
animated = new('Animated controller')
animated.keyframe_insert('location',frame=1)
own_driver = new('Own driver')
own_driver.driver_add('location',0).driver.expression = '1'
own_constraint = new('Own constraint')
own_constraint.constraints.new('LIMIT_LOCATION')
image_empty = new('Image reference')
image_empty.empty_display_type = 'IMAGE'
image_empty.data = bpy.data.images.new('Reference image',width=4,height=4)
asset = new('Empty asset')
asset.asset_mark()
fake = new('Fake User')
fake.use_fake_user = True
camera_child = new('Legacy camera script display')
camera_child.parent = scene.camera
mesh_parent = new('Mesh holder')
active.parent = mesh_parent
for index in range(3):
    parent = new('Mapping parent '+str(index))
    mapping.parent = parent
    mapping = parent
orphan_parent = new('Unused parent',False)
orphan_child = new('Unused child',False)
orphan_child.parent = orphan_parent
orphans = [orphan_parent, orphan_child, new('Unused leaf',False)]
second_scene = bpy.data.scenes.new('Other scene')
other_orphan = new('Other scene unused',False)
scene.collection.objects.unlink(other_orphan)
second_scene.collection.objects.link(other_orphan)
orphans.append(other_orphan)
cross_scene = new('Cross scene focus')
second_cam = bpy.data.cameras.new('Other camera data')
second_cam.dof.focus_object = cross_scene
second_camera_object = bpy.data.objects.new('Other camera',second_cam)
second_scene.collection.objects.link(second_camera_object)
second_scene.camera = second_camera_object
scene.view_layers.new('Second layer')
for layer in scene.view_layers:
    layer.update()

# 本地链接/Override保护在引用图判定之前成立；实际追加一个只读Empty。
library_source = new('Library Empty',False)
library = OUT/'empty-library.blend'
bpy.data.libraries.write(str(library), {library_source})
bpy.data.objects.remove(library_source,do_unlink=True)
with bpy.data.libraries.load(str(library),link=True) as (_,dst):
    dst.objects = ['Library Empty']
linked = dst.objects[0]
scene.collection.objects.link(linked)
protected.append(linked)
bpy.context.view_layer.update()
before = {obj.name: {'parent':obj.parent.name if obj.parent else None,'matrix':matrix(obj)} for obj in protected}
doomed, reasons = core.classify_empty_objects()
assert set(doomed) == set(orphans), {'doomed':[o.name for o in doomed],
    'unexpected_kept':[(o.name,reasons.get(o)) for o in orphans if o not in doomed],
    'unexpected_deleted':[(o.name,reasons.get(o)) for o in protected if o in doomed]}
assert all(obj in reasons for obj in protected)
assert checks.check_empty_objects(bpy.context) is None  # 大量控制器不得触发“垃圾空物体”告警。

# 引用扫描失败必须取消，不得换旧逻辑删除。
snapshot = {obj.name for obj in bpy.data.objects}
with patch.object(core,'classify_empty_objects',side_effect=RuntimeError('reference map failed')):
    try:
        result = bpy.ops.object.delete_empty_null_visn()
        assert result == {'CANCELLED'}
    except RuntimeError as exc:
        assert 'reference map failed' in str(exc)
assert {obj.name for obj in bpy.data.objects} == snapshot

# 分析器与清理按钮使用一致的候选口径。
for index in range(20):
    orphans.append(new('Unused extra '+str(index),False))
finding = checks.check_empty_objects(bpy.context)
assert finding and finding.count == len(orphans)
removed = {obj.name for obj in orphans}
assert bpy.ops.object.delete_empty_null_visn() == {'FINISHED'}
assert all(name not in bpy.data.objects for name in removed)
for name, old in before.items():
    obj = bpy.data.objects[name]
    assert (obj.parent.name if obj.parent else None) == old['parent']
    assert max(abs(a-b) for a,b in zip(matrix(obj),old['matrix'])) < 1e-5
assert scene.camera.data.dof.focus_object == focus
assert node.object.name == 'World mapping'
assert core.classify_empty_objects()[0] == ()
assert bpy.ops.object.delete_empty_null_visn() == {'FINISHED'}
marked_name = marked.name
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'protected.blend'))
bpy.ops.wm.open_mainfile(filepath=str(OUT/'protected.blend'))
assert bpy.data.objects[marked_name][core.CONTROL_ROLE] == 'future_mapping'
assert core.classify_empty_objects()[0] == ()
(OUT/'result.json').write_text(json.dumps({'ok':True,'version':bpy.app.version_string,
    'removed':len(removed),'protected':len(before),'marker_persists':True}),encoding='utf-8')
print('PASS_EMPTY_CLEANUP',bpy.app.version_string)
