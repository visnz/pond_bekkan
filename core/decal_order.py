"""打开旧工程时清理已退役的贴花层序数据。"""
import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

APPLIED = '_bekkan_decal_applied_offset'


def _bypass_node(tree, node, input_socket):
    source = input_socket.links[0].from_socket if input_socket.is_linked else None
    for output in node.outputs:
        for link in list(output.links):
            if source is not None:
                tree.links.new(source, link.to_socket)
    tree.nodes.remove(node)


def _restore_material(material):
    tree = material.node_tree
    injected = [node for node in tree.nodes
                if (node.type == 'GROUP' and node.get('_bekkan_receiver_input') and node.inputs)
                or (node.type == 'MIX_SHADER' and
                    (node.get('_bekkan_order_shell') or node.get('_bekkan_proxy_hidden')))]
    for node in injected:
        if node.type == 'GROUP':
            _bypass_node(tree, node, node.inputs[0])
        else:
            helpers = [link.from_node for i in (0, 2) for link in node.inputs[i].links
                       if link.from_node.type in {'ATTRIBUTE', 'BSDF_TRANSPARENT'}]
            _bypass_node(tree, node, node.inputs[1])
            for helper in set(helpers):
                if not any(socket.is_linked for socket in helper.outputs):
                    tree.nodes.remove(helper)
    material.pop('_bekkan_receiver_input', None)


@persistent
def migrate_old_order(*_):
    """仅在加载文件或重载插件时，清理旧版生成的数据。"""
    from .decals import is_box

    objects = [obj for obj in bpy.data.objects if obj.is_editable]
    boxes = [obj for obj in objects if is_box(obj)]
    old_groups = set()
    materials = set()
    for obj in objects:
        if obj.type != 'MESH':
            continue
        group = obj.pop('_bekkan_order_stack', None)
        if isinstance(group, bpy.types.ShaderNodeTree):
            old_groups.add(group)
            materials.update(slot.material for slot in obj.material_slots if slot.material)
        if obj.get('_bekkan_decal_proxy'):
            mesh = obj.data
            material = obj.active_material
            bpy.data.objects.remove(obj, do_unlink=True)
            if not mesh.users:
                bpy.data.meshes.remove(mesh)
            if material and material.get('_bekkan_decal_proxy') and not material.users:
                bpy.data.materials.remove(material)
    for box in boxes:
        saved_offset = box.get(APPLIED)
        if saved_offset is not None:
            box.location -= Vector(saved_offset)
            del box[APPLIED]
        for key, attribute in (('_bekkan_proxy_previous_camera', 'visible_camera'),
                               ('_bekkan_proxy_previous_raycast', 'visible_raycast')):
            saved = box.pop(key, None)
            if saved is not None and hasattr(box, attribute):
                setattr(box, attribute, bool(saved))
        for key in ('_bekkan_order_shell', '_bekkan_order_error', '_bekkan_proxy_hidden',
                    '_bekkan_proxy_error', '_bekkan_proxy_serial', '_bekkan_layer_serial'):
            box.pop(key, None)
        materials.update(slot.material for slot in box.material_slots if slot.material)
    for material in materials:
        if material.is_editable and material.node_tree:
            _restore_material(material)
    for group in old_groups:
        if not group.users and group.is_editable:
            bpy.data.node_groups.remove(group)


def register():
    bpy.app.handlers.load_post.append(migrate_old_order)
    bpy.app.timers.register(migrate_old_order, first_interval=0.05)


def unregister():
    if bpy.app.timers.is_registered(migrate_old_order):
        bpy.app.timers.unregister(migrate_old_order)
    bpy.app.handlers.load_post.remove(migrate_old_order)
