"""隔离本地 bare 远端：更新、未提交修改保护、分叉拒绝及重载时机。"""
import importlib
from pathlib import Path
import queue
import subprocess
import sys
import tempfile

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
debug = importlib.import_module(ROOT.name + '.core.debug')
git = debug._git_executable()


def run(root, *args):
    result = subprocess.run([git, '-C', str(root), *args], capture_output=True,
                            encoding='utf-8', errors='replace', timeout=20,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def commit(root, message):
    run(root, 'add', '.')
    run(root, '-c', 'user.name=Plugin Test', '-c', 'user.email=plugin-test@example.invalid',
        'commit', '-m', message)


def fails(root):
    before = run(root, 'rev-parse', 'HEAD')
    try:
        debug.pull_addon_repository(root, git=git, timeout=20)
        raise AssertionError('Expected pull to fail')
    except RuntimeError:
        pass
    assert run(root, 'rev-parse', 'HEAD') == before


with tempfile.TemporaryDirectory(prefix='git-update-', dir=ROOT / 'temp') as folder:
    folder = Path(folder).resolve()
    remote, source, target = (folder / name for name in ('remote.git', 'source', 'target'))
    run(folder, 'init', '--bare', '--initial-branch=main', str(remote))
    run(folder, 'clone', str(remote), str(source))
    (source / 'feature.txt').write_text('first', encoding='utf-8')
    commit(source, 'Initial fixture')
    run(source, 'push', '-u', 'origin', 'main')
    run(folder, 'clone', str(remote), str(target))
    (source / 'feature.txt').write_text('second', encoding='utf-8')
    commit(source, 'Remote feature')
    run(source, 'push')
    updated = debug.pull_addon_repository(target, git=git, timeout=20)
    assert updated['changed'] and (target / 'feature.txt').read_text() == 'second'
    assert not debug.pull_addon_repository(target, git=git, timeout=20)['changed']
    (target / 'local-only.txt').write_text('keep me', encoding='utf-8')
    (source / 'another.txt').write_text('remote', encoding='utf-8')
    commit(source, 'Unrelated update')
    run(source, 'push')
    fails(target)
    assert (target / 'local-only.txt').read_text() == 'keep me'
    assert not (target / 'another.txt').exists()
    run(target, 'add', 'local-only.txt')
    fails(target)
    commit(target, 'Save local work')
    fails(target)  # 本地保存后已有分叉，仍由用户人工合并。
    run(target, '-c', 'user.name=Plugin Test', '-c', 'user.email=plugin-test@example.invalid',
        'merge', '--no-edit', 'origin/main')
    (target / 'feature.txt').write_text('local editing', encoding='utf-8')
    (source / 'feature.txt').write_text('third', encoding='utf-8')
    commit(source, 'Conflicting remote update')
    run(source, 'push')
    fails(target)
    assert (target / 'feature.txt').read_text() == 'local editing'
    assert not run(target, 'ls-files', '--unmerged')
    (target / 'feature.txt').write_text('second', encoding='utf-8')
    fails(target)  # 非冲突的本地提交也形成分叉，不自动合并。
    run(target, '-c', 'user.name=Plugin Test', '-c', 'user.email=plugin-test@example.invalid',
        'merge', '--no-edit', 'origin/main')
    (target / 'local-commit.txt').write_text('local', encoding='utf-8')
    commit(target, 'Local commit')
    (source / 'another.txt').write_text('new remote', encoding='utf-8')
    commit(source, 'Diverged remote')
    run(source, 'push')
    fails(target)
    subfolder = target / 'not-an-addon'
    subfolder.mkdir()
    try:
        debug.pull_addon_repository(subfolder, git=git)
        raise AssertionError('Must reject parent repository')
    except RuntimeError as error:
        assert '不是 Git 仓库' in str(error)
    run(target, 'checkout', '--detach')
    fails(target)

calls = []
original_reload, original_popup = debug._reload_addon_from_disk, debug._show_update_result
debug._reload_addon_from_disk = lambda: calls.append('reload')
debug._show_update_result = lambda *args: calls.append(args[0])
try:
    for kind, result in (('error', 'test failure'), ('manual', '需要人工处理'), ('done', updated)):
        debug._pull_job = {'events': queue.Queue(), 'status': 'Testing'}
        debug._pull_job['events'].put((kind, result))
        assert debug._poll_pull_job() is None
        assert debug._pull_job is None
    assert calls == ['拉取失败，未重载', '无法直接拉取，需要人工处理', 'reload', '拉取完成并已重载']
finally:
    debug._reload_addon_from_disk, debug._show_update_result = original_reload, original_popup
print('PASS_DEBUG_GIT_UPDATE', bpy.app.version_string)
