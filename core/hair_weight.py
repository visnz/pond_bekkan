"""按选中网格顶点/对象的世界空间包围盒生成渐变权重顶点组（默认世界 Z 下端=1、上端=0）。"""

import re

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

DEFAULT_BASE_NAME = "头发飘动权重组"
_AXIS_INDEX = {"X": 0, "Y": 1, "Z": 2}


def _next_vgroup_name(obj, base_name=DEFAULT_BASE_NAME):
    """返回下一个递增编号的顶点组名称，如 头发飘动权重组_01、02、03。"""
    prefix = (base_name or DEFAULT_BASE_NAME).strip() or DEFAULT_BASE_NAME
    pattern = re.compile(rf"^{re.escape(prefix)}_(\d+)$")
    existing = {vg.name for vg in obj.vertex_groups}
    max_idx = 0
    for name in existing:
        match = pattern.match(name)
        if match:
            max_idx = max(max_idx, int(match.group(1)))

    idx = max_idx + 1
    while f"{prefix}_{idx:02d}" in existing:
        idx += 1
    return f"{prefix}_{idx:02d}"


def _calc_weight(coord_val, min_val, max_val, invert=False):
    """将坐标线性映射到 [0.0, 1.0]，默认下端(min)=1.0、上端(max)=0.0。"""
    span = max_val - min_val
    if span <= 1e-6:
        return 1.0
    t = (coord_val - min_val) / span if invert else (max_val - coord_val) / span
    return max(0.0, min(1.0, t))


def _assign_edit_mesh_weights(obj, axis_idx, base_name, invert):
    """在编辑模式下为选中顶点写入新的渐变顶点组。返回 (vg_name, count) 或 None。"""
    bm = bmesh.from_edit_mesh(obj.data)
    if not any(v.select for v in bm.verts):
        return None

    vg_name = _next_vgroup_name(obj, base_name)
    vgroup = obj.vertex_groups.new(name=vg_name)
    obj.vertex_groups.active_index = vgroup.index
    vg_index = vgroup.index

    # verify() 可能重分配自定义数据层，必须在收集 BMVert 引用前调用
    deform_layer = bm.verts.layers.deform.verify()
    selected = [v for v in bm.verts if v.select]
    mw = obj.matrix_world
    coords = [(v, (mw @ v.co)[axis_idx]) for v in selected]
    vals = [c for _, c in coords]
    min_val, max_val = min(vals), max(vals)

    for v, val in coords:
        v[deform_layer][vg_index] = _calc_weight(val, min_val, max_val, invert=invert)

    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    return vg_name, len(selected)


def _assign_object_mesh_weights(obj, axis_idx, base_name, invert, selected_only=False):
    """在物体/权重绘制模式下为网格顶点写入新的渐变顶点组。返回 (vg_name, count) 或 None。"""
    verts = obj.data.vertices
    if not verts:
        return None

    target_verts = [v for v in verts if v.select] if selected_only else list(verts)
    if not target_verts:
        return None

    mw = obj.matrix_world
    coords = [(v.index, (mw @ v.co)[axis_idx]) for v in target_verts]
    vals = [c for _, c in coords]
    min_val, max_val = min(vals), max(vals)

    vg_name = _next_vgroup_name(obj, base_name)
    vgroup = obj.vertex_groups.new(name=vg_name)
    obj.vertex_groups.active_index = vgroup.index

    for v_idx, val in coords:
        vgroup.add([v_idx], _calc_weight(val, min_val, max_val, invert=invert), 'REPLACE')

    obj.data.update()
    return vg_name, len(target_verts)


class MESH_OT_hair_flow_weight(bpy.types.Operator):
    bl_idname = "mesh.hair_flow_weight_visn"
    bl_label = "头发飘动权重组"
    bl_description = "按选中头发网格的世界空间包围盒创建渐变权重顶点组（默认 Z 轴下端=1，上端=0）"
    bl_options = {'REGISTER', 'UNDO'}

    base_name: StringProperty(
        name="名称前缀",
        default=DEFAULT_BASE_NAME,
    )  # type: ignore

    axis: EnumProperty(
        name="世界轴向",
        items=[
            ('Z', "Z 轴", "沿世界 Z 轴方向映射权重"),
            ('Y', "Y 轴", "沿世界 Y 轴方向映射权重"),
            ('X', "X 轴", "沿世界 X 轴方向映射权重"),
        ],
        default='Z',
    )  # type: ignore

    invert: BoolProperty(
        name="反转方向",
        description="默认下端(小值)=1、上端(大值)=0；开启后反转",
        default=False,
    )  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'EDIT_MESH', 'PAINT_WEIGHT'}

    def execute(self, context):
        axis_idx = _AXIS_INDEX[self.axis]
        results = []

        if context.mode == 'EDIT_MESH':
            edit_objs = [
                ob for ob in (context.objects_in_mode_unique_data or [context.edit_object])
                if ob is not None and ob.type == 'MESH'
            ]
            for ob in edit_objs:
                res = _assign_edit_mesh_weights(ob, axis_idx, self.base_name, self.invert)
                if res is not None:
                    results.append((ob.name, res[0], res[1]))
            if not results:
                self.report({'WARNING'}, "请先在编辑模式下选中头发网格顶点")
                return {'CANCELLED'}

        elif context.mode == 'PAINT_WEIGHT':
            ob = context.active_object
            if ob is None or ob.type != 'MESH':
                self.report({'WARNING'}, "请先选中一个网格对象")
                return {'CANCELLED'}
            use_mask = bool(getattr(ob.data, "use_paint_mask_vertex", False)
                            or getattr(ob.data, "use_paint_mask", False))
            res = _assign_object_mesh_weights(
                ob, axis_idx, self.base_name, self.invert, selected_only=use_mask
            )
            if res is None:
                self.report({'WARNING'}, "未找到可写入权重的顶点")
                return {'CANCELLED'}
            results.append((ob.name, res[0], res[1]))

        else:
            mesh_objs = [ob for ob in context.selected_objects if ob.type == 'MESH']
            if not mesh_objs and context.active_object and context.active_object.type == 'MESH':
                mesh_objs = [context.active_object]
            if not mesh_objs:
                self.report({'WARNING'}, "请先选中一个或多个网格对象")
                return {'CANCELLED'}
            for ob in mesh_objs:
                res = _assign_object_mesh_weights(ob, axis_idx, self.base_name, self.invert)
                if res is not None:
                    results.append((ob.name, res[0], res[1]))
            if not results:
                self.report({'WARNING'}, "所选网格没有顶点")
                return {'CANCELLED'}

        if len(results) == 1:
            obj_name, vg_name, count = results[0]
            self.report({'INFO'}, f"已在 {obj_name} 创建 {vg_name}（{count} 个顶点）")
        else:
            total = sum(r[2] for r in results)
            self.report({'INFO'}, f"已为 {len(results)} 个对象创建头发飘动权重组（共 {total} 个顶点）")
        return {'FINISHED'}


def register():
    bpy.utils.register_class(MESH_OT_hair_flow_weight)


def unregister():
    bpy.utils.unregister_class(MESH_OT_hair_flow_weight)
