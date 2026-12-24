"""把所选 Mesh 的求值后面片按材质写为世界坐标的二进制 STL。"""

import json
import os
from pathlib import Path
import re
import struct
import tempfile

import bpy
from bpy.props import BoolProperty, StringProperty


_TRIANGLE = struct.Struct('<12fH')
_COUNT = struct.Struct('<I')
_INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _safe_stem(name):
    return _INVALID_FILENAME.sub('_', name).strip(' .')[:120].rstrip(' .') or '未命名'


def _output_path(directory, blend_name, material_name, reserved):
    stem = _safe_stem(f'{blend_name}_{material_name}')
    number = 1
    while True:
        suffix = '' if number == 1 else f'_{number:02d}'
        path = directory / f'{stem}{suffix}.stl'
        if not path.exists() and path.name.casefold() not in reserved:
            reserved.add(path.name.casefold())
            return path
        number += 1


def export_by_material(objects, depsgraph, directory, blend_name):
    """返回 ([(材质名, 路径, 三角面数)], 无材质三角面数, 未使用材质槽数)。

    从求值后的 Mesh 读取修改器结果；只使用输入对象，不改场景选择或原网格。
    STL 顶点直接写入 Blender 世界坐标，不做轴向、单位或中心变换。
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise ValueError('导出文件夹不存在')

    files = {}
    reserved = set()
    skipped = 0
    unused_slots = 0
    published = []
    try:
        for obj in objects:
            if obj.type != 'MESH':
                continue
            evaluated = obj.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
            if mesh is None:
                continue
            try:
                mesh.calc_loop_triangles()
                matrix = evaluated.matrix_world
                mirrored = matrix.determinant() < 0
                vertices = mesh.vertices
                materials = mesh.materials
                polygons = mesh.polygons
                # 相当于对每个所选对象先做一轮非破坏式 Remove Unused 检查。
                used_indices = {polygon.material_index for polygon in polygons}
                unused_slots += sum(material is not None and index not in used_indices
                                    for index, material in enumerate(materials))
                for triangle in mesh.loop_triangles:
                    index = polygons[triangle.polygon_index].material_index
                    material = materials[index] if index < len(materials) else None
                    if material is None:
                        skipped += 1
                        continue
                    key = material.as_pointer()
                    if key not in files:
                        path = _output_path(directory, blend_name, material.name, reserved)
                        handle = tempfile.NamedTemporaryFile(mode='w+b', dir=directory,
                                                             prefix='.pond_stl_', suffix='.tmp',
                                                             delete=False)
                        handle.write(b'PondBekkan material STL'.ljust(80, b' '))
                        handle.write(_COUNT.pack(0))
                        files[key] = {'material': material.name, 'path': path,
                                      'temp': Path(handle.name), 'handle': handle, 'count': 0}
                    record = files[key]
                    indices = triangle.vertices
                    a = matrix @ vertices[indices[0]].co
                    b = matrix @ vertices[indices[1 if not mirrored else 2]].co
                    c = matrix @ vertices[indices[2 if not mirrored else 1]].co
                    normal = (b - a).cross(c - a).normalized()
                    record['handle'].write(_TRIANGLE.pack(
                        normal.x, normal.y, normal.z,
                        a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z, 0))
                    record['count'] += 1
                    if record['count'] >= 2 ** 32:
                        raise ValueError(f'{material.name} 的三角面数量超过 STL 上限')
            finally:
                evaluated.to_mesh_clear()

        for record in files.values():
            handle = record['handle']
            handle.seek(80)
            handle.write(_COUNT.pack(record['count']))
            handle.close()
            record['handle'] = None
        for record in files.values():
            # 不覆盖已有导出；同名文件在处理期间出现时也让本批次失败。
            os.rename(record['temp'], record['path'])
            published.append((record['material'], record['path'], record['count']))
        return published, skipped, unused_slots
    except Exception:
        for _, path, _ in published:
            path.unlink(missing_ok=True)
        raise
    finally:
        for record in files.values():
            if record['handle'] is not None:
                record['handle'].close()
            record['temp'].unlink(missing_ok=True)


class EXPORT_MESH_OT_material_stl_visn(bpy.types.Operator):
    bl_idname = 'export_mesh.material_stl_visn'
    bl_label = '按材质导出 STL'
    bl_description = '检查未使用材质槽，再按材质汇总导出；使用修改器结果和世界坐标，不改变原模型'
    bl_options = {'REGISTER'}

    directory: StringProperty(name='导出文件夹', subtype='DIR_PATH', options={'SKIP_SAVE'})
    filter_folder: BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    object_names: StringProperty(default='', options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        meshes = [obj for obj in context.selected_objects if obj.type == 'MESH']
        if context.mode != 'OBJECT':
            cls.poll_message_set('请先切换到物体模式')
            return False
        if not meshes:
            cls.poll_message_set('请至少选择一个 Mesh 对象')
        return bool(meshes)

    def invoke(self, context, _event):
        self.object_names = json.dumps([obj.name for obj in context.selected_objects
                                        if obj.type == 'MESH'], ensure_ascii=False)
        self.directory = (str(Path(bpy.data.filepath).parent) if bpy.data.filepath
                          else str(Path.home()))
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if context.mode != 'OBJECT':
            self.report({'ERROR'}, '请先切换到物体模式')
            return {'CANCELLED'}
        names = json.loads(self.object_names) if self.object_names else [
            obj.name for obj in context.selected_objects if obj.type == 'MESH']
        objects = [bpy.data.objects.get(name) for name in names]
        if not objects or any(obj is None or obj.type != 'MESH' for obj in objects):
            self.report({'ERROR'}, '所选 Mesh 已变化，请重新选择并导出')
            return {'CANCELLED'}
        blend_name = Path(bpy.data.filepath).stem if bpy.data.filepath else '未命名'
        try:
            exported, skipped, unused_slots = export_by_material(
                objects, context.evaluated_depsgraph_get(),
                bpy.path.abspath(self.directory), blend_name)
        except (OSError, ValueError, RuntimeError, OverflowError, struct.error) as exc:
            self.report({'ERROR'}, f'STL 导出失败：{exc}')
            return {'CANCELLED'}
        if not exported:
            self.report({'WARNING'}, f'没有可导出的材质面；检查到 {unused_slots} 个未使用材质槽')
            return {'CANCELLED'}
        count = sum(item[2] for item in exported)
        message = f'已按 {len(exported)} 种材质导出 {len(exported)} 个 STL，共 {count} 个三角面'
        if skipped:
            message += f'；跳过 {skipped} 个无材质三角面'
        if unused_slots:
            message += f'；忽略 {unused_slots} 个未使用材质槽'
        self.report({'INFO'}, message)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(EXPORT_MESH_OT_material_stl_visn)


def unregister():
    bpy.utils.unregister_class(EXPORT_MESH_OT_material_stl_visn)
