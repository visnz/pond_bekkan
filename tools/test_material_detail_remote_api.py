"""远程细化资产回归：使用当前Blender真实下载接口签名拦截请求，不访问外网。"""
import importlib
import inspect
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import create_autospec, patch

import bpy
from _bpy_internal.assets.remote_library import asset_downloader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
registered = importlib.import_module(ROOT.name + '.core.material_detail_registered')
md = importlib.import_module(ROOT.name + '.core.material_detail')
OUT = ROOT / 'temp' / ('detail-remote-api-' + str(bpy.app.version[1]))
OUT.mkdir(parents=True, exist_ok=True)


def legacy_api(asset_library_url, asset_library_local_path, asset_url, asset_hash, save_to):
    pass


def auth_api(asset_library_url, asset_library_auth_token, asset_library_local_path, asset_url, asset_hash, save_to):
    pass


with tempfile.TemporaryDirectory(dir=OUT) as folder:
    root = Path(folder)
    lib = SimpleNamespace(name='Test remote library', path=str(root), enabled=True,
                          remote_url='https://example.invalid/assets/', use_remote_url=True,
                          use_auth_token=True, auth_token='fixture-token')
    for func, expected in ((legacy_api, (lib.remote_url, root)),
                           (auth_api, (lib.remote_url, lib.auth_token, root))):
        args = registered._args(lib, func)
        assert args == expected
        inspect.signature(func).bind(*args, 'file.blend', 'sha256:' + 'a'*64, root/'file.blend')
    lib.use_auth_token = False
    assert registered._args(lib, auth_api)[1] == ''
    assert registered._args(lib, legacy_api) == (lib.remote_url, root)

    record = {'asset': {'variants': [{'storage': 'detail.blend', 'packed_image': '00_detail_scratch',
                                      'sha256': 'a'*64}]}}
    page = {'files': [{'path': 'detail.blend', 'url': 'detail.blend', 'hash': 'sha256:' + 'b'*64}],
            'assets': [{'id_type': 'NODETREE', 'name': 'Scratch', 'files': ['detail.blend'],
                        'meta': {'properties': [{'name': 'detail_asset_json', 'value': json.dumps(record)}]},
                        'thumbnail': {'url': 'thumb.webp', 'hash': 'sha256:' + 'c'*64}}]}
    for name, value in (('_asset-library-meta.json', {'api_versions': {'v1': {'url': 'index.json'}}}),
                        ('index.json', {'pages': [{'url': 'page.json'}]}), ('page.json', page)):
        (root/name).write_text(json.dumps(value), encoding='utf-8')
    infos = list(registered.entries(lib, '00_detail_'))
    assert len(infos) == 1
    info = infos[0]
    assert info['label'] == '00_detail_scratch'

    # 两个mock使用当前运行版本的真实签名；多传一个参数会在调用前抛出TypeError。
    preview = create_autospec(asset_downloader.download_preview)
    asset = create_autospec(asset_downloader.download_asset_file)
    app = SimpleNamespace(tempdir=str(root), online_access=True, background=False)
    libraries = {lib.name: lib}
    fake_bpy = SimpleNamespace(app=app, path=bpy.path,
                              context=SimpleNamespace(preferences=SimpleNamespace(
                                  filepaths=SimpleNamespace(asset_libraries=libraries))))
    with patch.object(registered, 'bpy', fake_bpy), \
            patch.object(asset_downloader, 'download_preview', preview), \
            patch.object(asset_downloader, 'download_asset_file', asset):
        thumb = registered.preview(info, lib)
        assert thumb == str(root/('pond-detail-' + 'c'*64 + '.webp'))
        args = preview.call_args.args
        assert args == (*registered._args(lib, preview), info['thumb_url'], info['thumb_hash'], Path(thumb))
        assert preview.call_count == 1
        Path(thumb).write_bytes(b'cached preview fixture')
        assert registered.preview(info, lib) == thumb and preview.call_count == 1
        try:
            registered.ensure_available(info)
            raise AssertionError('缺失资产应提示异步下载')
        except ValueError as exc:
            assert '正在下载' in str(exc)
        assert asset.call_count == 1
        assert asset.call_args.args == (*registered._args(lib, asset), info['file_url'],
                                       info['file_hash'], root/'detail.blend')

        # 复现截图对应的扫描入口：下载预览不会中断整库、候选仍会加入列表。
        Path(thumb).unlink()
        md.register()
        try:
            mat = bpy.data.materials.new('Remote API regression')
            settings = mat.material_detail_visn
            context = SimpleNamespace(preferences=SimpleNamespace(filepaths=SimpleNamespace(
                asset_libraries=libraries)))
            md.scan_assets(settings, context, lib.name)
            assert settings.library_error == ''
            assert len(settings.asset_files) == 1 and settings.asset_files[0].preview_path == thumb
            assert preview.call_count == 2
        finally:
            bpy.data.materials.remove(mat)
            md.unregister()
        app.online_access = False
        assert registered.preview(info, lib) == thumb and preview.call_count == 2
        try:
            registered.ensure_available(info)
            raise AssertionError('离线不应发起下载')
        except ValueError as exc:
            assert '在线访问' in str(exc)
        assert asset.call_count == 1

(OUT/'result.json').write_text(json.dumps({'ok': True, 'version': bpy.app.version_string,
    'preview_signature': str(inspect.signature(asset_downloader.download_preview)),
    'asset_signature': str(inspect.signature(asset_downloader.download_asset_file))}, indent=2), encoding='utf-8')
print('PASS_DETAIL_REMOTE_API', bpy.app.version_string)
