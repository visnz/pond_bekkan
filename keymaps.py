"""统一管理别馆默认键位，只移除本次创建的条目。"""
import bpy

from .core.playblast import legacy_preferences


# 顺序与原注册顺序一致，兼容修改过的插件快捷键。
_VIEW = ('3D View', 'VIEW_3D')
_SCREEN = ('Screen', 'EMPTY')
_BINDINGS = (
    (_VIEW, 'wm.toggle_pond_bekkan_sidebar_visn', 'ACCENT_GRAVE', dict(ctrl=True)),
    (_VIEW, 'object.drag_slider', 'RIGHTMOUSE', dict(alt=True)),
    (_VIEW, 'object.take_snapshot', 'RIGHTMOUSE', dict(ctrl=True, alt=True)),
    (_SCREEN, 'render.replay_playblast_visn', 'F11', dict(ctrl=True, shift=True)),
    (_SCREEN, 'render.playblast_visn', 'F12', dict(ctrl=True, shift=True)),
    (_SCREEN, 'script.reload', 'F8', {}),
)
_owned = []


def _install():
    wm = getattr(bpy.context, 'window_manager', None)
    config = wm.keyconfigs.addon if wm else None
    if config is None:
        return False
    legacy = legacy_preferences(bpy.context) is not None
    for (name, space), operator, key, mods in _BINDINGS:
        if legacy and operator in {'render.playblast_visn', 'render.replay_playblast_visn'}:
            continue
        km = config.keymaps.get(name)
        if km is None:
            km = config.keymaps.new(name=name, space_type=space, region_type='WINDOW')
        # 不接管其它插件或既有配置注册的同一条目。
        if any(item.idname == operator and item.type == key and item.value == 'PRESS'
               and all(getattr(item, m) == mods.get(m, False)
                       for m in ('ctrl', 'shift', 'alt', 'oskey'))
               for item in km.keymap_items):
            continue
        item = km.keymap_items.new(operator, key, 'PRESS', **mods)
        _owned.append((km, item))
    return True


def _on_startup():
    # Blender 启动时键位表可能晚于插件创建。
    if not _install() and not bpy.app.background:
        return 0.5
    return None


def register():
    if not _owned and not _install() and not bpy.app.timers.is_registered(_on_startup):
        bpy.app.timers.register(_on_startup, first_interval=0.5)


def unregister():
    if bpy.app.timers.is_registered(_on_startup):
        bpy.app.timers.unregister(_on_startup)
    while _owned:
        km, item = _owned.pop()
        try:
            km.keymap_items.remove(item)
        except (ReferenceError, RuntimeError, ValueError):
            # 用户已重置键位，旧 RNA 条目可能失效。
            continue
