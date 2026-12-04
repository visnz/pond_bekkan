"""同一接收网格上的有序贴花。盒子仍提供投影坐标，材质在接收点逐层混合。"""
import bpy
from bpy.app.handlers import persistent
from . import decals

ORDER = 'bekkan_decal_order'
STACK = '_bekkan_order_stack'
SHELL = '_bekkan_order_shell'
ROOT = '_bekkan_receiver_input'
MAPPING = '_bekkan_receiver_uv'
_busy = False
_tracked = {}
_rendering = False


def node(tree, kind, x, y):
    n = tree.nodes.new(kind)
    n.location = x, y
    return n


def wire(tree, source, dest):
    tree.links.new(source, dest)


def socket(tree, name, direction, typ):
    return tree.interface.new_socket(name=name, in_out=direction, socket_type=typ)


def look(mat, engine):
    if not mat or not mat.node_tree:
        raise ValueError('缺少贴花材质')
    tree = mat.node_tree
    out = tree.get_output_node(engine)
    if not out or not out.inputs['Surface'].is_linked:
        raise ValueError('未找到贴花材质输出')
    mix = out.inputs['Surface'].links[0].from_node
    if mix.get(SHELL):
        mix = mix.inputs[1].links[0].from_node
    # 旧版外观组与已解组的主画布使用同一遮罩/颜色约定。
    if mix.type == 'GROUP' and mix.node_tree:
        out = next(n for n in mix.node_tree.nodes if n.type == 'GROUP_OUTPUT' and n.is_active_output)
        mix = out.inputs[0].links[0].from_node
    if mix.type != 'MIX_SHADER' or not all(mix.inputs[i].is_linked for i in (0,2)):
        raise ValueError('排序需保留基础透明混合、图片遮罩和 RGB 颜色接线')
    fac = mix.inputs[0].links[0].from_node
    color = mix.inputs[2].links[0].from_node
    if fac.type != 'MATH' or fac.operation != 'MULTIPLY' or color.type != 'RGB':
        raise ValueError('排序支持基础遮罩乘覆盖、RGB 颜色的材质')
    mask = next((l.from_socket for inp in fac.inputs for l in inp.links if l.from_node.type=='TEX_IMAGE'),None)
    if mask is None:
        raise ValueError('找不到接入覆盖乘法的 Image Texture')
    return mask.node, mask.name, tuple(color.outputs[0].default_value)


def gate_shell(mat):
    """按当前着色对象的属性关闭盒面，其他共享此材质的盒子照常工作。"""
    tree = mat.node_tree
    for out in [n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL']:
        dest = out.inputs['Surface']
        if not dest.is_linked or dest.links[0].from_node.get(SHELL):
            continue
        src = dest.links[0].from_socket
        x, y = out.location
        out.location.x += 450
        attr = node(tree, 'ShaderNodeAttribute', x-200, y-240)
        attr.attribute_type = 'OBJECT'
        attr.attribute_name = SHELL
        off = node(tree, 'ShaderNodeBsdfTransparent', x, y-170)
        mix = node(tree, 'ShaderNodeMixShader', x+210, y)
        mix[SHELL] = True
        mix.label = '接收面已接管时隐藏盒面'
        for a,b in [(attr.outputs['Fac'],mix.inputs[0]),(src,mix.inputs[1]),
                    (off.outputs[0],mix.inputs[2]),(mix.outputs[0],dest)]:
            wire(tree,a,b)


def projection_settings(mat, engine):
    tex, _, _ = look(mat, engine)
    vector = tex.inputs['Vector']
    if vector.is_linked:
        uv = vector.links[0].from_node
        if uv.type == 'GROUP' and uv.node_tree and decals.projection_interface(uv.node_tree):
            return uv
    return next(n for n in mat.node_tree.nodes if n.type == 'GROUP' and n.node_tree
                and decals.projection_interface(n.node_tree))


def uv_mapping(mat):
    trees = [n.node_tree for n in mat.node_tree.nodes if n.type == 'GROUP' and n.node_tree]
    trees += [n.node_tree for tree in trees for n in tree.nodes if n.type == 'GROUP' and n.node_tree]
    base = next((tree for tree in trees if decals.projection_interface(tree)
                 and any(t.bl_idname=='ShaderNodeRaycast' for t in tree.nodes)), None)
    if not base:
        raise ValueError('缺少基础投影 UV 组')
    for tree in bpy.data.node_groups:
        if tree.get(MAPPING) == base:
            return tree
    tree = base.copy()
    tree.name = 'Decal · 接收面 UV'
    tree[MAPPING] = base
    socket(tree,'局部位置','INPUT','NodeSocketVector')
    socket(tree,'局部法线','INPUT','NodeSocketVector')
    inp = next(n for n in tree.nodes if n.type=='GROUP_INPUT')
    for n in list(tree.nodes):
        if n.type=='VECT_TRANSFORM':
            source = inp.outputs['局部位置' if n.vector_type=='POINT' else '局部法线']
            for link in list(n.outputs[0].links):
                wire(tree,source,link.to_socket)
            tree.nodes.remove(n)
    # 清理现已断开的 Raycast 与射线准备节点。
    out = next(n for n in tree.nodes if n.type=='GROUP_OUTPUT')
    keep = set()
    todo = [out]
    while todo:
        n = todo.pop()
        if n not in keep:
            keep.add(n)
            todo.extend(l.from_node for s in n.inputs for l in s.links)
    for n in list(tree.nodes):
        if n not in keep:
            tree.nodes.remove(n)
    return tree


def layer(tree, box, mat, ink, mapping, under, x):
    coords = node(tree,'ShaderNodeTexCoord',x,-220)
    coords.object = box
    geo = node(tree,'ShaderNodeNewGeometry',x,-480)
    combined = node(tree,'ShaderNodeCombineXYZ',x+440,-480)
    # 局部法线 = normalize(M.transpose() @ 世界法线)。RNA 矩阵路径按列索引。
    for axis in range(3):
        basis = node(tree,'ShaderNodeCombineXYZ',x,-760-axis*150)
        for component in range(3):
            driver = basis.inputs[component].driver_add('default_value').driver
            driver.type='AVERAGE'
            var=driver.variables.new()
            var.type='SINGLE_PROP'
            var.targets[0].id=box
            var.targets[0].data_path=f'matrix_world[{axis}][{component}]'
        dot=node(tree,'ShaderNodeVectorMath',x+220,-620-axis*130)
        dot.operation='DOT_PRODUCT'
        wire(tree,basis.outputs[0],dot.inputs[0])
        wire(tree,geo.outputs['Normal'],dot.inputs[1])
        wire(tree,dot.outputs['Value'],combined.inputs[axis])
    norm=node(tree,'ShaderNodeVectorMath',x+630,-420)
    norm.operation='NORMALIZE'
    wire(tree,combined.outputs[0],norm.inputs[0])
    uv=node(tree,'ShaderNodeGroup',x+820,-190)
    uv.node_tree=mapping
    projected=projection_settings(mat, 'CYCLES' if bpy.context.scene.render.engine=='CYCLES' else 'EEVEE')
    for key in ('Falloff','Opacity'):
        decals.projection_port(uv.inputs,key).default_value=decals.projection_port(projected.inputs,key).default_value
    wire(tree,coords.outputs['Object'],uv.inputs['局部位置'])
    wire(tree,norm.outputs[0],uv.inputs['局部法线'])
    source, channel, rgba = ink
    tex = node(tree, 'ShaderNodeTexImage', x+1020, -260)
    tex.image = source.image
    tex.extension, tex.interpolation = source.extension, source.interpolation
    wire(tree, decals.projection_port(uv.outputs,'UV'), tex.inputs['Vector'])
    mask = node(tree, 'ShaderNodeMath', x+1240, -190)
    mask.operation = 'MULTIPLY'
    wire(tree, decals.projection_port(uv.outputs,'OpacityMultiply'), mask.inputs[0])
    wire(tree, tex.outputs[channel], mask.inputs[1])
    color = node(tree, 'ShaderNodeRGB', x+1240, -400)
    color.outputs[0].default_value = rgba
    mix=node(tree,'ShaderNodeMixShader',x+1470,0)
    mix.label=f'{getattr(box,ORDER)} · {box.name}'
    wire(tree,mask.outputs[0],mix.inputs[0])
    wire(tree,under,mix.inputs[1])
    wire(tree,color.outputs[0],mix.inputs[2])
    return mix.outputs[0]


def attach(parent, group):
    if not parent.material_slots:
        if parent.data.users>1:
            parent.data=parent.data.copy()
        parent.data.materials.append(None)
    for slot in parent.material_slots:
        mat=slot.material
        if not mat:
            mat=bpy.data.materials.new('Decal · 接收底材')
            mat.use_nodes=True
            slot.link='OBJECT'
            slot.material=mat
        elif mat.library or (mat.get(ROOT)!=parent and (mat.users>1 or (slot.link=='DATA' and parent.data.users>1))):
            mat=mat.copy()
            slot.link='OBJECT'
            slot.material=mat
        tree=mat.node_tree
        if not tree:
            mat.use_nodes=True
            tree=mat.node_tree
        mat[ROOT]=parent
        for out in [n for n in tree.nodes if n.type=='OUTPUT_MATERIAL']:
            dest=out.inputs['Surface']
            previous=dest.links[0].from_socket if dest.is_linked else None
            if previous and previous.node.get(ROOT):
                previous.node.node_tree=group
                continue
            x,y=out.location
            n=node(tree,'ShaderNodeGroup',x,y)
            n.node_tree=group
            n[ROOT]=True
            out.location.x+=220
            if previous:
                wire(tree,previous,n.inputs[0])
            wire(tree,n.outputs[0],dest)


def detach(parent, group):
    for slot in parent.material_slots:
        mat=slot.material
        if not mat or not mat.node_tree:
            continue
        tree=mat.node_tree
        for n in list(tree.nodes):
            if n.type!='GROUP' or n.node_tree!=group:
                continue
            if n.inputs[0].is_linked:
                for link in list(n.outputs[0].links):
                    wire(tree,n.inputs[0].links[0].from_socket,link.to_socket)
            tree.nodes.remove(n)
        if mat.get(ROOT)==parent:
            del mat[ROOT]
    parent.pop(STACK,None)
    if not group.users:
        bpy.data.node_groups.remove(group)


def visible(obj, view_layer):
    if not _rendering:
        return obj.name in view_layer.objects and obj.visible_get(view_layer=view_layer)
    if obj.hide_render:
        return False
    # 任一未排除且可渲染的集合路径均可贡献该层。
    links = set(obj.users_collection)
    todo = [view_layer.layer_collection]
    while todo:
        branch = todo.pop()
        if branch.exclude or branch.collection.hide_render:
            continue
        if branch.collection in links:
            return True
        todo.extend(branch.children)
    return False


def refresh(parent, force=False):
    if not parent or parent.type!='MESH' or not parent.is_editable:
        return
    boxes=[o for o in parent.children if decals.is_box(o)]
    group=parent.get(STACK)
    if not any(getattr(o,ORDER)!=1000 for o in boxes):
        if group:
            detach(parent,group)
        for o in boxes:
            o.pop(SHELL,None)
        _tracked.pop(parent.session_uid,None)
        return
    # ID 自定义属性在保存和改名后仍保留同序次序。
    occupied=set()
    serial=max((int(o.get('_bekkan_layer_serial',0)) for o in boxes),default=0)
    for o in boxes:
        order=o.get('_bekkan_layer_serial')
        if not order or order in occupied:
            serial+=1
            o['_bekkan_layer_serial']=serial
        occupied.add(o['_bekkan_layer_serial'])
    boxes.sort(key=lambda o:(getattr(o,ORDER),o['_bekkan_layer_serial']))
    selected = [o for o in boxes if visible(o, bpy.context.view_layer)]
    engine = 'CYCLES' if bpy.context.scene.render.engine == 'CYCLES' else 'EEVEE'
    sources = [look(o.active_material,engine) for o in selected]
    signature=str([(o.session_uid,getattr(o,ORDER),o.active_material.session_uid,
                    tex.image.session_uid if tex.image else 0,tex.extension,tex.interpolation,channel,rgba,
                    tuple(decals.projection_port(projection_settings(o.active_material,engine).inputs,key).default_value
                          for key in ('Falloff','Opacity')))
                   for o,(tex,channel,rgba) in zip(selected,sources)]) + engine
    _tracked[parent.session_uid]=(parent,tuple(boxes))
    if group and not force and group.get('_layout')==signature:
        return
    layers=[]
    for o,source in zip(selected,sources):
        mat=o.active_material
        if not mat or not mat.is_editable:
            raise ValueError(f'{o.name} 缺少可编辑的基础贴花材质')
        layers.append((o,mat,source,uv_mapping(mat)))
    new=bpy.data.node_groups.new('Decal · '+parent.name+' · 顺序','ShaderNodeTree')
    try:
        socket(new,'底材','INPUT','NodeSocketShader')
        socket(new,'表面','OUTPUT','NodeSocketShader')
        under=node(new,'NodeGroupInput',-230,0).outputs[0]
        for i,args in enumerate(layers):
            under=layer(new,*args,under,i*1680)
        out=node(new,'NodeGroupOutput',len(layers)*1680,0)
        wire(new,under,out.inputs[0])
        for _,mat,_,_ in layers:
            gate_shell(mat)
        attach(parent,new)
        parent[STACK]=new
        new['_layout']=signature
        for o in boxes:
            o[SHELL]=1.0
    finally:
        if not new.users:
            bpy.data.node_groups.remove(new)
    if group and not group.users:
        bpy.data.node_groups.remove(group)


def update_order(obj, context):
    global _busy
    if _busy:
        return
    _busy=True
    try:
        refresh(obj.parent)
    except ValueError as exc:
        print('[贴花渲染顺序]',exc)
        obj['_bekkan_order_error']=str(exc)
    else:
        obj.pop('_bekkan_order_error',None)
    finally:
        _busy=False


def deferred():
    global _busy
    _busy=True
    try:
        for uid, (parent, previous_boxes) in list(_tracked.items()):
            try:
                if parent.name not in bpy.context.scene.objects:
                    continue
                for obj in previous_boxes:
                    try:
                        if obj.parent != parent:
                            obj.pop(SHELL,None)
                    except ReferenceError:
                        pass
                refresh(parent)
            except ReferenceError:
                _tracked.pop(uid,None)
            except ValueError as exc:
                print('[贴花渲染顺序]',exc)
    finally:
        _busy=False


@persistent
def changed(scene, depsgraph):
    if _tracked and not _busy and not _rendering and not bpy.app.timers.is_registered(deferred):
        if any(isinstance(u.id,(bpy.types.Object,bpy.types.Collection,bpy.types.Scene,bpy.types.Material,bpy.types.NodeTree)) for u in depsgraph.updates):
            bpy.app.timers.register(deferred,first_interval=.1)


@persistent
def reload_state(*_):
    _tracked.clear()
    _tracked.update((o.session_uid,(o,tuple(b for b in o.children if decals.is_box(b))))
                    for o in bpy.data.objects if o.get(STACK))


@persistent
def before_render(scene, *_):
    global _rendering
    _rendering=True
    if _tracked:
        deferred()


@persistent
def after_render(scene, *_):
    global _rendering
    _rendering=False
    if _tracked and not bpy.app.timers.is_registered(deferred):
        bpy.app.timers.register(deferred, first_interval=.1)


def register():
    setattr(bpy.types.Object,ORDER,bpy.props.IntProperty(name='渲染顺序',default=1000,
            description='同一接收网格上按数值升序混合，较大值覆盖较小值',update=update_order))
    bpy.app.handlers.render_init.append(before_render)
    bpy.app.handlers.render_complete.append(after_render)
    bpy.app.handlers.render_cancel.append(after_render)
    bpy.app.handlers.depsgraph_update_post.append(changed)
    for handlers in (bpy.app.handlers.load_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        handlers.append(reload_state)
    bpy.app.timers.register(reload_state,first_interval=.1)


def unregister():
    for f in (reload_state,deferred):
        if bpy.app.timers.is_registered(f):
            bpy.app.timers.unregister(f)
    for handlers in (bpy.app.handlers.load_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        handlers.remove(reload_state)
    bpy.app.handlers.render_init.remove(before_render)
    bpy.app.handlers.render_complete.remove(after_render)
    bpy.app.handlers.render_cancel.remove(after_render)
    bpy.app.handlers.depsgraph_update_post.remove(changed)
    _tracked.clear()
    delattr(bpy.types.Object,ORDER)
