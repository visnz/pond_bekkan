# core 逻辑层注册中心：全部 Operator / PropertyGroup / 纯函数，无任何 Panel。
# 注意：core/addonmanager（颈椎拯救者）不在这里注册——它只随别馆模式 UI 激活
# （决策点 3，见 ui/bekkan/__init__.py）。core/analyzer 常驻（标记数据随 .blend 保存）。
from . import (snapshot, hierarchy, stage, anime, breath, skirt_autosway, render_preset, texture,
               organize, lumen, synccheck, c4d_bridge, preset_lib, version,
               palette, trace2solid, sixproj, lightdesk, bakemap, splitter,
               renderlayers, analyzer, outline, debug, light_probe, unselectable, shader_tools,
               workspace_setup, autoblend, fab_material, visibility_audit,
               file_size_audit, geometry_tools, fotosketcher, material_stl_export,
               world_sun_calc, motionstyle, node_tools, playblast, lookdev, material_detail, decals, decal_folders, decal_order,
               keyframe_audit, shader_bake, camera_center_edit, ridge_select, hair_weight, alpha_mask,
               curve_sync)

_MODULES = (
    snapshot, hierarchy, stage, anime, breath, skirt_autosway, render_preset, texture,
    organize, lumen, synccheck, c4d_bridge, preset_lib, version,
    palette, trace2solid, sixproj, lightdesk, bakemap, splitter,
    renderlayers, analyzer, outline, debug, light_probe, unselectable, shader_tools,
    workspace_setup, autoblend, fab_material, visibility_audit, file_size_audit,
    geometry_tools, fotosketcher, material_stl_export, world_sun_calc, motionstyle, node_tools, playblast, lookdev, material_detail, decals, decal_folders, decal_order,
    keyframe_audit,
    shader_bake,
    camera_center_edit,
    ridge_select, hair_weight, alpha_mask,
    curve_sync,
)


def register():
    for m in _MODULES:
        m.register()


def unregister():
    for m in reversed(_MODULES):
        m.unregister()
