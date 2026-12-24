"""空对象安全清理的统一判定；检测和删除共用，保留引用、控制器与明确保留的数据。"""
import bpy

CONTROL_ROLE = 'pond_bekkan_control_role'


def mark_control_empty(obj, role):
    """新建长期使用的控制/数据Empty时调用，未接线或暂时断开引用也不会被清理。"""
    if obj.type != 'EMPTY' or not isinstance(role, str) or not role.strip():
        raise ValueError('控制标记需要空对象及非空用途标识')
    obj[CONTROL_ROLE] = role
    return obj


def _own_use(obj, children):
    if not obj.is_editable or obj.library or obj.override_library:
        return '链接或覆盖数据'
    if obj.data is not None:
        return '带有数据（如参考图片）'
    if obj.instance_type != 'NONE' or obj.instance_collection is not None:
        return '实例控制器'
    if obj.get(CONTROL_ROLE):
        return '脚本控制器：' + str(obj[CONTROL_ROLE])
    if obj.keys():
        return '自定义属性/脚本数据'
    if obj.animation_data is not None or obj.constraints or obj.modifiers:
        return '动画、驱动或约束'
    if obj.use_fake_user or obj.asset_data:
        return '显式保留或资产'
    if obj.parent and obj.parent.type != 'EMPTY':
        return '非Empty对象的辅助子级'
    if any(child.type != 'EMPTY' for child in children):
        return '包含实际对象'
    return ''


def _structural_only(owner, obj, empties):
    """忽略单纯集合归属及待检Empty之间的父子边；额外ID引用一律保留。"""
    if isinstance(owner, bpy.types.Collection):
        member = owner.objects.get(obj.name) == obj
    elif isinstance(owner, bpy.types.Scene):
        # 主集合为内嵌ID；每个已求值视图层的Base也持有一个结构引用。
        # Scene上的自定义ID、节点、驱动等额外引用必须在这两类之外被保留。
        structural = int(owner.collection.objects.get(obj.name) == obj)
        structural += sum(layer.objects.get(obj.name) == obj for layer in owner.view_layers)
        return structural > 0 and owner.user_of_id(obj) == structural
    elif isinstance(owner, bpy.types.Object):
        member = owner in empties and owner.parent == obj
    else:
        return False
    return member and owner.user_of_id(obj) == 1


def classify_empty_objects():
    """全文件引用图仅扫描一次；失败时抛错，调用方不得改用宽松规则继续删除。"""
    objects = tuple(bpy.data.objects)
    empties = {obj for obj in objects if obj.type == 'EMPTY'}
    if not empties:
        return (), {}
    children = {obj: [] for obj in empties}
    for obj in objects:
        if obj.parent in empties:
            children[obj.parent].append(obj)
    users = bpy.data.user_map(subset=empties)
    protected = {}
    for obj in empties:
        reason = _own_use(obj, children[obj])
        if not reason:
            for owner in users.get(obj, ()):
                if not _structural_only(owner, obj, empties):
                    reason = '被引用：' + owner.bl_rna.identifier + ' / ' + owner.name
                    break
        if reason:
            protected[obj] = reason
    # 控制器的整个空父级链都是变换的一部分，不能只保留末端目标。
    pending = list(protected)
    while pending:
        parent = pending.pop().parent
        if parent in empties and parent not in protected:
            protected[parent] = '受保护对象的父级'
            pending.append(parent)
    doomed = tuple(sorted(empties - protected.keys(), key=lambda obj: obj.name))
    return doomed, protected


def remove_unused_empties():
    doomed, protected = classify_empty_objects()
    count = len(doomed)
    if doomed:
        # 父级传播保证没有保留对象的父级在删除列表中；不先改写任何保留对象的变换。
        bpy.data.batch_remove(ids=doomed)
    return count, len(protected)
