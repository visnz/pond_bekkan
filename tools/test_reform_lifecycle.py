"""只在独立、出厂设置的 Blender 进程运行。验证单入口注册、失败回退和键位所有权。"""
import importlib
from pathlib import Path
import sys
from types import SimpleNamespace

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
Registry = importlib.import_module(ROOT.name + '.lifecycle').Registry
events = []


def component(name, fail=False):
    def start():
        events.append('+' + name)
        if fail:
            raise RuntimeError('fixture')
    return SimpleNamespace(__name__=name, register=start, unregister=lambda: events.append('-' + name))


broken = Registry((component('a'), component('b', True), component('c')))
try:
    broken.register()
except RuntimeError as error:
    assert str(error) == 'fixture'
else:
    raise AssertionError('必须报告注册失败')
broken.unregister()
assert events == ['+a', '+b', '-b', '-a'], events
print('PASS_REGISTRATION_ROLLBACK')

kc = bpy.context.window_manager.keyconfigs.addon
view = kc.keymaps.new(name='3D View', space_type='VIEW_3D')
other = view.keymap_items.new('object.take_snapshot', 'RIGHTMOUSE', 'PRESS', ctrl=True, alt=True)
other_id = other.id
errors = []


def count_binding(name, op):
    km = kc.keymaps.get(name)
    return sum(1 for item in km.keymap_items if item.idname == op) if km else 0


def enable():
    mod = addon_utils.enable(ROOT.name, default_set=True, refresh_handled=True, handle_error=errors.append)
    assert mod and not errors, errors
    assert Path(mod.__file__).resolve().parent == ROOT
    bake = mod.core.shader_bake
    assert bake.BakeInputError is bake.selection.BakeInputError
    assert bake.usable_outputs is bake.selection.usable_outputs
    assert isinstance(mod.core._registry, mod.lifecycle.Registry)
    assert isinstance(mod.ui.bekkan._panels, mod.lifecycle.Registry)
    assert mod.core._MODULES.count(mod.core.curve_sync) == 1
    assert hasattr(bpy.types.Scene, 'curve_sync_visn')
    assert bpy.ops.anim.curve_sync_visn.get_rna_type()
    assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_keyframe_audit_graph')
    return mod


def disable():
    addon_utils.disable(ROOT.name, default_set=False, refresh_handled=True, handle_error=errors.append)
    assert not errors, errors
    assert not hasattr(bpy.types.Scene, 'curve_sync_visn')
    assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_keyframe_audit_graph') is None


addon = enable()
addon.register()
addon.ui.unregister()
addon.ui.register()
assert len(addon.core._MODULES) == len(set(addon.core._MODULES))
for (km, _), op, key, mods in addon.keymaps._BINDINGS:
    assert count_binding(km, op) == 1, (km, op)
assert not any(item.idname == 'object.take_snapshot' for km, item in addon.keymaps._owned)
disable()
assert count_binding('3D View', 'object.take_snapshot') == 1
assert any(k.id == other_id for k in view.keymap_items)
assert count_binding('3D View', 'object.drag_slider') == 0
view.keymap_items.remove(other)
assert not bpy.app.timers.is_registered(addon.keymaps._on_startup)
print('PASS_FOREIGN_KEYMAP_SURVIVES')

# 从磁盘重新导入后，所有默认快捷键各出现一次，禁用后一起释放。
importlib.reload(addon)
addon = enable()
assert len(addon.keymaps._owned) == 6
for (km, _), op, key, mods in addon.keymaps._BINDINGS:
    assert count_binding(km, op) == 1, (km, op)
assert not hasattr(bpy.context.preferences.addons[ROOT.name].preferences, 'mode')
assert not hasattr(bpy.types.Scene, 'pond_sixway')
assert hasattr(bpy.types.Scene, 'pond_ld_groups')
assert bpy.ops.pond.select_parents.get_rna_type()
assert bpy.ops.object.fast_camera_visn.get_rna_type()
assert bpy.ops.object.cspzt_camera_visn.get_rna_type()
assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_lightdesk')
assert not any(name.startswith(ROOT.name + '.ui.pond') for name in sys.modules)
disable()
assert not addon.keymaps._owned
for (km, _), op, key, mods in addon.keymaps._BINDINGS:
    assert count_binding(km, op) == 0, (km, op)
print('PASS_CLEAN_RELOAD_AND_DISABLE')
