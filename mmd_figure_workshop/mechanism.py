# SPDX-License-Identifier: GPL-3.0-or-later
"""Parametric mechanisms in mm. These are local, user-adjustable constructions, not supplier parts."""

import math
import numpy as np
from . import solid as so
from .core import norm, unit, bound

M = so.M


def hinge(d=8.0, fit=0.2, pin=3.2, wall=0.85, axial=0.23):
    bound(d, 3.0, 45.0, "铰链直径")
    r = d / 2.0
    h = d * 0.52
    bore = pin * 0.5 + fit
    if r - bore < wall:
        raise ValueError("销孔外余量不足，请增大铰链或减小销径")
    # Symmetric yoke and center tongue with a shouldered pin inserted from +Z.
    span = max(d * 0.34, wall * 1.3)
    lip = h - span / 2 - axial
    if lip < wall:
        raise ValueError("叉耳厚度不足，请增大铰链直径")
    mid = span * 0.5
    root = -r - fit * 2 - wall * 0.7
    lo = so.cylinder(r, -h, -mid - axial)
    hi = so.cylinder(r, mid + axial, h)
    arm = so.box((d * 0.97, d * 0.77, lip), (-d * 0.48, 0, h - lip / 2))
    neck = so.box((d * 1.32 + root, d * 0.72, h * 2), ((root - d * 1.32) * 0.5, 0, 0))
    hole = so.cylinder(bore, -h - 2, h + 2)
    fixed = so.batch([hi, lo, arm, arm.mirror((0, 0, 1)), neck]) - hole
    flap = so.cylinder(r, -mid, mid) + so.box((d * 1.28, d * 0.73, span), (0.63 * d, 0, 0))
    moving = flap - hole
    head = max(0.92, 0.110 * d)
    rad = pin * 0.5
    shaft = so.cylinder(rad, -h - 0.3 * head, h + axial) + so.cylinder(rad * 1.38, h + axial, h + axial + head)
    shaft += so.cylinder(rad * 0.87, -h - 0.76 * head, -h - 0.3 * head, rad)
    return {"01_叉耳": so.check(fixed), "02_活动舌": so.check(moving), "03_带帽轴": so.check(shaft)}, dict(
        type="HINGE",
        axis=np.array([0.0, 0.0, 1.0]),
        moving=["02_活动舌"],
        stationary=["01_叉耳", "03_带帽轴"],
        pin_d=pin,
        radial=fit,
        axial=axial,
        diameter=d,
        ear_wall=lip,
        assembly=["活动舌沿 +X 侧进入叉耳", "带帽轴自 +Z 压入，仅在远端与外耳固定，勿粘活动舌"],
        design_note="需实测轴配合与承重，按材料选择胶接或金属轴",
    )


def ball(d=8.0, fit=0.2, wall=1.1, axial=0.08):
    r = d * 0.5
    inside = r + fit
    t = max(wall, min(1.7, 0.26 * r))
    outside = inside + t
    stem = max(0.34 * r, 0.78)
    collar = r * 0.46
    drop = outside * 1.95
    # A split capture socket. The front aperture at the capture lip is smaller than the ball.
    if r - stem < fit + 0.4:
        raise ValueError("球头太小，球颈无法避让")
    core = M.sphere(r, 52) + so.cylinder(stem, 0.3 * r, 2.42 * r, n=40)
    lip = max(r * 0.46, math.sqrt(max(0, inside**2 - (r - 0.12) ** 2)) + 0.18)
    if lip >= inside - 0.12:
        raise ValueError("球径不足以留住球头")
    cup = M.sphere(outside, 60) + so.cylinder(max(1.6, collar * 1.5), -drop, -inside, n=48)
    cup = so.check(cup - M.sphere(inside, 56))
    cut = so.cylinder((inside**2 - lip**2) ** 0.5 + 0.04, lip, outside + 1.0, outside + 1.2, n=56)
    cup = so.check(cup - cut)
    if (inside**2 - lip**2) ** 0.5 + 0.04 >= r:
        raise ValueError("球窝开口过宽")
    half = unit([0.0, 1.0, 0.0])
    front = cup.trim_by_plane(-half, axial / 2)
    back = cup.trim_by_plane(half, axial / 2)
    return {"01_球窝前片": so.check(front), "02_球窝后片": so.check(back), "03_球头": so.check(core)}, dict(
        type="BALL",
        axis=np.array([0.0, 1.0, 0.0]),
        moving=["03_球头"],
        stationary=["01_球窝前片", "02_球窝后片"],
        diameter=d,
        radial=fit,
        wall=t,
        lip_aperture=2 * ((inside**2 - lip**2) ** 0.5 + 0.04),
        assembly=["球头沿 +Y 侧放入前窝", "从 +Y 合拢后窝，只固定两半外缘"],
        design_note="分体窝用于检验包络和避让。保持力、磨损和锁止取决于打样与材料",
    )


def support(height=94.0, post_d=5.0, base_d=74.0, base_h=5.0, fit=0.2, waist=27.0, axial=0.25, style="BEVEL"):
    h = height
    r = post_d / 2
    if base_h <= 1.7 or h < r * 5:
        raise ValueError("底座或高度不足")
    base = so.circle_plate(base_d, base_h, style)
    # A blind socket leaves the underside intact. Height is from plate top to open cradle centre.
    depth = min(base_h - 1.1, max(r * 2.2, 2.4))
    insertion = depth - axial
    center = np.array([0.0, min(base_d * 0.305, waist * 0.58 + r * 1.7), 0.0])
    if style == "OVAL":
        center[1] *= 0.82
    if center[1] - r < waist * 0.5 + 0.8 or center[1] + r + fit + 1.2 > base_d * 0.47 * (
        0.72 if style == "OVAL" else 1
    ):
        raise ValueError("底座放不下腰托与立杆，增大直径或减小腰托开口")
    socket = so.cylinder(r + fit, -depth, 0.5).translate(center)
    base = so.check(base - socket)
    post = so.cylinder(r, -insertion, h + 1.25).translate(center)
    # Open-front padded C-shape with a transverse connector at the back.
    radius = waist / 2 + fit
    bar = max(1.35, min(2.5, r * 0.75))
    thick = max(3.0, post_d * 0.87)
    cuff = so.cylinder(radius + bar, h - thick * 0.5, h + thick * 0.5, n=96) - so.cylinder(
        radius, h - thick, h + thick, n=96
    )
    cuff = cuff - so.box((2.45 * (radius + bar), 2.4 * radius, thick * 3), (0, -radius * 1.2 - radius * 0.1, h))
    dist = center[1] - radius
    beam = so.box((max(3.0, post_d * 0.8), dist, thick), (0, radius + dist / 2, h))
    top = so.batch([cuff, beam, post])
    if len(top.decompose()) != 1:
        raise ValueError("撑杆与腰托未连接")
    return {"01_承重底座": base, "02_腰托与立杆": top}, dict(
        type="POST",
        axis=np.array([0.0, 0.0, 1.0]),
        moving=["02_腰托与立杆"],
        stationary=["01_承重底座"],
        height=h,
        post=post_d,
        base_d=base_d,
        radial=fit,
        depth=insertion,
        top_center=[0.0, 0.0, h],
        waist_d=waist,
        opening="-Y",
        assembly=["立杆向下插入盲孔", "从前方将腰部靠入托环，用透明带锁住开口"],
        design_note="腰托为开放结构，按量得的腰围调节。打印前检查头发、翅膀与撑杆间隙",
    )


def carrier(props):
    return {k: v for k, v in props.items() if k not in ["axis", "moving", "stationary"]}


def place(items, meta, point, axis, up=None):
    R = so.frame(axis, up)
    placed = {k: so.check(m.transform(np.column_stack((R, point)))) for k, m in items.items()}
    data = {**meta, "axis": R @ meta["axis"], "center": np.asarray(point, float), "matrix": R}
    return placed, data


def validate(items, meta, angle=55.0, steps=28):
    from . import checks

    fixed = {k: items[k] for k in meta["stationary"]}
    moving = {k: items[k] for k in meta["moving"]}
    rows = {name: checks.verify(*so.extract(obj), samples=2000)[0] for name, obj in items.items()}
    OK = all(r["exportable"] and r.get("solids") == 1 for r in rows.values())
    pairs = checks.pairs(items, meta.get("radial", 0.3) + 0.2)
    route = []
    if meta["type"] == "POST":
        route.append(checks.travel(moving, fixed, meta["axis"], meta["depth"] + 4, steps))
    else:
        for deg in [angle, -angle]:
            route.append(checks.travel(moving, fixed, meta["axis"], deg, steps, True, meta["center"]))
    if meta["type"] == "HINGE":
        loc = meta["matrix"]
        d = meta["diameter"]
        pin_name = list(items)[2]
        stator = list(items)[0]
        blade = list(items)[1]
        route.append(checks.travel({blade: items[blade]}, {stator: items[stator]}, loc[:, 0], d * 2, 14))
        route.append(
            checks.travel(
                {pin_name: items[pin_name]}, {stator: items[stator], blade: items[blade]}, loc[:, 2], d * 2, 12
            )
        )
    elif meta["type"] == "BALL":
        front, back, ball = list(items)
        loc = meta["matrix"]
        d = meta["diameter"]
        route.append(checks.travel({ball: items[ball]}, {front: items[front]}, loc[:, 1], d * 2, 10))
        route.append(
            checks.travel({back: items[back]}, {front: items[front], ball: items[ball]}, loc[:, 1], d * 2, 10)
        )
    return dict(
        design=meta,
        parts=rows,
        pairs=pairs,
        tests=route,
        valid=OK and all(not r["conflict"] for r in pairs),
        motion=all(q["clear_samples"] and not q["sweep_warning"] for q in route),
        note="转动为逐角度采样，组装为单方向连续平移；没有模拟摩擦、塑料变形或疲劳。",
    )


def create(kind=None, point=None, axis=None, up=None, **params):
    from . import studio as s, parts
    import json
    from .core import save, encode

    c = s.cfg()
    s.ensure_print()
    kind = kind or c.joint
    if point is None or axis is None:
        point, axis = parts.boundary_axis()
        if c.plane_axis == "BONE" and kind == "HINGE":
            # Translate a deformer's length axis to a hinge pivot, using local bone X for its axis.
            bone = c.rig.data.bones.active
            posebone = c.rig.pose.bones[bone.name]
            matrix = np.asarray(c.rig.matrix_world @ posebone.matrix)
            up = unit(matrix[:3, 1])
            axis = unit(matrix[:3, 0])
    if kind == "HINGE":
        m, meta = hinge(params.get("diameter", c.size), c.fit, c.pin_d, max(0.68, c.limit), c.axial)
    elif kind == "BALL":
        m, meta = ball(params.get("diameter", c.size), c.fit, max(0.96, c.limit))
    elif kind in ("POST", "CUFF"):
        m, meta = support(
            params.get("height", c.stand_h),
            c.post_d,
            c.base_d,
            c.base_h,
            c.fit,
            params.get("waist", c.waist),
            c.axial,
            c.base_shape,
        )
    else:
        raise ValueError(kind)
    bodies, meta = place(m, meta, point, axis, up)
    r = validate(
        bodies, meta, params.get("angle", c.ball_angle if kind == "BALL" else c.angle), params.get("steps", c.samples)
    )
    s.object_mode()
    out = []
    for j, (name, item) in enumerate(bodies.items()):
        ob = parts.add_solid(
            item,
            name,
            "HINGE" if name in meta["moving"] else ("PIN" if name.endswith("轴") else "OTHER"),
            group="40 机构",
            mechanism=meta["type"],
            motion=name in meta["moving"],
            center=list(point),
            axis=list(meta["axis"]),
        )
        out.append(ob)
    from . import assembly

    assembly.group(out, kind)
    assembly.route_keys(out, assembly.mechanism_steps(out, meta))
    s.select(*out)
    path = save(
        s.step("08 " + {"HINGE": "铰链", "BALL": "球窝", "POST": "支架"}[meta["type"]]) / "机构与运动.json", r
    )
    s.record(
        "机构",
        ("结构通过" if r["valid"] else "结构待查") + " · " + ("测试范围通过" if r["motion"] else "运动或装入有干涉"),
        [path],
    )
    return out, r


def hinge_embed(base, point, pin_axis, toward_end, d=7.0, fit=0.2, pin=2.65, wall=0.8, axial=0.24):
    """Replace a narrow band around a joint. Keep all original triangles outside the two planar interfaces."""
    n = unit(np.array(pin_axis, dtype=float))
    if norm(np.cross(n, toward_end)) < 0.000001:
        raise ValueError("铰链轴与肢体方向平行")
    R = so.frame(n, toward_end)
    # The size is inferred in millimetres. Keep bores and web open.
    local = base.transform(np.column_stack((R.T, -R.T @ point)))
    x = d * 0.90
    proximal = so.check(local.trim_by_plane((-1.0, 0.0, 0.0), x), "近端")
    distal = so.check(local.trim_by_plane((1.0, 0.0, 0.0), x), "远端")
    parts, meta = hinge(d, fit, pin, wall, axial)
    k1, k2, k3 = parts
    if so.overlap(proximal, parts[k1]) < wall**3 or so.overlap(distal, parts[k2]) < wall**3:
        raise ValueError("骨点未落在实体内或预留料不足，请调整中心、轴向和尺寸")
    parts[k1] = so.check(parts[k1] + proximal)
    parts[k2] = so.check(parts[k2] + distal)
    if any(len([sub for sub in t.decompose() if sub.volume() > 0]) != 1 for t in parts.values()):
        raise ValueError("接合后存在浮块，请调整孔位或先合并相交组件")
    meta.update(replaced_band_mm=2 * x, embedded=True)
    return place(parts, meta, point, n, toward_end)


def at_bone(a, bone_name):
    if not a or not bone_name:
        raise ValueError("在姿势模式选中膝、肘或目标骨")
    from . import studio as s

    b = a.pose.bones.get(bone_name)
    if not b:
        raise ValueError("未找到活动骨 " + bone_name)
    w = a.matrix_world
    head = np.array((w @ b.head)[:]) * s.mm()
    tail = np.array((w @ b.tail)[:]) * s.mm()
    child = max(
        [p for p in b.children if (p.head - b.head).length > b.length * 0.4],
        key=lambda q: (q.head - b.head).length,
        default=None,
    )
    if child and (norm(tail - head) < 0.01 or norm(tail - head) < s.mm() * 0.5 * (child.head - b.head).length):
        tail = np.array((w @ child.head)[:]) * s.mm()
    upper = b.parent
    while upper and norm(np.array((w @ upper.head)[:]) * s.mm() - head) < 0.1:
        upper = upper.parent
    if not upper:
        x = unit(tail - head)
        axis = so.frame(x)[:, 0]
    else:
        shoulder = np.array((w @ upper.head)[:]) * s.mm()
        before = unit(head - shoulder)
        after = unit(tail - head)
        x = unit(before + after)
        if norm(x) < 0.25:
            x = after
        axis = unit(np.cross(before, after)) if norm(np.cross(before, after)) > 0.08 else so.frame(x)[:, 0]
    return head, axis, x


def embed_object(o, point, pin_axis, toward_end, label="铰链", **params):
    from . import studio as s, parts
    from .core import save

    c = s.cfg()
    s.ensure_print(o)
    b, meta = hinge_embed(
        parts.solid(o),
        np.asarray(point, float),
        pin_axis,
        toward_end,
        d=params.get("d", c.size),
        fit=c.fit,
        pin=params.get("pin", c.pin_d),
        wall=c.limit,
        axial=c.axial,
    )
    r = validate(b, meta, params.get("angle", c.angle), params.get("steps", c.samples))
    if not r["valid"]:
        raise ValueError("关节插入发生碰撞、非流形或穿面，请调整骨点、铰链径或厚度")
    s.object_mode()
    obs = [
        parts.add_solid(
            v,
            label + " · " + k,
            "PIN" if k.endswith("轴") else ("HINGE" if k in meta["moving"] else "OTHER"),
            group="41 实装关节",
            mechanism="HINGE",
            motion=k in meta["moving"],
            center=list(point),
            axis=list(meta["axis"]),
        )
        for k, v in b.items()
    ]
    from . import assembly

    assembly.group(obs, label)
    assembly.route_keys(obs, assembly.mechanism_steps(obs, meta))
    s.stash([o])
    s.select(*obs)
    file = save(s.step("08 " + label) / "关节实装.json", r)
    s.record("实装铰链", f"{len(obs)} 件 · " + ("采样与路径通过" if r["motion"] else "运动范围待调整"), [file])
    return obs, r
