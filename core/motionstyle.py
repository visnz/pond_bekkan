# core/motionstyle.py — 运动曲线 Motion Style（内置自 blender_org/blender_speed_curve 1.0.2）
#
# 功能：AE 风格缓动滑块（改选中关键帧的手柄）+ 在曲线编辑器、Dope Sheet/时间轴背景
# 叠加 F-Curve 的速度曲线与加速度曲线。
# 面板（含追踪集 UIList）在 ui/bekkan/motionstyle_panel.py；采样算法在 core/fcurve_speed.py。
# 本文件只放 Operator / PropertyGroup / 纯函数——AGENTS「core 禁止出现 Panel/UIList」。
#
# ── 两处叠加的区别（2026-11-29）──
#   曲线编辑器：有数值轴，速度按 scale_y 真实缩放，0 基准线在 y=0；
#   加速度另归一套比例（按本曲线速度峰值归一化），只比形态不比大小。
#   Dope Sheet / 时间轴：只有时间轴，纵向按「当前可见范围内的 min/max」自适应，
#   每条曲线各自归一化，所以 0 不一定在中线——拖到只看见一小段时比例尺就只覆盖
#   那一小段（0 0 0 1 2 3 那段不会被画面外那个 1000 的尖峰压平）。
#
# ── 为什么重写（上游 1.0.2 在「选中整个角色骨骼」时会卡一分钟以上）──
# 上游对 fc.select 的全部曲线，每次重绘都按 0.01 帧步长全量重采样 + 4 轮纯 Python
# 平滑 + 重建全部顶点，没有任何缓存。选中 150 条曲线时单次重绘 ≈ 750 万次
# fcurve.evaluate + 1500 万次解释器循环，全部阻塞主线程。
#
# ── 现在的分层设计（对应使用场景）──
#   1. 追踪集（默认范围）：用户显式挑出来的曲线，实时维护、按单曲线给足点数。
#      微调某条曲线时只重算那一条，实测一帧内出结果。
#   2. 全部选中（备用范围）：按「总点数预算 + 单帧时间预算」自动降精度，
#      300+ 骨骼 / 900 帧的极端情况也是逐帧滴灌，UI 不会卡死。
#   3. 采样结果全部进缓存，键 = 关键帧指纹（crc32，含手柄）+ 步长 + 视窗范围；
#      曲线没动、视图没动就直接画缓存，零采样开销。
#   4. 单帧时间预算（_FRAME_BUDGET_MS）用「滴灌」实现：一帧算不完就先用旧几何
#      顶着并 tag_redraw，下一帧继续。正在被拖动的曲线因为指纹变脏会被排到队首，
#      所以手感上永远是「你手上那条」最先更新。
#
# ── 关于后台线程 ──
# bpy 的动画求值不是线程安全的，worker 线程里读 F-Curve 会在 undo/重载时崩，
# 所以这里不做线程，改用「指纹缓存 + 时间预算滴灌」换到同样的效果：
# 该付的钱只付一次，且任何一帧最多付 35ms。
#
# ── 实测（Blender 5.3.0 本机，每条曲线 30 个关键帧，evaluate ≈ 0.78µs/次）──
#                            首次采样    缓存命中
#   微调单条（精度 1）        3.1 ms      0.1 ms
#   追踪 16 条（精度 1）     46.9 ms      0.2 ms
#   常见 630 条 / 200 帧    188.7 ms      8.1 ms   ← 命中后只剩指纹开销
#   极端 900 条 / 900 帧    326.9 ms     10.6 ms
#   首次那一下被 _FRAME_BUDGET_MS 切片，所以任何一帧都不会超过 35ms。
#   基准脚本：temp/bench_speed.py（blender -b --factory-startup --python 跑）
#
# GPU 资源按 AGENTS「惰性初始化」约定放模块级 dict，首次用到时现建，
# blender --background --python 下 import 也必须安全（gpu 导入失败只是降级不画）。
import sys
import time

import bpy
from bpy.app.handlers import persistent
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty,
                       FloatProperty, FloatVectorProperty, IntProperty,
                       PointerProperty, StringProperty)
from bpy.types import Operator, PropertyGroup

try:
    import gpu
    from gpu_extras.batch import batch_for_shader
except Exception:      # 无 GPU 后端（--background）时降级
    gpu = None
    batch_for_shader = None

from .fcurve_speed import (fit_range, keyframe_signature, sample_motion,
                           step_from_precision, to_pixels, to_vertices)

# ---- 采样预算（数值来由见模块头「实测」一节）----
_POINT_BUDGET = 50000      # 一次重绘所有曲线的总点数预算（管 16~200 条的中段）
_PER_CURVE_MAX = 20000     # 单曲线点数上限（≈ 一帧工作量，够 0.01 帧精度铺满 200 帧）
_PER_CURVE_MIN = 128       # 单曲线点数下限（900 条这种极端情况才会碰到）
_FRAME_BUDGET_MS = 35.0    # 单帧采样时间预算，超了下一帧继续（滴灌）
_CACHE_LIMIT = 4000        # 采样缓存条目上限（必须远大于常见曲线的数量，否则会抖）

# 模块级 GPU 资源 + 缓存（惰性初始化）
# poly=True 表示用的是 POLYLINE_UNIFORM_COLOR（屏幕空间展开 + 抗锯齿）；
# aa_fail 记住「这个版本/驱动上拿不到该 shader」，之后直接走普通线条，不再每帧重试。
_GPU = {"handler": None, "ds_handler": None, "shader": None,
        "poly": False, "aa_fail": False}
_LINE_WIDTH = 1.45           # 像素。POLYLINE 的宽度走 uniform，glLineWidth 在核心模式里会被夹到 1
_ZERO = {"key": None, "batch": None}
_CACHE = {}
_GLOBAL = {"index": None, "t": 0.0}   # 全库 (data_path, 下标) → [fc] 兜底索引
_SCAN = {"key": None, "t": 0.0, "fcurves": []}   # 「全部选中」全场景扫描的短时效缓存
_STATS = {"curves": 0, "points": 0, "step": 0.0, "ms": 0.0, "pending": 0,
          "tick": 0, "why": "", "err": "", "bad": [], "bad_labels": [],
          "side": "", "picked": 0, "accel": 0, "speed": 0,
          # 时间轴那一侧单独记（两个回调各画各的，统计不能混）
          "strip_curves": 0, "strip_accel": 0, "strip_speed": 0,
          "strip_tick": 0, "strip_why": ""}
_TRACE = []          # 逐段埋点，定位「取到曲线却不画」这类问题；稳定后可删
_STRIP_TRACE = []    # 时间轴那一侧的埋点（两个回调各写各的，不能共用 _TRACE）
_STATS["trace"] = _TRACE
_STATS["strip_trace"] = _STRIP_TRACE

# draw handler 句柄存在 driver_namespace（不随 importlib.reload 清空）：
# F8 热重载会重置本模块的 _GPU，但旧回调仍挂在 SpaceGraphEditor /
# SpaceDopeSheetEditor 上，靠这两个槽位把旧的摘掉，避免每热重载一次就多画一遍。
_HANDLER_KEY = "_pond_motionstyle_draw"
_HANDLER_KEY_STRIP = "_pond_motionstyle_strip_draw"


def stats():
    """给面板读的上一帧绘制统计"""
    return dict(_STATS)


# ---------------------------------------------------------------- 采样参数

def curve_budget(n_curves):
    """每条曲线能分到多少点：总量按曲线数均分，再夹到 [下限, 上限]。
    追踪集通常只有几条，所以直接吃满上限——这就是「追踪集实时且够精细」的来源。"""
    n = max(1, int(n_curves))
    return max(_PER_CURVE_MIN, min(_PER_CURVE_MAX, _POINT_BUDGET // n))


def effective_step(precision, x_min, x_max, budget):
    """精度 → 实际步长：取「用户要求的精度」和「点数预算允许的步长」里更粗的那个。
    精度是目标值，预算才是硬约束；面板会把实际步长显示出来，不做静默截断。"""
    span = max(1e-6, float(x_max) - float(x_min))
    return max(step_from_precision(precision), span / max(1, int(budget)))


# ---------------------------------------------------------------- F-Curve 收集

def _action_fcurves(action, slot):
    """从一个 action 里捞出属于 slot 的全部 F-Curve。

    Blender 5.2 起 Action 是分层（slotted）结构，**没有 Action.fcurves 直接访问**
    （见 core/hierarchy.py 同一处注释），必须走 layers → strips → channelbags。
    先按 slot 精确取；该 strip 里没有这个 slot 的 bag（返回 None，或 bag 存在但为空）
    时退化成该 strip 的全部 channelbag——相机 / 复用 action 这类情况下 slot 绑定
    经常和曲线实际所在的 bag 对不上，不退化就会静默取到 0 条。"""
    found = []
    try:
        for layer in getattr(action, "layers", ()) or ():
            for strip in getattr(layer, "strips", ()) or ():
                bag = None
                if slot is not None and hasattr(strip, "channelbag"):
                    bag = strip.channelbag(slot)
                if bag is not None and len(bag.fcurves):
                    found.extend(bag.fcurves)
                    continue
                for other in getattr(strip, "channelbags", ()) or ():
                    found.extend(other.fcurves)
    except Exception:
        pass
    if found:
        return found
    legacy = getattr(action, "fcurves", None)      # 4.2 及更早（5.x 上是 None）
    return list(legacy) if legacy is not None else []


def _fcurve_collection(obj):
    """对象身上全部可编辑的 F-Curve：当前 action +（action 为空时）NLA 条带里的 action"""
    ad = getattr(obj, "animation_data", None)
    if ad is None:
        return ()
    found = []
    action = getattr(ad, "action", None)
    if action is not None:
        found.extend(_action_fcurves(action, getattr(ad, "action_slot", None)))
    if not found:
        # NLA 驱动的物体：action 为空，曲线在各条带的 action 里
        for track in getattr(ad, "nla_tracks", ()) or ():
            for strip in getattr(track, "strips", ()) or ():
                act = getattr(strip, "action", None)
                if act is None:
                    continue
                found.extend(_action_fcurves(act, getattr(strip, "action_slot", None)))
    return found


def _graph_objects(context):
    """Graph Editor 里应当显示的物体：活动物体优先，其余选中物体跟上。

    注意不能只用 context.active_object——曲线编辑器显示的是**所有选中物体**，
    而 active_object 只是最后点过的那个；两者不一致时按 active 取会一条都取不到。"""
    out, seen = [], set()
    cand = []
    ao = getattr(context, "active_object", None)
    if ao is not None:
        cand.append(ao)
    for attr in ("selected_editable_objects", "selected_objects"):
        cand.extend(getattr(context, attr, ()) or ())
    for obj in cand:
        try:
            ptr = obj.as_pointer()
        except Exception:
            continue
        if ptr in seen:
            continue
        seen.add(ptr)
        out.append(obj)
    return out


# ── 面板权威上下文 ──
# draw handler 里的 bpy.context 是「当前窗口」的上下文：多窗口 / 多场景时
# 它给出的 scene 和选中物体可能和用户眼前那个曲线编辑器不是同一个，
# 表现就是面板里明明有追踪项、回调里却读到空列表，于是什么都不画。
# 所以面板每次绘制都把「自己看到的 props」交给这里，回调优先用它，
# 曲线收集也优先走这个 scene，而不是靠回调自己的 context。
#
# ⚠️ 这里只存「场景地址（int）」，绝不存 props 结构体本身。
#    跨帧持有 PropertyGroup 是崩溃源（2026-11-29 实测 0xC0000005）：
#    undo / 打开新文件会把 Scene 连同它的 IDProperty 组整块释放重建，而 Python
#    侧的 PropertyGroup 属于「非 ID 结构体」——失效后**没有任何保护**，读属性
#    不会抛 ReferenceError，而是直接解引用已释放的 IDProperty 组。
#    所以曾用「读 props.enabled 看会不会抛异常」来验活的写法本身就是崩因
#    （栈：pyrna_prop_to_py → RNA_property_boolean_get → IDP_GetPropertyFromGroup）。
#    正确做法：只记地址，每帧用 bpy.data.scenes 重新解析成新的结构体。
_UI = {"scene_ptr": 0}


def bind_ui_props(props):
    """面板绘制时调用：只记住「用户眼前这个 Scene」的地址，不持有结构体"""
    ptr = 0
    try:
        owner = props.id_data
        if isinstance(owner, bpy.types.Scene):
            ptr = owner.as_pointer()
    except Exception:
        ptr = 0
    _UI["scene_ptr"] = ptr


def _scene_from_ptr(ptr):
    """按地址在 bpy.data.scenes 里找回还活着的 Scene。
    找不到 = 那个场景已经被换文件/撤销销毁，此时必须放弃旧数据。"""
    if not ptr:
        return None
    try:
        for scene in bpy.data.scenes:
            try:
                if scene.as_pointer() == ptr:
                    return scene
            except Exception:
                continue
    except Exception:
        pass
    return None


def current_props(context_scene=None):
    """绘制回调用的 props：面板绑定的优先，其次才是回调自己的 context.scene。

    每次都从活着的 Scene 上现取，不复用上一帧拿到的对象——崩溃就是复用来的。"""
    scene = _scene_from_ptr(_UI.get("scene_ptr"))
    if scene is None:
        scene = context_scene
    if scene is None:
        return None
    try:
        return getattr(scene, "motion_style_props", None)
    except Exception:
        return None


def _props_scene(props):
    """props 所属的 Scene（追踪集/DopeSheet 都跟着它走）"""
    try:
        owner = props.id_data
        if isinstance(owner, bpy.types.Scene):
            return owner
    except Exception:
        pass
    return None


def active_fcurves(context):
    """当前激活物体的全部 F-Curve"""
    obj = getattr(context, "active_object", None)
    if obj is None:
        return []
    try:
        return list(_fcurve_collection(obj))
    except Exception:
        return []


def selected_fcurve_pairs(context):
    """[(所属物体, F-Curve)] —— 选中的曲线连同它到底属于谁。
    加追踪集时用这个写 id_name，避免 active_object 和曲线实际归属不一致。"""
    pairs = []
    for obj in _graph_objects(context):
        try:
            for fc in _fcurve_collection(obj):
                if fc.select:
                    pairs.append((obj, fc))
        except Exception:
            continue
    return pairs


def selected_fcurves(context):
    """Graph Editor 里被选中的全部 F-Curve。
    Pose 模式下选骨骼会把选择同步到通道上，这里会一次返回几十上百条。"""
    return [fc for _obj, fc in selected_fcurve_pairs(context)]


def _action_ptr(obj):
    """物体当前 Action 的地址（没有动画数据返回 0）。5.x 的分层 Action 也走这里。"""
    try:
        ad = getattr(obj, "animation_data", None)
        act = getattr(ad, "action", None) if ad is not None else None
        return act.as_pointer() if act is not None else 0
    except Exception:
        return 0


def selected_fcurves_in_scene(props):
    """「全部选中」的兜底：不看 context，直接扫 props 所属 Scene 里被选中物体的选中通道。
    只在 context 连物体都取不到时才会被调用。

    两条硬约束（都是踩过的坑）：
      1. 只扫「物体被选中」的——曲线编辑器只显示选中物体的通道，而 fc.select
         是粘的：切走物体后它仍是 True，不过滤就会画出整场戏的曲线；
      2. 缓存键带上选中物体列表——否则勾选/取消物体后 0.5 秒内还拿旧结果。"""
    sc = _props_scene(props)
    scenes = [sc] if sc is not None else list(getattr(bpy.data, "scenes", ()) or ())
    objs = []
    for scene in scenes:
        for obj in getattr(scene, "objects", ()) or ():
            if getattr(obj, "animation_data", None) is None:
                continue
            try:
                if not obj.select_get():
                    continue
            except Exception:
                continue
            objs.append(obj)
    key = (getattr(props, "as_pointer", lambda: 0)(),
           tuple(obj.as_pointer() for obj in objs),
           # 动作指针一起进键：animation_data_clear() / 换 Action 会把这些
           # F-Curve 结构体整批释放，而物体指针没变，只靠上一行会命中旧缓存
           # ——拿到已释放的 F-Curve 就是同一类野指针崩溃。
           tuple(_action_ptr(obj) for obj in objs))
    if _SCAN["key"] == key and (time.perf_counter() - _SCAN["t"]) < 0.5:
        return list(_SCAN["fcurves"])
    out, seen = [], set()
    for obj in objs:
        try:
            fcurves = _fcurve_collection(obj)
        except Exception:
            continue
        for fc in fcurves:
            if not fc.select:
                continue
            try:
                ptr = fc.as_pointer()
            except Exception:
                continue
            if ptr in seen:
                continue
            seen.add(ptr)
            out.append(fc)
    _SCAN.update(key=key, t=time.perf_counter(), fcurves=list(out))
    return out


def _key_from_label(label):
    """'rotation_euler[2]' → ('rotation_euler', 2)。
    带点的（骨骼标签 Spine.rotation_euler[0]）反推不回 data_path，返回 None。"""
    if not label or not label.endswith("]"):
        return None
    head, _sep, tail = label.rpartition("[")
    if not head or "." in head:
        return None
    try:
        return (head, int(tail[:-1]))
    except ValueError:
        return None


def resolve_tracked(props):
    """解析追踪列表 → ([(item, fc)], [(项名, 失败原因)])。

    列表里存的是 (物体名, data_path, 数组下标)，不用指针：存进 .blend 后重开、
    撤销都不会拿到野指针，代价是改名/重建后可能解析不到。
    所以这里除了按记录的对象名精确匹配，还留了一层全库兜底：物体名对不上时，
    在整个 .blend 里找唯一一条 (data_path, 下标) 相同的曲线。只有唯一时才采用，
    否则宁可报错也不画错曲线。"""
    pairs, reasons = [], []
    if props is None or not len(props.tracked):
        return pairs, reasons

    cache = {}

    def by_name(name):
        if name in cache:
            return cache[name]
        obj = bpy.data.objects.get(name) if name else None
        table = {}
        if obj is not None:
            for fc in _fcurve_collection(obj):
                table.setdefault((fc.data_path, fc.array_index), fc)
        cache[name] = (obj, table)
        return cache[name]

    def anywhere(key):
        """全库唯一匹配兜底。整表带 2 秒时效缓存：解析失败时每帧重建全库索引
        会把视图拖慢，而这种「改名/旧记录」场景本来就不需要每帧精确。"""
        if _GLOBAL["index"] is None or (time.perf_counter() - _GLOBAL["t"]) > 2.0:
            index = {}
            for obj in bpy.data.objects:
                if getattr(obj, "animation_data", None) is None:
                    continue
                try:
                    fcurves = _fcurve_collection(obj)
                except Exception:
                    continue
                for fc in fcurves:
                    index.setdefault((fc.data_path, fc.array_index), []).append(fc)
            _GLOBAL["index"] = index
            _GLOBAL["t"] = time.perf_counter()
        hits = _GLOBAL["index"].get(key) or []
        return hits[0] if len(hits) == 1 else None

    for item in props.tracked:
        label = item.name or f"{item.data_path}[{item.index}]"
        key = (item.data_path, item.index)
        if not item.data_path:
            # 旧版本残留的空记录：试着从显示名反推（只认「属性[下标]」这种物体级形态，
            # 骨骼标签带 bone 名，反推不回去，所以不去猜）
            key = _key_from_label(item.name)
            if key is None:
                reasons.append((label, "这条记录是空的（旧版本残留）→ 删掉重加"))
                continue
        obj, table = by_name(item.id_name)
        fc = table.get(key)
        if fc is None:
            fc = anywhere(key)
        if fc is None:
            if obj is None:
                reasons.append((label, f"找不到物体「{item.id_name or '(空)'}」"))
            else:
                reasons.append((label, f"「{obj.name}」里没有 {key[0]}[{key[1]}]"))
            continue
        pairs.append((item, fc))

    seen, uniq = set(), []
    for item, fc in pairs:
        try:
            ptr = fc.as_pointer()
        except Exception:
            continue
        if ptr in seen:
            continue
        seen.add(ptr)
        uniq.append((item, fc))
    return uniq, reasons


def tracked_fcurves(props):
    """解析追踪列表 → 实际的 F-Curve（绘制用，失败原因见 resolve_tracked）"""
    return [fc for _item, fc in resolve_tracked(props)[0]]


def _short_label(data_path, index):
    """pose.bones["Spine"].rotation_euler + 0 → Spine.rotation_euler[0]"""
    tail = data_path or ""
    if '"' in tail:
        _head, _sep, rest = tail.partition('"')
        name, _sep2, prop = rest.partition('"')
        tail = f"{name}.{prop.lstrip('].')}"     # 去掉残留的 ] 和 .
    else:
        tail = tail.split(".")[-1]
    return f"{tail}[{index}]"


# ---------------------------------------------------------------- 绘制

def _get_shader():
    """优先 POLYLINE_UNIFORM_COLOR：它在顶点着色器里把折线展开成屏幕空间四边形，
    边缘按 lineWidth 做渐变，所以有抗锯齿；UNIFORM_COLOR 的 GL_LINE 是硬边，
    而且核心模式（Blender 4+）下 line_width>1 基本被驱动夹成 1 像素。
    拿不到就退回旧的，不影响功能。"""
    if _GPU["shader"] is not None:
        return _GPU["shader"]
    if gpu is None:
        return None
    if not _GPU["aa_fail"]:
        try:
            _GPU["shader"] = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
            _GPU["poly"] = True
            return _GPU["shader"]
        except Exception:
            _GPU["aa_fail"] = True
    try:
        _GPU["shader"] = gpu.shader.from_builtin("UNIFORM_COLOR")
        _GPU["poly"] = False
    except Exception:
        try:
            _GPU["shader"] = gpu.shader.from_builtin("2D_UNIFORM_COLOR")
            _GPU["poly"] = False
        except Exception:
            _GPU["shader"] = None
    return _GPU["shader"]


def _viewport_size(region):
    """POLYLINE 的 viewportSize 必须是真实视口尺寸（像素），否则线宽和抗锯齿都会算错。"""
    try:
        return tuple(float(v) for v in gpu.state.viewport_get()[2:])
    except Exception:
        return (float(getattr(region, "width", 1)), float(getattr(region, "height", 1)))


def _curve_alpha(n):
    """条数越多整体越淡：alpha = 1/√n，下限 0.15（再淡就看不清走向了）。
    十几条曲线叠在一起时这一步比调颜色有效得多。"""
    try:
        n = max(1, int(n))
    except Exception:
        n = 1
    return max(0.15, min(1.0, 1.0 / (n ** 0.5)))


def _with_alpha(color, alpha):
    c = tuple(color)
    if len(c) == 3:
        return (c[0], c[1], c[2], alpha)
    return (c[0], c[1], c[2], float(c[3]) * alpha)


def _zero_batch(shader, x_min, x_max):
    """速度 0 基准线（视图空间两根点），同样缓存"""
    key = (round(x_min, 3), round(x_max, 3))
    if _ZERO["key"] != key or _ZERO["batch"] is None:
        # 用 LINE_STRIP 而不是 LINES：POLYLINE_UNIFORM_COLOR 只在折线模式下
        # 做屏幕空间展开，LINES 会画不出来
        _ZERO["batch"] = batch_for_shader(
            shader, "LINE_STRIP", {"pos": [(key[0], 0.0), (key[1], 0.0)]})
        _ZERO["key"] = key
    return _ZERO["batch"]


def _view_range(region, view2d):
    try:
        x_min = view2d.region_to_view(0, 0)[0]
        x_max = view2d.region_to_view(region.width, region.height)[0]
    except Exception:
        return None
    if x_max < x_min:
        x_min, x_max = x_max, x_min
    if not x_max > x_min:
        return None
    pad = (x_max - x_min) * 0.02          # 稍微外扩，避免边缘被切
    return round(x_min - pad, 3), round(x_max + pad, 3)


def _make_batch(shader, verts):
    """建顶点缓冲。先用 numpy 数组（快），失败退回 list。
    各版本 GPUVertBuf.attr_fill 对 numpy 的宽松度不一样，退回一次只是首帧慢点，
    总比整批静默失败、面板显示「没有可绘制的曲线」强。"""
    try:
        return batch_for_shader(shader, "LINE_STRIP", {"pos": verts})
    except Exception:
        try:
            return batch_for_shader(
                shader, "LINE_STRIP",
                {"pos": [[float(a), float(b)] for a, b in verts]})
        except Exception:
            return None


def _entry_batch(shader, entry, key, builder):
    """按 key 缓存单条曲线的顶点缓冲。
    同一条曲线会在两个地方用不同的变换画（曲线编辑器用视图坐标、时间轴用像素坐标），
    所以缓冲挂在条目里按 key 分槽，各画各的，不互相踩。"""
    batches = entry["batches"]
    batch = batches.get(key)
    if batch is not None:
        return batch
    batch = _make_batch(shader, builder())
    if batch is None:
        return None
    if len(batches) > 4:           # 缩放/窗口大小变动时别无限堆
        batches.clear()
    batches[key] = batch
    return batch


def _collect(props, context):
    """按面板「分析范围」取曲线 → (curves, use_tracked)，顺手写诊断字段。
    曲线编辑器回调和时间轴回调共用这一套语义：两边看到的永远是同一批曲线。"""
    use_tracked = props.scope == "TRACKED"
    if use_tracked:
        pairs, reasons = resolve_tracked(props)
        curves = [fc for _item, fc in pairs]
        _STATS["bad"] = [f"{label}：{why}" for label, why in reasons]
        _STATS["bad_labels"] = [label for label, _why in reasons]
    else:
        curves = selected_fcurves(context)
        if not curves and not _graph_objects(context):
            # 只有「context 里连物体都取不到」才是上下文失效。
            # 取得到物体但一条通道都没选中，是用户的真实意图：什么都不画。
            # （早先写成 `selected or 场景扫描`，空选择会触发兜底 → 全场景曲线）
            curves = selected_fcurves_in_scene(props)
        _STATS["bad"] = []
        _STATS["bad_labels"] = []
    _STATS["picked"] = len(curves)
    return curves, use_tracked


def _sync_entries(curves, k_min, k_max, step, with_accel, deadline):
    """采样/取缓存 → (entries, pending, alive_ptrs)。

    缓存键 = (曲线指针, 视窗范围, 步长, 是否要加速度)：
    曲线编辑器与时间轴的可见范围通常不一样，两个范围各存一份，避免互相顶掉后
    每帧来回重采样。指纹（关键帧 crc32）不变就完全不采样。"""
    queue = []
    for fc in curves:
        try:
            ptr = fc.as_pointer()
        except Exception:
            continue
        sig = keyframe_signature(fc)
        key = (ptr, k_min, k_max, step, with_accel)
        entry = _CACHE.get(key)
        dirty = entry is None or entry["sig"] != sig
        queue.append((dirty, fc, key, sig, entry))
    # 脏的排前面：正在拖的那条永远第一个算。排序键必须用 bool 本身，
    # 不能和「0=优先」这种数字混着当布尔用（早期版本就是这么静默不采样的）。
    queue.sort(key=lambda row: not row[0])
    _TRACE.append(f"queue={len(queue)} dirty={sum(1 for r in queue if r[0])} "
                  f"cache={len(_CACHE)}")

    entries, pending, alive = [], 0, set()
    for dirty, fc, key, sig, entry in queue:
        alive.add(key[0])
        if dirty:
            if time.perf_counter() > deadline:
                pending += 1          # 这一帧不够了，先用旧几何顶着
            else:
                t, v, accel = sample_motion(fc, k_min, k_max, step,
                                            with_accel=with_accel)
                vmin, vmax = fit_range(v)
                amin, amax = fit_range(accel)
                entry = {"sig": sig, "t": t, "v": v, "accel": accel,
                         "vmin": vmin, "vmax": vmax, "amin": amin, "amax": amax,
                         "vpeak": max(abs(vmin), abs(vmax)),
                         "apeak": max(abs(amin), abs(amax)),
                         "batches": {}}
                _CACHE[key] = entry
        if entry is None or entry["t"].size < 2:
            if len(_TRACE) < 20:
                _TRACE.append(f"skip {fc.data_path}[{fc.array_index}] "
                              f"entry={entry is not None}")
            continue
        entries.append(entry)
    return entries, pending, alive


def _graph_draw_list(shader, entries, props):
    """曲线编辑器：速度用 0 基准 + scale_y（真实数值轴），加速度是另一个量纲，
    按「这条曲线的速度峰值」归一化后再由 accel_gain 微调，这样两条曲线高度可比、
    只比形态不比大小。返回 ([(batch, color)], 点数, 速度条数, 加速度条数)。"""
    scale_y = float(props.scale_y)
    # 曲线越多越淡：十几条叠在一起时靠透明度和线宽区分，比换颜色有效
    alpha = _curve_alpha(len(entries))
    speed_color = _with_alpha(props.speed_color, alpha)
    accel_color = _with_alpha(props.accel_color, alpha)

    def speed_verts(entry):
        return to_vertices(entry["t"], entry["v"], scale_y)

    out, points, n_speed, n_accel = [], 0, 0, 0
    for entry in entries:
        if props.show_speed:
            batch = _entry_batch(shader, entry, ("G", round(scale_y, 6)), 
                                 lambda e=entry: speed_verts(e))
            if batch is not None:
                out.append((batch, speed_color))
                points += int(entry["t"].size)
                n_speed += 1
        if (props.show_accel and entry["accel"] is not None
                and entry["vpeak"] > 1e-9 and entry["apeak"] > 1e-9):
            gain = scale_y * entry["vpeak"] / entry["apeak"] * float(props.accel_gain)
            batch = _entry_batch(
                shader, entry, ("G", round(gain, 6)),
                lambda e=entry, g=gain: to_vertices(e["t"], e["accel"], g))
            if batch is not None:
                out.append((batch, accel_color))
                points += int(entry["t"].size)
                n_accel += 1
    return out, points, n_speed, n_accel


def _strip_draw_list(shader, entries, props, region, view2d, k_min, k_max):
    """时间轴 / Dope Sheet：没有数值轴，纵向按「当前可见范围里的实际 min/max」自适应，
    0 不一定在中线上。每条曲线各自归一化（加速度量纲比速度大几个数量级，共用一套
    比例会把速度压成直线）。返回同上。"""
    width = float(region.width)
    height = float(region.height)
    # 纵向可用区：顶上那行是帧号刻度（固定 ~22px），避开它；底部留 4px
    top_pad = min(22.0, height * 0.35)
    usable = max(6.0, height - top_pad - 4.0)
    band = usable * 0.94
    center = 4.0 + usable * 0.5
    # 帧→像素：只用 region_to_view（左边缘、右边缘各问一次再线性插值）。
    # 不能用 view_to_region——它在这类「只有横向缩放」的视图里返回值不可靠
    # （实测 Dope Sheet 里给出 12000 这种离谱像素），region_to_view 是稳的。
    try:
        f_left = float(view2d.region_to_view(0, 0)[0])
        f_right = float(view2d.region_to_view(region.width, 0)[0])
    except Exception:
        f_left, f_right = k_min, k_max
    if f_right <= f_left:
        f_left, f_right = k_min, k_max
    sx = width / max(1e-9, (f_right - f_left))
    # 像素 x = (帧 - f_left) * sx。基准只能取 f_left 这一个，
    # 再叠一个 -f_left*sx 的偏移就等于把 f_left 减两遍，曲线整体右移 |f_left| 帧
    # （缩放/平移时 f_left 变，看起来像「只是平移」）。
    _STRIP_TRACE.clear()
    _STRIP_TRACE.append(f"w={width:.0f} h={height:.0f} f={f_left:.2f}..{f_right:.2f} "
                        f"sx={sx:.3f} band={band:.1f} sampled={k_min:.1f}..{k_max:.1f}")

    alpha = _curve_alpha(len(entries))
    speed_color = _with_alpha(props.speed_color, alpha)
    accel_color = _with_alpha(props.accel_color, alpha)

    def pack(entry, values, vmin, vmax, gain):
        span = (vmax - vmin)
        if span < 1e-12:                    # 全平：压在中线上，别除零
            return to_pixels(entry["t"], values, f_left, sx, 0.0, center, 0.0)
        sy = band / span * gain
        y0 = center - (vmin + vmax) * 0.5 * sy
        return to_pixels(entry["t"], values, f_left, sx, 0.0, y0, sy)

    def key_of(entry, vmin, vmax, gain):
        span = (vmax - vmin)
        sy = band / span * gain if span > 1e-12 else 0.0
        y0 = center - (vmin + vmax) * 0.5 * sy
        return ("T", round(sx, 4), round(f_left, 3), round(y0, 3),
                round(sy, 6), int(width), int(height))

    out, points, n_speed, n_accel = [], 0, 0, 0
    for entry in entries:
        if props.show_speed:
            vmin, vmax = entry["vmin"], entry["vmax"]
            batch = _entry_batch(
                shader, entry, key_of(entry, vmin, vmax, 1.0),
                lambda e=entry, a=vmin, b=vmax: pack(e, e["v"], a, b, 1.0))
            if batch is not None:
                out.append((batch, speed_color))
                points += int(entry["t"].size)
                n_speed += 1
        if props.show_accel and entry["accel"] is not None:
            amin, amax = entry["amin"], entry["amax"]
            gain = float(props.accel_gain)
            batch = _entry_batch(
                shader, entry, key_of(entry, amin, amax, gain),
                lambda e=entry, a=amin, b=amax, g=gain: pack(e, e["accel"], a, b, g))
            if batch is not None:
                out.append((batch, accel_color))
                points += int(entry["t"].size)
                n_accel += 1
    _STRIP_TRACE.append(f"batches speed={n_speed} accel={n_accel} pts={points}")
    return out, points, n_speed, n_accel


def _pixel_projection(width, height):
    """把绘制矩阵换成「区域像素坐标」：原点左下，x 向右，y 向上。
    Dope Sheet 自己留下的视图矩阵 y 是 0~1 的怪范围，不能像曲线编辑器那样直接用，
    所以时间轴这一侧显式接管投影。"""
    from mathutils import Matrix
    return Matrix(((2.0 / max(1.0, width), 0.0, 0.0, -1.0),
                   (0.0, 2.0 / max(1.0, height), 0.0, -1.0),
                   (0.0, 0.0, 1.0, 0.0),
                   (0.0, 0.0, 0.0, 1.0)))


def draw_speed_curve():
    """Graph Editor WINDOW/POST_VIEW 绘制回调。

    回调里没有 UI 可用，所以任何一步没走通都把原因写进 _STATS["why"] / ["err"]，
    面板底部原样显示——比让人翻系统控制台猜快得多。"""
    # F8 热重载后，旧函数对象仍挂在 SpaceGraphEditor 上（_GPU 被重置，来不及摘）。
    # 旧回调与当前模块共享同一份 globals，会重复画一遍并写脏统计。
    # 这里比对「正在执行的这份代码」和「模块里现在绑定的函数」：不是同一个就退休。
    mod = sys.modules.get(__name__)
    current = getattr(mod, "draw_speed_curve", None) if mod is not None else None
    if current is not None and getattr(current, "__code__", None) is not draw_speed_curve.__code__:
        return
    _STATS["tick"] = _STATS.get("tick", 0) + 1    # 心跳：面板据此判断回调到底跑没跑
    try:
        _draw_motion("GRAPH")
    except Exception as exc:      # 回调里抛异常会让 Blender 每帧刷控制台，这里收进口袋
        _STATS["err"] = f"{type(exc).__name__}: {exc}"
        _STATS["why"] = "回调异常"


def draw_strip_curve():
    """Dope Sheet / 时间轴 WINDOW/POST_VIEW 绘制回调（同一份数据，换个地方看）。

    时间轴只有时间轴，没有数值轴：纵向按当前可见范围内的 min/max 自适应，
    拖时间轴放大到只看见一小段时，比例尺就只覆盖那一小段。"""
    mod = sys.modules.get(__name__)
    current = getattr(mod, "draw_strip_curve", None) if mod is not None else None
    if current is not None and getattr(current, "__code__", None) is not draw_strip_curve.__code__:
        return
    _STATS["strip_tick"] = _STATS.get("strip_tick", 0) + 1
    try:
        _draw_motion("STRIP")
    except Exception as exc:
        _STATS["strip_why"] = f"{type(exc).__name__}: {exc}"


def _draw_motion(mode):
    graph = mode == "GRAPH"
    # 每帧先清空：不然上一帧的原因/计数会留在面板上，误导排查方向
    # （两个回调各清各的，时间轴的计数不能被曲线编辑器那侧覆盖）
    if graph:
        _STATS.update(err="", why="", curves=0, points=0, step=0.0, ms=0.0,
                      pending=0, accel=0, speed=0)
        _TRACE.clear()
    else:
        _STATS.update(strip_why="", strip_curves=0, strip_accel=0)
    if gpu is None or batch_for_shader is None:
        if graph:
            _STATS["why"] = "GPU 模块不可用（gpu 导入失败）"
        return
    context = bpy.context
    area = getattr(context, "area", None)
    if area is None or area.type != ("GRAPH_EDITOR" if graph else "DOPESHEET_EDITOR"):
        if graph:
            _STATS["why"] = "当前区域不是曲线编辑器"
        return
    region = getattr(context, "region", None)
    if region is None or getattr(region, "type", "") != "WINDOW":
        return                       # 通道列表 / 侧栏 / 状态栏不画
    view2d = getattr(region, "view2d", None)
    scene = getattr(context, "scene", None)
    props = current_props(scene)
    if props is None:
        if graph:
            _STATS["why"] = "找不到 motion_style_props（面板还没画过一遍？把侧栏往下滚一下）"
            _STATS["side"] = "回调取不到 props"
        return
    if not props.enabled:
        if graph:
            _STATS["why"] = "开关关闭"
        return
    if not (props.show_speed or props.show_accel):
        if graph:
            _STATS["why"] = "速度和加速度都没勾"
        return

    curves, use_tracked = _collect(props, context)
    if graph:
        # 诊断：把回调这一侧真正看到的东西写出来，面板底部原样显示。
        # 面板侧和这里不一致时（多窗口/多场景），一眼就能看出来。
        owner = _props_scene(props)
        _TRACE.append(f"curves={len(curves)} useTracked={use_tracked} bad={len(_STATS['bad'])}")
        _STATS["side"] = (f"回调：scene={getattr(owner, 'name', '-')} "
                          f"记录={len(props.tracked)} 取到={len(curves)} tick={_STATS['tick']}")
    if not curves:
        if graph:
            if not use_tracked:
                _STATS["why"] = "没有选中通道（左侧点通道名或按 A 全选）"
            elif not len(props.tracked):
                _STATS["why"] = "追踪集为空（左侧选中通道后点 +）"
            elif _STATS["bad"]:
                _STATS["why"] = f"{len(_STATS['bad'])}/{len(props.tracked)} 条解析失败"
            else:
                _STATS["why"] = "追踪集为空"
            _STATS.update(curves=0, points=0, step=0.0, ms=0.0, pending=0)
            now = time.perf_counter()
            if now - _STATS.get("lastlog", 0.0) > 2.0:
                _STATS["lastlog"] = now
                print(f"[motionstyle] {_STATS['side']} | 原因={_STATS['why']} | "
                      + " → ".join(_TRACE))
        return

    # 视窗范围拿不到时退回场景帧范围：视窗同步会差一点，但至少画得出来
    bounds = _view_range(region, view2d) if (region is not None and view2d is not None) else None
    if bounds is None:
        sc = getattr(context, "scene", None)
        if sc is not None and sc.frame_end > sc.frame_start:
            bounds = (float(sc.frame_start) - 2.0, float(sc.frame_end) + 2.0)
            if graph:
                _STATS["why"] = "取不到视窗，已退回场景帧范围"
        else:
            if graph:
                _STATS["why"] = "取不到视窗范围"
            return
    k_min, k_max = bounds
    if graph:
        _TRACE.append(f"bounds={k_min:.2f}..{k_max:.2f}")
    budget = curve_budget(len(curves))
    step = effective_step(props.precision, k_min, k_max, budget)
    with_accel = bool(props.show_accel)
    if graph:
        _TRACE.append(f"step={step:.4g} budget={budget}")
    shader = _get_shader()
    if shader is None:
        if graph:
            _STATS["why"] = "着色器创建失败"
        return

    t0 = time.perf_counter()
    deadline = t0 + _FRAME_BUDGET_MS * 0.001
    entries, pending, alive = _sync_entries(curves, k_min, k_max, step,
                                            with_accel, deadline)
    if graph:
        _TRACE.append(f"entries={len(entries)} pending={pending}")

    if graph:
        draw_list, points, n_speed, n_accel = _graph_draw_list(shader, entries, props)
    else:
        draw_list, points, n_speed, n_accel = _strip_draw_list(
            shader, entries, props, region, view2d, k_min, k_max)

    if graph and not draw_list and not pending:
        _STATS["why"] = _STATS["why"] or "没有可绘制的批次"

    try:
        gpu.state.blend_set("ALPHA")
        if not _GPU.get("poly"):
            gpu.state.line_width_set(_LINE_WIDTH)
    except Exception:
        pass
    pushed = False
    try:
        if not graph:
            # 时间轴：显式接管投影到像素坐标（见 _pixel_projection 注释）
            from mathutils import Matrix
            gpu.matrix.push()
            pushed = True
            gpu.matrix.load_matrix(Matrix.Identity(4))
            gpu.matrix.load_projection_matrix(
                _pixel_projection(region.width, region.height))
        shader.bind()
        if _GPU.get("poly"):
            # 抗锯齿线的宽度/视口尺寸是 uniform，不设的话线宽会退化成 1 像素硬边
            shader.uniform_float("viewportSize", _viewport_size(region))
            shader.uniform_float("lineWidth", _LINE_WIDTH)
        if graph:
            shader.uniform_float("color", (0.5, 0.5, 0.5, 0.5))
            _zero_batch(shader, k_min, k_max).draw(shader)
        last_color = None
        for batch, color in draw_list:
            if color != last_color:
                shader.uniform_float("color", color)
                last_color = color
            batch.draw(shader)
    except Exception as exc:
        # GPU 上下文重建过（换文件/改渲染引擎），缓存里的 batch 可能失效
        if graph:
            _STATS["err"] = f"{type(exc).__name__}: {exc}"
            _STATS["why"] = "绘制调用失败"
        if _GPU.get("poly"):
            # 抗锯齿这条路走不通（老驱动 / shader 变体缺失）：永久退回普通线条，
            # 否则每帧都重试同一次失败
            _GPU["aa_fail"] = True
            if graph:
                _STATS["err"] += "（已退回普通线条，无抗锯齿）"
        _CACHE.clear()
        _ZERO.update(key=None, batch=None)
        _GPU["shader"] = None
    finally:
        if pushed:
            try:
                gpu.matrix.pop()
            except Exception:
                pass
        try:
            gpu.state.line_width_set(1.0)
            gpu.state.blend_set("NONE")
        except Exception:
            pass

    if graph:
        _STATS.update(curves=n_speed + n_accel, points=points, step=step,
                      ms=(time.perf_counter() - t0) * 1000.0, pending=pending,
                      accel=n_accel, speed=n_speed)
        if draw_list:
            _STATS["why"] = ""
        if pending:
            area.tag_redraw()             # 滴灌：下一帧接着算
    else:
        _STATS.update(strip_curves=n_speed + n_accel, strip_accel=n_accel,
                      strip_speed=n_speed)
        if pending:
            area.tag_redraw()
    # 只清理本帧没用到的条目（比如换了物体）。整表清空会让 900 条曲线
    # 恰好卡在上限附近时每帧全量重算，那是灾难。
    if len(_CACHE) > _CACHE_LIMIT:
        for key in [k for k in _CACHE if k[0] not in alive]:
            _CACHE.pop(key, None)


def ensure_draw_handler():
    """常驻注册（enabled=False 时回调里早退）。
    热重载前遗留的旧回调先摘掉，否则 F8 一次多一层绘制。"""
    if _GPU["handler"] is None:
        try:
            stale = bpy.app.driver_namespace.pop(_HANDLER_KEY, None)
        except Exception:
            stale = None
        if stale is not None:
            try:
                bpy.types.SpaceGraphEditor.draw_handler_remove(stale, "WINDOW")
            except Exception:
                pass
        try:
            _GPU["handler"] = bpy.types.SpaceGraphEditor.draw_handler_add(
                draw_speed_curve, (), "WINDOW", "POST_VIEW")
            bpy.app.driver_namespace[_HANDLER_KEY] = _GPU["handler"]
        except Exception:
            _GPU["handler"] = None

    if _GPU["ds_handler"] is None:
        try:
            stale = bpy.app.driver_namespace.pop(_HANDLER_KEY_STRIP, None)
        except Exception:
            stale = None
        if stale is not None:
            try:
                bpy.types.SpaceDopeSheetEditor.draw_handler_remove(stale, "WINDOW")
            except Exception:
                pass
        try:
            _GPU["ds_handler"] = bpy.types.SpaceDopeSheetEditor.draw_handler_add(
                draw_strip_curve, (), "WINDOW", "POST_VIEW")
            bpy.app.driver_namespace[_HANDLER_KEY_STRIP] = _GPU["ds_handler"]
        except Exception:
            _GPU["ds_handler"] = None


def remove_draw_handler():
    for key, space in ((_HANDLER_KEY, bpy.types.SpaceGraphEditor),
                       (_HANDLER_KEY_STRIP, bpy.types.SpaceDopeSheetEditor)):
        slot = "handler" if key == _HANDLER_KEY else "ds_handler"
        handler = _GPU[slot]
        try:
            handler = bpy.app.driver_namespace.pop(key, handler)
        except Exception:
            pass
        if handler is not None:
            try:
                space.draw_handler_remove(handler, "WINDOW")
            except Exception:
                pass
        _GPU[slot] = None


def _prune_load_handler():
    """清掉热重载前留下的同名回调（模块 reload 后函数对象会换新的）"""
    for coll in (bpy.app.handlers.load_post,
                 bpy.app.handlers.undo_post,
                 bpy.app.handlers.redo_post):
        for fn in list(coll):
            if (getattr(fn, "__module__", None) == __name__
                    and getattr(fn, "__name__", None) in ("_reset_on_load",
                                                          "_reset_on_undo")):
                try:
                    coll.remove(fn)
                except Exception:
                    pass


def _forget_all():
    """所有跨帧缓存一起作废。换文件、撤销、重做都会把 ID 整块换掉，
    缓存里的指针（以及 batch 背后的 GPU 缓冲）就全部作废了。"""
    _UI["scene_ptr"] = 0
    _CACHE.clear()
    _ZERO.update(key=None, batch=None)
    _GLOBAL.update(index=None, t=0.0)
    _SCAN.update(key=None, t=0.0, fcurves=[])


@persistent
def _reset_on_load(_dummy):
    """换文件后清缓存：旧 batch 的 GPU 缓冲不可信，指针也会撞号"""
    try:
        _forget_all()
        _migrate_props()
    except Exception:
        pass


@persistent
def _reset_on_undo(_dummy):
    """撤销 / 重做：deep undo 会把 Scene 整个重建，上一帧缓存的 props 地址、
    扫到的 F-Curve、采样批数据全部失效。不清的话下一帧就会去读野指针——
    这就是 2026-11-29 那次 0xC0000005（join / transform_apply 之后重绘崩）。"""
    try:
        _forget_all()
    except Exception:
        pass


_PROPS_VERSION = 2   # 2 = 加速度默认关闭（老 .blend 里存的是 True）


def _migrate_props():
    """只迁移一次的属性初始化。
    加速度以前默认开，场景属性存进 .blend 后改默认值对它无效——不迁移的话
    老工程打开还是满屏粉色。用 props_version 记一次，迁移完就不再覆盖，
    用户之后在面板里手动打开会被尊重。

    注意：addon 注册时 Blender 还处于 _RestrictData（连 bpy.data.scenes 都不能访问），
    这里必须整体兜住——抛出去会让整个 addon 注册失败、连模块都从 sys.modules 里掉出来。"""
    try:
        scenes = list(bpy.data.scenes)
    except Exception:
        return
    for scene in scenes:
        props = getattr(scene, "motion_style_props", None)
        if props is None:
            continue
        try:
            if props.props_version < _PROPS_VERSION:
                props.show_accel = False
                props.props_version = _PROPS_VERSION
        except Exception:
            pass


# ---------------------------------------------------------------- 缓动滑块

def _tag_graph_redraw():
    """属性一改就重画：曲线编辑器 + Dope Sheet/时间轴两边的区域都刷"""
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    try:
        for win in wm.windows:
            for area in win.screen.areas:
                if area.type in {"GRAPH_EDITOR", "DOPESHEET_EDITOR"}:
                    area.tag_redraw()
    except Exception:
        pass


def _selected_rows(kfs):
    """选中的关键帧 → [(下标, 关键帧)]"""
    return [(i, kf) for i, kf in enumerate(kfs) if kf.select_control_point]


def apply_easing(context, side, value):
    """按百分比改选中关键帧两侧手柄的长度（长度 = 到相邻关键帧距离 × value%），
    方向沿用原手柄斜率，原本是 LINEAR/CONSTANT 的压成水平。"""
    obj = getattr(context, "active_object", None)
    if obj is None:
        return
    changed_any = False
    for fcurve in _fcurve_collection(obj):
        kfs = fcurve.keyframe_points
        targets = _selected_rows(kfs)
        if not targets:
            continue
        changed = False
        last = len(kfs) - 1
        for i, kf in targets:
            if side in {"LEFT", "BOTH"} and i > 0:
                prev_kf = kfs[i - 1]
                was_linear = (kf.handle_left_type == "VECTOR"
                              or prev_kf.interpolation in {"LINEAR", "CONSTANT"})
                center = kf.co
                handle = kf.handle_left
                curr_dx = center[0] - handle[0]
                curr_dy = center[1] - handle[1]
                slope = curr_dy / curr_dx if curr_dx > 0.0001 else 0.0
                # 强制贝塞尔，滑块拖动才看得见效果
                if prev_kf.interpolation != "BEZIER":
                    prev_kf.interpolation = "BEZIER"
                if kf.handle_left_type != "FREE":
                    kf.handle_left_type = "FREE"
                dist_x = max(0.001, center[0] - prev_kf.co[0])
                target_dx = max(0.001, dist_x * (value / 100.0))
                slope = 0.0 if was_linear else slope
                kf.handle_left = (center[0] - target_dx, center[1] - target_dx * slope)
                changed = True

            if side in {"RIGHT", "BOTH"} and i < last:
                next_kf = kfs[i + 1]
                was_linear = (kf.handle_right_type == "VECTOR"
                              or kf.interpolation in {"LINEAR", "CONSTANT"})
                center = kf.co
                handle = kf.handle_right
                curr_dx = handle[0] - center[0]
                curr_dy = handle[1] - center[1]
                slope = curr_dy / curr_dx if curr_dx > 0.0001 else 0.0
                if kf.interpolation != "BEZIER":
                    kf.interpolation = "BEZIER"
                if kf.handle_right_type != "FREE":
                    kf.handle_right_type = "FREE"
                dist_x = max(0.001, next_kf.co[0] - center[0])
                target_dx = max(0.001, dist_x * (value / 100.0))
                slope = 0.0 if was_linear else slope
                kf.handle_right = (center[0] + target_dx, center[1] + target_dx * slope)
                changed = True

        if changed:
            fcurve.update()
            changed_any = True

    if changed_any:
        _tag_graph_redraw()


# ---------------------------------------------------------------- 属性

class MotionStyleTrackedCurve(PropertyGroup):
    """追踪列表项：只存逻辑定位，不存指针"""
    name: StringProperty()          # 面板显示用的短名
    id_name: StringProperty()       # 物体名（骨骼曲线就是骨架物体名）
    data_path: StringProperty()
    index: IntProperty()


class MotionStyleProps(PropertyGroup):
    """挂在 Scene 上（随 .blend 保存），对应上游 1.0.2 的 scene.speed_curve_props"""

    enabled: BoolProperty(
        name="显示运动曲线",
        description="在曲线编辑器 / 时间轴背景叠加 F-Curve 的速度与加速度曲线",
        default=False,
        update=lambda self, context: _tag_graph_redraw(),
    )
    scope: EnumProperty(
        name="分析范围",
        description="追踪集 = 实时维护的小集合（微调用）；全部选中 = 按预算自动降精度（看全貌用）",
        items=[
            ("TRACKED", "追踪集", "只分析追踪列表里的曲线，单条给足精度，改动即重算"),
            ("SELECTED", "全部选中", "分析当前选中的全部曲线，按总点数预算自动降精度"),
        ],
        default="TRACKED",
        update=lambda self, context: _tag_graph_redraw(),
    )
    precision: IntProperty(
        name="精度",
        description="采样步长 = 10^-精度 帧（2 = 0.01 帧，1 = 0.1 帧，0 = 1 帧，"
                    "-1 = 10 帧，-2 = 100 帧）；实际步长还受点数预算约束",
        default=1, min=-2, max=2,
        update=lambda self, context: _tag_graph_redraw(),
    )
    scale_y: FloatProperty(
        name="曲线幅度",
        description="速度曲线纵向缩放（仅曲线编辑器；时间轴按可见范围自动适配）",
        default=5.0, min=0.01, max=100.0,
        update=lambda self, context: _tag_graph_redraw(),
    )
    show_speed: BoolProperty(
        name="速度",
        description="绘制速度曲线（属性值/帧）",
        default=True,
        update=lambda self, context: _tag_graph_redraw(),
    )
    show_accel: BoolProperty(
        name="加速度",
        description="绘制加速度曲线（速度的变化率）。默认关闭——它只在需要判断"
                    "「加速/减速在哪一帧」时才有用，平时开着只会把画面挤乱。"
                    "曲线编辑器里按本曲线的速度峰值归一化，只比形态不比大小",
        default=False,
        update=lambda self, context: _tag_graph_redraw(),
    )
    accel_gain: FloatProperty(
        name="加速度幅度",
        description="加速度曲线的额外纵向缩放（1 = 峰值对齐速度峰值）",
        default=1.0, min=0.05, max=20.0,
        update=lambda self, context: _tag_graph_redraw(),
    )
    speed_color: FloatVectorProperty(
        name="速度颜色",
        subtype="COLOR", size=4, min=0.0, max=1.0,
        description="#4CD7D7 的线性值（GPU 直接按线性输出，这里不能存 sRGB）",
        default=(0.0723, 0.6795, 0.6795, 1.0),
        update=lambda self, context: _tag_graph_redraw(),
    )
    accel_color: FloatVectorProperty(
        name="加速度颜色",
        subtype="COLOR", size=4, min=0.0, max=1.0,
        description="#FF8AD0 的线性值",
        default=(1.0, 0.2540, 0.6311, 1.0),
        update=lambda self, context: _tag_graph_redraw(),
    )
    tracked: CollectionProperty(type=MotionStyleTrackedCurve)
    tracked_index: IntProperty(default=0, min=0)
    props_version: IntProperty(default=0, options={"HIDDEN"})

    ease_in: IntProperty(
        name="Ease In", min=0, max=100, default=65, subtype="PERCENTAGE",
        update=lambda self, context: apply_easing(context, "LEFT", self.ease_in),
    )
    ease_out: IntProperty(
        name="Ease Out", min=0, max=100, default=88, subtype="PERCENTAGE",
        update=lambda self, context: apply_easing(context, "RIGHT", self.ease_out),
    )
    ease_both: IntProperty(
        name="Ease Both", min=0, max=100, default=99, subtype="PERCENTAGE",
        update=lambda self, context: apply_easing(context, "BOTH", self.ease_both),
    )


# ---------------------------------------------------------------- 操作符

class POND_OT_motionstyle_track_selected(Operator):
    """把当前选中的曲线加入追踪集（微调它们时会实时重算）"""
    bl_idname = "pond.motionstyle_track_selected"
    bl_label = "加入追踪"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(selected_fcurves(context))

    def execute(self, context):
        props = context.scene.motion_style_props
        existing = {(i.id_name, i.data_path, i.index) for i in props.tracked}
        added = 0
        for obj, fc in selected_fcurve_pairs(context):
            key = (obj.name, fc.data_path, fc.array_index)
            if key in existing:
                continue
            item = props.tracked.add()
            item.name = _short_label(fc.data_path, fc.array_index)
            item.id_name = obj.name
            item.data_path = fc.data_path
            item.index = fc.array_index
            existing.add(key)
            added += 1
        _tag_graph_redraw()
        self.report({"INFO"}, f"加入追踪 {added} 条（共 {len(props.tracked)} 条）")
        return {"FINISHED"}


class POND_OT_motionstyle_untrack_selected(Operator):
    """把当前选中的曲线移出追踪集"""
    bl_idname = "pond.motionstyle_untrack_selected"
    bl_label = "移出追踪"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        props = getattr(context.scene, "motion_style_props", None)
        return bool(props and len(props.tracked))

    def execute(self, context):
        props = context.scene.motion_style_props
        drop = {(obj.name, fc.data_path, fc.array_index)
                for obj, fc in selected_fcurve_pairs(context)}
        removed = 0
        for i in range(len(props.tracked) - 1, -1, -1):
            item = props.tracked[i]
            if (item.id_name, item.data_path, item.index) in drop:
                props.tracked.remove(i)
                removed += 1
        props.tracked_index = min(props.tracked_index, max(0, len(props.tracked) - 1))
        _tag_graph_redraw()
        self.report({"INFO"}, f"移出追踪 {removed} 条")
        return {"FINISHED"}


class POND_OT_motionstyle_drop_broken(Operator):
    """删掉追踪集里解析不到曲线的失效项（物体改名/删除、旧版本残留）"""
    bl_idname = "pond.motionstyle_drop_broken"
    bl_label = "清理失效项"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        props = getattr(context.scene, "motion_style_props", None)
        return bool(props and len(props.tracked))

    def execute(self, context):
        props = context.scene.motion_style_props
        _pairs, reasons = resolve_tracked(props)
        bad = {label for label, _why in reasons}
        removed = 0
        for i in range(len(props.tracked) - 1, -1, -1):
            item = props.tracked[i]
            label = item.name or f"{item.data_path}[{item.index}]"
            if label in bad:
                props.tracked.remove(i)
                removed += 1
        props.tracked_index = min(props.tracked_index, max(0, len(props.tracked) - 1))
        _tag_graph_redraw()
        self.report({"INFO"}, f"清理失效项 {removed} 条")
        return {"FINISHED"}


class POND_OT_motionstyle_clear_tracked(Operator):
    """清空追踪集"""
    bl_idname = "pond.motionstyle_clear_tracked"
    bl_label = "清空追踪"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.motion_style_props
        while len(props.tracked):
            props.tracked.remove(0)
        props.tracked_index = 0
        _tag_graph_redraw()
        return {"FINISHED"}


class POND_OT_motionstyle_set_interp(Operator):
    """把选中关键帧的插值类型改成指定值，并重置手柄类型"""
    bl_idname = "pond.motionstyle_set_interp"
    bl_label = "设置关键帧插值"
    bl_options = {"REGISTER", "UNDO"}

    interp_type: StringProperty(default="BEZIER")
    target_side: StringProperty(default="RIGHT")

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and getattr(obj, "animation_data", None))

    def execute(self, context):
        obj = context.active_object
        changed_any = False
        for fcurve in _fcurve_collection(obj):
            kfs = fcurve.keyframe_points
            targets = _selected_rows(kfs)
            if not targets:
                continue
            changed = False
            for i, kf in targets:
                if self.target_side in {"RIGHT", "BOTH"}:
                    kf.interpolation = self.interp_type
                    if self.interp_type == "BEZIER":
                        kf.handle_right_type = "AUTO_CLAMPED"
                    elif self.interp_type == "LINEAR":
                        kf.handle_right_type = "VECTOR"
                    changed = True
                if self.target_side in {"LEFT", "BOTH"}:
                    if i > 0:
                        kfs[i - 1].interpolation = self.interp_type
                    if self.interp_type == "BEZIER":
                        kf.handle_left_type = "AUTO_CLAMPED"
                    elif self.interp_type == "LINEAR":
                        kf.handle_left_type = "VECTOR"
                    changed = True
            if changed:
                fcurve.update()
                changed_any = True
        if changed_any:
            _tag_graph_redraw()
        return {"FINISHED"}


class POND_OT_motionstyle_clear_cache(Operator):
    """清空速度曲线采样缓存（一般不用点，指纹变了会自动失效）"""
    bl_idname = "pond.motionstyle_clear_cache"
    bl_label = "清空采样缓存"
    bl_options = {"REGISTER"}

    def execute(self, context):
        _CACHE.clear()
        _GLOBAL["index"] = None
        _ZERO.update(key=None, batch=None)
        _tag_graph_redraw()
        self.report({"INFO"}, "速度曲线缓存已清空")
        return {"FINISHED"}


_classes = (
    MotionStyleTrackedCurve,
    MotionStyleProps,
    POND_OT_motionstyle_track_selected,
    POND_OT_motionstyle_untrack_selected,
    POND_OT_motionstyle_clear_tracked,
    POND_OT_motionstyle_drop_broken,
    POND_OT_motionstyle_set_interp,
    POND_OT_motionstyle_clear_cache,
)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.motion_style_props = PointerProperty(type=MotionStyleProps)
    _prune_load_handler()
    bpy.app.handlers.load_post.append(_reset_on_load)
    bpy.app.handlers.undo_post.append(_reset_on_undo)
    bpy.app.handlers.redo_post.append(_reset_on_undo)
    _migrate_props()
    ensure_draw_handler()


def unregister():
    remove_draw_handler()
    _prune_load_handler()
    _forget_all()
    _GPU["shader"] = None
    if hasattr(bpy.types.Scene, "motion_style_props"):
        del bpy.types.Scene.motion_style_props
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
