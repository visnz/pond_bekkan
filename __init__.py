# 别馆个人维护版。沿用包名与原作者信息，兼容已有偏好和快捷键。
bl_info = {
    "name": "PondBekkan",
    "category": "3D View",
    "author": "蛙灾 & 桶桶",
    "blender": (5, 2, 0),
    "location": "View3D > Sidebar（N 面板）",
    "description": "别馆工具箱 · 场景制作、动画、节点与工程管理",
    "version": (2, 0, 0),
}


# ── 开发期热重载（禁用/启用或 F8 时子模块一并刷新） ──
import importlib
import sys


def _refresh_submodules():
    """按真实依赖关系重新导入，避免重载后跨文件混用两版类。"""
    # Blender 通常已先调用 unregister。重复释放空注册表是安全的。
    if '_registry' in globals():
        _registry.unregister()
    prefix = __name__ + '.'
    for name in tuple(sys.modules):
        if not name.startswith(prefix):
            continue
        child = sys.modules.pop(name)
        # reload 保留根模块的 globals；只清除指向旧子模块的直接绑定。
        local = name[len(prefix):]
        if globals().get(local) is child:
            globals().pop(local, None)
    importlib.invalidate_caches()


if globals().get('_addon_loaded'):
    _refresh_submodules()
_addon_loaded = True


from . import prefs, core, ui, keymaps
from .lifecycle import Registry

_registry = Registry((prefs, core, ui, keymaps))


def register():
    _registry.register()


def unregister():
    _registry.unregister()
