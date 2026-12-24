# 别馆模式 UI：📸快照 → 📋工程分析 → ✨灯光合成 → 灯光台 → 不可选对象 → 工具箱五面板 → 颈椎拯救者
# （保持原排列顺序）
# 颈椎拯救者的 core（属性/操作符）只随别馆模式注册（决策点 3）；
# 工程分析的 core 常驻，这里只注册它的面板。
# 灯光台面板引用蛙灾 Pond 的面板类（ui/pond/panels/lightdesk.py），正文零副本。
import bpy

from . import (snapshot_panel, analyzer_panel, light_compose_panel,
               lightdesk_panel, unselectable_panel, decals_panel, panels, outline_panel, addonmanager_panel,
               shader_panel, geometry_panel, print_panel, motionstyle_panel)
from ...core import addonmanager as _am_core


def _safe(fn):
    """单个面板注册失败不牵连后面的：热重载/重复注册时曾经整链断掉，
    结果是一部分面板静默消失（曲线还在画，侧栏却空了）。"""
    try:
        fn()
    except Exception as exc:
        print(f"[bekkan] {getattr(fn, '__module__', '?')}.{getattr(fn, '__name__', '?')} "
              f"失败：{type(exc).__name__}: {exc}")


def register():
    _safe(snapshot_panel.register)
    _safe(analyzer_panel.register)
    _safe(light_compose_panel.register)
    _safe(lightdesk_panel.register)
    _safe(unselectable_panel.register)
    _safe(decals_panel.register)
    _safe(panels.register)
    _safe(outline_panel.register)
    _safe(shader_panel.register)
    _safe(geometry_panel.register)
    _safe(print_panel.register)
    _safe(motionstyle_panel.register)   # Graph Editor 侧栏「动画」页（不在 3D 视图）
    _safe(_am_core.register)
    _safe(addonmanager_panel.register)


def unregister():
    # 先恢复被管理器移动过的面板，再注销本模式 UI。
    # 同样逐项包裹：某一项抛 "may not be registered" 时若直接中断，
    # 剩下的类会残留，再来一次注册就撞 "already registered"，整页消失。
    _safe(addonmanager_panel.unregister)
    _safe(_am_core.unregister)
    _safe(motionstyle_panel.unregister)
    _safe(print_panel.unregister)
    _safe(geometry_panel.unregister)
    _safe(shader_panel.unregister)
    _safe(outline_panel.unregister)
    _safe(panels.unregister)
    _safe(decals_panel.unregister)
    _safe(unselectable_panel.unregister)
    _safe(lightdesk_panel.unregister)
    _safe(light_compose_panel.unregister)
    _safe(analyzer_panel.unregister)
    _safe(snapshot_panel.unregister)
