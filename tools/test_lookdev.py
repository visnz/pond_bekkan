"""隔离后台：集合/World共用、原生设置复制、求值实例取景、源场景保护及失败回滚。"""
import importlib
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
ld = importlib.import_module(ROOT.name + '.core.lookdev')


def scalar(owner):
    return {prop.identifier: tuple(getattr(owner, prop.identifier)) if getattr(prop, 'is_array', False)
            else getattr(owner, prop.identifier) for prop in owner.bl_rna.properties
            if prop.type in {'BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'}}


def snapshot(scene):
    return {'render': scalar(scene.render), 'image': scalar(scene.render.image_settings),
            'ffmpeg': scalar(scene.render.ffmpeg), 'cycles': scalar(scene.cycles),
            'eevee': scalar(scene.eevee), 'view': scalar(scene.view_settings),
            'display': scalar(scene.display_settings), 'units': scalar(scene.unit_settings)}


def identities():
    return {name: set(getattr(bpy.data, name)) for name in (
        'scenes', 'collections', 'objects', 'meshes', 'worlds', 'lights', 'cameras', 'materials')}


ld.register()
try:
    source = bpy.context.scene
    area = next(area for area in bpy.context.screen.areas if area.type == 'VIEW_3D')
    with bpy.context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
        # 不复制主场景其余内容；测试资产远离原点，并带有求值修改器、嵌套与实例。
        asset = bpy.data.collections.new('Asset')
        child = bpy.data.collections.new('Asset Child')
        source.collection.children.link(asset)
        asset.children.link(child)
        bpy.ops.mesh.primitive_cube_add(size=2, location=(14, -6, 9))
        subject = bpy.context.object
        for collection in list(subject.users_collection):
            collection.objects.unlink(subject)
        child.objects.link(subject)
        subject.rotation_euler = (0.2, 0.3, 0.5)
        modifier = subject.modifiers.new('Array', 'ARRAY')
        modifier.count = 2
        modifier.relative_offset_displace = (1.5, 0, 0)
        contents = bpy.data.collections.new('Instance Contents')
        mesh = subject.data.copy()
        nested = bpy.data.objects.new('Nested geometry', mesh)
        contents.objects.link(nested)
        instance = bpy.data.objects.new('Collection instance', None)
        asset.objects.link(instance)
        instance.instance_type = 'COLLECTION'
        instance.instance_collection = contents
        instance.location = (18, -7, 11)
        bpy.context.view_layer.update()
        bpy.context.view_layer.active_layer_collection = next(
            layer for layer in bpy.context.view_layer.layer_collection.children if layer.collection == asset)
        assert ld.selected_collections(bpy.context) == [asset]
        outliner = SimpleNamespace(scene=source, area=SimpleNamespace(type='OUTLINER'),
                                   selected_ids=[child, asset, subject, source.collection])
        assert ld.selected_collections(outliner) == [asset]
        source.render.engine = 'CYCLES'
        source.cycles.samples = 37
        source.cycles.preview_samples = 19
        source.render.resolution_x, source.render.resolution_y = 1280, 720
        source.render.resolution_percentage = 67
        source.render.fps = 30
        source.render.filepath = '//render/source.png'
        source.render.image_settings.media_type = 'IMAGE'
        source.render.image_settings.file_format = 'PNG'
        source.render.image_settings.color_mode = 'RGBA'
        source.render.image_settings.color_depth = '16'
        source.view_settings.exposure = 0.3
        source.world.use_fake_user = True
        source.frame_set(13, subframe=0.25)
        before = snapshot(source)
        before_objects = {obj: (obj.matrix_world.copy(), tuple(obj.users_collection),
                                obj.select_get(), obj.data) for obj in source.objects}
        before_children = tuple(source.collection.children)
        source_world = source.world
        worlds_before = set(bpy.data.worlds)
        # 新建前主场景的默认Cube也在范围内；新场景必须只用所选集合取景。
        result = bpy.ops.scene.collection_lookdev_visn('EXEC_DEFAULT')
        assert result == {'FINISHED'}
        look = bpy.context.scene
        assert look != source and look.world == source_world
        assert source_world.use_fake_user
        after = snapshot(look)
        assert after == before, {key: (before[key], after[key]) for key in before if before[key] != after[key]}
        assert set(bpy.data.worlds) == worlds_before
        assert (look.frame_current, look.frame_subframe) == (13, 0.25)
        assert look.collection.children.get(asset.name) == asset
        assert all(obj in look.objects[:] for obj in asset.all_objects)
        assert all(obj in asset.all_objects[:] for obj in look.objects if obj in source.objects[:])
        assert snapshot(source) == before and source.world == source_world
        assert tuple(source.collection.children) == before_children
        for obj, (matrix, collections, selected, data) in before_objects.items():
            assert obj.matrix_world == matrix and tuple(obj.users_collection) == collections
            assert obj.select_get(view_layer=source.view_layers[0]) == selected and obj.data == data
        camera = look.camera
        helpers = bpy.context.view_layer.active_layer_collection.collection
        assert helpers != asset and helpers not in source.collection.children[:]
        assert sum(obj.type == 'LIGHT' for obj in helpers.objects) == 3
        backdrop = next(obj for obj in helpers.objects if obj.type == 'MESH')
        assert len(backdrop.data.vertices) == 70 and len(backdrop.data.polygons) == 34
        assert len([obj for obj in helpers.objects if obj.type == 'CAMERA']) == 1
        assert all(polygon.use_smooth for polygon in backdrop.data.polygons)
        assert camera.location.x > 10
        # 所有资产求值实例的包围盒均在镜头内，不计入棚和灯光。
        bpy.context.view_layer.update()
        count = 0
        for item in bpy.context.evaluated_depsgraph_get().object_instances:
            if item.object.original == backdrop or item.object.type not in ld._GEOMETRY_TYPES:
                continue
            for corner in item.object.bound_box:
                uv = world_to_camera_view(look, camera, item.matrix_world @ Vector(corner))
                assert 0.02 < uv.x < 0.98 and 0.02 < uv.y < 0.98 and uv.z > 0, tuple(uv)
            count += 1
        assert count >= 2
        assert not math.isclose(camera.location.length, 0)
        assert backdrop.data.polygons[0].normal.z > 0.99
        assert backdrop.data.polygons[-1].normal.y < -0.99
        print('PASS_LINK_SETTINGS_CAMERA', bpy.app.version_string, count)
        # 双向共享材质/对象引用，不复制模型；副场景新增物体默认进入独立摄影棚。
        assert look.objects[subject.name] == source.objects[subject.name]
        source_world['lookdev_sync_probe'] = 4
        assert look.world['lookdev_sync_probe'] == 4
        del source_world['lookdev_sync_probe']
        # 空集合失败不残留场景/World；主动注入后期失败，验证所有创建的数据可回滚。
        bpy.context.window.scene = source
        empty = bpy.data.collections.new('Empty')
        source.collection.children.link(empty)
        ids_before = identities()
        try:
            ld.create_lookdev(bpy.context, [empty])
            raise AssertionError('Empty collection should fail')
        except ValueError:
            pass
        assert identities() == ids_before and bpy.context.scene == source
        original_camera = ld._camera
        ld._camera = lambda *args: (_ for _ in ()).throw(RuntimeError('Injected failure'))
        try:
            try:
                ld.create_lookdev(bpy.context, [asset])
                raise AssertionError('Expected injected failure')
            except RuntimeError as error:
                assert 'Injected' in str(error)
        finally:
            ld._camera = original_camera
        assert identities() == ids_before and bpy.context.scene == source
        assert snapshot(source) == before
        # Eevee、无World、宽高比与重复调用；新场景保持各自独立，不覆盖旧Lookdev。
        source.render.engine = next(item.identifier for item in
            source.render.bl_rna.properties['engine'].enum_items if 'EEVEE' in item.identifier)
        source.world = None
        source.render.resolution_x, source.render.resolution_y = 720, 1280
        before_eevee = snapshot(source)
        second, camera = ld.create_lookdev(bpy.context, [asset])
        assert second != look and second.world is None and snapshot(second) == before_eevee
        assert second.camera != look.camera
        assert second.objects[subject.name] == subject
        print('PASS_ROLLBACK_EEVEE_REPEAT', bpy.app.version_string)
finally:
    ld.unregister()
print('PASS_LOOKDEV')
