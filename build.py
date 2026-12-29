"""构建别馆。独立工程分析工具可以单独打包，不参与主插件的注册和启动。"""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
DIST = ROOT / 'dist'
ASSETS = (
    'core/alpha_mask_nodes.blend',
    'core/decal_base.blend',
    'core/autoblend_assets/data.blend',
    'core/autoblend_assets/COPYING',
    'core/autoblend_assets/README.md',
    'core/material_detail_lib/ORIGIN.md',
    'core/playblast_assets/COPYING',
    'core/playblast_assets/ORIGIN.md',
)


def package_files():
    """直接发布开发目录内的单一入口，保留原包名和资源相对路径。"""
    for path in ('__init__.py', 'prefs.py', 'keymaps.py', 'lifecycle.py', 'LICENSE', *ASSETS):
        yield path, (ROOT / path).read_bytes()
    for folder in ('core', 'ui'):
        for source in sorted((ROOT / folder).rglob('*.py')):
            if '__pycache__' not in source.parts:
                yield source.relative_to(ROOT).as_posix(), source.read_bytes()


def analyzer_panel():
    """独立包只有工程分析面板，复用主包的表格、操作与绘制。"""
    source = (ROOT / 'ui/bekkan/analyzer_panel.py').read_text(encoding='utf-8')
    # 独立包没有工程检查父面板和面板管理器。
    start = source.index('class BEKKAN_PT_project_checks(')
    end = source.index('class VIEW3D_PT_analyze_visn(', start)
    source = source[:start] + source[end:]
    poll = source.index('    @classmethod\n    def poll(', start)
    draw = source.index('    def draw(', poll)
    source = source[:poll] + source[draw:]
    for old, new in (
        ('from ...core.analyzer import', 'from ..core.analyzer import'),
        ('from ...core.addonmanager.common import PANEL_CATEGORY', "PANEL_CATEGORY = '工程分析'"),
        ('from .prefs import module_enabled\n', ''),
        ("    bl_parent_id = 'BEKKAN_PT_project_checks'\n", ''),
        ("    bl_options = {'DEFAULT_CLOSED'}\n", ''),
        ('    BEKKAN_PT_project_checks,\n', ''),
    ):
        if source.count(old) != 1:
            raise ValueError(f'请核对独立工程分析面板的适配项 {old!r}')
        source = source.replace(old, new, 1)
    compile(source, 'ui/analyzer_panel.py', 'exec')
    return source.encode('utf-8')


def analyzer_files():
    template = ROOT / 'build_assets/analyzer'
    for name in ('__init__.py', 'prefs.py'):
        yield name, (template / name).read_bytes()
    for path in ('LICENSE', 'core/empty_cleanup.py'):
        yield path, (ROOT / path).read_bytes()
    for source in sorted((ROOT / 'core/analyzer').glob('*.py')):
        yield source.relative_to(ROOT).as_posix(), source.read_bytes()
    yield 'ui/analyzer_panel.py', analyzer_panel()


def build(analyzer=False):
    if analyzer:
        package, filename, files = 'analyzer_tool', 'analyzer_standalone.zip', analyzer_files()
    else:
        package, filename, files = 'pond_bekkan', 'pond_bekkan.zip', package_files()
    DIST.mkdir(exist_ok=True)
    output = DIST / filename
    # 构建中途失败时，保留上次成功的安装包。
    staging = output.with_suffix('.zip.tmp')
    try:
        with ZipFile(staging, 'w', ZIP_DEFLATED) as archive:
            for path, data in files:
                archive.writestr(f'{package}/{path}', data)
        staging.replace(output)
    finally:
        staging.unlink(missing_ok=True)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--analyzer', action='store_true', help='仅构建旧有的独立工程分析工具')
    print(build(parser.parse_args().analyzer))
