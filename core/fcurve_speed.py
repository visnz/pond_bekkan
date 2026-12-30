# core/fcurve_speed.py — F-Curve 瞬时速度采样（纯逻辑，只依赖 numpy，不碰 bpy/gpu）
#
# 上游 blender_speed_curve 1.0.2 的采样有三个问题：步长硬编码 0.01 帧、每条曲线
# 每次重绘全量重算、算完还要跑 4 轮纯 Python [1,2,1] 平滑。这里重写为：
#   · step = 10 ** -精度（精度 -2~2 钳制，即 100 帧 ~ 0.01 帧，越粗越适合看大跨度形态）
#   · 均匀网格 + numpy 向量化求值，中心差分窗口固定 0.02 帧（保留关键帧真实斜率）
#   · 步长偏粗时补关键帧 ±0.025 的尖峰点，防止过冲/急停被网格漏掉
#
# 关于平滑（2026-11-28 实测，脚本 temp/test_smoothing_effect.py）：
#   [1,2,1]/4 在步长 0.01 下与不平滑的最大差 ≤0.05~0.47% 峰值（480px 图里 2px 内），
#   属于看不见的量级；步长放到 0.5 帧时会把「保持后急停」的直角抹掉 42%，
#   1 帧时抹掉 83%——也就是把工具本来要给人看的加速度突变洗平。
#   所以默认不做平滑：中心差分窗口本身就是低通，额外平滑只是在掩盖折线锯齿。
#
# 加速度（2026-11-29 加入）：不是「对采样出来的速度再差一次」，那样等于在采样网格上
#   差分，粗步长下会把冲击抹成一团。这里直接用二阶中心差分对 F-Curve 求值：
#     a = (f(x+h) - 2f(x) + f(x-h)) / h²      h = ACCEL_DELTA（0.25 帧）
#   代价是每点多一次 evaluate（2 → 3 次），所以只有面板开了加速度才走这条路。
import zlib

import numpy as np

DELTA = 0.02          # 中心差分窗口（帧）
ACCEL_DELTA = 0.25    # 加速度的差分窗口（帧）。不能用 0.02：fcurve.evaluate 返回
                      # 的是 float32，值本身有 ~3e-7 的量化台阶，二阶差分要除以 h²，
                      # h=0.02 时 3e-7/4e-4 ≈ 7e-4 的假加速度，比真实加速度还大——实测
                      # 「匀速段」的加速度会变成 ±0.002 的锯齿（temp/test_accel_shape.py）。
                      # h=0.25 时量化误差降到 ~1e-5，曲线立刻变平滑，代价是抹掉 0.5 帧以内
                      # 的细节（24fps 下约半帧，看缓动形态足够）。
SPIKE_OFFSET = 0.025  # 关键帧补充点与关键帧的间距，需 > DELTA
MIN_PRECISION = -2    # 精度 -2 = 步长 100 帧（大跨度看形态）
MAX_PRECISION = 2     # 精度 2 = 步长 0.01 帧
SMOOTH_ITERATIONS = 0  # 留作对照；>0 时按 [1,2,1]/4 迭代
_MAX_POINTS = 200000   # 单曲线采样点数硬上限（防手滑输入把主线程钉死）

_EMPTY = np.zeros(0, dtype=np.float64)

# 指纹用的临时缓冲（按属性名复用，避免每条曲线每次重绘都 malloc 三块 numpy）
_BUFS = {}


def _scratch(name, size):
    arr = _BUFS.get(name)
    if arr is None or arr.size < size:
        arr = np.empty(size, dtype=np.float32)
        _BUFS[name] = arr
    return arr[:size]


def clamp_precision(value):
    """钳制精度到 [MIN_PRECISION, MAX_PRECISION]。
    面板上的 IntProperty 已经 min/max 了，这里再兜一次：
    旧文件、脚本赋值、Python 侧直接改属性都可能绕过 UI。"""
    try:
        value = int(value)
    except Exception:
        return 1
    return max(MIN_PRECISION, min(MAX_PRECISION, value))


def step_from_precision(precision):
    """精度 → 采样步长（帧），指数表达：2→0.01，1→0.1，0→1，-1→10，-2→100"""
    return 10.0 ** (-clamp_precision(precision))


def keyframe_signature(fcurve):
    """关键帧指纹：数量 + co/handle 的 crc32 + 修改器数量 + mute。
    用作采样缓存的有效性判断——曲线没被改动就完全跳过重采样。
    用 foreach_get 走 C 循环取数，比逐点读 kf.co 快两个量级。"""
    kfs = fcurve.keyframe_points
    n = len(kfs)
    extra = (len(fcurve.modifiers), bool(getattr(fcurve, "mute", False)))
    if n == 0:
        return (0, 0) + extra
    buf = []
    try:
        for attr in ("co", "handle_left", "handle_right"):
            arr = _scratch(attr, 2 * n)
            kfs.foreach_get(attr, arr)
            buf.append(arr.tobytes())
        crc = zlib.crc32(b"".join(buf)) & 0xFFFFFFFF
        return (n, crc) + extra
    except Exception:
        # foreach_get 不可用时的手动兜底：连手柄一起算，否则拖手柄不刷新
        h = n
        for kf in kfs:
            for px, py in (kf.co, kf.handle_left, kf.handle_right):
                h = (h * 1000003) ^ int(px * 1000.0)
                h = (h * 1000003) ^ int(py * 1000.0)
        return (n, h & 0xFFFFFFFF) + extra


def sample_motion(fcurve, start_frame, end_frame, step, delta=DELTA,
                  with_accel=False, iterations=SMOOTH_ITERATIONS):
    """在 [start_frame, end_frame] 上采样，返回 (t, speed, accel)。

    t 单位是帧；speed 单位是「属性值/帧」；accel 单位是「属性值/帧²」。
    with_accel=False 时 accel 为 None（省掉每点一次 evaluate）。
    点太少 / 参数非法时返回 (_EMPTY, _EMPTY, None)。"""
    if fcurve is None:
        return _EMPTY, _EMPTY, None
    step = float(step)
    span = float(end_frame) - float(start_frame)
    if step <= 0.0 or span <= 0.0:
        return _EMPTY, _EMPTY, None
    n = int(np.floor(span / step)) + 1
    if n < 2:
        return _EMPTY, _EMPTY, None
    if n > _MAX_POINTS:
        n = _MAX_POINTS

    t_grid = float(start_frame) + step * np.arange(n, dtype=np.float64)
    t = t_grid

    # 网格比关键帧间距粗时，补关键帧两侧的尖峰点，否则过冲/急停会被跨过去。
    # 先补齐再统一求值：尖峰点和网格点走同一条求值路径，不会两套公式对不上。
    if step > 2.0 * SPIKE_OFFSET:
        lo = t[0] + SPIKE_OFFSET
        hi = t[-1] - SPIKE_OFFSET
        spikes = []
        for kf in fcurve.keyframe_points:
            x = kf.co[0]
            if lo < x < hi:
                spikes.append(x - SPIKE_OFFSET)
                spikes.append(x + SPIKE_OFFSET)
        if spikes:
            t = np.concatenate((t, np.asarray(spikes, dtype=np.float64)))
            t.sort(kind="stable")

    ev = fcurve.evaluate
    size = t.size
    # 中心差分：两批各 size 次 evaluate，一次生成器喂给 numpy
    v_plus = np.fromiter((ev(x) for x in (t + delta)), np.float64, size)
    v_minus = np.fromiter((ev(x) for x in (t - delta)), np.float64, size)
    v = (v_plus - v_minus) * (0.5 / delta)

    accel = None
    if with_accel:
        # 加速度用自己的（更宽的）窗口，理由见文件头 ACCEL_DELTA 注释。
        # 只在**均匀网格**上算，尖峰点用插值补：尖峰点离关键帧只有 0.025 帧，
        # 而加速度窗口有 0.25 帧，直接在尖峰点上求值等于「拿窗口去跨拐点」，
        # 会在每个关键帧上炸出一堆假尖刺把正常幅度压平（实测 30 倍）。
        h = max(float(delta), ACCEL_DELTA)
        acc_frames = t_grid
        bounds = None
        keys = fcurve.keyframe_points
        if len(keys) >= 2 and not fcurve.modifiers:
            first, last = keys[0].co[0], keys[-1].co[0]
            if first < last:
                bounds = first, last
                h = min(h, (last - first) * 0.5)
                # 在首尾改用区间内的差分窗口，避免将外推速度的跳变算入轨迹。
                acc_frames = np.clip(t_grid, first + h, last - h)
        gs = t_grid.size
        a_plus = np.fromiter((ev(x) for x in (acc_frames + h)), np.float64, gs)
        a_minus = np.fromiter((ev(x) for x in (acc_frames - h)), np.float64, gs)
        a_zero = np.fromiter((ev(x) for x in acc_frames), np.float64, gs)
        a_grid = (a_plus - 2.0 * a_zero + a_minus) / (h * h)
        accel = (a_grid if size == gs
                 else np.interp(t, t_grid, a_grid))
        if bounds is not None:
            first, last = bounds
            accel[(t < first) | (t > last)] = 0.0

    for _ in range(max(0, int(iterations))):
        if n <= 2:
            break
        v[1:-1] = (v[:-2] + 2.0 * v[1:-1] + v[2:]) * 0.25

    return t, v, accel


def sample_speed(fcurve, start_frame, end_frame, step, delta=DELTA,
                 iterations=SMOOTH_ITERATIONS):
    """只要速度时的便捷包装（保留旧签名，temp/test_sampler.py 还在用）"""
    t, v, _a = sample_motion(fcurve, start_frame, end_frame, step, delta,
                             with_accel=False, iterations=iterations)
    return t, v


def to_vertices(t, v, scale_y):
    """打包成 batch_for_shader 能直接吃的 (N,2) float32 顶点（x=帧, y=速度×幅度）"""
    out = np.empty((t.size, 2), dtype=np.float32)
    out[:, 0] = t
    np.multiply(v, float(scale_y), out=out[:, 1])
    return out


def fit_range(v):
    """一列采样的 (最小值, 最大值)；空数组返回 (0, 0)"""
    if v is None or v.size == 0:
        return 0.0, 0.0
    return float(v.min()), float(v.max())


def to_pixels(t, v, t0, sx, x0, y0, sy):
    """打包成屏幕像素坐标（时间轴用）：x = x0 + (t-t0)*sx，y = y0 + v*sy。
    时间轴没有数值轴，纵向映射由调用方按「可见范围内的 min/max」算好后传进来。"""
    out = np.empty((t.size, 2), dtype=np.float32)
    np.multiply(v, float(sy), out=out[:, 1])
    out[:, 1] += float(y0)
    out[:, 0] = t
    out[:, 0] -= float(t0)
    out[:, 0] *= float(sx)
    out[:, 0] += float(x0)
    return out
