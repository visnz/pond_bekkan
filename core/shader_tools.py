# 别馆节点脚本：整理材质、合成和几何节点的当前编辑层，其余工具用于材质。
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
import bpy
from . import image_downscale, texture_resolution
from .geometry_tools import current_geometry_tree


_LAYOUT_OUTPUT_TYPES = {'OUTPUT_MATERIAL', 'GROUP_OUTPUT', 'COMPOSITE'}


def current_material_tree(context):
    space = context.space_data
    if (not space or space.type != 'NODE_EDITOR'
            or space.tree_type != 'ShaderNodeTree'
            or getattr(space, 'shader_type', None) != 'OBJECT'
            or not isinstance(getattr(space, 'id', None), bpy.types.Material)):
        return None
    tree = getattr(space, 'edit_tree', None)
    return tree if tree and tree.bl_idname == 'ShaderNodeTree' else None


def current_compositor_tree(context):
    space = context.space_data
    if not space or space.type != 'NODE_EDITOR' or space.tree_type != 'CompositorNodeTree':
        return None
    tree = space.edit_tree
    return tree if tree and tree.bl_idname == 'CompositorNodeTree' else None


def _node_size(node, ui_scale):
    width = max(float(node.width), 32.0)
    dimensions = node.dimensions
    if dimensions.x > 1 and dimensions.y > 1:
        if node.hide:
            return max(dimensions.x / ui_scale, 32), max(dimensions.y / ui_scale, 32)
        # dimensions 含界面缩放，而 width 是节点坐标；用比例换回同一单位。
        return width, max(32, dimensions.y * width / dimensions.x)
    if node.type == 'REROUTE':
        return 32.0, 32.0
    if node.hide:
        return width, 40.0
    # 新建但尚未绘制的节点 dimensions 为 0；采用保守尺寸，不能只看默认 height=100。
    standard = {'TEX_IMAGE': 330, 'MAPPING': 390, 'TEX_COORD': 260,
                'BSDF_PRINCIPLED': 760, 'OUTPUT_MATERIAL': 180,
                'BUMP': 230, 'NORMAL_MAP': 200, 'VALTORGB': 240}
    sockets = sum(not socket.hide and socket.enabled for socket in (*node.inputs, *node.outputs))
    return width, max(float(node.height), standard.get(node.type, 110 + 24 * sockets))


def _owner_at_level(node, parent):
    while node is not None and node.parent != parent:
        node = node.parent
    return node


def _layout_level(nodes, sizes, links, horizontal_gap, vertical_gap, *, frame_layout=False):
    """按到末端的最长距离分列，按下游位置/输入插口顺序排列分支。"""
    outgoing = {node: set() for node in nodes}
    incoming = {node: set() for node in nodes}
    ports = defaultdict(list)
    for source, target, port in links:
        if source != target:
            outgoing[source].add(target)
            incoming[target].add(source)
            ports[source, target].append(port)

    # 先求完整布局，遇到环时取消；不能在半途挪动部分节点。
    degree = {node: len(outgoing[node]) for node in nodes}
    distance = {node: 0 for node in nodes}
    queue = deque(node for node in nodes if degree[node] == 0)
    processed = 0
    while queue:
        target = queue.popleft()
        processed += 1
        for source in incoming[target]:
            distance[source] = max(distance[source], distance[target] + 1)
            degree[source] -= 1
            if degree[source] == 0:
                queue.append(source)
    if processed != len(nodes):
        if frame_layout:
            return _layout_frame_blocks(nodes, sizes, links, outgoing, incoming,
                                        horizontal_gap, vertical_gap)
        raise ValueError('存在循环连线或交叉回连的框架，请先检查连线或调整框架分组')

    # 各个互不相连的网络分开摆放，未连接的备用节点也会保留。
    remaining = set(nodes)
    components = []
    while remaining:
        seed = min(remaining, key=lambda n: n.name)
        connected, pending = set(), [seed]
        while pending:
            node = pending.pop()
            if node in connected:
                continue
            connected.add(node)
            pending.extend((incoming[node] | outgoing[node]) - connected)
        remaining.difference_update(connected)
        components.append(connected)
    components.sort(key=lambda group: (
        not any(n.type in _LAYOUT_OUTPUT_TYPES for n in group),
        -len(group), min(n.name for n in group),
    ))

    positions = {}
    total_width = total_height = 0.0
    for component in components:
        columns = defaultdict(list)
        maximum = max(distance[n] for n in component)
        for node in component:
            columns[maximum - distance[node]].append(node)
        xs, x = {}, 0.0
        for rank in sorted(columns):
            xs[rank] = x
            x += max(sizes[n][0] for n in columns[rank]) + horizontal_gap
        local = {}
        for rank in sorted(columns, reverse=True):
            desired = {}
            for node in columns[rank]:
                targets = outgoing[node]
                if targets:
                    # 插口索引使同接一个 BSDF 的颜色/粗糙度/法线等分支上下有序。
                    anchors = [local[t][1] - min(sizes[t][1] - 24,
                               40 + 22 * min(ports[node, t])) for t in targets]
                    desired[node] = sum(anchors) / len(anchors) + 40
                else:
                    desired[node] = 0.0
            ordered = sorted(columns[rank], key=lambda n: (-desired[n], n.name))
            tops = []
            for index, node in enumerate(ordered):
                top = desired[node]
                if index:
                    previous = ordered[index - 1]
                    top = min(top, tops[-1] - sizes[previous][1] - vertical_gap)
                tops.append(top)
            # 整列平移，均衡贴近下游；节点之间的间距始终保持。
            shift = sum(desired[n] - y for n, y in zip(ordered, tops)) / len(ordered)
            for node, top in zip(ordered, tops):
                local[node] = (xs[rank], top + shift)
        top = max(y for _, y in local.values())
        bottom = min(local[n][1] - sizes[n][1] for n in component)
        for node, (x_node, y_node) in local.items():
            positions[node] = (x_node, y_node - top - total_height)
        total_width = max(total_width, x - horizontal_gap)
        total_height += top - bottom + vertical_gap * 2
    return positions, (total_width, max(0, total_height - vertical_gap * 2))


def _layout_frame_blocks(nodes, sizes, links, outgoing, incoming, horizontal_gap, vertical_gap):
    """把相互可达的布局单元合成一块，块内按名称纵向排放。"""
    visited, finished = set(), []
    for node in nodes:
        if node in visited:
            continue
        visited.add(node)
        pending = [(node, iter(outgoing[node]))]
        while pending:
            current, targets = pending[-1]
            target = next(targets, None)
            if target is None:
                finished.append(current)
                pending.pop()
            elif target not in visited:
                visited.add(target)
                pending.append((target, iter(outgoing[target])))

    owners, blocks, block_sizes = {}, {}, {}
    for node in reversed(finished):
        if node in owners:
            continue
        members, pending = [], [node]
        owners[node] = node
        while pending:
            current = pending.pop()
            members.append(current)
            for source in incoming[current]:
                if source not in owners:
                    owners[source] = node
                    pending.append(source)
        members.sort(key=lambda member: (member.type not in _LAYOUT_OUTPUT_TYPES,
                                         member.name))
        # 沿用真实节点作为计算代表，以保留外围算法的输出优先级。
        representative = members[0]
        blocks[representative] = members
        for member in members:
            owners[member] = representative
        width = max(sizes[member][0] for member in members)
        height = sum(sizes[member][1] for member in members) + vertical_gap * (len(members) - 1)
        block_sizes[representative] = (width, height)

    block_links = [(owners[source], owners[target], port) for source, target, port in links
                   if owners[source] != owners[target]]
    block_positions, size = _layout_level(list(blocks), block_sizes, block_links,
                                         horizontal_gap, vertical_gap)
    positions = {}
    for block, members in blocks.items():
        x, y = block_positions[block]
        for member in members:
            positions[member] = (x, y)
            y -= sizes[member][1] + vertical_gap
    return positions, size


def _check_shader_cycles(nodes, links):
    dependencies = TopologicalSorter()
    for node in nodes:
        dependencies.add(node)
    # Blender 会把闭环中的连线标记为无效，仍需检查这些实际插口连接。
    for link in links:
        dependencies.add(link.to_socket.node, link.from_socket.node)
    try:
        dependencies.prepare()
    except CycleError as error:
        cycle = error.args[1]
        names = [node.name for node in cycle[:6]]
        if len(cycle) > 6:
            names.extend(('…', cycle[-1].name))
        raise ValueError('检测到节点循环连线：' + ' → '.join(names)) from None


def _multi_input_stacks(links):
    """同父框、只连到同一个多输入插口的节点可以作为一组摆放。"""
    by_source = defaultdict(list)
    for link in links:
        by_source[link.from_node].append(link)
    by_input = defaultdict(list)
    for node, outgoing in by_source.items():
        if len(outgoing) != 1 or node.type in {'FRAME', 'REROUTE'}:
            continue
        link = outgoing[0]
        if link.to_socket.is_multi_input and link.is_valid and not link.is_muted:
            by_input[node.parent, link.to_socket].append(link)
    by_parent = defaultdict(list)
    for (parent, _), group in by_input.items():
        if len(group) > 1:
            group.sort(key=lambda link: (-link.multi_input_sort_id, link.from_node.name))
            by_parent[parent].append([link.from_node for link in group])
    return by_parent


def _layout_with_stacks(nodes, sizes, links, stacks, horizontal_gap, vertical_gap):
    if not stacks:
        return _layout_level(nodes, sizes, links, horizontal_gap, vertical_gap, frame_layout=True)

    owners = {}
    offsets = {}
    packed_sizes = sizes.copy()
    for members in stacks:
        lead = members[0]
        widest = max(sizes[n][0] for n in members)
        dx = max(24.0, min(48.0, min(sizes[n][0] for n in members) * 0.2))
        height = drop = 0.0
        for index, node in enumerate(members):
            width, node_height = sizes[node]
            x = widest - width + (len(members) - index - 1) * dx
            owners[node] = lead
            offsets[node] = (x, -drop)
            height = max(height, drop + node_height)
            drop += max(52.0, node_height * 0.44)
        packed_sizes[lead] = (widest + (len(members) - 1) * dx, height)

    units = [node for node in nodes if owners.get(node, node) == node]
    unit_links = [(owners.get(source, source), owners.get(target, target), port)
                  for source, target, port in links]
    positions, size = _layout_level(units, packed_sizes, unit_links, horizontal_gap,
                                   vertical_gap, frame_layout=True)
    positions.update({node: (positions[owners[node]][0] + x, positions[owners[node]][1] + y)
                      for node, (x, y) in offsets.items()})
    return positions, size


def arrange_shader_tree(tree, horizontal_gap=110.0, vertical_gap=65.0, ui_scale=1.0):
    """只改变本层节点位置及框架尺寸，不进入引用的节点组，不改连线/参数。"""
    nodes = list(tree.nodes)
    if not nodes:
        return 0
    node_links = list(tree.links)
    _check_shader_cycles(nodes, node_links)
    stacks = _multi_input_stacks(node_links) if tree.bl_idname == 'GeometryNodeTree' else {}
    children = defaultdict(list)
    for node in nodes:
        children[node.parent].append(node)
    sizes = {n: _node_size(n, max(ui_scale, 0.01)) for n in nodes}
    planned = {}
    frame_sizes = {}
    links = [(link.from_node, link.to_node, list(link.to_node.inputs).index(link.to_socket))
             for link in node_links]

    def plan(parent):
        siblings = children[parent]
        for node in siblings:
            if node.type == 'FRAME' and children[node]:
                size = plan(node)
                header = max(60, float(node.label_size) + 24)
                for child in children[node]:
                    x, y = planned[child]
                    planned[child] = (x + 40, y - header)
                size = (size[0] + 80, size[1] + header + 40)
                if not node.shrink:
                    size = (max(size[0], sizes[node][0]), max(size[1], sizes[node][1]))
                frame_sizes[node] = sizes[node] = size
        level_links = []
        for source, target, port in links:
            source = _owner_at_level(source, parent)
            target = _owner_at_level(target, parent)
            if source in siblings and target in siblings and source != target:
                level_links.append((source, target, port))
        positions, size = _layout_with_stacks(siblings, sizes, level_links, stacks.get(parent),
                                             horizontal_gap, vertical_gap)
        planned.update(positions)
        return size

    plan(None)
    anchor = next((n for n in nodes if n.type in _LAYOUT_OUTPUT_TYPES
                   and getattr(n, 'is_active_output', False)), nodes[0])
    old_anchor = anchor.location_absolute.copy()
    new_anchor = [0.0, 0.0]
    parent = anchor
    while parent:
        x, y = planned[parent]
        new_anchor[0] += x
        new_anchor[1] += y
        parent = parent.parent
    shift = (old_anchor.x - new_anchor[0], old_anchor.y - new_anchor[1])
    before = {n: (n.location.copy(), n.width, n.height) for n in nodes}
    try:
        # parent/连线/节点宽度均保留；框架允许随整理后的内容扩展。
        for node in nodes:
            x, y = planned[node]
            node.location = (x + shift[0], y + shift[1]) if node.parent is None else (x, y)
        for frame, size in frame_sizes.items():
            frame.width, frame.height = size
    except Exception:
        for node, (location, width, height) in before.items():
            node.location = location
            if node.type == 'FRAME':
                node.width, node.height = width, height
        raise
    return len(nodes)


def selected_images_to_non_color(tree):
    images = {n.image for n in tree.nodes if n.select and n.type == 'TEX_IMAGE' and n.image}
    changed = already = skipped = 0
    for image in images:
        if image.colorspace_settings.name == 'Non-Color':
            already += 1
            continue
        if not image.is_editable:
            skipped += 1
            continue
        try:
            image.colorspace_settings.name = 'Non-Color'
            changed += 1
        except (TypeError, RuntimeError):
            skipped += 1
    return changed, already, skipped


def _driver_referenced_nodes(tree, nodes):
    """保护原生驱动变量引用的节点（含其他数据块上的驱动），不执行表达式。"""
    protected = set()
    paths = {node.path_from_id(): node for node in nodes}
    # all_ids 不包含材质等数据块内嵌的节点树，需补上。
    ids = set(bpy.data.all_ids)
    ids.update(getattr(owner, 'node_tree', None) for owner in tuple(ids))
    ids.add(tree)
    for owner in ids:
        animation = getattr(owner, 'animation_data', None)
        for curve in getattr(animation, 'drivers', ()):
            for variable in curve.driver.variables:
                for target in variable.targets:
                    target_id = getattr(target, 'id', None)
                    path = getattr(target, 'data_path', '')
                    if target_id != tree:
                        if (getattr(target_id, 'node_tree', None) != tree
                                or not path.startswith('node_tree.')):
                            continue
                        path = path[len('node_tree.'):]
                    if not path.startswith('nodes['):
                        continue
                    node = next((node for prefix, node in paths.items()
                                 if path == prefix or path.startswith(prefix + '.')
                                 or path.startswith(prefix + '[')), None)
                    if node is None:
                        # 数字下标会因删除别的节点而变化；未知节点路径同样保守保留全树。
                        return set(nodes)
                    protected.add(node)
    return protected


def select_nodes_unrelated_to_output(tree):
    """只选本层没有通向任何输出的节点；不分析常量、组内插口或任意 Python 引用。"""
    nodes = list(tree.nodes)
    outputs = {node for node in nodes
               if node.type.startswith('OUTPUT_') or node.type == 'GROUP_OUTPUT'}
    if not outputs:
        # 没有判断依据时保持原选择，不能把整棵树误当成废弃分支。
        raise ValueError('当前编辑层没有输出节点，已保持原选择')

    incoming = defaultdict(set)
    for link in tree.links:
        # 连线即保留：不根据 mute、is_valid、Mix 常量或当前渲染器做激进裁剪。
        incoming[link.to_node].add(link.from_node)
    required = set()
    pending = list(outputs | _driver_referenced_nodes(tree, nodes))
    while pending:
        node = pending.pop()
        if node in required:
            continue
        required.add(node)
        pending.extend(incoming[node] - required)

    unrelated = {node for node in nodes if node not in required and node.type != 'FRAME'}
    # 替换选择而非追加；零候选也清掉旧选择，避免误删此前选中的有效节点。
    active = tree.nodes.active
    for node in nodes:
        node.select = node in unrelated
    tree.nodes.active = active if active in unrelated else next(
        (node for node in nodes if node in unrelated), None)
    return len(unrelated)


class _MaterialShaderOperator:
    @classmethod
    def poll(cls, context):
        tree = current_material_tree(context)
        if tree is None:
            cls.poll_message_set('请在 Shader Editor 中打开一个材质')
            return False
        if not tree.is_editable:
            cls.poll_message_set('当前节点树为不可编辑的链接数据')
            return False
        return True


class NODE_OT_arrange_material_visn(bpy.types.Operator):
    bl_idname = 'node.arrange_material_visn'
    bl_label = '整理当前节点'
    bl_description = ('按连线从左到右整理当前编辑层；几何节点中接入同一多输入插口的独立分支错位叠放。'
                      '保留连线和参数，支持撤销')
    bl_options = {'REGISTER', 'UNDO'}

    horizontal_gap: bpy.props.FloatProperty(name='水平间距', default=110, min=30, max=1000)
    vertical_gap: bpy.props.FloatProperty(name='垂直间距', default=65, min=30, max=1000)

    @classmethod
    def poll(cls, context):
        tree = current_material_tree(context) or current_compositor_tree(context) or current_geometry_tree(context)
        if tree is None:
            cls.poll_message_set('请打开材质、合成或几何节点树')
            return False
        if not tree.is_editable:
            cls.poll_message_set('当前节点树为不可编辑的链接数据')
            return False
        return True

    def execute(self, context):
        tree = current_material_tree(context) or current_compositor_tree(context) or current_geometry_tree(context)
        try:
            count = arrange_shader_tree(tree, self.horizontal_gap, self.vertical_gap,
                                        max(context.preferences.system.ui_scale, 1.0))
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region:
            with context.temp_override(region=region):
                bpy.ops.node.view_all()
        context.area.tag_redraw()
        self.report({'INFO'}, f'已整理 {count} 个节点，连线和参数保持不变')
        return {'FINISHED'}


class NODE_OT_selected_images_non_color_visn(_MaterialShaderOperator, bpy.types.Operator):
    bl_idname = 'node.selected_images_non_color_visn'
    bl_label = '选中贴图设为 Non-Color'
    bl_description = '将选中的 Image Texture 节点所用图片设为 Non-Color；同一图片的其他材质引用也会同步变化'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        changed, already, skipped = selected_images_to_non_color(current_material_tree(context))
        if not (changed or already or skipped):
            self.report({'WARNING'}, '请先选中带有图片的 Image Texture 节点')
            return {'CANCELLED'}
        self.report({'INFO'}, f'已修改 {changed} 张图片，原本为 Non-Color {already} 张，跳过 {skipped} 张')
        context.area.tag_redraw()
        return {'FINISHED'}


class NODE_OT_select_unrelated_shader_nodes_visn(_MaterialShaderOperator, bpy.types.Operator):
    bl_idname = 'node.select_unrelated_shader_nodes_visn'
    bl_label = '选择与输出无关的节点'
    bl_description = ('选中当前编辑层中未通向任何输出的节点；保留框架及驱动变量引用，'
                      '只选择不删除，支持撤销')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            count = select_nodes_unrelated_to_output(current_material_tree(context))
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        context.area.tag_redraw()
        self.report({'INFO'}, f'已选中 {count} 个与输出无关的节点' if count
                    else '未发现与输出无关的节点，已清空选择')
        return {'FINISHED'}


_classes = (NODE_OT_arrange_material_visn, NODE_OT_selected_images_non_color_visn,
            NODE_OT_select_unrelated_shader_nodes_visn)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    image_downscale.register()
    texture_resolution.register()


def unregister():
    texture_resolution.unregister()
    image_downscale.unregister()
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
