"""别馆功能的加载顺序。工程分析常驻，第三方面板管理随界面启停。"""
from importlib import import_module
from ..lifecycle import Registry

_MODULE_NAMES = (
    'snapshot', 'hierarchy', 'stage', 'anime',
    'breath', 'skirt_autosway', 'render_preset', 'texture',
    'lightdesk', 'analyzer', 'outline', 'debug',
    'light_probe', 'unselectable', 'shader_tools', 'workspace_setup',
    'autoblend', 'fab_material', 'visibility_audit', 'file_size_audit',
    'geometry_tools', 'fotosketcher', 'material_stl_export', 'world_sun_calc',
    'motionstyle', 'node_tools', 'playblast', 'lookdev',
    'material_detail', 'decals', 'decal_folders', 'decal_order',
    'keyframe_audit', 'shader_bake', 'camera_center_edit', 'ridge_select',
    'hair_weight', 'alpha_mask', 'curve_sync',
)

_MODULES = tuple(import_module('.' + name, __name__) for name in _MODULE_NAMES)
_registry = Registry(_MODULES)
register = _registry.register
unregister = _registry.unregister
