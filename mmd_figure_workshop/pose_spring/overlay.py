# SPDX-License-Identifier: GPL-3.0-or-later
"""Wireframe proxy gizmos scoped to the active armature in pose mode."""

import bpy, math
from mathutils import Vector
from . import runtime, fingercheck
from .engine import Shape, profile, X, Y, Z
from .setup import ready

_line = None
_hud = None
stroke_arm = None
stroke_keys = ()
goal = None
RING = [(math.cos(i * math.pi / 10), math.sin(i * math.pi / 10)) for i in range(21)]


def geometry(shape, lines):
    def loop(points):
        last = None
        for p in points:
            if last is not None:
                lines.extend((last, p))
            last = p

    a, b, c = shape.a, shape.b, shape.center
    x, y, z = (shape.q @ u for u in (X, Y, Z))
    if shape.kind == "BOX":
        xx, yy, zz = (v * j for v, j in zip((x, y, z), shape.size))
        for axis, m, n in [(xx, yy, zz), (yy, zz, xx), (zz, xx, yy)]:
            for i, j in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                corner = c + m * i + n * j
                lines.extend((corner - axis, corner + axis))
    elif shape.kind == "SPHERE" or (a - b).length < 1e-8:
        for u, v in ((x, y), (y, z), (z, x)):
            loop(c + (u * h + v * k) * shape.r for h, k in RING)
    else:
        for p in (a, b):
            loop(p + (x * h + z * k) * shape.r for h, k in RING)
        for u in (x, z):
            for sign in (-1, 1):
                dr = u * (shape.r * sign)
                lines.extend((a + dr, b + dr))
            for p, sign in ((a, -1), (b, 1)):
                loop(p + (u * h + y * (sign * k)) * shape.r for h, k in RING[:11])


def rig():
    con = bpy.context
    if not ready(con) or not con.space_data or con.space_data.type != "VIEW_3D":
        return None
    if not con.space_data.overlay.show_overlays:
        return None
    o = con.object
    if (
        (o.pose_spring.draw and len(o.pose_spring.slots)) or o == stroke_arm or fingercheck.current(o)
    ) and o.visible_get():
        return o
    return None


def draw_lines():
    o = rig()
    if o is None:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    pal = (
        (0.075, 0.96, 0.62, 0.78),
        (0.16, 0.63, 1, 0.8),
        (1.0, 0.54, 0.055, 1.0),
        (1.0, 0.94, 0.47, 1.0),
        (1.0, 0.63, 0.04, 0.85),
        (1.0, 0.032, 0.105, 1.0),
    )
    batches = [[] for _ in pal]
    c = o.pose_spring
    report = fingercheck.current(o)
    if report:
        batches[4] = report.edges
        batches[5] = report.fingers
    if stroke_arm == o and stroke_keys:
        ps = [o.pose.bones.get(k) for k in stroke_keys]
        if None not in ps:
            pts = [o.matrix_world @ p.head for p in ps] + [o.matrix_world @ ps[-1].tail]
            for a, b in zip(pts[:-1], pts[1:]):
                batches[0].extend((a, b))
            rr = max(0.00002, sum((a - b).length for a, b in zip(pts[:-1], pts[1:])) * 0.026)
            rv = bpy.context.region_data
            facing = rv.view_rotation
            right, up = facing @ X, facing @ Y
            for i, pos in enumerate(pts):
                r = rr * (1 if i == len(ps) else 0.53)
                loop = [pos + (u * right + v * up) * r for u, v in RING]
                for a, b in zip(loop[:-1], loop[1:]):
                    batches[0 if i < len(ps) else 3].extend((a, b))
            if goal is not None:
                batches[2].extend((pts[-1], goal))
                for axis in (right, up):
                    batches[2].extend((goal - axis * rr, goal + axis * rr))
    for pb in o.pose.bones if c.draw else ():
        e = pb.spring_proxy
        if not e.enabled or (c.overlay_selected and not (pb.select if hasattr(pb, "select") else pb.bone.select)):
            continue
        idx = (
            (3 if pb.bone == o.data.bones.active else 2)
            if (pb.select if hasattr(pb, "select") else pb.bone.select)
            else int(e.role == "FIXED")
        )
        shp = Shape(pb, o.matrix_world @ pb.matrix, profile(o, pb))
        geometry(shp, batches[idx])
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    blend = gpu.state.blend_get()
    depth = gpu.state.depth_test_get()
    try:
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE" if c.overlay_xray or stroke_arm == o or report else "LESS_EQUAL")
        for color, points in zip(pal, batches):
            if points:
                batch = batch_for_shader(shader, "LINES", {"pos": points})
                shader.bind()
                shader.uniform_float("color", color)
                batch.draw(shader)
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)


def draw_text():
    o = rig()
    if o is None:
        return
    import blf

    s = runtime.live()
    label = ""
    if stroke_arm == o and stroke_keys:
        label = "拖动骨链    %d 节    ·    绿线是骨链    黄圈是末端    十字是目标" % len(stroke_keys)
    elif fingercheck.current(o):
        report = fingercheck.current(o)
        if report.pairs:
            label = "红色指面   /   黄色邻面    ·    %d 对相交    ·    %s 与 %s" % (
                (report.pairs,) + report.contacts.most_common(1)[0][0]
            )
        else:
            label = "本帧未检出指面相交   ·   %d 个手指三角面" % sum(report.count.values())
    elif o.pose_spring.edit:
        label = "代理编辑   Shift A 添加    G 移动    S 尺寸    R 转向    X 移除    Tab 完成"
    elif s and s.arm == o:
        label = "随骨预览    %d 摆动    %d 碰撞体    %d 次修正" % (len(s.keys), len(s.fixed), s.contacts)
    if label:
        scale = bpy.context.preferences.system.ui_scale
        text = 0
        blf.size(text, int(14 * scale))
        blf.enable(text, blf.SHADOW)
        blf.shadow(text, 3, 0.0, 0.0, 0.0, 1.0)
        blf.shadow_offset(text, 1, -1)
        blf.position(text, 24 * scale, 62 * scale, 0)
        blf.color(text, 1.0, 0.87, 0.45, 1.0)
        blf.draw(text, label)
        blf.disable(text, blf.SHADOW)


def ensure(context=None):
    global _line, _hud
    if bpy.app.background:
        return
    if _line is None:
        _line = bpy.types.SpaceView3D.draw_handler_add(draw_lines, (), "WINDOW", "POST_VIEW")
        _hud = bpy.types.SpaceView3D.draw_handler_add(draw_text, (), "WINDOW", "POST_PIXEL")
    if context:
        runtime.redraw()


def remove():
    global _line, _hud, goal, stroke_keys, stroke_arm
    stroke_arm = goal = None
    stroke_keys = ()
    for handle in (_line, _hud):
        if handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")
    _line = None
    _hud = None
