"""采样回归，可用带 NumPy 的 Python 或 Blender 后台执行。"""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

import numpy as np

root = Path(__file__).resolve().parents[1]
spec = spec_from_file_location('fcurve_speed', root / 'core/fcurve_speed.py')
sampler = module_from_spec(spec)
spec.loader.exec_module(sampler)


class Curve:
    def __init__(self, frames, evaluate, modifiers=()):
        self.keyframe_points = [SimpleNamespace(co=(frame, 0)) for frame in frames]
        self.evaluate = evaluate
        self.modifiers = modifiers


def quadratic_with_constant_extrapolation(frame):
    x = min(max(frame, 4), 12) - 4
    return x + 0.05 * x * x


# 首尾为常量外推，区间内加速度为 0.1。关键帧间距和取景边界均应独立于步长。
curve = Curve([4, 8, 12], quadratic_with_constant_extrapolation)
for start, end, step in [(2, 14, .1), (2.03, 14, .2), (4, 12, .01), (7.2, 9.1, .1)]:
    frames, speed, acceleration = sampler.sample_motion(curve, start, end, step, with_accel=True)
    speed_frames, speed_only = sampler.sample_speed(curve, start, end, step)
    np.testing.assert_array_equal(frames, speed_frames)
    np.testing.assert_array_equal(speed, speed_only)
    inside = (frames >= 4) & (frames <= 12)
    np.testing.assert_allclose(acceleration[inside], .1, atol=1e-11)
    assert np.count_nonzero(acceleration[~inside]) == 0

# 很短的曲线在两键内缩小差分窗口。
short = Curve([2, 2.25], lambda frame: min(max(frame - 2, 0), .25) ** 2)
frames, _, acceleration = sampler.sample_motion(short, 1.5, 2.5, .0625, with_accel=True)
np.testing.assert_allclose(acceleration[(frames >= 2) & (frames <= 2.25)], 2, atol=1e-11)

# 中间关键帧的急停仍保留。
stop = Curve([4, 8, 12], lambda frame: min(max(frame - 4, 0), 4))
frames, _, acceleration = sampler.sample_motion(stop, 2, 14, .1, with_accel=True)
assert abs(frames[np.argmin(acceleration)] - 8) < .1
assert min(acceleration) < -3.5

# 修改器可能在键区间外继续驱动曲线。
cycles = Curve([4, 12], np.sin, modifiers=('CYCLES',))
frames, _, acceleration = sampler.sample_motion(cycles, 2, 14, .01, with_accel=True)
h = sampler.ACCEL_DELTA
expected = (np.sin(frames + h) - 2 * np.sin(frames) + np.sin(frames - h)) / (h * h)
np.testing.assert_allclose(acceleration, expected, atol=1e-11)

print('PASS_FCURVE_SPEED', 'boundary acceleration, interior stop, speed and modifiers')
