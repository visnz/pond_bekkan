"""关键帧连续性数值筛选；返回候选，不推断动画师的动作意图。"""
import math
from statistics import median

from mathutils import Quaternion

TAU = math.tau


def angle(a, b):
    return 2 * math.acos(min(1.0, abs(a.normalized().dot(b.normalized()))))


def sign_runs(values):
    """以左侧正常键为基准；短段两侧须都是保守的近反号边界。"""
    q = [Quaternion(v).normalized() for v in values]
    signs, previous = [1], q[0]
    for value in q[1:]:
        sign = -1 if previous.dot(value) < 0 else 1
        signs.append(sign)
        previous = value * sign
    result, i = [], 1
    while i < len(q):
        if signs[i] != -1:
            i += 1
            continue
        start = i
        while i + 1 < len(q) and signs[i + 1] == -1:
            i += 1
        end = i
        left = q[start - 1].dot(q[start])
        right = q[end].dot(q[end + 1]) if end + 1 < len(q) else None
        if left < -.9 and (right is None or right < -.9):
            result.append(dict(start=start, end=end, score=-left,
                detail=f'左边界 dot={left:.5f}；实际转角 {math.degrees(angle(q[start-1],q[start])):.2f}°'
                       + (f'；右边界 dot={right:.5f}' if right is not None else '；延续到Action末尾')))
        i += 1
    return result


def wraps(times, values, max_gap):
    """仅将接近整周的密集跳变列为候选；完整保留后续片段的相对变化。"""
    offsets, offset = [0.0], 0.0
    for i in range(1, len(values)):
        delta = values[i] - values[i-1]
        turns = round(delta / TAU)
        if (0 < times[i]-times[i-1] <= max_gap and turns
                and abs(delta-turns*TAU) <= math.radians(45)):
            offset -= turns * TAU
        offsets.append(offset)
    result, i = [], 1
    while i < len(values):
        if abs(offsets[i]) < 1e-8:
            i += 1
            continue
        start, delta = i, offsets[i]
        while i+1 < len(values) and abs(offsets[i+1]-delta) < 1e-8:
            i += 1
        result.append(dict(start=start,end=i,offset=delta,
            score=abs(values[start]-values[start-1])/TAU,
            detail=f'片段整体平移 {math.degrees(delta):+.0f}°；也可能是刻意整周旋转，请确认'))
        i += 1
    return result


def spikes(times, values, rotation=False, floor=.01, max_gap=2.0, sensitivity=6.0):
    """只检测两侧均异常且迅速回归的1–3键短段；局部median/MAD抑制正常急转。"""
    if len(times) < 9:
        return []
    distance = angle if rotation else lambda a,b: abs(a-b)
    speed = [distance(a,b)/(tb-ta) for ta,tb,a,b in zip(times,times[1:],values,values[1:])]
    result, occupied = [], set()
    for count in (1,2,3):
        for start in range(1, len(times)-count):
            end, left, right = start+count-1, start-1, start+count
            if any(i in occupied for i in range(left,right+1)):
                continue
            if any(not 0 < times[j+1]-times[j] <= max_gap for j in range(left,right)):
                continue
            neighbors = [speed[j] for j in range(max(0,left-8),min(len(speed),right+8))
                         if not left <= j < right and 0 < times[j+1]-times[j] <= max_gap]
            if len(neighbors) < 4:
                continue
            med = median(neighbors)
            mad = median(abs(v-med) for v in neighbors)
            limit = max(floor,med*4,med+sensitivity*1.4826*mad)
            if min(speed[left],speed[end]) <= limit:
                continue
            duration = times[right]-times[left]
            if distance(values[left],values[right])/duration > limit/2:
                continue
            predicted = []
            for j in range(start,right):
                t = (times[j]-times[left])/duration
                predicted.append(values[left].slerp(values[right],t) if rotation else
                                 values[left]+(values[right]-values[left])*t)
            residual = min(distance(values[j],p) for j,p in zip(range(start,right),predicted))
            if residual <= floor*duration/4:
                continue
            score = min(speed[left],speed[end])/limit
            result.append(dict(start=start,end=end,predicted=predicted,score=score,
                detail=(f'进入/退出速度 {speed[left]:.3g}/{speed[end]:.3g}；局部阈值 {limit:.3g}'
                        + (' rad/Action帧' if rotation else ' 单位/Action帧')
                        + '；可能是刻意冲击或反弹，请确认')))
            occupied.update(range(start,right))
    return result
