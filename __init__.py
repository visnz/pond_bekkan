# PondBekkan —— 池塘 × 别馆 合并插件
# 逻辑层（core）一套代码共同维护；UI 层（ui）两套皮肤：
#   蛙灾模式 = 池塘四抽屉（蛙灾）  别馆模式 = 别馆工具箱（桶桶）
# 发行三版本（build.py 产出，改 _build_mode.py 与 bl_info 名称）：
#   合体版 pond_bekkan（偏好设置里切换模式，默认蛙灾）
#   蛙灾独立版 Pond ／ 别馆独立版 bekkan_visn（无开关，打开即原 UI）
bl_info = {
    "name": "PondBekkan",
    "category": "3D View",
    "author": "蛙灾 & 桶桶",
    "blender": (5, 2, 0),  # 仅支持 Blender 5.2
    "location": "View3D > Sidebar（N 面板）",
    "description": "池塘与别馆的合并工具箱：一套核心，两套界面",
    "version": (1, 0, 0),
}

import bpy

# ── 开发期热重载（禁用/启用或 F8 时子模块一并刷新） ──
import importlib
import sys


def _reload_submodules():
    pkg = __name__
    mods = sorted((m for m in sys.modules if m.startswith(pkg + ".")),
                  reverse=True)
    for name in mods:
        try:
            importlib.reload(sys.modules[name])
        except Exception as e:
            print(f"[pond_bekkan] reload {name} 失败: {e}")


# 顶层模块被 Blender 重新导入时（F8 / 重新勾选），刷新所有子模块
if "_addon_loaded" in globals():
    _reload_submodules()
_addon_loaded = True

from . import prefs as _prefs
from . import core as _core
from . import ui as _ui


# ── F8 = 重载脚本 ──
# Blender 5.x 的默认键位表（presets/keyconfig/keymap_data/blender_default.py:879）
# 只在 legacy（Blender 2.7x 键位表）分支里绑了 script.reload → F8；
# 默认 "Blender" 键位表里 F8 是空的（Shift+F8 才是切到序列编辑器）。
# 这里用 addon 键位表补回来：只在插件启用时存在，不写进用户键位表。
_F8_KM = {"km": None, "kmi": None}


def _register_f8_reload():
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is None:
        return
    km = kc.keymaps.get("Screen")
    if km is None:
        km = kc.keymaps.new(name="Screen", space_type="EMPTY",
                            region_type="WINDOW")
    # 已经存在就别重复加（F8 热重载会重新走一遍 register）
    for kmi in km.keymap_items:
        if kmi.idname == "script.reload" and kmi.type == "F8":
            return
    kmi = km.keymap_items.new("script.reload", type="F8", value="PRESS")
    _F8_KM["km"], _F8_KM["kmi"] = km, kmi


def _unregister_f8_reload():
    km, kmi = _F8_KM["km"], _F8_KM["kmi"]
    if km is not None and kmi is not None:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _F8_KM["km"] = _F8_KM["kmi"] = None


def _ensure_f8_later():
    """开机自启这条路上，addon 键位表可能还没建好（window_manager 未就绪），
    注册时加不进去。等事件循环转起来再补一次，只跑一趟。"""
    try:
        _register_f8_reload()
    except Exception:
        pass
    return None


def register():
    _prefs.register()
    _core.register()
    _ui.register()  # 内部按构建版本/偏好设置决定初始模式
    _register_f8_reload()
    if _F8_KM["kmi"] is None:
        try:
            bpy.app.timers.register(_ensure_f8_later, first_interval=1.0)
        except Exception:
            pass


def unregister():
    try:
        if bpy.app.timers.is_registered(_ensure_f8_later):
            bpy.app.timers.unregister(_ensure_f8_later)
    except Exception:
        pass
    _unregister_f8_reload()
    _ui.unregister()
    _core.unregister()
    _prefs.unregister()
