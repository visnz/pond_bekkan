# 别馆模块开关：名单唯一来源。
# 在根 prefs.py 中通过 __annotations__ 动态挂到 AddonPreferences 上。

MODULES = [
    ("show_snapshot", "快照对比"),
    ("show_analyzer", "工程分析"),
    ("show_parents", "层级工具"),
    ("show_stage", "场景搭建工具"),
    ("show_rig_animation", "绑定 & 动画"),
    ("show_texture", "贴图索引"),
    ("show_render_preset", "渲染 & 摄像机"),
    ("show_toon_outline", "三渲二"),
    ("show_addonmanager", "颈椎拯救者"),
    ("show_motionstyle", "运动曲线"),
    ("show_lightdesk", "灯光台"),  # 接回原同名偏好，旧工程和面板开关不变
]


def module_enabled(key: str) -> bool:
    """供面板 poll 查询。取不到偏好时按「开」处理——poll 里抛异常会让整页
    面板（含同分类的兄弟面板）一起消失，比多显示一个面板难查得多。"""
    import bpy
    try:
        prefs = bpy.context.preferences.addons[
            __package__.split(".")[0]
        ].preferences
    except Exception:
        return True
    return getattr(prefs, key, True)
