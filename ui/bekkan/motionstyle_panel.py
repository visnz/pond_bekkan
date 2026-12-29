# 别馆 · 运动曲线面板 + 追踪集 UIList（逻辑在 core/motionstyle.py，采样在 core/fcurve_speed.py）
#
# 注意：本面板挂在 Graph Editor 侧栏（bl_space_type = GRAPH_EDITOR），
# 与别馆其余 VIEW_3D 面板不同——在 3D 视图的「别馆」页看不到它。
# 打开动画曲线编辑器（Shift+F6）后，侧栏会多出一个「动画」页签。
# Dope Sheet / 时间轴里另有一个精简版（只有曲线开关，没有缓动滑块），
# 因为曲线在时间轴上也能看——不用为了开个开关专门开曲线编辑器。
#
# ⚠ 两个面板只能是「兄弟」，不能是「父子」：
# 共用代码放在 _MotionStylePanelBase 这个**不继承 bpy.types.Panel** 的 mixin 里。
# 曾经写成 class BEKKAN_PT_motionstyle_timeline(BEKKAN_PT_motionstyle)，
# 结果注册顺序一变成「先父后子」，父类的 PanelType 就会被从 GRAPH_EDITOR 的
# 空间面板表里挤掉——曲线照画（回调在 core 层），但曲线编辑器侧栏的「动画」
# 页签永远不出现，重启也没用。实测：父类单独注册 → 页签在；再注册继承它的
# 子类 → 页签消失；反过来先子后父 → 页签在。所以这里彻底断开继承关系。
import bpy

from ...core.motionstyle import bind_ui_props, stats, step_from_precision
from .prefs import module_enabled

_INTERP_BUTTONS = (
    ("BEZIER", "IPO_BEZIER"),
    ("LINEAR", "IPO_LINEAR"),
    ("CONSTANT", "IPO_CONSTANT"),
)


class BEKKAN_UL_motionstyle_tracked(bpy.types.UIList):
    bl_idname = "BEKKAN_UL_motionstyle_tracked"

    def draw_item(self, context, layout, data, item, icon, active_data,
                  active_propname, index=0):
        broken = item.name in set(stats().get("bad_labels") or ())
        row = layout.row(align=True)
        row.label(text=item.name or "(空)", icon="ERROR" if broken else "NONE")
        if broken:
            row.label(text="", icon="QUESTION")


class _MotionStylePanelBase:
    """两处侧栏面板共用的外观与绘制代码。
    故意不继承 bpy.types.Panel——见文件头注释。"""

    bl_label = "运动曲线"
    bl_region_type = "UI"
    bl_category = "动画"

    @classmethod
    def poll(cls, context):
        return module_enabled("show_motionstyle")

    # ---- 缓动行：滑块 + 三个插值类型按钮 ----
    def _ease_row(self, layout, props, prop_name, side):
        split = layout.split(factor=0.1, align=True)
        split.label(text={"LEFT": " < ", "RIGHT": " > ", "BOTH": " >< "}[side])

        split2 = split.split(factor=0.7, align=True)
        split2.prop(props, prop_name, text="", slider=True)

        row = split2.row(align=True)
        for interp, icon in _INTERP_BUTTONS:
            op = row.operator("pond.motionstyle_set_interp", text="", icon=icon)
            op.interp_type = interp
            op.target_side = side

    # ---- 速度 / 加速度曲线 ----
    def _draw_speed_box(self, layout, props, timeline=False):
        box = layout.box()
        box.prop(props, "enabled", text="显示运动曲线")
        if not props.enabled:
            box.label(text="关闭时零开销（回调里直接早退）", icon="INFO")
            return

        box.row(align=True).prop(props, "scope", expand=True)

        row = box.row(align=True)
        row.prop(props, "show_speed", text="速度", toggle=True)
        row.prop(props, "show_accel", text="加速度", toggle=True)

        col = box.column(align=True)
        col.prop(props, "precision", text="精度", slider=True)
        if not timeline:
            # 时间轴纵向是自适应缩放，这个幅度只对曲线编辑器有意义
            col.prop(props, "scale_y", text="曲线幅度")

        # 加速度默认关：只在需要判断「哪一帧在加速/减速」时才打开
        acol = box.column(align=True)
        acol.active = props.show_accel
        acol.prop(props, "accel_gain", text="加速度幅度")

        row = box.row(align=True)
        row.prop(props, "speed_color", text="速度色")
        arow = row.row(align=True)
        arow.active = props.show_accel
        arow.prop(props, "accel_color", text="加速度色")

        if not props.show_accel:
            box.label(text="加速度按需开启（判断加减速时再点上面）", icon="INFO")
        box.label(text="曲线越多整体越淡（1/√条数）", icon="NONE")

        box.separator()
        if props.scope == "TRACKED":
            self._draw_tracked(box, props)
        else:
            picked = stats().get("picked", 0)
            if picked:
                box.label(text=f"当前选中通道 {picked} 条（越多步长自动越粗）", icon="INFO")
                box.label(text="用来快速看整段动画的加减速形态")
            else:
                box.label(text="没有选中任何通道", icon="INFO")
                box.label(text="左侧点通道名，或按 A 全选")

        box.separator()
        self._draw_stats(box, props, timeline)
        box.operator("pond.motionstyle_clear_cache", text="清空采样缓存", icon="FILE_REFRESH")

    def _draw_tracked(self, box, props):
        row = box.row()
        row.template_list("BEKKAN_UL_motionstyle_tracked", "", props, "tracked",
                          props, "tracked_index", rows=3)
        col = row.column(align=True)
        col.operator("pond.motionstyle_track_selected", text="", icon="ADD")
        col.operator("pond.motionstyle_untrack_selected", text="", icon="REMOVE")
        col.operator("pond.motionstyle_clear_tracked", text="", icon="TRASH")

        if not len(props.tracked):
            hint = box.column(align=True)
            hint.label(text="追踪集为空", icon="INFO")
            hint.label(text="左侧曲线区选中通道后点 +")
            hint.label(text="追踪的曲线改动后会立刻重算")
        else:
            bad = stats().get("bad") or ()
            if bad:
                warn = box.column(align=True)
                warn.label(text=f"{len(bad)} 条追踪项解析不到曲线", icon="ERROR")
                for line in list(bad)[:2]:
                    warn.label(text=line)
                box.operator("pond.motionstyle_drop_broken", icon="TRASH")

    def _draw_stats(self, box, props, timeline=False):
        st = stats()
        col = box.column(align=True)
        if timeline:
            # 时间轴是独立回调，只报它自己那一侧的状态——
            # 用曲线编辑器的统计会一直显示「handler 未注册」（那边可能根本没开）
            done = st.get("strip_speed", 0)
            col.label(text=f"时间轴：速度 {done} 条 · 加速度 {st.get('strip_accel', 0)} 条",
                      icon="NONE")
            if not st.get("strip_curves", 0):
                if not st.get("strip_tick"):
                    col.label(text="时间轴回调没跑（handler 未注册）", icon="ERROR")
                elif st.get("strip_why"):
                    col.label(text=f"原因：{st['strip_why'][:48]}", icon="ERROR")
                elif st.get("why"):
                    # 原因通常出在取曲线那一步，两边共用同一份 why
                    col.label(text=f"原因：{st['why']}", icon="ERROR")
            return
        if not st["curves"] and not st["pending"]:
            col.label(text="本帧没有可绘制的曲线", icon="INFO")
            if not st["tick"]:
                col.label(text="绘制回调一次都没跑（handler 未注册）", icon="ERROR")
            elif st.get("why"):
                col.label(text=f"原因：{st['why']}", icon="ERROR")
            if st.get("err"):
                col.label(text=st["err"][:64], icon="ERROR")
            owner = getattr(props, "id_data", None)
            col.label(text=f"面板：scene={getattr(owner, 'name', '-')} "
                           f"记录={len(props.tracked)}", icon="NONE")
            if st.get("side"):
                col.label(text=st["side"], icon="NONE")
            return
        col.label(text=f"速度 {st.get('speed', 0)} 条 · 加速度 {st.get('accel', 0)} 条 · "
                       f"步长 {st['step']:.3g} 帧 · {st['points']:,} 点")
        col.label(text=f"采样耗时 {st['ms']:.1f} ms（缓存命中则不重采）")
        if st["pending"]:
            col.label(text=f"{st['pending']} 条排队中，逐帧补齐", icon="TIME")
        if st.get("err"):
            col.label(text=st["err"][:64], icon="ERROR")
        # 时间轴那一侧是独立回调，单独报一句，方便确认「时间轴到底画没画」
        if st.get("strip_tick"):
            line = (f"时间轴：速度 {st.get('strip_speed', 0)} 条 · "
                    f"加速度 {st.get('strip_accel', 0)} 条")
            if st.get("strip_why"):
                line += f"（{st['strip_why'][:40]}）"
            col.label(text=line, icon="NONE")


class BEKKAN_PT_motionstyle(_MotionStylePanelBase, bpy.types.Panel):
    bl_label = "运动曲线"
    bl_idname = "BEKKAN_PT_motionstyle"
    bl_space_type = "GRAPH_EDITOR"

    def draw(self, context):
        layout = self.layout
        props = getattr(context.scene, "motion_style_props", None)
        if props is None:
            layout.label(text="motion_style_props 未注册", icon="ERROR")
            return
        # 把「用户眼前这个 Scene 的 props」交给绘制回调：多窗口/多场景时
        # 回调自己的 bpy.context.scene 不一定是这个，两边会读到不同数据
        bind_ui_props(props)

        layout.label(text="MOTION STYLE 1.0.2 · 内置", icon="IPO_BEZIER")

        box = layout.box()
        col = box.column(align=True)
        col.scale_y = 1.3
        self._ease_row(col, props, "ease_in", "LEFT")
        self._ease_row(col, props, "ease_out", "RIGHT")
        self._ease_row(col, props, "ease_both", "BOTH")

        layout.separator()
        self._draw_speed_box(layout, props)

        layout.separator()
        row = layout.row()
        row.alignment = "RIGHT"
        row.label(text="@WILLY_WORK")


class BEKKAN_PT_motionstyle_timeline(_MotionStylePanelBase, bpy.types.Panel):
    """Dope Sheet / 时间轴侧栏的精简版：只放曲线开关，缓动滑块留给曲线编辑器"""
    bl_label = "运动曲线"
    bl_idname = "BEKKAN_PT_motionstyle_timeline"
    bl_space_type = "DOPESHEET_EDITOR"

    def draw(self, context):
        layout = self.layout
        props = getattr(context.scene, "motion_style_props", None)
        if props is None:
            layout.label(text="motion_style_props 未注册", icon="ERROR")
            return
        bind_ui_props(props)
        layout.label(text="MOTION STYLE 1.0.2 · 时间轴", icon="IPO_BEZIER")
        self._draw_speed_box(layout, props, timeline=True)
        layout.label(text="曲线纵向按可见范围自适应，0 不一定在中线", icon="INFO")


_classes = (
    BEKKAN_UL_motionstyle_tracked,
    BEKKAN_PT_motionstyle,
    BEKKAN_PT_motionstyle_timeline,
)


# 记录「真正注册到 Blender 上的类对象」。
# 不能靠 getattr(bpy.types, 名字) 判断是否已注册：热重载（importlib.reload）后
# Python 类对象被换掉，bpy.types 里留下的旧 RNA 类既没有 bl_rna 可注销，
# 又占着名字让新类 register_class 撞 already registered。结果就是
# 「曲线还在画（绘制回调在 core 层），侧栏的『动画』页却永远不出现」。
_NS_KEY = "_pond_bekkan_motionstyle_classes"


def register():
    ns = bpy.app.driver_namespace
    # 先把上一次注册（可能是上一个模块版本）的类摘干净
    for c in reversed(tuple(ns.get(_NS_KEY) or ())):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
    ok = []
    for c in _classes:
        try:
            bpy.utils.register_class(c)
            ok.append(c)
        except Exception as exc:
            print(f"[motionstyle] 注册 {c.__name__} 失败：{type(exc).__name__}: {exc}")
    ns[_NS_KEY] = ok


def unregister():
    ns = bpy.app.driver_namespace
    # 重开文件会清空 driver_namespace，已注册的面板类仍然存在。
    # 热重载优先取实际注册的类，丢失记录时只清理本模块自有的类。
    for c in reversed(tuple(ns.pop(_NS_KEY, None) or _classes)):
        if not c.is_registered:
            continue
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
