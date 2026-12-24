# 插件开发调试：延迟注销并从磁盘重新导入本插件。
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading

import bpy


def _reload_addon_from_disk():
    """在 UI 操作结束后调用；先注销旧类，再重新导入整个插件包。"""
    import addon_utils
    import importlib
    import sys
    package = __package__.rpartition('.')[0]
    old = sys.modules.get(package)
    persistent = getattr(old, '__addon_persistent__', False)
    errors = []
    def on_error(exc=None):
        import traceback
        errors.append(''.join(traceback.format_exception(exc)) if exc is not None
                      else traceback.format_exc())
    addon_utils.disable(package, default_set=False, refresh_handled=True, handle_error=on_error)
    if errors:
        raise RuntimeError('注销插件失败：' + '\n'.join(errors))
    for name in tuple(sys.modules):
        if name == package or name.startswith(package + '.'):
            del sys.modules[name]
    importlib.invalidate_caches()
    module = addon_utils.enable(package, default_set=False, persistent=persistent, refresh_handled=True,
                                handle_error=on_error)
    if module is None or errors:
        raise RuntimeError('重新加载失败：' + '\n'.join(errors))
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()
    print('[PondBekkan] 已从磁盘重载插件')


_reload_pending = False
_pull_job = None


class ManualGitIntervention(RuntimeError):
    pass


def _addon_git_root():
    # resolve 会沿 5.3 的目录联接找到实际维护的源码仓库。
    return Path(__file__).resolve().parents[1]


def _git_executable():
    git = shutil.which('git')
    if git:
        return git
    if os.name == 'nt':
        for variable in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
            base = os.environ.get(variable)
            if base:
                candidate = Path(base) / 'Git' / 'cmd' / 'git.exe'
                if candidate.is_file():
                    return str(candidate)
    raise RuntimeError('没有找到 Git，请先安装 Git 并让 Blender 能找到它')


def _git_run(git, root, arguments, timeout):
    env = os.environ.copy()
    env.update(GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never', GIT_OPTIONAL_LOCKS='0')
    try:
        result = subprocess.run(
            [git, '-C', str(root), *arguments], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, encoding='utf-8', errors='replace',
            timeout=timeout, env=env,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as error:
        raise RuntimeError('Git 操作超时，未重载插件；请检查网络和仓库状态') from error
    if result.returncode:
        raise RuntimeError((result.stdout + '\n' + result.stderr).strip()
                           or f'Git 操作失败（{result.returncode}）')
    return result.stdout.strip()


def pull_addon_repository(root, git=None, progress=None, timeout=120):
    """只处理插件自己的仓库；不自动提交、暂存、重置或解决分叉。线程中不访问 bpy。"""
    root = Path(root).resolve()
    if not (root / '.git').exists():
        raise RuntimeError('插件目录不是 Git 仓库；请使用仓库版插件，压缩包安装版不能直接拉取')
    git = git or _git_executable()
    run = lambda *args: _git_run(git, root, list(args), timeout)
    if Path(run('rev-parse', '--show-toplevel')).resolve() != root:
        raise RuntimeError('Git 仓库根目录与插件目录不一致，未拉取')
    branch = run('symbolic-ref', '--short', 'HEAD')
    upstream = run('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}')
    if run('status', '--porcelain', '--untracked-files=normal'):
        raise ManualGitIntervention('本地有未提交内容，无法直接拉取。请先人工提交或处理修改后重试。')
    before = run('rev-parse', 'HEAD')
    if progress:
        progress('正在拉取 ' + upstream)
    # pull 先更新远端引用；仅允许快进，绝不进入自动合并/变基或冲突状态。
    try:
        output = run('pull', '--no-rebase', '--ff-only')
    except RuntimeError as error:
        try:
            ahead, behind = map(int, run('rev-list', '--left-right', '--count',
                                         'HEAD...@{upstream}').split())
        except (RuntimeError, ValueError):
            raise error
        if ahead and behind:
            raise ManualGitIntervention('本地与远端都有新提交，无法直接拉取。请人工合并分支后重试。') from error
        raise
    after = run('rev-parse', 'HEAD')
    return {'branch': branch, 'upstream': upstream, 'before': before, 'after': after,
            'changed': before != after, 'output': output}


def _pull_worker(job, root):
    try:
        result = pull_addon_repository(
            root, progress=lambda text: job['events'].put(('progress', text)))
        job['events'].put(('done', result))
    except ManualGitIntervention as error:
        job['events'].put(('manual', str(error)))
    except Exception as error:
        job['events'].put(('error', str(error)))


def update_status():
    return _pull_job['status'] if _pull_job is not None else None


def _show_update_result(title, lines, error=False):
    def draw(menu, context):
        for line in lines:
            menu.layout.label(text=line)
    bpy.context.window_manager.popup_menu(draw, title=title, icon='ERROR' if error else 'CHECKMARK')


def _poll_pull_job():
    global _pull_job, _reload_pending
    job = _pull_job
    if job is None:
        return None
    final = None
    while True:
        try:
            kind, value = job['events'].get_nowait()
        except queue.Empty:
            break
        if kind == 'progress':
            job['status'] = value
        else:
            final = kind, value
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()
    if final is None:
        return 0.2
    _pull_job = None
    kind, value = final
    if kind in {'error', 'manual'}:
        print('[PondBekkan] 拉取失败：' + value)
        _show_update_result('无法直接拉取，需要人工处理' if kind == 'manual' else '拉取失败，未重载',
                            [*value.splitlines()[-8:], '当前插件继续运行；处理后再点击此按钮。'], True)
        return None
    _reload_pending = True
    try:
        _reload_addon_from_disk()
        _show_update_result('拉取完成并已重载', [
            f'{value["branch"]}：{value["before"][:7]} → {value["after"][:7]}'
            if value['changed'] else f'{value["branch"]} 已是最新，插件已重载'])
    except Exception as error:
        import traceback
        traceback.print_exc()
        _show_update_result('已拉取，但重载失败',
                            [str(error), '请查看系统控制台，修复后重新启用插件。'], True)
    finally:
        _reload_pending = False
    return None


class WM_OT_reload_pond_bekkan(bpy.types.Operator):
    bl_idname = 'wm.reload_pond_bekkan_visn'
    bl_label = '重载插件'
    bl_description = '从磁盘重新加载池塘/别馆代码，保留偏好设置；快照等临时状态会清空'

    @classmethod
    def poll(cls, context):
        return not _reload_pending and _pull_job is None

    def execute(self, context):
        global _reload_pending
        _reload_pending = True
        def reload_later():
            global _reload_pending
            try:
                _reload_addon_from_disk()
            except Exception:
                import traceback
                traceback.print_exc()
                def draw_error(menu, context):
                    menu.layout.label(text='插件重载失败，请查看系统控制台；修复后重新启用插件。')
                bpy.context.window_manager.popup_menu(draw_error, title='重载失败', icon='ERROR')
            finally:
                _reload_pending = False
            return None
        bpy.app.timers.register(reload_later, first_interval=0.2)
        self.report({'INFO'}, '正在从磁盘重载池塘/别馆插件…')
        return {'FINISHED'}


class WM_OT_pull_reload_pond_bekkan(bpy.types.Operator):
    bl_idname = 'wm.pull_reload_pond_bekkan_visn'
    bl_label = '拉取最新＋重载'
    bl_description = ('从插件仓库当前分支拉取远端更新，成功后重载；本地有未提交内容或分叉提交时'
                      '提示人工处理；快照等临时状态会清空')

    @classmethod
    def poll(cls, context):
        return not _reload_pending and _pull_job is None

    def execute(self, context):
        global _pull_job
        root = _addon_git_root()
        if not (root / '.git').exists():
            self.report({'WARNING'}, '当前插件不是 Git 仓库版，无法直接拉取更新')
            return {'CANCELLED'}
        try:
            _git_executable()
        except RuntimeError as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        job = {'events': queue.Queue(), 'status': '正在检查插件仓库'}
        _pull_job = job
        threading.Thread(target=_pull_worker, args=(job, root), daemon=True).start()
        bpy.app.timers.register(_poll_pull_job, first_interval=0.2)
        self.report({'INFO'}, '正在后台拉取最新版本，完成后自动重载插件…')
        return {'FINISHED'}


def register():
    bpy.utils.register_class(WM_OT_reload_pond_bekkan)
    bpy.utils.register_class(WM_OT_pull_reload_pond_bekkan)


def unregister():
    global _pull_job
    # 禁用/手动热重载时取消 UI 回调；正在执行的 Git 完成后也不自动启用插件。
    _pull_job = None
    if bpy.app.timers.is_registered(_poll_pull_job):
        bpy.app.timers.unregister(_poll_pull_job)
    bpy.utils.unregister_class(WM_OT_pull_reload_pond_bekkan)
    bpy.utils.unregister_class(WM_OT_reload_pond_bekkan)
