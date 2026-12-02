"""把集合链接到独立 Lookdev 场景；不改源对象、集合、World 和渲染设置。"""
import math

import bpy
from mathutils import Vector


_GEOMETRY_TYPES = {'MESH', 'CURVE', 'SURFACE', 'META', 'FONT', 'VOLUME', 'POINTCLOUD', 'CURVES'}


def _descendants(collection):
    result, pending = set(), [collection]
    while pending:
        item = pending.pop()
        if item not in result:
            result.add(item)
            pending.extend(item.children)
    return result


def selected_collections(context):
    """Outliner 使用选中集合；3D 侧栏使用当前活跃集合，拒绝场景主集合。"""
    scene = getattr(context, 'scene', None)
    if scene is None:
        return []
    allowed = _descendants(scene.collection) - {scene.collection}
    if getattr(context.area, 'type', None) == 'OUTLINER':
        candidates = [item for item in getattr(context, 'selected_ids', ())
                      if isinstance(item, bpy.types.Collection) and item in allowed]
    else:
        layer = getattr(context.view_layer, 'active_layer_collection', None)
        candidates = [layer.collection] if layer and layer.collection in allowed else []
    # 同时选中父集合和子集合时只链接外层，避免在新场景根目录重复出现。
    candidates = list(dict.fromkeys(candidates))
    return [item for item in candidates if not any(
        item in _descendants(other) for other in candidates if other != item)]


def geometry_bounds(depsgraph):
    """新场景链接后求值，包含修改器、集合实例与节点实例；仅用于保守取景。"""
    low, high = Vector((math.inf,) * 3), Vector((-math.inf,) * 3)
    found = False
    for instance in depsgraph.object_instances:
        obj = instance.object
        if obj.type not in _GEOMETRY_TYPES or not instance.show_self:
            continue
        corners = obj.bound_box
        if all(tuple(corner) == (-1.0, -1.0, -1.0) for corner in corners):
            continue
        for corner in corners:
            point = instance.matrix_world @ Vector(corner)
            if not all(math.isfinite(value) for value in point):
                raise ValueError('集合中存在无效几何坐标，无法布置摄影棚')
            for axis in range(3):
                low[axis] = min(low[axis], point[axis])
                high[axis] = max(high[axis], point[axis])
            found = True
    if not found:
        raise ValueError('所选集合没有可见几何体，无法按尺寸创建 Lookdev 环境')
    return low, high


def _aim(obj, target):
    obj.rotation_euler = (target - obj.location).to_track_quat('-Z', 'Y').to_euler()


def _studio(collection, low, high, made):
    center = (low + high) * 0.5
    scale = max(max(high - low), 0.01)
    floor = low.z - scale * 0.005
    bend = high.y + scale * 1.5
    radius = scale
    # 一张连通的开放曲面：地面、1/4圆弧、背板；没有顶部或侧墙。
    profile = [(low.y - scale * 20, floor), (bend, floor)]
    for step in range(1, 33):
        angle = math.pi * 0.5 * step / 32
        profile.append((bend + radius * math.sin(angle),
                        floor + radius * (1 - math.cos(angle))))
    profile.append((bend + radius, high.z + scale * 12))
    vertices = [(center.x + sign * scale * 20, y, z)
                for y, z in profile for sign in (-1, 1)]
    faces = [(index * 2, index * 2 + 1, index * 2 + 3, index * 2 + 2)
             for index in range(len(profile) - 1)]
    mesh = bpy.data.meshes.new('Lookdev 无缝棚')
    made.append(mesh)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    for face in mesh.polygons:
        face.use_smooth = True
    backdrop = bpy.data.objects.new('Lookdev 无缝棚', mesh)
    made.append(backdrop)
    collection.objects.link(backdrop)
    material = bpy.data.materials.new('Lookdev 中性灰')
    made.append(material)
    material.diffuse_color = (0.5, 0.5, 0.5, 1)
    material.use_nodes = True
    shader = next(node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
    shader.inputs['Base Color'].default_value = (0.5, 0.5, 0.5, 1)
    shader.inputs['Roughness'].default_value = 0.65
    mesh.materials.append(material)
    for name, offset, power, size in (
            ('主光', (-3, -4, 4.5), 600, 3),
            ('补光', (4, -2, 2.5), 200, 4),
            ('轮廓光', (0, 3, 4), 400, 2.5)):
        data = bpy.data.lights.new('Lookdev ' + name, 'AREA')
        made.append(data)
        data.energy = power * scale ** 2
        data.shape = 'DISK'
        data.size = size * scale
        light = bpy.data.objects.new(data.name, data)
        made.append(light)
        collection.objects.link(light)
        light.location = center + Vector(offset) * scale
        _aim(light, center)
    return center, scale


def _camera(scene, collection, low, high, center, scale, made):
    data = bpy.data.cameras.new('Lookdev 相机')
    made.append(data)
    data.lens = 50
    data.sensor_width = 36
    data.sensor_fit = 'HORIZONTAL'
    camera = bpy.data.objects.new('Lookdev 相机', data)
    made.append(camera)
    collection.objects.link(camera)
    direction = Vector((1, -2.4, 1.1)).normalized()
    camera.location = center + direction
    _aim(camera, center)
    rotation = camera.rotation_euler.to_quaternion()
    aspect = (scene.render.resolution_x * scene.render.pixel_aspect_x
              / (scene.render.resolution_y * scene.render.pixel_aspect_y))
    tan_x = data.sensor_width / (2 * data.lens)
    tan_y = tan_x / aspect
    distance = scale
    for x in (low.x, high.x):
        for y in (low.y, high.y):
            for z in (low.z, high.z):
                point = rotation.inverted() @ (Vector((x, y, z)) - center)
                distance = max(distance, point.z + 1.3 * abs(point.x) / tan_x,
                               point.z + 1.3 * abs(point.y) / tan_y)
    camera.location = center + direction * distance
    data.clip_start = max(scale * 0.001, 0.00001)
    data.clip_end = max(100, distance + scale * 100)
    scene.camera = camera
    return camera


def create_lookdev(context, collections):
    """使用原生 Copy Settings 创建空场景，失败只移除本次新建的数据。"""
    source = context.scene
    window = context.window
    if not window or not collections or any(item == source.collection for item in collections):
        raise ValueError('请在当前场景中选择具体的资产集合')
    source_layer = context.view_layer
    made = []
    scene = None
    try:
        # 原生 EMPTY 复制引擎/渲染/色彩/单位/帧等设置，不带入合成树、剪辑或主场景对象。
        if 'FINISHED' not in bpy.ops.scene.new(type='EMPTY'):
            raise RuntimeError('Blender 未能创建空场景')
        scene = window.scene
        made.append(scene)
        copied_world = scene.world
        if copied_world and copied_world != source.world:
            made.append(copied_world)
            # 原生复制也可能继承 Fake User，只清本次副本，避免留下无用 World。
            copied_world.use_fake_user = False
        scene.name = 'Lookdev · ' + collections[0].name
        scene.world = source.world  # 明确共用同一个 World 数据块。
        scene['lookdev_source_scene'] = source.name
        for collection in collections:
            scene.collection.children.link(collection)
        scene.frame_set(source.frame_current, subframe=source.frame_subframe)
        window.view_layer.update()
        low, high = geometry_bounds(context.evaluated_depsgraph_get())
        helpers = bpy.data.collections.new('Lookdev 摄影棚')
        made.append(helpers)
        scene.collection.children.link(helpers)
        center, scale = _studio(helpers, low, high, made)
        camera = _camera(scene, helpers, low, high, center, scale, made)
        # 活跃集合指向独立摄影棚，避免之后新增灯光/道具被误加进共享资产集合。
        window.view_layer.active_layer_collection = next(
            layer for layer in window.view_layer.layer_collection.children
            if layer.collection == helpers)
        if copied_world and copied_world != source.world and copied_world.users == 0:
            made.remove(copied_world)
            bpy.data.worlds.remove(copied_world)
        return scene, camera
    except Exception:
        window.scene = source
        window.view_layer = source_layer
        if made:
            bpy.data.batch_remove(ids=made)
        raise


class SCENE_OT_collection_lookdev_visn(bpy.types.Operator):
    bl_idname = 'scene.collection_lookdev_visn'
    bl_label = '创建 Lookdev 场景'
    bl_description = ('链接选中集合（3D侧栏使用活跃集合），复制当前场景渲染参数并共用World；'
                      '创建独立无缝棚、相机和灯光。模型与材质修改会同步到原场景')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if not context.scene or not context.window or context.mode != 'OBJECT':
            cls.poll_message_set('请在物体模式下选择资产集合')
            return False
        if not selected_collections(context):
            cls.poll_message_set('请在大纲中选择资产集合，不能选择场景主集合')
            return False
        return True

    def execute(self, context):
        collections = selected_collections(context)
        if not collections:
            self.report({'ERROR'}, '请先选择资产集合')
            return {'CANCELLED'}
        try:
            scene, camera = create_lookdev(context, collections)
        except (ValueError, RuntimeError, TypeError) as error:
            self.report({'ERROR'}, f'Lookdev 创建失败：{error}')
            return {'CANCELLED'}
        area = context.area if getattr(context.area, 'type', None) == 'VIEW_3D' else next(
            (area for area in context.screen.areas if area.type == 'VIEW_3D'), None)
        if area and area.spaces.active.region_3d:
            area.spaces.active.region_3d.view_perspective = 'CAMERA'
        self.report({'INFO'}, f'已创建 {scene.name}，链接 {len(collections)} 个集合并共用原 World')
        return {'FINISHED'}


def register():
    bpy.utils.register_class(SCENE_OT_collection_lookdev_visn)


def unregister():
    bpy.utils.unregister_class(SCENE_OT_collection_lookdev_visn)
