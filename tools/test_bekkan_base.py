"""在隔离的 Blender 出厂场景验证别馆入口、灯光台和面板恢复。"""
from pathlib import Path
import sys

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
errors = []
module = addon_utils.enable(ROOT.name, default_set=True, refresh_handled=True,
                            handle_error=errors.append)
assert module and not errors, errors
assert Path(module.__file__).resolve().parent == ROOT, module.__file__

manager = module.core.addonmanager
panel = bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_lightdesk')
prefs = bpy.context.preferences.addons[ROOT.name].preferences
scene = bpy.context.scene
assert panel and panel.bl_category == '别馆管理' and panel.bl_order == 10
assert manager.common.BEKKAN_CATEGORIES == {'别馆', '别馆管理'}
assert manager.common.BEKKAN_CATEGORIES <= manager.common.get_excluded_categories()
assert bpy.app.timers.is_registered(manager._deferred_refresh)
module.ui.register()
assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_lightdesk') is panel
prefs.show_lightdesk = False
assert not panel.poll(bpy.context)
prefs.show_lightdesk = True
assert panel.poll(bpy.context)

lamp = next(obj for obj in scene.objects if obj.type == 'LIGHT')
second = lamp.copy()
scene.collection.objects.link(second)
bpy.context.view_layer.update()
bpy.ops.object.select_all(action='DESELECT')
lamp.select_set(True)
bpy.context.view_layer.objects.active = lamp
scene.pond_ld_newname = 'BaseQA'
assert bpy.ops.pond.ld_group_new() == {'FINISHED'}
assert bpy.ops.pond.ld_assign(group='BaseQA') == {'FINISHED'}
assert lamp.pond_ld_group == 'BaseQA' and not second.pond_ld_group
assert not second.hide_get()
assert bpy.ops.pond.ld_solo(mode='GRP', target='BaseQA') == {'FINISHED'}
assert not lamp.hide_get() and second.hide_get() and not second.hide_render
assert bpy.ops.pond.ld_solo(mode='OFF') == {'FINISHED'}
assert not lamp.hide_get() and not second.hide_get() and not scene.pond_ld_solo
print('PASS_LIGHTDESK_POLL_ASSIGN_SOLO_RESTORE')


class BEKKANQA_PT_external(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'QA External'
    bl_label = 'QA External'

    def draw(self, context):
        pass


bpy.utils.register_class(BEKKANQA_PT_external)


def move_external_panel():
    assert bpy.ops.addonmanager.refresh_categories() == {'FINISHED'}
    index = scene.addon_manager_categories.find('QA External')
    assert index >= 0
    scene.addon_manager_category_index = index
    assert BEKKANQA_PT_external.bl_category == '别馆管理' and BEKKANQA_PT_external.is_registered


def check_restored():
    assert BEKKANQA_PT_external.bl_category == 'QA External' and BEKKANQA_PT_external.is_registered
    assert not bpy.app.timers.is_registered(manager._deferred_refresh)
    assert not hasattr(scene, 'addon_manager_categories')
    assert bpy.types.Panel.bl_rna_get_subclass_py('BEKKAN_PT_lightdesk') is None


try:
    move_external_panel()
    module.ui.unregister()
    module.ui.unregister()
    check_restored()
    assert lamp.pond_ld_group == 'BaseQA'
    module.ui.register()
    assert bpy.app.timers.is_registered(manager._deferred_refresh)
    move_external_panel()
    addon_utils.disable(ROOT.name, default_set=True, refresh_handled=True, handle_error=errors.append)
    assert not errors, errors
    check_restored()
    print('PASS_EXTERNAL_PANEL_RESTORE_AND_TIMER_CLEANUP')
finally:
    if BEKKANQA_PT_external.is_registered:
        bpy.utils.unregister_class(BEKKANQA_PT_external)
