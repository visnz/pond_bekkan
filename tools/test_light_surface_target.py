"""隔离测试：既有灯光沿 -Z 命中表面，保位绑定；旧新建路径及失败恢复。"""
import importlib
import json
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
addon = importlib.import_module(ROOT.name)
helper = importlib.import_module(ROOT.name + '.core.light_surface_target')
OUT = ROOT / 'temp' / ('light-surface-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)


def select(obj):
    for other in bpy.context.selected_objects:
        other.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def surface(scene, z, name='Surface'):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-10, -10, 0), (10, -10, 0), (10, 10, 0), (-10, 10, 0)], [], [(0, 1, 2, 3)])
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location.z = z
    return obj


def fixture(parented=False):
    scene = bpy.data.scenes.new('Surface target test')
    bpy.context.window.scene = scene
    back, front = surface(scene, -2, 'Far wall'), surface(scene, 0, 'First wall')
    front.hide_select = True
    front.display_type = 'BOUNDS'
    data = bpy.data.lights.new('Original area', 'AREA')
    data.shape, data.size, data.size_y, data.energy = 'RECTANGLE', 3.25, 1.75, 725
    data.color = (.7, .8, .9)
    data.keyframe_insert(data_path='energy', frame=1)
    light = bpy.data.objects.new('Original light', data)
    scene.collection.objects.link(light)
    light.location = (1, 2, 4)
    light['render_preset'] = 'keep'
    child = bpy.data.objects.new('Light child preset', None)
    scene.collection.objects.link(child)
    child.parent, child.location = light, (.2, .3, -.1)
    if parented:
        parent = bpy.data.objects.new('Original parent', None)
        scene.collection.objects.link(parent)
        parent.location = (2, -1, .5)
        light.parent = parent
        light.matrix_parent_inverse = Matrix.Translation((-2, 1, -.5))
    select(light)
    bpy.context.view_layer.update()
    return scene, light, child, front


def snapshot(light):
    return (light.parent, light.parent_type, light.parent_bone,
            tuple(tuple(row) for row in light.matrix_parent_inverse), helper._p2e_transform_state(light),
            tuple(c.as_pointer() for c in light.constraints),
            tuple(bpy.context.selected_objects), bpy.context.active_object)


def verify_case(parented=False):
    scene, light, child, front = fixture(parented)
    data, uid = light.data, light.session_uid
    old_parent = light.parent
    world, child_world = light.matrix_world.copy(), child.matrix_world.copy()
    count = len(scene.objects)
    assert bpy.ops.object.add_light_with_constraint() == {'FINISHED'}
    target = light.parent
    assert len(scene.objects) == count + 1 and sum(o.type == 'LIGHT' for o in scene.objects) == 1
    assert light.session_uid == uid and light.data == data
    assert target.type == 'EMPTY' and target.parent == old_parent
    assert (target.matrix_world.translation - Vector((1, 2, 0))).length < 1e-5
    assert helper._p2e_matrix_close(light.matrix_world, world)
    assert child.parent == light and helper._p2e_matrix_close(child.matrix_world, child_world)
    assert light.data.energy == 725 and light.data.type == 'AREA' and light.data.size == 3.25
    assert light['render_preset'] == 'keep' and front.hide_select and front.display_type == 'BOUNDS'
    assert bpy.context.active_object == light and light.select_get()
    assert target.get(helper.CONTROL_ROLE) == helper._ROLE
    assert light.constraints[-1].track_axis == 'TRACK_NEGATIVE_Z'
    assert bpy.ops.object.add_light_with_constraint() == {'FINISHED'}
    assert len(scene.objects) == count + 1
    print('PASS parented' if parented else 'PASS same_light_nearest_surface_params_children_and_repeat')


def run():
    addon.register()
    try:
        verify_case()
        verify_case(True)
        scene, light, child, front = fixture()
        wall = surface(scene, 0, 'Vertical wall')
        wall.matrix_world = Matrix.Translation((-2, 0, 0)) @ Matrix.Rotation(1.5707963267948966, 4, 'Y')
        light.rotation_euler.y = 1.5707963267948966
        bpy.context.view_layer.update()
        target, hit, added = helper.bind_existing_light(bpy.context, light)
        assert hit == wall and (target.matrix_world.translation - Vector((-2, 2, 4))).length < 1e-4
        print('PASS rotated_local_minus_z_hits_vertical_wall')
        scene, light, child, front = fixture()
        own = surface(scene, 2, 'Own light helper geometry')
        own.parent = light
        own.matrix_parent_inverse = light.matrix_world.inverted()
        bpy.context.view_layer.update()
        point, hit = helper.first_surface(bpy.context, light)
        assert hit == front and abs(point.z) < 1e-5
        print('PASS skips_own_helper_mesh')
        # 光轴改为朝侧面，水平墙不能命中；不得留下新对象或改动原灯。
        light.rotation_euler.y = 1.5707963267948966
        bpy.context.view_layer.update()
        before, objects = snapshot(light), set(scene.objects)
        assert bpy.ops.object.add_light_with_constraint() == {'CANCELLED'}
        assert snapshot(light) == before and set(scene.objects) == objects
        print('PASS no_hit_keeps_state')
        light.rotation_euler.y = 0
        bpy.context.view_layer.update()
        before = snapshot(light)
        original_close = helper._p2e_matrix_close
        helper._p2e_matrix_close = lambda *args: False
        try:
            assert bpy.ops.object.add_light_with_constraint() == {'CANCELLED'}
        finally:
            helper._p2e_matrix_close = original_close
        assert snapshot(light) == before and set(scene.objects) == objects
        print('PASS constraint_failure_restores_channels_parent_selection_and_constraints')
        # 非灯光原入口仍创建一个 Spot 和一个中心 Empty。
        front.hide_select = False
        select(front)
        count = len(scene.objects)
        assert bpy.ops.object.add_light_with_constraint() == {'FINISHED'}
        created = bpy.context.active_object
        assert created.type == 'LIGHT' and created.data.type == 'SPOT' and len(scene.objects) == count + 2
        assert created.parent.type == 'EMPTY' and created.constraints[-1].target == created.parent
        print('PASS legacy_mesh_creates_spot')
        (OUT / 'result.json').write_text(json.dumps({'ok': True, 'version': bpy.app.version_string}), encoding='utf-8')
    finally:
        addon.unregister()


if __name__ == '__main__':
    run()
