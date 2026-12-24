"""按需复用/追加用户法线叠加资产；不修改库文件或偏好设置。"""
from pathlib import Path

import bpy

from .material_detail_lib import channels

GROUP_NAME = '法线叠加 · 表面偏移相加'
LIBRARY_FILE = '桶桶的Blender资产库.blend'
_SOURCE = '_visn_detail_normal_asset_source'


def resolve(settings):
    explicit = settings.normal_asset_file
    if not explicit:
        exact = bpy.data.node_groups.get(GROUP_NAME)
        candidates = ([exact] if exact else []) + [group for group in bpy.data.node_groups if group.get(_SOURCE)]
        for group in candidates:
            try:
                channels.normal_group_sockets(group)
                return {'group': group.name, 'path': ''}
            except ValueError:
                pass
    paths = [Path(bpy.path.abspath(explicit)).resolve()] if explicit else [
        Path(bpy.path.abspath(library.path)) / LIBRARY_FILE for library in bpy.context.preferences.filepaths.asset_libraries]
    for path in paths:
        if not path.is_file():
            continue
        path = path.resolve()
        for group in bpy.data.node_groups:
            if group.get(_SOURCE) and Path(group[_SOURCE]).resolve() == path:
                channels.normal_group_sockets(group)
                return {'group': group.name, 'path': ''}
        # 这里只读名称清单，真正追加和接口复检在执行阶段。
        try:
            with bpy.data.libraries.load(str(path), link=False) as (source, _target):
                if GROUP_NAME in source.node_groups:
                    return {'group': GROUP_NAME, 'path': str(path)}
        except (OSError, RuntimeError) as error:
            raise ValueError('无法读取法线节点库：' + str(path)) from error
    raise ValueError('未找到法线叠加资产；请在材质细化设置中指定你的资产库 blend 文件')


def load(asset):
    if not asset['path']:
        group = bpy.data.node_groups.get(asset['group'])
        channels.normal_group_sockets(group)
        return group, []
    before = set(bpy.data.node_groups)
    try:
        with bpy.data.libraries.load(asset['path'], link=False) as (source, target):
            if GROUP_NAME not in source.node_groups:
                raise ValueError('资产库中已找不到法线叠加节点组')
            target.node_groups = [GROUP_NAME]
        group, = target.node_groups
        channels.normal_group_sockets(group)
        group[_SOURCE] = asset['path']
        return group, list(set(bpy.data.node_groups) - before)
    except Exception as error:
        discard(list(set(bpy.data.node_groups) - before))
        if isinstance(error, (OSError, RuntimeError)):
            raise ValueError('无法载入法线叠加资产：' + asset['path']) from error
        raise


def discard(groups):
    pending = list(groups)
    while pending:
        removable = [group for group in pending if group.users - int(group.use_fake_user) == 0]
        if not removable:
            return
        for group in removable:
            pending.remove(group)
            bpy.data.node_groups.remove(group)
