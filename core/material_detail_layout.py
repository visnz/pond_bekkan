"""细化层插在输入连线中间，整组节点只沿X轴让位；计划阶段不改图。"""
from collections import defaultdict

from .shader_tools import _node_size


def absolute(node):
    point = node.location.copy()
    parent = node.parent
    while parent:
        point += parent.location
        parent = parent.parent
    return point


def rect(node):
    point = absolute(node)
    width, height = _node_size(node, 1.0)
    return point.x, point.y-height, point.x+width, point.y


def plan(tree, socket, shader, vector_normal=False, half_size=None):
    source = socket.links[0].from_node if socket.is_linked else None
    parents, parent = {None}, source.parent if source else shader.parent
    while parent:
        parents.add(parent)
        parent = parent.parent
    level = shader.parent
    while level not in parents:
        level = level.parent

    def owner(node):
        while node and node.parent != level:
            node = node.parent
        return node

    children, boxes = defaultdict(list), {}
    for node in tree.nodes:
        children[node.parent].append(node)

    def box(node):
        if node not in boxes:
            if node.type == 'FRAME' and children[node]:
                inside = [box(child) for child in children[node]]
                boxes[node] = (min(r[0] for r in inside)-40, min(r[1] for r in inside)-40,
                               max(r[2] for r in inside)+40, max(r[3] for r in inside)+60)
            else:
                boxes[node] = rect(node)
        return boxes[node]

    target, source = owner(shader), owner(source)
    target_box = box(target)
    half_width, half_height, gap = (620 if vector_normal else 500), 480, 90
    if half_size:
        half_width,half_height = max(half_width,half_size[0]),max(half_height,half_size[1])
    if source and source != target:
        source_box = box(source)
        center_x = (source_box[2] + target_box[0]) / 2
        center_y = (source_box[1]+source_box[3]+target_box[1]+target_box[3]) / 4
    else:
        source = None
        center_x = target_box[0] - gap - half_width
        center_y = (target_box[1]+target_box[3]) / 2
    left, right = [], []
    for node in children[level]:
        bounds = box(node)
        side = left if node == source or (node != target and (bounds[0]+bounds[2])/2 < center_x) else right
        side.append(node)
    relevant = lambda node: node in {source, target} or (
        box(node)[3] > center_y-half_height-gap and box(node)[1] < center_y+half_height+gap)
    left_need = max((box(node)[2] - (center_x-half_width-gap) for node in left if relevant(node)), default=0)
    right_need = max(((center_x+half_width+gap)-box(node)[0] for node in right if relevant(node)), default=0)
    shift = max(0, left_need, right_need)
    moves = {node: (node.location.x + (-shift if node in left else shift), node.location.y)
             for node in children[level]} if shift else {}
    # 在用户Frame内部插入时，Frame会向外扩展；外层相邻节点也沿X让位。
    def moved_box(node):
        bounds = box(node)
        delta = moves[node][0]-node.location.x if node in moves else 0
        return bounds[0]+delta, bounds[1], bounds[2]+delta, bounds[3]

    def union(bounds):
        return (min(r[0] for r in bounds)-40, min(r[1] for r in bounds)-40,
                max(r[2] for r in bounds)+40, max(r[3] for r in bounds)+60)

    container = level
    expanded = union([moved_box(node) for node in children[level]] + [
        (center_x-half_width, center_y-half_height, center_x+half_width, center_y+half_height)])
    while container:
        others = [node for node in children[container.parent] if node != container]
        middle = (box(container)[0]+box(container)[2])/2
        left_outer = [node for node in others if (box(node)[0]+box(node)[2])/2 < middle]
        overlaps = lambda node: box(node)[3] > expanded[1]-gap and box(node)[1] < expanded[3]+gap
        push_left = max(0, max((box(node)[2]-(expanded[0]-gap) for node in left_outer if overlaps(node)), default=0))
        push_right = max(0, max((expanded[2]+gap-box(node)[0] for node in others
                               if node not in left_outer and overlaps(node)), default=0))
        for node in others:
            delta = -push_left if node in left_outer else push_right
            if delta:
                moves[node] = (node.location.x+delta, node.location.y)
        expanded = union([expanded] + [moved_box(node) for node in others])
        container = container.parent
    return {'origin':[center_x-(half_width-40), center_y+320], 'parent':level, 'moves':moves,
            'center':(center_x,center_y), 'half_size':(half_width,half_height)}


def apply(layout, frames):
    for node, position in layout['moves'].items():
        node.location = position
    for frame in frames:
        if layout['parent']:
            point = absolute(frame)
            frame.parent = layout['parent']
            frame.location = point-absolute(layout['parent'])
