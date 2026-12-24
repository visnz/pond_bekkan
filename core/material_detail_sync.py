"""按Frame同步细化层：原生复制节点，外部调整不进入副本。"""
import json
import uuid
from types import SimpleNamespace

import bpy

from . import material_detail as md

_TAG = '_visn_detail_sync_node'


def _units(material):
    tree = material.node_tree
    records = {(item['kind'], item['id']): item for item in md.operations(material)}
    result = {}
    for unit in md.layer_units(material):
        record = records[(unit['kind'], unit['id'])]
        if record['error']:
            raise ValueError('细化层记录异常：' + record['error'])
        frame, lib = unit['frame'], md.LIBRARIES[unit['kind']]
        members = set()
        for node in tree.nodes:
            parent = node
            while parent and parent != frame:
                parent = parent.parent
            if parent == frame:
                members.add(node)
        role = frame[lib.ROLE].removesuffix('_frame')
        mix = next((node for node in members if node.get(lib.OWNER) == unit['id']
                    and node.get(lib.ROLE) == role + '_mix'), None)
        if mix is None:
            raise ValueError('细化框缺少主混合节点：' + frame.name)
        normal_base = unit['kind'] == 'DATA' and record['manifest']['config']['channels'][int(role.split('_')[1])].get('normal_base',False)
        inlet = mix.inputs['Strength'] if normal_base else mix.inputs.get('法线 A') if mix.type == 'GROUP' else mix.inputs[1]
        # 原始Value/RGB是旧材质的起点，移植时改用目标材质的当前输入。
        seeds = {node for node in members if str(node.get(lib.ROLE, '')).startswith('original_')
                 and all(link.to_socket==inlet for output in node.outputs for link in output.links)}
        pending, boundaries, visited = ([] if normal_base else [inlet]), [], set()
        while pending:
            socket = pending.pop()
            if socket in visited:
                continue
            visited.add(socket)
            if not socket.is_linked or socket.links[0].from_node in seeds:
                continue
            node = socket.links[0].from_node
            if node not in members:
                boundaries.append(socket)
            else:
                pending.extend(s for s in node.inputs if s.is_linked)
        if len(boundaries) > 1:
            raise ValueError('细化框的原信号入口不唯一：' + frame.name)
        inlet = boundaries[0] if boundaries else inlet
        if unit['kind'] == 'COLOR':
            layer = record['manifest']['config']['layers'][int(role.split('_')[1])]
            default = record['manifest']['default']
        else:
            parts = role.split('_')
            channel = record['manifest']['config']['channels'][int(parts[1])]
            layer = channel['layers'][int(parts[3])]
            default = record['manifest']['channels'][int(parts[1])].get('default')
        result[frame] = {**unit, 'members':members, 'inlet':inlet, 'mix':mix,
                         'seeds':seeds, 'layer':layer, 'record':record, 'default':default,
                         'normal_base':normal_base}
    # 不把一个受管理层复制两遍；用户普通的嵌套Frame仍保留。
    if any(a != b and a in other['members'] for a in result for b, other in result.items()):
        raise ValueError('细化框互相嵌套，请先将各细化层放在同一级')
    return result


def _nearest(socket, membership):
    pending = [link.from_socket for link in socket.links]
    found, visited = {}, set()
    while pending:
        output = pending.pop()
        if output in visited:
            continue
        visited.add(output)
        node = output.node
        if node in membership:
            frame = membership[node]
            if frame in found and found[frame] != output:
                raise ValueError('同一细化框有多个输出路径，无法确定同步结果')
            found[frame] = output
        else:
            pending.extend(link.from_socket for inp in node.inputs for link in inp.links)
    if len(found) > 1:
        raise ValueError('通道包含并行的细化分支，无法确定叠层顺序')
    return next(iter(found.items()), None)


def _chains(material, shader):
    units = _units(material)
    membership = {node:frame for frame, unit in units.items() for node in unit['members']}
    result = {}
    for channel, label, _ in md.CHANNELS:
        name = 'Normal' if channel == 'NORMAL' else md._SOCKETS[channel]
        target = shader.inputs.get(name)
        if target is None and channel == 'COLOR':
            target = shader.inputs.get('Color')
        if target is None:
            continue
        chain, socket, visited = [], target, set()
        while (hit := _nearest(socket, membership)):
            frame, output = hit
            if frame in visited:
                raise ValueError('细化层连线形成循环')
            visited.add(frame)
            unit = units[frame]
            if channel == 'NORMAL' and output.type != 'VECTOR':
                raise ValueError('法线细化框需要输出解码后的法线向量，才能独立同步')
            chain.append({**unit, 'output':output})
            if unit.get('normal_base'):
                break
            socket = unit['inlet']
            if socket.is_linked and socket.links[0].from_node in unit['members']:
                break
        if chain:
            result[channel] = {'target':target, 'layers':list(reversed(chain))}
    return result


def _replacement(material, chains):
    tree = material.node_tree
    units = [unit for chain in chains.values() for unit in chain['layers']]
    members = {node:unit for unit in units for node in unit['members']}
    for unit in units:
        exits = [link for link in unit['output'].links if link.to_node not in unit['members']]
        if len(exits)>1:
            raise ValueError('目标细化层同时被多个分支使用，请使用追加')
    changes = []
    for node in tree.nodes:
        if node in members:
            continue
        for socket in node.inputs:
            if not socket.is_linked or socket.links[0].from_node not in members:
                continue
            source, seen = socket.links[0].from_socket, set()
            while source and source.node in members:
                unit = members[source.node]
                if source != unit['output'] or unit['frame'] in seen:
                    raise ValueError('目标细化层存在其他外部引用，请使用追加或先整理连线')
                seen.add(unit['frame'])
                inlet = unit['inlet']
                if not unit.get('normal_base') and inlet.is_linked and inlet.links[0].from_node not in unit['members']:
                    source = inlet.links[0].from_socket
                else:
                    default = unit['default']
                    if (inlet.is_linked and inlet.links[0].from_node in unit['seeds']
                            and hasattr(inlet.links[0].from_socket,'default_value')):
                        default = md.color._plain(inlet.links[0].from_socket.default_value)
                    source = None
            changes.append((socket, source, default if source is None else None))
    if members:
        # 手动加入框内的节点也在删除范围内，不能破坏其动画或驱动依赖。
        paths = [node.path_from_id() for node in members]
        for owner, prefixes in ((tree, paths), (material, ['node_tree.' + path for path in paths])):
            if any(md._path_matches(curve.data_path, prefixes) for curve in md._animation_curves(owner)):
                raise ValueError('目标细化层有动画或驱动，请使用追加')
        for owner in md._ids_with_trees():
            animation = getattr(owner, 'animation_data', None)
            for curve in animation.drivers if animation else ():
                for variable in curve.driver.variables:
                    for target in variable.targets:
                        prefixes = paths if target.id == tree else ['node_tree.' + path for path in paths] if target.id == material else []
                        if md._path_matches(target.data_path, prefixes):
                            raise ValueError('其他数据引用目标细化层的驱动，请使用追加')
    return set(members), changes


def _socket(node, template, output=False):
    sockets = node.outputs if output else node.inputs
    originals = template.node.outputs if output else template.node.inputs
    return sockets[list(originals).index(template)]


def _record(material, shader, channel, unit, nodes, target, source, default, basis=None):
    """每框生成独立v1记录，后续仍能添加、检查、移除和再次同步。"""
    kind = 'COLOR' if channel == 'COLOR' else 'DATA'
    lib = md.LIBRARIES[kind]
    token = 'visn-' + kind.lower() + '-' + uuid.uuid4().hex
    oldlib = md.LIBRARIES[unit['kind']]
    prefix = unit['frame'][oldlib.ROLE].removesuffix('_frame')
    newprefix = 'layer_0' if kind == 'COLOR' else 'channel_0_layer_0'
    for index, (original,node) in enumerate(nodes.items()):
        role = original.get(oldlib.ROLE, '')
        role = newprefix + role[len(prefix):] if role.startswith(prefix + '_') else 'user_' + str(index)
        for library in md.LIBRARIES.values():
            for key in (library.OWNER, library.ROLE, library.MANIFEST):
                if key in node:
                    del node[key]
        node[lib.OWNER], node[lib.ROLE] = token, role
    if basis:
        basis[lib.OWNER],basis[lib.ROLE] = token,'original_0'
    layer = dict(unit['layer'])
    image = next((node for original, node in nodes.items() if original.get(oldlib.ROLE) == prefix + '_image'), None)
    if image is None:
        raise ValueError('细化框缺少候选图片节点')
    layer.pop('image_path', None)
    if image.image:
        layer.pop('empty_image', None)
        layer['image_name'] = image.image.name
    else:
        layer.pop('image_name', None)
        layer['empty_image'] = True
    base = {'operation_id':token, 'allow_shared':True}
    entry = {'target_node':shader.name, 'target_socket':target.identifier, 'layers':[layer]}
    mix = nodes[unit['mix']]
    if kind == 'COLOR':
        config = lib._normalize({**base, **entry})
        manifest = {'version':1, 'operation_id':token, 'config':config, 'config_hash':lib._hash(config),
                    'target':md.color._socket_ref(target, False),
                    'source':md.color._socket_ref(source, True) if source else None,
                    'default':default, 'loaded_images':[]}
    else:
        entry['channel'] = 'Normal' if channel == 'NORMAL' else md._SOCKETS[channel]
        if channel == 'NORMAL':
            if unit.get('normal_base'):
                entry.update(data_type='VECTOR',normal_base=True)
            else:
                entry.update(data_type='VECTOR', normal_group=mix.node_tree.name)
        config = lib._normalize({**base, 'channels':[entry], 'allow_untextured':True, 'skip_without_image':False})
        manifest = {'version':1, 'config':config, 'config_hash':lib._hash(config), 'skipped':[],
                    'channels':[{'index':0,'channel':entry['channel'],'target':md.color._socket_ref(target,False),
                        'source':md.color._socket_ref(source,True) if source else None,
                        'default':default,'layer_count':1,'normal_encoded_rgb':False}]}
    all_nodes = list(nodes.values()) + ([basis] if basis else [])
    manifest['roles'] = {node[lib.ROLE]:node.bl_idname for node in all_nodes}
    manifest['links'] = lib._owned_links(material.node_tree, token) if kind == 'COLOR' else lib._links(material.node_tree, token)
    manifest['anchor_target'] = md.color._socket_ref(target,False)
    frame = nodes[unit['frame']]
    frame[lib.MANIFEST] = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
    return kind, token


def synchronize(context, material, source, mode='APPEND'):
    md.color._editable(material)
    if getattr(context.space_data,'edit_tree',None)!=material.node_tree:
        raise ValueError('当前编辑器的目标材质已切换，请重新打开同步')
    if source == material:
        raise ValueError('来源材质与当前材质相同')
    if source is None or source.node_tree is None:
        raise ValueError('请选择包含细化层的来源材质')
    if mode not in {'APPEND','REPLACE'}:
        raise ValueError('不支持的同步方式')
    shader = md.shader_target(material)
    chains = _chains(source, md.shader_target(source))
    if not chains:
        raise ValueError('来源材质没有接到目标BSDF的细化层')
    targets = {}
    for channel in chains:
        name = 'Normal' if channel == 'NORMAL' else md._SOCKETS[channel]
        target = shader.inputs.get(name) or (shader.inputs.get('Color') if channel == 'COLOR' else None)
        if target is None:
            raise ValueError('当前BSDF没有对应通道：' + channel)
        if not target.is_linked:
            path=target.path_from_id('default_value')
            if any(md._path_matches(curve.data_path,[path]) for curve in md._animation_curves(material.node_tree)):
                raise ValueError('目标通道的原数值有动画或驱动，请先连接明确的原始信号')
        targets[channel] = target
    tree = material.node_tree
    removed, changes = set(), []
    if mode == 'REPLACE':
        previous = {key:value for key,value in _chains(material,shader).items() if key in chains}
        removed, changes = _replacement(material, previous)
    for channel, target in targets.items():
        if target.is_linked and any(unit.get('normal_base') for unit in chains[channel]['layers']):
            replacement = next((change for change in changes if change[0] == target), None)
            if replacement is None or replacement[1] is not None:
                raise ValueError('来源包含基础法线接入，目标Normal需为空；已有法线请使用叠加细化层')
    old_nodes = set(tree.nodes)
    old_links = [(link.from_socket, link.to_socket) for link in tree.links]
    old_positions = {node:tuple(node.location) for node in tree.nodes}
    old_defaults = {socket:md.color._plain(socket.default_value) for node in tree.nodes for socket in node.inputs
                    if hasattr(socket,'default_value')}
    old_records = {node:dict((key,node[key]) for lib in md.LIBRARIES.values()
                            for key in (lib.MANIFEST,) if key in node) for node in tree.nodes}
    old_selection, old_active = {node:node.select for node in tree.nodes}, tree.nodes.active
    old_memory = material.material_detail_visn.target_uuid,material.material_detail_visn.remembered_target
    old_uuid = shader.get('_visn_detail_target_uuid')
    temp = None
    try:
        temp = source.copy()
        staging = temp.node_tree
        staging.animation_data_clear()
        temp.animation_data_clear()
        units = [unit for chain in chains.values() for unit in chain['layers']]
        originals = {node for unit in units for node in unit['members'] - unit['seeds']}
        indices = {node:index for index,node in enumerate(source.node_tree.nodes)}
        clones = {node:staging.nodes[indices[node]] for node in originals}
        membership = {node:unit['frame'] for unit in units for node in unit['members']}
        for node in list(staging.nodes):
            if node not in clones.values():
                staging.nodes.remove(node)
        for original, node in clones.items():
            node[_TAG] = str(indices[original])
            if original.parent not in originals:
                node.parent = None
                node.location = md.detail_layout.absolute(original)
        # 跨框连线全部丢弃；主入口与框间顺序稍后以目标材质重建。
        reverse = {clone:original for original,clone in clones.items()}
        for link in list(staging.links):
            if membership[reverse[link.from_node]] != membership[reverse[link.to_node]]:
                staging.links.remove(link)
        for unit in units:
            if unit.get('normal_base'):
                continue
            inlet = _socket(clones[unit['inlet'].node],unit['inlet'])
            for link in list(inlet.links):
                staging.links.remove(link)
        group = tree.nodes.new('ShaderNodeGroup')
        group.node_tree = staging
        for node in tree.nodes:
            node.select = node == group
        tree.nodes.active = group
        region = next(region for region in context.area.regions if region.type == 'WINDOW')
        with context.temp_override(region=region):
            if bpy.ops.node.group_ungroup() != {'FINISHED'}:
                raise ValueError('Blender未能展开复制的细化框')
        pasted = {int(node[_TAG]):node for node in tree.nodes if node not in old_nodes and _TAG in node}
        clones = {original:pasted[indices[original]] for original in originals}
        for node in clones.values():
            del node[_TAG]
        for target, origin, default in changes:
            if origin:
                tree.links.new(origin,target)
            else:
                for link in list(target.links):
                    tree.links.remove(link)
                md.channels._set_default(target,default)
        created, placed, neighbors = [], set(), []
        for channel, chain in chains.items():
            target = targets[channel]
            for unit in chain['layers']:
                nodes = {node:clones[node] for node in unit['members']-unit['seeds']}
                frame = nodes[unit['frame']]
                inlet = _socket(nodes[unit['inlet'].node],unit['inlet'])
                output = _socket(nodes[unit['output'].node],unit['output'],True)
                source_socket = target.links[0].from_socket if target.is_linked else None
                default = md.color._plain(target.default_value)
                basis = None
                if channel=='NORMAL' and source_socket is None and not unit.get('normal_base'):
                    basis = tree.nodes.new('ShaderNodeNewGeometry')
                    basis.parent = frame
                    basis.label = '原始法线'
                    basis.location = (inlet.node.location.x-220,inlet.node.location.y+60)
                    tree.links.new(basis.outputs['Normal'],inlet)
                local_nodes = list(nodes.values()) + ([basis] if basis else [])
                bounds = [md.detail_layout.rect(node) for node in local_nodes if node.type!='FRAME']
                left,bottom = min(r[0] for r in bounds),min(r[1] for r in bounds)
                right,top = max(r[2] for r in bounds),max(r[3] for r in bounds)
                point = md.detail_layout.absolute(frame)
                offset = ((left+right)/2-point.x,(bottom+top)/2-point.y)
                visible_tree = SimpleNamespace(nodes=[node for node in tree.nodes
                    if (node in old_nodes and node not in removed) or node in placed])
                layout = md.detail_layout.plan(visible_tree,target,shader,channel=='NORMAL',
                    ((right-left)/2+40,(top-bottom)/2+60))
                frame.location = (layout['center'][0]-offset[0],layout['center'][1]-offset[1])
                md.detail_layout.apply(layout,[frame])
                placed.update(local_nodes)
                previous = md._existing(material,target)
                if previous and not previous['error'] and md.verify(material,previous['kind'],previous['id'])['valid']:
                    neighbors.append((previous,md.color._socket_ref(target,False),md.color._socket_ref(inlet,False)))
                if not unit.get('normal_base'):
                    md.channels._set_default(inlet,default)
                    if source_socket:
                        tree.links.new(source_socket,inlet)
                tree.links.new(output,target)
                token = _record(material,shader,channel,unit,nodes,target,source_socket,default,basis)
                created.append(token)
        # 更新复制层之间的邻接记录；既有手改旧层不认领。
        for kind, token in created:
            record = md._operation_record(material,kind,token)
            for entry in md._entries(record):
                # 末尾手加节点可能才是实际输出，以原记录的源连线确认目标。
                unit = next(unit for chain in chains.values() for unit in chain['layers']
                            if clones[unit['frame']].get(md.LIBRARIES[kind].OWNER)==token)
                actual_output = _socket(clones[unit['output'].node],unit['output'],True)
                destinations = [link.to_socket for link in actual_output.links
                                if link.to_node not in {clones[node] for node in unit['members']-unit['seeds']}]
                if len(destinations) != 1:
                    raise ValueError('复制层的输出连接不唯一')
                entry['target'] = md.color._socket_ref(destinations[0],False)
            md._write_record(material,record)
            if not md.verify(material,kind,token)['valid']:
                raise ValueError('复制后的细化层未通过结构检查')
        for record,old_target,new_target in neighbors:
            if (record['kind'],record['id']) in created:
                continue
            for entry in md._entries(record):
                if entry['target']==old_target:
                    entry['target']=new_target
            md._write_record(material,record)
        md._remember_target(material,shader)
        for node in tree.nodes:
            node.select = node not in old_nodes
        tree.nodes.active = clones[units[-1]['mix']]
        for node in removed:
            tree.nodes.remove(node)
        return {'layers':len(created),'channels':len(chains),'mode':mode}
    except Exception:
        for node in list(tree.nodes):
            if node not in old_nodes:
                tree.nodes.remove(node)
        for link in list(tree.links):
            tree.links.remove(link)
        for origin,target in old_links:
            tree.links.new(origin,target)
        for socket,value in old_defaults.items():
            socket.default_value = value
        for node,position in old_positions.items():
            node.location = position
            node.select = old_selection[node]
            for key,value in old_records[node].items():
                node[key] = value
        tree.nodes.active = old_active
        material.material_detail_visn.target_uuid,material.material_detail_visn.remembered_target = old_memory
        if old_uuid is None:
            if '_visn_detail_target_uuid' in shader:
                del shader['_visn_detail_target_uuid']
        else:
            shader['_visn_detail_target_uuid'] = old_uuid
        raise
    finally:
        if temp:
            bpy.data.materials.remove(temp)
