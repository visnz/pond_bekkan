"""按 Blender 注册目录的发布索引查找细节资产，仅在添加时载入打包 Image。"""
from functools import lru_cache
import hashlib
import inspect
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

import bpy

LEGACY_FILE = '常用写实类贴图.blend'


def _child(root, value):
    path = (root / value).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError('资产路径超出注册目录')
    return path


def _relative_url(value):
    parts = urlsplit(value)
    if parts.netloc or parts.scheme or parts.query or parts.fragment:
        raise ValueError('细节资产需要库内相对 URL')
    return unquote(parts.path)


def _read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _standalone(root, lib, prefix):
    # 同步包可仅含 blend 和 cats；只读取目录文本，不把节点组、证据图或 4K 像素追加进工程。
    for blend in root.rglob(LEGACY_FILE):
        with bpy.data.libraries.load(str(blend), link=False) as (source, target):
            if '写实贴图目录.v2.json' not in source.texts:
                continue
            target.texts = ['写实贴图目录.v2.json']
        text = target.texts[0]
        try:
            catalog = json.loads(text.as_string())
        finally:
            bpy.data.texts.remove(text)
        stat = blend.stat()
        for asset in catalog['assets']:
            for variant in asset['variants']:
                label = variant.get('packed_image', '')
                if not label or not label.casefold().startswith(prefix.casefold()):
                    continue
                record = {k: catalog[k] for k in ('schema_version','example_only','pack_id','staging_defaults')}
                record['asset'] = asset
                yield dict(path=str(blend / 'NodeTree' / label), label=label, blend=str(blend),
                           group=asset['blender_asset'], image=label, digest=variant['sha256'],
                           record=json.dumps(record, ensure_ascii=False), library=lib.name,
                           file_hash=str(stat.st_mtime_ns), file_url='', thumb_url='', thumb_hash='')


def entries(lib, prefix):
    root = Path(bpy.path.abspath(lib.path)).resolve()
    meta = root / '_asset-library-meta.json'
    if not meta.is_file():
        if not getattr(lib, 'use_remote_url', False) and root.is_dir():
            yield from _standalone(root, lib, prefix)
        return
    url = _read(meta)['api_versions']['v1']['url']
    index = _read(_child(root, _relative_url(url)))
    for page_ref in index['pages']:
        page = _read(_child(root, _relative_url(page_ref['url'])))
        files = {f['path']: f for f in page['files']}
        for asset in page['assets']:
            if asset['id_type'] != 'NODETREE':
                continue
            name = asset['name']
            props = asset.get('meta', {}).get('properties', [])
            record = next((p['value'] for p in props if p['name'] == 'detail_asset_json'), '')
            file = next((files[p] for p in asset['files'] if p in files), None)
            if not file:
                continue
            variant = {}
            if record:
                info = json.loads(record)['asset']
                variant = next((v for v in info['variants'] if v.get('storage') == Path(file['path']).name and v.get('packed_image')), {})
                if not variant:
                    continue
                label = variant['packed_image']
            elif Path(file['path']).name == LEGACY_FILE and '灰度遮罩' in asset['meta'].get('tags', []):
                label = '00_detail_' + name
            else:
                continue
            if not label.casefold().startswith(prefix.casefold()):
                continue
            blend = _child(root, file['path'])
            thumb = asset.get('thumbnail', {})
            yield dict(path=str(blend / 'NodeTree' / label), label=label, blend=str(blend),
                       group=name, image=variant.get('packed_image',''), digest=variant.get('sha256',''),
                       record=record, library=lib.name, file_hash=file['hash'], file_url=file['url'],
                       thumb_url=thumb.get('url',''), thumb_hash=thumb.get('hash',''))


def _args(lib, download):
    # 5.2为(URL,缓存目录)，5.3在中间增加认证token；按实际函数能力匹配，避免错位。
    args = (lib.remote_url,)
    if 'asset_library_auth_token' in inspect.signature(download).parameters:
        args += (lib.auth_token if getattr(lib, 'use_auth_token', False) else '',)
    return (*args, Path(bpy.path.abspath(lib.path)))


def preview(info, lib):
    blend = Path(info['blend'])
    if blend.is_file():
        # A remote file can still belong to an older index while the new thumbnails arrive.
        stat = blend.stat()
        if not getattr(lib, 'use_remote_url', False) or (
                _file_hash(blend, stat.st_size, stat.st_mtime_ns) == info['file_hash'].lower()):
            return str(blend / 'NodeTree' / info['group'])
    url = info['thumb_url']
    if not url:
        return ''
    root = Path(lib.path).resolve()
    path = _child(root, _relative_url(url))
    if path.is_file() or not getattr(lib,'use_remote_url',False):
        return str(path)
    digest = info['thumb_hash'].split(':')[-1]
    if not re.fullmatch('[0-9a-fA-F]{64}',digest):
        return ''
    dst = Path(bpy.app.tempdir) / ('pond-detail-' + digest + '.webp')
    if not dst.exists() and bpy.app.online_access and not bpy.app.background:
        from _bpy_internal.assets.remote_library import asset_downloader
        asset_downloader.download_preview(*_args(lib, asset_downloader.download_preview), url, info['thumb_hash'], dst)
    return str(dst)


@lru_cache(maxsize=64)
def _file_hash(path, size, mtime_ns):
    # size 和 mtime_ns 使替换后的缓存文件重新校验。
    with path.open('rb') as stream:
        return 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()


def ensure_available(info):
    lib = bpy.context.preferences.filepaths.asset_libraries.get(info['library'])
    if not lib or not getattr(lib,'enabled',True):
        raise ValueError('资产库已变更，请刷新候选列表')
    root = Path(lib.path).resolve()
    path = _child(root,info['blend'])
    if not getattr(lib,'use_remote_url',False):
        if path.is_file():
            return path
        raise ValueError('库内 blend 文件不存在，请刷新资产库')
    from _bpy_internal.assets.remote_library import asset_downloader
    if path.is_file():
        stat = path.stat()
        if _file_hash(path, stat.st_size, stat.st_mtime_ns) == info['file_hash'].lower():
            return path
    if not bpy.app.online_access:
        raise ValueError('贴图库尚未缓存，请启用 Blender 在线访问并刷新')
    _child(root,_relative_url(info['file_url']))
    asset_downloader.download_asset_file(*_args(lib, asset_downloader.download_asset_file),
                                         info['file_url'],info['file_hash'],path)
    raise ValueError('Blender 正在下载细节资产，下载完成后再点添加')


def load(info):
    source = ensure_available(info)
    key = json.dumps([str(source),info['file_hash'],info['group']],ensure_ascii=False)
    existing = next((im for im in bpy.data.images if im.get('pond_detail_source') == key and im.packed_file),None)
    if existing:
        return existing,False
    name = info['image']
    # 早期两张资产的贴图名是 Eagle ID，只能沿真实节点组引用找到它。
    if not name:
        before = set(bpy.data.images)
        im = None
        with bpy.data.libraries.load(str(source),link=False) as (src,dst):
            if info['group'] not in src.node_groups:
                raise ValueError('资产与索引不一致，请刷新库')
            dst.node_groups = [info['group']]
        group = dst.node_groups[0]
        try:
            maps = {n.image for n in group.nodes if n.type=='TEX_IMAGE' and n.image and n.image.packed_file}
            if len(maps)!=1:
                raise ValueError('旧资产缺少唯一的打包图')
            im = maps.pop()
        finally:
            bpy.data.node_groups.remove(group)
            for extra in set(bpy.data.images) - before:
                if extra != im and extra.users == 0:
                    bpy.data.images.remove(extra)
        created = im not in before
    else:
        with bpy.data.libraries.load(str(source),link=False) as (src,dst):
            if name not in src.images:
                raise ValueError('索引中的打包图不存在，请刷新库')
            dst.images=[name]
        im = dst.images[0]
        created = True
    if not im.packed_file or (info['digest'] and hashlib.sha256(im.packed_file.data).hexdigest()!=info['digest']):
        if created:
            bpy.data.images.remove(im)
        raise ValueError('资产贴图校验失败，请重新同步库')
    im['pond_detail_source']=key
    if info['record']:
        im['detail_asset_json']=info['record']
    return im,created

