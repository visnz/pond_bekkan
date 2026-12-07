"""别馆贴花：投射盒、表面放置及材质使用关系。"""
from pathlib import Path
import json

import bmesh
import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix
from . import decal_trace

FLAG = "decal_projector"
BASE = "bekkan_decal_base"
GROUP = "bekkan_decal_projection"
DUAL_PROJECTION = "bekkan_decal_dual_projection"
CATALOG_HIDDEN = "_bekkan_decal_material_hidden"
SNAP_STATE = "_bekkan_decal_snap_before"
EDIT_SNAP = dict(use_snap=True, snap_elements={'FACE'}, use_snap_translate=True,
                 use_snap_align_rotation=True, snap_target='ACTIVE', use_snap_selectable=True)


PROJECTION_PORTS = {'UV':'UV 坐标', 'OpacityMultiply':'不透明度遮罩',
                    'Falloff':'边缘衰减', 'Opacity':'朝向衰减'}


def projection_port(sockets, key):
    return sockets.get(PROJECTION_PORTS[key]) or sockets.get(key)


def projection_interface(tree):
    return all(projection_port(tree.interface.items_tree, key) for key in PROJECTION_PORTS)


def localize_projection(tree):
    if not tree.is_editable or not projection_interface(tree):
        return
    for key, translated in PROJECTION_PORTS.items():
        port = tree.interface.items_tree.get(key)
        if port:
            port.name = translated


def is_box(obj):
    if obj.type != 'MESH':
        return False
    attr = obj.data.attributes.get(FLAG)
    return bool(obj.get("bekkan_decal_box") or
                (attr and attr.domain == 'FACE' and attr.data_type == 'FLOAT'))


def projection_material(mat):
    if not mat or not mat.node_tree:
        return False
    if not any(n.type == 'GROUP' for n in mat.node_tree.nodes):
        return False
    todo = [(link.from_socket, ()) for n in mat.node_tree.nodes
            if n.type == 'OUTPUT_MATERIAL' and n.is_active_output
            for socket in n.inputs for link in socket.links]
    seen = set()
    while todo:
        output, parents = todo.pop()
        key = (output, parents)
        if key in seen:
            continue
        seen.add(key)
        node = output.node
        inputs = node.inputs
        if node.mute:
            inputs = [l.from_socket for l in node.internal_links if l.to_socket == output]
        elif node.type == 'GROUP' and node.node_tree:
            tree = node.node_tree
            if (tree.get(GROUP) or
                    projection_interface(tree)
                    and any(n.type in {'MATERIAL_RAYCAST', 'GROUP'} for n in tree.nodes)):
                return True
            parents = (*parents, node)
            inputs = [s for n in tree.nodes if n.type == 'GROUP_OUTPUT' and n.is_active_output
                      for s in n.inputs if s.identifier == output.identifier]
        elif node.type == 'GROUP_INPUT' and parents:
            inputs = [s for s in parents[-1].inputs if s.identifier == output.identifier]
            parents = parents[:-1]
        todo.extend((link.from_socket, parents) for s in inputs for link in s.links)
    return False


_projection_cache = {}


@persistent
def _invalidate_projection_cache(_scene, depsgraph):
    if not _projection_cache:
        return
    for update in depsgraph.updates:
        data = update.id.original
        if isinstance(data, bpy.types.NodeTree):
            _projection_cache.clear()
            return
        if isinstance(data, bpy.types.Material):
            _projection_cache.pop(data.session_uid, None)


def is_projection_cached(mat):
    if not mat:
        return False
    if mat.session_uid not in _projection_cache:
        _projection_cache[mat.session_uid] = projection_material(mat)
    return _projection_cache[mat.session_uid]


def focus_decal_material(scene, mat):
    """UIList 按 bpy.data.materials 中的索引定位，再处理筛选和显示顺序。"""
    if not is_projection_cached(mat):
        return
    index = bpy.data.materials.find(mat.name)
    if index < 0 or bpy.data.materials[index] != mat:
        index = next((i for i, candidate in enumerate(bpy.data.materials) if candidate == mat), -1)
    if index >= 0:
        scene.bekkan_decal_mat_index = index
        scene.bekkan_decal_inspect = mat


class BEKKAN_PG_decal_material(bpy.types.PropertyGroup):
    material: bpy.props.PointerProperty(type=bpy.types.Material)


def keep_decal_material(scene, mat):
    if is_projection_cached(mat):
        if mat.is_editable and CATALOG_HIDDEN in mat:
            del mat[CATALOG_HIDDEN]
        catalog = scene.bekkan_decal_material_catalog
        if not any(entry.material == mat for entry in catalog):
            catalog.add().material = mat


def material_catalog():
    """文件级材质列表，使用状态按实际贴花槽统计。"""
    available = {entry.material for scene in bpy.data.scenes
                 for entry in scene.bekkan_decal_material_catalog if entry.material}
    used = set()
    for obj in bpy.data.objects:
        if not obj.material_slots:
            continue
        materials = {slot.material for slot in obj.material_slots if slot.material}
        box = bool(materials) and is_box(obj)
        if box:
            used.update(materials)
        available.update(mat for mat in materials
                         if (box or (mat.is_editable and not mat.get(CATALOG_HIDDEN))) and is_projection_cached(mat))
    return available, used


def drop_decal_material(mat):
    for scene in bpy.data.scenes:
        if not scene.is_editable:
            continue
        catalog = scene.bekkan_decal_material_catalog
        for index in reversed(range(len(catalog))):
            if catalog[index].material == mat:
                catalog.remove(index)
        if scene.bekkan_decal_inspect == mat:
            scene.bekkan_decal_inspect = None
    # 有非贴花引用或资产标记时只移出列表，保留材质数据。
    if not mat.is_editable:
        return False
    if mat.asset_data or mat.users > int(mat.use_fake_user):
        mat[CATALOG_HIDDEN] = True
        return False
    mat.use_fake_user = False
    _projection_cache.pop(mat.session_uid, None)
    bpy.data.materials.remove(mat, do_unlink=False)
    return True


def flatten_legacy_look(mat):
    """把旧模板的纯静态外观移到材质画布。只迁移能完整保留配置的基础组。"""
    if not mat or not mat.is_editable or not mat.node_tree:
        return
    tree = mat.node_tree
    allowed = {'GROUP_INPUT', 'GROUP_OUTPUT', 'TEX_IMAGE', 'RGB', 'MATH', 'MIX_SHADER', 'BSDF_TRANSPARENT'}
    for group in list(tree.nodes):
        if group.type != 'GROUP' or not group.node_tree:
            continue
        source = group.node_tree
        if not source.name.startswith('Decal · 基础外观') or source.animation_data or tree.animation_data:
            continue
        if not source.interface.items_tree.get('覆盖') or any(n.type not in allowed for n in source.nodes):
            continue
        internal = {}
        for old in source.nodes:
            if old.type in {'GROUP_INPUT','GROUP_OUTPUT'}:
                continue
            n = tree.nodes.new(old.bl_idname)
            internal[old] = n
            n.parent = group.parent
            n.location = group.location + old.location
            n.label = old.label
            n.width = old.width
            for prop in ('image','extension','projection','projection_blend','interpolation','operation','use_clamp','mute'):
                if hasattr(old,prop):
                    setattr(n,prop,getattr(old,prop))
            if old.type == 'TEX_IMAGE':
                for prop in ('frame_duration','frame_start','frame_offset','use_cyclic','use_auto_refresh'):
                    setattr(n.image_user, prop, getattr(old.image_user,prop))
            for a,b in zip(old.inputs,n.inputs):
                if hasattr(a,'default_value'):
                    b.default_value = a.default_value
            if old.type == 'RGB':
                n.outputs[0].default_value = old.outputs[0].default_value
        def index(sockets, socket):
            return list(sockets).index(socket)
        for link in source.links:
            origin = link.from_node
            if origin.type == 'GROUP_INPUT':
                entry = next(s for s in group.inputs if s.identifier == link.from_socket.identifier)
                value = entry.links[0].from_socket if entry.is_linked else entry.default_value
            else:
                value = internal[origin].outputs[index(origin.outputs,link.from_socket)]
            dest = link.to_node
            if dest.type == 'GROUP_OUTPUT':
                port = next(s for s in group.outputs if s.identifier == link.to_socket.identifier)
                targets = [l.to_socket for l in port.links]
            else:
                targets = [internal[dest].inputs[index(dest.inputs,link.to_socket)]]
            for target in targets:
                if isinstance(value,bpy.types.NodeSocket):
                    tree.links.new(value,target)
                else:
                    target.default_value=value
        for port in group.outputs:
            for link in port.links:
                link.to_node.location.x += 800
        tree.nodes.remove(group)


@persistent
def upgrade_looks(*_):
    for tree in list(bpy.data.node_groups):
        if tree.bl_idname=='ShaderNodeTree' and tree.get(DUAL_PROJECTION):
            decal_trace.ensure_trace_routes(tree)
        if tree.bl_idname=='ShaderNodeTree' and (tree.get(GROUP) or tree.name.startswith('DecalsUV')):
            localize_projection(tree)
    for mat in bpy.data.materials:
        if mat.node_tree and any(n.type=='GROUP' and n.node_tree and
                                 n.node_tree.name.startswith('Decal · 基础外观') for n in mat.node_tree.nodes):
            flatten_legacy_look(mat)
    for scene in bpy.data.scenes:
        if not scene.is_editable:
            continue
        for obj in scene.objects:
            if is_box(obj):
                for slot in obj.material_slots:
                    keep_decal_material(scene, slot.material)


def base_material():
    for mat in bpy.data.materials:
        if (mat.get(BASE) and not mat.library and mat.node_tree
                and any(n.type == 'GROUP' and n.node_tree and n.node_tree.get(DUAL_PROJECTION)
                        for n in mat.node_tree.nodes) and projection_material(mat)):
            flatten_legacy_look(mat)
            for node in mat.node_tree.nodes:
                if node.type=='GROUP' and node.node_tree:
                    decal_trace.ensure_trace_routes(node.node_tree)
            return mat
    with bpy.data.libraries.load(str(Path(__file__).with_name('decal_base.blend'))) as (_, dst):
        dst.materials = ['Decal · 基础']
    mat = dst.materials[0]
    if not mat:
        raise RuntimeError("基础贴花材质未能加载")
    mat.diffuse_color = (1, 1, 1, 0.08)
    for n in mat.node_tree.nodes:
        if n.type == 'GROUP' and n.node_tree and projection_interface(n.node_tree):
            n.node_tree[GROUP] = True
            decal_trace.ensure_trace_routes(n.node_tree)
    return mat


def appearance(mat):
    if mat and mat.node_tree:
        for n in mat.node_tree.nodes:
            if n.type == 'GROUP' and n.node_tree and n.node_tree.interface.items_tree.get('覆盖'):
                if any(child.type == 'TEX_IMAGE' for child in n.node_tree.nodes):
                    return n.node_tree
    return None


def collection(scene):
    col = scene.bekkan_decal_collection
    if col and col in tuple(scene.collection.children_recursive):
        if not any(other != scene and col in tuple(other.collection.children_recursive) for other in bpy.data.scenes):
            return col
    col = bpy.data.collections.new("Decals")
    scene.collection.children.link(col)
    scene.bekkan_decal_collection = col
    return col


def select_collection_visible(context):
    col = context.scene.bekkan_decal_collection
    if not col:
        return True
    paths = [context.view_layer.layer_collection]
    while paths:
        layer = paths.pop()
        if layer.exclude or layer.hide_viewport or layer.collection.hide_viewport or layer.collection.hide_select:
            continue
        if layer.collection == col and layer.is_visible:
            return True
        paths.extend(layer.children)
    return col not in tuple(context.scene.collection.children_recursive)


def create_box(scene):
    mat = base_material()
    col = collection(scene)
    folder = getattr(scene, 'bekkan_decal_folder', None)
    if folder in tuple(col.children_recursive):
        col = folder
    mesh = bpy.data.meshes.new("Decal Box")
    bm = bmesh.new()
    try:
        bmesh.ops.create_cube(bm, size=2)
        bm.to_mesh(mesh)
    finally:
        bm.free()
    attr = mesh.attributes.new(FLAG, 'FLOAT', 'FACE')
    attr.data.foreach_set('value', [1.0] * len(mesh.polygons))
    mesh.materials.append(mat)
    obj = bpy.data.objects.new("Decal", mesh)
    obj['bekkan_decal_box'] = True
    if hasattr(obj,'visible_shadow'):
        obj.visible_shadow = False
    obj.show_axis = True
    lock_box(obj, scene)
    obj.show_wire = True
    obj.show_transparent = True
    obj.color = (1, 1, 1, 0.08)
    col.objects.link(obj)
    scene.cycles.transparent_max_bounces = max(scene.cycles.transparent_max_bounces, 32)
    return obj


def select_only(context, objects):
    for obj in context.selected_objects:
        obj.select_set(False)
    for obj in objects:
        obj.select_set(True)
    context.view_layer.objects.active = objects[0]


def show_box_overlay(obj, display='TEXTURED'):
    if obj.display_bounds_type != 'BOX':
        obj.display_bounds_type = 'BOX'
    if obj.display_type != display:
        obj.display_type = display
    if not obj.show_bounds:
        obj.show_bounds = True


def lock_box(obj, scene):
    show_box_overlay(obj, 'BOUNDS')
    locked = scene.bekkan_decal_managed and scene.bekkan_decal_default_lock
    if obj.hide_select != locked:
        obj.hide_select = locked


def end_edit(scene):
    obj = scene.bekkan_decal_edit_object
    scene.bekkan_decal_edit_object = None
    if obj and obj.is_editable:
        lock_box(obj, scene)
        for layer in scene.view_layers if obj.hide_select else ():
            if obj.name in layer.objects:
                obj.select_set(False, view_layer=layer)
                if layer.objects.active == obj:
                    layer.objects.active = None
    restore_snap(scene)


def restore_snap(scene):
    saved = scene.pop(SNAP_STATE, None)
    if saved:
        for key, value in json.loads(saved).items():
            setattr(scene.tool_settings, key, set(value) if key == 'snap_elements' else value)


def apply_edit_snap(scene):
    if not scene.bekkan_decal_snap:
        restore_snap(scene)
        return
    settings = scene.tool_settings
    if SNAP_STATE not in scene:
        scene[SNAP_STATE] = json.dumps({k: sorted(settings.snap_elements) if k == 'snap_elements'
                                        else getattr(settings, k) for k in EDIT_SNAP})
    for key, value in EDIT_SNAP.items():
        setattr(settings, key, value)


def activate(context, obj):
    scene = context.scene
    if obj.name not in context.view_layer.objects:
        context.view_layer.update()
    if obj.name not in context.view_layer.objects or not obj.visible_get(view_layer=context.view_layer):
        raise ValueError("请先显示此对象及其集合")
    if not obj.is_editable:
        raise ValueError("链接对象无法编辑")
    previous = scene.bekkan_decal_edit_object
    locked = obj.hide_select
    obj.hide_select = False
    if obj not in context.selectable_objects:
        obj.hide_select = locked
        raise ValueError("请检查集合禁选和局部视图")
    if previous != obj:
        end_edit(scene)
    for slot in obj.material_slots:
        keep_decal_material(scene, slot.material)
    focus_decal_material(scene, obj.active_material)
    scene.bekkan_decal_edit_object = obj
    show_box_overlay(obj)
    apply_edit_snap(scene)
    select_only(context, [obj])
    if not bpy.app.timers.is_registered(_watch_edit):
        bpy.app.timers.register(_watch_edit, first_interval=0.12)


def _watch_edit():
    editing = False
    for scene in bpy.data.scenes:
        if not scene.bekkan_decal_edit_object and SNAP_STATE not in scene:
            continue
        obj = scene.bekkan_decal_edit_object
        if obj and any(w.scene == scene and w.view_layer.objects.active == obj
                       and obj.select_get(view_layer=w.view_layer) for w in bpy.context.window_manager.windows):
            editing = True
        else:
            end_edit(scene)
    return 0.12 if editing else None


@persistent
def _sync_boxes(scene, depsgraph):
    if not scene.bekkan_decal_managed:
        return
    for update in depsgraph.updates:
        obj = update.id.original
        if (isinstance(obj, bpy.types.Object) and obj.is_editable and is_box(obj)
                and not any(s.bekkan_decal_edit_object == obj for s in bpy.data.scenes)):
            lock_box(obj, scene)


@persistent
def reset_editing(*_):
    _projection_cache.clear()
    for scene in bpy.data.scenes:
        if SNAP_STATE in scene or scene.bekkan_decal_edit_object:
            end_edit(scene)
        if scene.bekkan_decal_managed:
            sync_lock_setting(scene, None)
    return None


def sync_lock_setting(scene, context):
    for obj in scene.objects:
        if is_box(obj) and obj.is_editable and obj != scene.bekkan_decal_edit_object:
            lock_box(obj, scene)


def sync_management(scene, context):
    if not scene.bekkan_decal_managed:
        end_edit(scene)
        from .decal_folders import restore_solos
        restore_solos(scene)
    sync_lock_setting(scene, context)


def sync_snap_setting(scene, context):
    if scene.bekkan_decal_managed and scene.bekkan_decal_edit_object:
        apply_edit_snap(scene)


def active_receiver(context):
    obj = context.active_object
    if not obj or not obj.select_get():
        return None
    return obj.parent if is_box(obj) else obj


class BEKKAN_OT_decal_place(bpy.types.Operator):
    bl_idname = "object.place_decal_visn"
    bl_label = "添加贴花"
    bl_description = "在活跃物体原点创建贴花，沿物体局部 Z 轴对齐"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if not context.scene.bekkan_decal_managed or context.mode != 'OBJECT' or not active_receiver(context):
            cls.poll_message_set("请选中一个接收物体")
            return False
        return True

    def execute(self, context):
        scene = context.scene
        target = active_receiver(context)
        if not select_collection_visible(context):
            self.report({'WARNING'}, "请先显示贴花集合")
            return {'CANCELLED'}
        old_bounces = scene.cycles.transparent_max_bounces
        obj = create_box(scene)
        obj.name = "Decal" + target.name
        obj.parent = target
        # 直接使用父空间，不用逆矩阵抵消父变换。新盒保持本地 P/R=0、S=1。
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.matrix_basis = Matrix.Identity(4)
        try:
            activate(context, obj)
        except (ValueError, RuntimeError) as exc:
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if not mesh.users:
                bpy.data.meshes.remove(mesh)
            scene.cycles.transparent_max_bounces = old_bounces
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class BEKKAN_OT_decal_manage(bpy.types.Operator):
    bl_idname = "object.manage_decal_visn"
    bl_label = "管理贴花"
    bl_options = {'UNDO'}
    action: bpy.props.EnumProperty(items=[(k, label, '') for k, label in (
        ('SELECT','选中'), ('COPY','复制'), ('DELETE','删除'), ('USERS','选择材质用户'),
        ('UNIQUE','独立材质'), ('ASSIGN','应用材质'), ('MATERIAL_DELETE','删除闲置贴花材质'),
        ('FINISH','结束编辑'))])
    target: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, properties):
        target = properties.target
        return {
            'COPY': f'复制「{target}」到原文件夹，共用材质，并进入副本编辑',
            'DELETE': f'从当前场景删除贴花「{target}」，操作可撤销',
            'SELECT': f'激活「{target}」，启用面吸附',
            'FINISH': '结束贴花编辑，显示为包围盒并恢复吸附',
            'USERS': f'选择当前视图中使用「{target}」的可选对象',
            'ASSIGN': f'将「{target}」应用到当前贴花',
            'MATERIAL_DELETE': f'从列表移除「{target}」，材质无其他用途时删除数据',
        }.get(properties.action, '管理贴花')

    def execute(self, context):
        if not context.scene.bekkan_decal_managed or context.mode != 'OBJECT':
            return {'CANCELLED'}
        scene = context.scene
        obj = context.active_object
        if self.action == 'FINISH':
            editing = scene.bekkan_decal_edit_object
            if editing:
                focus_decal_material(scene, editing.active_material)
            end_edit(scene)
            return {'FINISHED'}
        if self.action in {'USERS', 'ASSIGN', 'MATERIAL_DELETE'}:
            mat = bpy.data.materials.get(self.target)
            available, used = material_catalog()
            if mat not in available:
                return {'CANCELLED'}
            if self.action == 'MATERIAL_DELETE':
                if mat in used:
                    self.report({'WARNING'}, '还有贴花使用这个材质')
                    return {'CANCELLED'}
                if not drop_decal_material(mat):
                    self.report({'INFO'}, '已移出贴花列表，材质仍有其他用途')
            elif self.action == 'USERS':
                focus_decal_material(scene, mat)
                users = [o for o in context.selectable_objects if any(s.material == mat for s in o.material_slots)]
                if not users:
                    self.report({'INFO'}, "当前视图层的材质使用对象均被隐藏或禁选")
                    return {'FINISHED'}
                select_only(context, users)
            elif obj and is_box(obj) and obj.is_editable and obj.material_slots:
                slot = obj.material_slots[obj.active_material_index]
                previous = slot.material
                if slot.link == 'DATA' and obj.data.users > 1:
                    slot.link = 'OBJECT'
                slot.material = mat
                keep_decal_material(scene, previous)
                keep_decal_material(scene, mat)
                focus_decal_material(scene, mat)
            else:
                return {'CANCELLED'}
            return {'FINISHED'}
        obj = scene.objects.get(self.target)
        if not obj or (self.action != 'SELECT' and (not is_box(obj) or not obj.is_editable)):
            return {'CANCELLED'}
        if self.action == 'SELECT':
            if is_box(obj):
                try:
                    activate(context, obj)
                except ValueError as exc:
                    self.report({'WARNING'}, str(exc))
                    return {'CANCELLED'}
                return {'FINISHED'}
            if obj not in context.selectable_objects:
                self.report({'WARNING'}, "对象在当前视图层隐藏或禁选")
                return {'CANCELLED'}
            select_only(context,[obj])
        elif self.action == 'COPY':
            if not select_collection_visible(context):
                self.report({'WARNING'}, "请先显示贴花集合")
                return {'CANCELLED'}
            copy = obj.copy()
            copy.data = obj.data.copy()
            root = collection(scene)
            destinations = [c for c in obj.users_collection if c == root or c in tuple(root.children_recursive)]
            for col in destinations or [root]:
                col.objects.link(copy)
            try:
                activate(context, copy)
            except (ValueError, RuntimeError) as exc:
                mesh = copy.data
                bpy.data.objects.remove(copy, do_unlink=True)
                if not mesh.users:
                    bpy.data.meshes.remove(mesh)
                self.report({'WARNING'}, str(exc))
                return {'CANCELLED'}
        elif self.action == 'DELETE':
            for col in list(obj.users_collection):
                if col == scene.collection or col in tuple(scene.collection.children_recursive):
                    if any(s != scene and (col == s.collection or col in tuple(s.collection.children_recursive)) for s in bpy.data.scenes):
                        self.report({'WARNING'}, "对象集合被共享，请先在当前场景独立集合")
                        return {'CANCELLED'}
            from .decal_folders import restore
            for layer in scene.view_layers:
                if layer.bekkan_decal_solo_object == obj:
                    restore(layer)
            if scene.bekkan_decal_edit_object == obj:
                end_edit(scene)
            for slot in obj.material_slots:
                keep_decal_material(scene, slot.material)
            if len(obj.users_scene) == 1:
                mesh = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                if not mesh.users:
                    bpy.data.meshes.remove(mesh)
            else:
                for col in list(obj.users_collection):
                    if col == scene.collection or col in tuple(scene.collection.children_recursive):
                        col.objects.unlink(obj)
        elif self.action == 'UNIQUE':
            mat = obj.active_material
            if not mat:
                return {'CANCELLED'}
            independent = mat.copy()
            independent.pop(BASE, None)
            shared = appearance(mat)
            if shared:
                separate = shared.copy()
                for n in independent.node_tree.nodes:
                    if n.type == 'GROUP' and n.node_tree == shared:
                        n.node_tree = separate
            slot = obj.material_slots[obj.active_material_index]
            if slot.link == 'DATA' and obj.data.users > 1:
                slot.link = 'OBJECT'
            slot.material = independent
            keep_decal_material(scene, mat)
            keep_decal_material(scene, independent)
            focus_decal_material(scene, independent)
        return {'FINISHED'}


_classes = (BEKKAN_PG_decal_material, BEKKAN_OT_decal_place, BEKKAN_OT_decal_manage)


def _list_activate(scene, context):
    region = context.region
    if (not region or region.type != 'UI' or not context.area
            or context.area.type != 'VIEW_3D' or context.mode != 'OBJECT'):
        return
    index = scene.bekkan_decal_index
    if 0 <= index < len(scene.objects):
        obj = scene.objects[index]
        if is_box(obj) and scene.bekkan_decal_edit_object != obj:
            bpy.ops.object.manage_decal_visn(action='SELECT', target=obj.name)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.bekkan_decal_managed = bpy.props.BoolProperty(name='启用贴花管理', default=True,
        description='关闭时结束编辑，释放贴花供原生多选、移动或删除', update=sync_management)
    bpy.types.Scene.bekkan_decal_snap = bpy.props.BoolProperty(name='编辑时启用面吸附', default=True,
        description='通过面板编辑贴花时临时启用面吸附', update=sync_snap_setting)
    bpy.types.Scene.bekkan_decal_default_lock = bpy.props.BoolProperty(name='Decals 默认不可选', default=True,
        description='关闭后可在视图中同时选择多张贴花', update=sync_lock_setting)
    bpy.types.Scene.bekkan_decal_collection = bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.Scene.bekkan_decal_index = bpy.props.IntProperty(min=0, update=_list_activate)
    bpy.types.Scene.bekkan_decal_mat_index = bpy.props.IntProperty()
    bpy.types.Scene.bekkan_decal_material_catalog = bpy.props.CollectionProperty(type=BEKKAN_PG_decal_material)
    bpy.types.Scene.bekkan_decal_inspect = bpy.props.PointerProperty(type=bpy.types.Material)
    bpy.types.Scene.bekkan_decal_user_index = bpy.props.IntProperty()
    bpy.types.Scene.bekkan_decal_edit_object = bpy.props.PointerProperty(type=bpy.types.Object)
    bpy.app.handlers.depsgraph_update_post.append(_invalidate_projection_cache)
    bpy.app.handlers.depsgraph_update_post.append(_sync_boxes)
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        handlers.append(reset_editing)
    bpy.app.handlers.load_post.append(upgrade_looks)
    bpy.app.timers.register(upgrade_looks, first_interval=.15)
    bpy.app.timers.register(reset_editing, first_interval=0.1)


def unregister():
    bpy.app.handlers.load_post.remove(upgrade_looks)
    for callback in (reset_editing, _watch_edit, upgrade_looks):
        if bpy.app.timers.is_registered(callback):
            bpy.app.timers.unregister(callback)
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        handlers.remove(reset_editing)
    bpy.app.handlers.depsgraph_update_post.remove(_invalidate_projection_cache)
    bpy.app.handlers.depsgraph_update_post.remove(_sync_boxes)
    reset_editing()
    del bpy.types.Scene.bekkan_decal_edit_object
    for name in ('bekkan_decal_managed', 'bekkan_decal_snap', 'bekkan_decal_default_lock', 'bekkan_decal_user_index', 'bekkan_decal_inspect', 'bekkan_decal_mat_index', 'bekkan_decal_material_catalog', 'bekkan_decal_index', 'bekkan_decal_collection'):
        delattr(bpy.types.Scene,name)
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
