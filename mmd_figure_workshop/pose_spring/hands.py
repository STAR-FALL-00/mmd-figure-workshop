# SPDX-License-Identifier: GPL-3.0-or-later
"""MMD hand relaxation and pole-preserving two-link arm posing."""

import math
from mathutils import Quaternion, Vector
from .engine import unit, cap_direction, set_pose, accepts


def lookup(arm):
    from .mapping import names

    return names(arm)


def turn(pb, rotation):
    m = rotation.to_matrix().to_4x4() @ pb.matrix
    m.translation = pb.matrix.translation
    set_pose(pb, m, pb.parent.matrix if pb.parent else None)


def hand_pose(ctx, style):
    rig = ctx.object
    cfg = rig.pose_spring
    b = lookup(rig)
    count = 0
    status = []
    flex = {
        "SOFT": [(3, 12, 6), (8, 17, 9), (14, 22, 11), (19, 25, 12), (8, 14, 10)],
        "NEAR": [(5, 17, 7), (12, 24, 10), (17, 29, 11), (20, 33, 12), (8, 14, 14)],
        "OPEN": [(2, 5, 3), (3, 7, 4), (4, 9, 4), (7, 10, 6), (6, 8, 5)],
        "WRIST": [],
    }[style]
    for side, sign in (("左", 1), ("右", -1)):
        if not (cfg.left_hand if sign == 1 else cfg.right_hand):
            continue
        get = lambda k: b.get(side + k)
        wr = get("手首")
        el = get("ひじ") or get("肘")
        mid = get("中指1")
        index = get("人指1") or get("人差指1")
        little = get("小指1")
        if not all((wr, el, mid, index, little)):
            continue
        aim = unit(mid.head - wr.head)
        axis = unit(wr.head - el.head)
        desired = cap_direction(aim, axis, cfg.wrist_limit)
        old_angle = math.degrees(aim.angle(axis))
        if accepts(wr):
            turn(wr, aim.rotation_difference(desired))
            ctx.view_layer.update()
            count += 1
        angle = math.degrees(unit(mid.head - wr.head).angle(axis))
        status.append("%s腕 %.0f° → %.0f°" % (side, old_angle, angle))
        if not flex:
            continue
        rest = lambda p: p.bone.head_local
        forward = unit(rest(mid) - rest(wr))
        across = unit(rest(little) - rest(index))
        across = unit(across - forward * across.dot(forward))
        inside = unit(across.cross(forward)) * sign
        r = math.radians
        for digit, name in enumerate(("人指" if get("人指1") else "人差指", "中指", "薬指", "小指", "親指")):
            for j, num in enumerate(("012" if digit == 4 else "123")):
                p = get(name + num)
                if not p or not accepts(p) or p.spring_proxy.enabled and p.spring_proxy.role == "SWING":
                    continue
                bend = r(flex[digit][j] * cfg.curl)
                if digit == 4:
                    rot = Quaternion(forward, -sign * bend) @ Quaternion(
                        inside, -sign * r(14 * cfg.curl * [0.45, 0.55, 0.05][j])
                    )
                else:
                    rot = Quaternion(across, sign * bend)
                    if not j:
                        spread = [-5.0, -0.8, 2.0, 6.5][digit] * cfg.opening
                        rot = Quaternion(inside, -sign * r(spread)) @ rot
                # Use the rest basis each time so a repeated click is idempotent.
                base = p.bone.matrix_local.to_quaternion()
                q = base.inverted() @ rot @ base
                if p.rotation_mode == "QUATERNION":
                    p.rotation_quaternion = q
                elif p.rotation_mode == "AXIS_ANGLE":
                    ax, ang = q.to_axis_angle()
                    p.rotation_axis_angle = (ang, *ax)
                else:
                    p.rotation_euler = q.to_euler(p.rotation_mode, p.rotation_euler)
                count += 1
    if not count:
        raise ValueError("找不到能调整的日文 MMD 手首、手指和ひじ骨。请确认左右手开关")
    ctx.view_layer.update()
    return "  ".join(status)


class ArmReach:
    def __init__(self, ctx, side):
        self.ctx = ctx
        b = lookup(ctx.object)
        self.upper = b.get(side + "腕")
        self.elbow = b.get(side + "ひじ") or b.get(side + "肘")
        self.wrist = b.get(side + "手首")
        if not (self.upper and self.elbow and self.wrist):
            raise ValueError("需要 MMD 的腕、ひじ、手首骨")
        if not (accepts(self.upper) and accepts(self.elbow)):
            raise ValueError("手臂正由 IK 或其他约束驱动")
        self.names = [self.upper.name, self.elbow.name, self.wrist.name]
        a, m, z = self.upper.head.copy(), self.elbow.head.copy(), self.wrist.head.copy()
        self.start = (a, m, z)
        self.len1 = (m - a).length
        self.len2 = (z - m).length
        direction = unit(z - a)
        self.pole = unit(m - a - direction * (m - a).dot(direction), unit(direction.orthogonal()))
        if min(self.len1, self.len2) < 1e-6:
            raise ValueError("手臂骨长度不足")

    def place(self, target):
        a, m, z = self.start
        l, r = self.len1, self.len2
        direction = unit(target - a)
        # Bound very short or over-extended reaches and retain the elbow plane.
        d = max(abs(l - r) + min(l, r) * 0.035, min((target - a).length, (l + r) * 0.998))
        pole = unit(self.pole - direction * direction.dot(self.pole), unit(direction.orthogonal()))
        along = (l * l - r * r + d * d) / (2 * d)
        elbow = a + direction * along + pole * math.sqrt(max(0, l * l - along * along))
        wrist = a + direction * d
        turn(self.upper, unit(self.elbow.head - a).rotation_difference(unit(elbow - a)))
        self.ctx.view_layer.update()
        turn(self.elbow, unit(self.wrist.head - self.elbow.head).rotation_difference(unit(wrist - self.elbow.head)))
        self.ctx.view_layer.update()
        return self.wrist.head.copy()
