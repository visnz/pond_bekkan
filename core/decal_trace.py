"""共享投影组的静态求交档位；只编译当前节点引用的5/10/15次链。"""
import math

import bpy

BUDGETS = (5, 10, 15)
DEFAULT_BUDGET = 10
BUDGET = '_bekkan_decal_trace_budget'
CORE = '_bekkan_decal_trace_core'
VERSION = '_bekkan_decal_trace_routes'
LABEL = 'Cycles 求交次数 · 下拉选择 5 / 10 / 15 次'
STATE = ('Origin', 'Remaining', 'Position', 'Normal', 'Valid')
ANGLE_VERSION = '_bekkan_decal_angle_limit'
ANGLE_SOCKET = '最大投影夹角'
RANGE_VERSION = '_bekkan_decal_parameter_ranges'
RANGES = (
    ('边缘衰减','Falloff',0.0,0.99,
     '沿贴花盒Z深度，在上下边界渐隐。调大：淡出区更窄；调小：淡出区更宽。0.9表示最后约10%的深度渐隐。'),
    ('朝向衰减','Opacity',0.01,1.0,
     '倾斜接收面的渐隐程度。调大：斜面更早变淡；调小：只有接近垂直才明显变淡。最大投影夹角另行控制硬截断。'),
)


def _ports(tree, direction):
    return {s.name for s in tree.interface.items_tree
            if s.item_type == 'SOCKET' and s.in_out == direction}


def receiver_node(projection):
    for node in projection.nodes:
        tree = node.node_tree if node.type == 'GROUP' else None
        if (tree and {'Position','Direction','Length','Bias'} <= _ports(tree,'INPUT')
                and {'Hit Position','Hit Normal','Is Hit'} <= _ports(tree,'OUTPUT')):
            return node
    return None


def _step_tree(template):
    for node in template.nodes:
        tree = node.node_tree if node.type == 'GROUP' else None
        if (tree and set(STATE) <= _ports(tree,'INPUT') and set(STATE) <= _ports(tree,'OUTPUT')
                and any(n.bl_idname == 'ShaderNodeRaycast' for n in tree.nodes)):
            return tree
    raise ValueError('未找到现有的单次贴花求交组')


def _build(template, core, count):
    tree = template.copy()  # 继承插口identifier，切换档位时保留外部连线与参数。
    tree.name = f'贴花求交 · {count}次'
    tree.nodes.clear()
    tree[BUDGET], tree[CORE], tree[VERSION] = count, core, 1
    tree.use_fake_user = True
    entry = tree.nodes.new('NodeGroupInput')
    entry.location = (-300,0)
    previous = None
    for index in range(count):
        node = tree.nodes.new('ShaderNodeGroup')
        node.node_tree = core
        node.name = f'Trace {index+1:02d}'
        node.label = f'第 {index+1} 次求交'
        node.width, node.location = 210, (index*260,0)
        if previous:
            for key in STATE:
                tree.links.new(previous.outputs[key],node.inputs[key])
        else:
            tree.links.new(entry.outputs['Position'],node.inputs['Origin'])
            tree.links.new(entry.outputs['Length'],node.inputs['Remaining'])
        for key in ('Direction','Bias'):
            tree.links.new(entry.outputs[key],node.inputs[key])
        previous = node
    output = tree.nodes.new('NodeGroupOutput')
    output.is_active_output = True
    output.location = (count*260,0)
    for dest,origin in (('Hit Position','Position'),('Hit Normal','Normal'),('Is Hit','Valid')):
        tree.links.new(previous.outputs[origin],output.inputs[dest])
    return tree


def _assign(node, tree):
    values = {socket.identifier:list(socket.default_value) if hasattr(socket.default_value,'__len__')
              and not isinstance(socket.default_value,str) else socket.default_value
              for socket in node.inputs if hasattr(socket,'default_value')}
    node.node_tree = tree
    for socket in node.inputs:
        if socket.identifier in values:
            socket.default_value = values[socket.identifier]
    node.label, node.width = LABEL, 340


def ensure_trace_routes(projection):
    """只升级双引擎模板；已有合法档位保留，原单次求交算法继续共用。"""
    if not projection.is_editable or not projection.get('bekkan_decal_dual_projection'):
        return None
    node = receiver_node(projection)
    if node is None:
        return None
    template = node.node_tree
    core = _step_tree(template)
    options, created = {}, []
    original, label, width = template, node.label, node.width
    try:
        for count in BUDGETS:
            choice = next((tree for tree in bpy.data.node_groups
                           if tree.get(BUDGET)==count and tree.get(CORE)==core
                           and tree.get(VERSION)==1),None)
            if choice is None:
                choice = _build(template,core,count)
                created.append(choice)
            options[count] = choice
        selected = template.get(BUDGET,DEFAULT_BUDGET)
        selected = selected if selected in BUDGETS else DEFAULT_BUDGET
        if node.node_tree != options[selected] or node.label != LABEL:
            _assign(node,options[selected])
        if not projection.get(VERSION):
            node.location.x -= 350
            node.location.y -= 260
        projection[VERSION] = 1
        ensure_angle_limit(projection)
        ensure_parameter_ranges(projection)
        return {'node':node,'options':options,'budget':selected}
    except Exception:
        _assign(node,original)
        node.label,node.width = label,width
        for tree in created:
            if tree.users-int(tree.use_fake_user)==0:
                bpy.data.node_groups.remove(tree)
        raise


def set_trace_budget(projection, count):
    if count not in BUDGETS:
        raise ValueError('贴花求交次数只能选5、10或15')
    route = ensure_trace_routes(projection)
    if route is None:
        raise ValueError('此节点组不是可升级的双引擎贴花投影组')
    _assign(route['node'],route['options'][count])
    return route['node']


def ensure_angle_limit(projection):
    """世界空间命中法线与投射盒世界Z轴比较；复用已有求交，不新增射线。"""
    if projection.get(ANGLE_VERSION)==1:
        return
    receiver = receiver_node(projection)
    normal_mix = next((node for node in projection.nodes if node.type=='MIX' and node.data_type=='VECTOR'
        and any(link.from_node==receiver and link.from_socket.name=='Hit Normal'
                for socket in node.inputs for link in socket.links)),None)
    outputs = [node for node in projection.nodes if node.type=='GROUP_OUTPUT' and node.is_active_output]
    if receiver is None or normal_mix is None or len(outputs)!=1:
        raise ValueError('未找到双引擎投影的世界命中法线与有效输出')
    target = outputs[0].inputs.get('不透明度遮罩') or outputs[0].inputs.get('OpacityMultiply')
    if target is None or not target.is_linked:
        raise ValueError('贴花投影缺少现有不透明度输出')
    previous = target.links[0].from_socket
    created, socket = [], None
    try:
        socket = projection.interface.new_socket(name=ANGLE_SOCKET,in_out='INPUT',socket_type='NodeSocketFloat')
        socket.subtype = 'ANGLE'
        socket.min_value,socket.max_value = 0,math.pi/2
        socket.default_value = math.radians(60)
        socket.description = '接收面法线与贴花Z轴的最大夹角，超过后隐藏；60度可过滤近垂直立面'
        # 追加接口时旧实例先生成0；接口默认值不会反写实例，需仅在首次创建时初始化。
        owners = [*bpy.data.materials,*bpy.data.worlds]
        trees = list(bpy.data.node_groups)+[owner.node_tree for owner in owners if owner.node_tree]
        for tree in trees:
            if tree.is_editable:
                for node in tree.nodes:
                    if node.type=='GROUP' and node.node_tree==projection:
                        node.inputs[socket.identifier].default_value = socket.default_value
        entry = next(node for node in projection.nodes if node.type=='GROUP_INPUT')
        world_normal = next(s for s in normal_mix.outputs if s.type=='VECTOR')
        frame = projection.nodes.new('NodeFrame')
        created.append(frame)
        frame.name,frame.label = 'Decal Angle Limit','投影角度限制 · 复用命中法线'
        frame.use_custom_color,frame.color = True,(.16,.23,.30)
        frame.location = (outputs[0].location.x-800,outputs[0].location.y-700)
        def new(kind,label,x,y):
            node = projection.nodes.new(kind)
            created.append(node)
            node.parent,node.label,node.location = frame,label,(x,y)
            node.width = 190
            return node
        axis = new('ShaderNodeVectorTransform','贴花Z轴 → 世界',0,0)
        axis.vector_type,axis.convert_from,axis.convert_to = 'VECTOR','OBJECT','WORLD'
        axis.inputs['Vector'].default_value = (0,0,1)
        axis_unit = new('ShaderNodeVectorMath','单位Z轴',220,0)
        axis_unit.operation = 'NORMALIZE'
        normal_unit = new('ShaderNodeVectorMath','单位命中法线',220,-180)
        normal_unit.operation = 'NORMALIZE'
        dot = new('ShaderNodeVectorMath','法线与Z轴夹角的余弦',440,0)
        dot.operation = 'DOT_PRODUCT'
        cosine = new('ShaderNodeMath','角度阈值 → 余弦',440,-180)
        cosine.operation = 'COSINE'
        reject = new('ShaderNodeMath','超过最大夹角',660,0)
        reject.operation = 'LESS_THAN'
        mask = new('ShaderNodeMix','超出夹角时隐藏',880,0)
        mask.data_type = 'FLOAT'
        for origin,dest in ((axis.outputs[0],axis_unit.inputs[0]),
            (world_normal,normal_unit.inputs[0]),(axis_unit.outputs[0],dot.inputs[0]),
            (normal_unit.outputs[0],dot.inputs[1]),(entry.outputs[socket.identifier],cosine.inputs[0]),
            (dot.outputs['Value'],reject.inputs[0]),(cosine.outputs[0],reject.inputs[1]),
            (reject.outputs[0],mask.inputs[0]),(previous,mask.inputs[2]),(mask.outputs[0],target)):
            projection.links.new(origin,dest)
        mask.inputs[3].default_value = 0
        projection[ANGLE_VERSION] = 1
    except Exception:
        for node in reversed(created):
            projection.nodes.remove(node)
        if socket:
            projection.interface.remove(socket)
        projection.links.new(previous,target)
        raise


def ensure_parameter_ranges(projection):
    """界面范围、悬停说明及着色器钳制一致；旧值仅在越界时收回。"""
    for name,legacy,low,high,description in RANGES:
        item = projection.interface.items_tree.get(name) or projection.interface.items_tree.get(legacy)
        if item is None:
            raise ValueError('贴花投影缺少参数：'+name)
        item.min_value,item.max_value = low,high
        item.default_value = min(high,max(low,item.default_value))
        item.description = description
        if projection.get(RANGE_VERSION)!=1:
            links = [link for link in projection.links if link.from_node.type=='GROUP_INPUT'
                     and link.from_socket.identifier==item.identifier and link.to_node.type=='MAP_RANGE']
            if len(links)!=1:
                raise ValueError('无法确认衰减参数的现有接线：'+name)
            link = links[0]
            origin,target = link.from_socket,link.to_socket
            clamp = projection.nodes.new('ShaderNodeClamp')
            clamp.name = 'Decal Clamp '+legacy
            clamp.label = f'{name}范围 {low:g}–{high:g}'
            clamp.width = 230
            clamp.location = (120 if legacy=='Falloff' else 400,-420)
            clamp.inputs['Min'].default_value,clamp.inputs['Max'].default_value = low,high
            projection.links.new(origin,clamp.inputs['Value'])
            projection.links.new(clamp.outputs[0],target)
    projection[RANGE_VERSION] = 1
    owners = [*bpy.data.materials,*bpy.data.worlds]
    trees = list(bpy.data.node_groups)+[owner.node_tree for owner in owners if owner.node_tree]
    changes = []
    for tree in trees:
        if not tree.is_editable:
            continue
        for node in tree.nodes:
            if node.type!='GROUP' or node.node_tree!=projection:
                continue
            for name,legacy,low,high,_ in RANGES:
                socket = node.inputs.get(name) or node.inputs.get(legacy)
                if socket and not socket.is_linked:
                    value = min(high,max(low,socket.default_value))
                    if socket.default_value!=value:
                        changes.append((tree.name,node.name,name,socket.default_value,value))
                        socket.default_value = value
    return changes
