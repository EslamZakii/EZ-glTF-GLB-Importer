"""Pure-Python quaternion helpers (x, y, z, w order, as stored in glTF)."""
import math
from typing import List, Sequence, Tuple

Quat = Tuple[float, float, float, float]


def normalize(q: Sequence[float]) -> Quat:
    length = math.sqrt(sum(c * c for c in q)) or 1.0
    return (q[0] / length, q[1] / length, q[2] / length, q[3] / length)


def slerp(a: Sequence[float], b: Sequence[float], t: float) -> Quat:
    a, b = normalize(a), normalize(b)
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0.0:  # take the short way round
        b = tuple(-c for c in b)
        dot = -dot
    if dot > 0.9995:
        return normalize(tuple(x + (y - x) * t for x, y in zip(a, b)))
    theta = math.acos(dot)
    sin_theta = math.sin(theta)
    wa = math.sin((1.0 - t) * theta) / sin_theta
    wb = math.sin(t * theta) / sin_theta
    return tuple(wa * x + wb * y for x, y in zip(a, b))


def angle_degrees(a: Sequence[float], b: Sequence[float]) -> float:
    dot = abs(sum(x * y for x, y in zip(normalize(a), normalize(b))))
    return math.degrees(2.0 * math.acos(min(1.0, dot)))


def densify_rotation_keys(
    times: Sequence[float], quats: Sequence[Sequence[float]], max_step_degrees: float = 10.0
) -> Tuple[List[float], List[Quat]]:
    """Insert slerp-sampled keys wherever neighbouring keys rotate more than ``max_step_degrees``.

    Maya interpolates Euler channels linearly while glTF slerps quaternions; small steps make
    the two agree. Per-frame baked animation (the common case) gets no extra keys.
    """
    if not times:
        return [], []
    out_times, out_quats = [float(times[0])], [normalize(quats[0])]
    for i in range(1, len(times)):
        a, b = quats[i - 1], quats[i]
        steps = max(1, int(math.ceil(angle_degrees(a, b) / max_step_degrees)))
        for step in range(1, steps + 1):
            t = step / float(steps)
            out_times.append(times[i - 1] + (times[i] - times[i - 1]) * t)
            out_quats.append(normalize(b) if step == steps else slerp(a, b, t))
    return out_times, out_quats
