"""沿网格边界或同符号谷脊延伸选择边。"""

from math import acos, atan2, radians

import bmesh
import bpy


MIN_FEATURE_ANGLE = radians(45)
MAX_TURN = radians(75)


def _signed_dihedral(edge):
    if len(edge.link_faces) != 2:
        return 0.0

    positive_side = []
    negative_side = []
    for face in edge.link_faces:
        loop = next(loop for loop in face.loops if loop.edge == edge)
        side = positive_side if loop.vert == edge.verts[0] else negative_side
        side.append(face.normal)

    direction = (edge.verts[1].co - edge.verts[0].co).normalized()
    dot = max(-1.0, min(1.0, positive_side[0].dot(negative_side[0])))
    return atan2(direction.dot(positive_side[0].cross(negative_side[0])), dot)


def _walk(seed, start_vertex, first_edge, face_count, seed_sign):
    path = [first_edge]
    previous_vertex = start_vertex
    current_vertex = first_edge.other_vert(start_vertex)
    visited = {seed}

    while True:
        incoming = (current_vertex.co - previous_vertex.co).normalized()
        candidates = [edge for edge in current_vertex.link_edges
                      if edge not in visited and len(edge.link_faces) == face_count]
        ranked = []
        for edge in candidates:
            outgoing = (edge.other_vert(current_vertex).co - current_vertex.co).normalized()
            turn = acos(max(-1.0, min(1.0, incoming.dot(outgoing))))
            angle = _signed_dihedral(edge)
            feature_ok = face_count == 1 or angle * seed_sign >= MIN_FEATURE_ANGLE
            if turn <= MAX_TURN and feature_ok:
                ranked.append((turn / MAX_TURN, edge))

        if not ranked:
            break
        ranked.sort(key=lambda item: item[0])
        if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 0.08:
            break

        next_edge = ranked[0][1]
        visited.add(next_edge)
        path.append(next_edge)
        previous_vertex, current_vertex = current_vertex, next_edge.other_vert(current_vertex)
        if current_vertex == start_vertex:
            break

    return path


class MESH_OT_select_signed_ridge_chain(bpy.types.Operator):
    bl_idname = 'mesh.select_signed_ridge_chain_visn'
    bl_label = '沿谷脊线选择'
    bl_description = '从一个边种子沿同符号谷脊或网格边界延伸选择，不修改几何'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.edit_object is not None

    def execute(self, context):
        obj = context.edit_object
        if obj is None or obj.type != 'MESH':
            self.report({'ERROR'}, '请在网格编辑模式下选择一条种子边')
            return {'CANCELLED'}

        bm = bmesh.from_edit_mesh(obj.data)
        selected = [edge for edge in bm.edges if edge.select]
        if len(selected) != 1:
            self.report({'ERROR'}, f'请只选择一条种子边，当前为 {len(selected)} 条')
            return {'CANCELLED'}

        seed = selected[0]
        face_count = len(seed.link_faces)
        if face_count not in (1, 2):
            self.report({'ERROR'}, f'种子边必须是边界边或双面边，当前连接 {face_count} 个面')
            return {'CANCELLED'}

        seed_dihedral = _signed_dihedral(seed)
        seed_sign = 1 if seed_dihedral >= 0 else -1
        left = _walk(seed, seed.verts[0], seed, face_count, seed_sign)
        right = _walk(seed, seed.verts[1], seed, face_count, seed_sign)
        chain = set(left + right)

        for face in bm.faces:
            face.select_set(False)
        for vertex in bm.verts:
            vertex.select_set(False)
        for edge in bm.edges:
            edge.select_set(edge in chain)

        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        kind = '边界' if face_count == 1 else '双面谷脊'
        self.report({'INFO'}, f'已选择 {len(chain)} 条{kind}边')
        return {'FINISHED'}


def register():
    bpy.utils.register_class(MESH_OT_select_signed_ridge_chain)


def unregister():
    bpy.utils.unregister_class(MESH_OT_select_signed_ridge_chain)
